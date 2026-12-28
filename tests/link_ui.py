"""GTK integration test for right-click Properties. Run in a disposable HOME."""
import os
import sys
import threading
import traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import bridge
import engine
import manager as m
from test_engine import HTTP, Handler


def wait_for(predicate):
    for _ in range(130):
        if predicate():
            return
        yield 40
    raise AssertionError('Timed out waiting for GTK or transfer')


def open_properties(job):
    row = ui.rows[job['id']]
    event = m.Gdk.Event.new(m.Gdk.EventType.BUTTON_PRESS)
    event.window = row.widget.get_window()
    event.button = 3
    event.time = m.Gtk.get_current_event_time()
    event.x = event.y = event.x_root = event.y_root = 100.0
    display = m.Gdk.Display.get_default()
    pointer = (display.get_default_seat().get_pointer() if m.Gtk.get_minor_version() >= 20
               else display.get_device_manager().get_client_pointer())
    event.set_device(pointer)
    row.widget.emit('button-press-event',event)
    assert ui.selected_id == job['id']
    assert row.menu.get_visible()
    action = row.menu.get_children()[0]
    assert action.get_label()=='Properties'
    row.menu.popdown()
    action.activate()
    assert ui.details.link.get_text()==job['url']
    return ui.details


def exercise():
    # Start a non-range transfer and pause while the original socket is live.
    job = engine.new_job(url+'/plain',ui.config['folder'])
    job.update(name='Unchanged.zip',confirmed=True,temp=os.path.join(job['folder'],'temp'))
    ui.jobs.append(job)
    yield from wait_for(lambda: job['state']=='Downloading' and job['done']>0)
    ui.pause(job)
    yield from wait_for(lambda: job['state']=='Paused')
    progress = job['done']
    held = ui.held[job['id']]
    props = open_properties(job)
    props.link.set_text('file:///etc/passwd')
    props.save.clicked()
    assert props.message.get_visible() and not props.check
    props.link.set_text(url+'/missing')
    props.resume.clicked()
    yield from wait_for(lambda: props.check is None)
    assert '404' in props.message.get_text()
    assert held.parked.is_set() and job['done']==progress and job['url']==url+'/plain'
    props.link.set_text(url+'/renewed')
    props.resume.clicked()
    props.close()
    yield 350
    assert held.parked.is_set() and job['url']==url+'/plain'
    props = open_properties(job)
    props.link.set_text(url+'/file?new')
    http.slow=False
    props.save.clicked()
    yield from wait_for(lambda: ui.details is None)
    assert not held.is_alive() and job['id'] not in ui.held
    assert job['state']=='Paused' and job['done']==progress
    assert engine.load(ui.path,None)['jobs'][0]['url']==url+'/file?new'
    job.update(state='Failed',error='Expired link',restart_required=True)
    ui.refresh()
    props=open_properties(job)
    props.link.set_text(url+'/file?latest')
    props.resume.clicked()
    yield from wait_for(lambda: job['state']=='Finished')
    assert job['url']==url+'/file?latest' and job['name']=='Unchanged.zip'
    with open(os.path.join(job['folder'],job['name']),'rb') as f:
        assert f.read()==http.payload
    assert ('/file?latest','bytes={}-'.format(progress),http.tag) in http.logs
    assert not open_properties(job).link.get_editable()
    ui.details.close()
    print('Right-click, invalid link, cancel, held socket, Save, Save & resume and exact contents passed')


def step():
    try:
        m.GLib.timeout_add(next(steps),step)
    except StopIteration:
        results.append(True)
        m.Gtk.main_quit()
    except Exception:
        traceback.print_exc()
        m.Gtk.main_quit()
    return False


if __name__=='__main__':
    if not os.environ.get('HOME','').startswith('/tmp/') or os.path.exists(bridge.DATA):
        sys.exit('Use a fresh temporary HOME under /tmp.')
    bridge.prepare()
    m.init_gtk()
    lock,server=bridge.listen()
    http=HTTP(('127.0.0.1',0),Handler)
    http.payload=os.urandom(6*engine.CHUNK)
    http.tag,http.slow,http.logs,http.ignore_range='"constant"',True,[],False
    url='http://127.0.0.1:{}'.format(http.server_port)
    threading.Thread(target=http.serve_forever,daemon=True).start()
    ui=m.Manager(server)
    results=[]
    steps=exercise()
    m.GLib.timeout_add(100,step)
    m.Gtk.main()
    http.shutdown()
    server.close()
    assert results
