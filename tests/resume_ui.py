"""Exercise pause/resume controls with a loopback server and disposable HOME."""
import os
import sys
import threading
import traceback
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import bridge
import engine
import manager as m
from test_engine import HTTP, Handler


def click(job, first_word):
    buttons = ui.rows[job['id']].actions.get_children()
    button = next(b for b in buttons if b.get_tooltip_text().startswith(first_word))
    button.clicked()


def answer(response):
    for dialog in m.Gtk.Window.list_toplevels():
        if isinstance(dialog, m.Gtk.MessageDialog) and dialog.get_visible():
            dialog.response(response)
            return False
    return True


def wait_for(job, state):
    for _ in range(130):
        if job['state'] == state:
            return
        yield 40
    raise AssertionError((state, job))


def add_job(path):
    http.slow = True
    http.logs = []
    job = engine.new_job(url+path, ui.config['folder'])
    job.update(confirmed=True, temp=os.path.join(job['folder'],'temp'))
    ui.jobs.append(job)
    return job


def exercise():
    # A site that ignores Range must stay on one connection through two pauses.
    job = add_job('/plain')
    for i in range(2):
        yield from wait_for(job, 'Downloading')
        yield 120
        click(job, 'Pause')
        yield from wait_for(job, 'Paused')
        assert job['id'] in ui.held and job['id'] not in ui.work
        done = job['done']
        assert 0 < done < job['total']
        yield 320
        assert job['done'] == done
        if not i:
            click(job, 'Resume')
        else:
            ui.resume_all.clicked()
    http.slow = False
    yield from wait_for(job,'Finished')
    assert len(http.logs) == 1, http.logs
    with open(os.path.join(job['folder'],job['name']),'rb') as f:
        assert f.read()==http.payload
    print('Two pauses with the same HTTP response passed')

    job = add_job('/range')
    yield from wait_for(job, 'Downloading')
    click(job, 'Pause')
    yield from wait_for(job, 'Paused')
    assert 0 < job['done'] < job['total']
    part, meta = engine.files(job,bridge.DATA)
    saved = job['done']
    http.ignore_range = True
    http.slow = False
    click(job, 'Resume')
    yield from wait_for(job, 'Failed')
    assert job['restart_required'] and job['done'] == saved
    m.GLib.timeout_add(60,answer,m.Gtk.ResponseType.CANCEL)
    click(job, 'Retry')
    assert os.path.exists(part) and os.path.exists(meta)
    m.GLib.timeout_add(60,answer,3)
    click(job, 'Retry')
    assert ui.details.link.get_text() == job['url']
    ui.details.close()
    assert job['restart_required'] and job['done'] == saved
    http.ignore_range = False
    http.logs = []
    m.GLib.timeout_add(60,answer,2)
    click(job, 'Retry')
    yield from wait_for(job, 'Finished')
    assert all(h and not h.startswith('bytes=0-') for p,h,t in http.logs)
    with open(os.path.join(job['folder'],job['name']),'rb') as f:
        assert f.read()==http.payload
    print('Canceled restart and successful retry at the saved offset passed')

    job = add_job('/plain')
    yield from wait_for(job, 'Downloading')
    ui.pause_all.clicked()
    yield from wait_for(job, 'Paused')
    assert job['id'] in ui.held
    ui.quit()
    outcomes.append(job)


def step():
    try:
        m.GLib.timeout_add(next(steps), step)
    except StopIteration:
        pass
    except Exception:
        traceback.print_exc()
        m.Gtk.main_quit()
    return False


if __name__ == '__main__':
    if not os.environ.get('HOME', '').startswith('/tmp/') or os.path.exists(bridge.DATA):
        sys.exit('Use a fresh temporary HOME under /tmp for this test.')
    bridge.prepare()
    m.init_gtk()
    lock, server = bridge.listen()
    http = HTTP(('127.0.0.1', 0), Handler)
    http.payload = os.urandom(8*engine.CHUNK)
    http.tag, http.ignore_range = '"sample"', False
    url = 'http://127.0.0.1:{}'.format(http.server_port)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    ui = m.Manager(server)
    ui.config['connections'] = 2
    outcomes = []
    steps = exercise()
    m.GLib.timeout_add(100,step)
    m.Gtk.main()
    http.shutdown()
    server.close()
    assert outcomes and not ui.held and not ui.work
    assert engine.load(ui.path,{})['jobs'][-1]['state']=='Paused'
    assert os.path.isfile(engine.files(outcomes[0],bridge.DATA)[0])
    print('Quitting while a connection is held preserved the partial file')
