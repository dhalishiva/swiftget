"""Standalone GTK smoke test. Set HOME to an empty temporary directory first."""
import os
import sys
import time
import tempfile
import threading
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import bridge
import destinations
import engine
import manager as m


class TestServer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        requests.append(self.path)
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Disposition', 'attachment; filename=ignored.zip')
        self.end_headers()
        self.wfile.write(data[:65536])
        time.sleep(.65)
        self.wfile.write(data[65536:])


def exercise():
    root = os.path.join(os.environ['HOME'], 'Downloads', 'SwiftGet')
    temp = os.path.join(root, 'temp')
    assert ui.config['folder'] == root
    assert ui.config['connections'] == 64
    assert ui.config['parallel'] == 2
    assert all(os.path.isdir(os.path.join(root, t[0])) for t in destinations.GROUPS)
    assert ui.jobs[0]['state'] == 'Paused'
    ui.jobs.clear()
    assert ui.request(dict(action='review', urls=[url+'/file'], filename='Studio session.flac'))['ok']
    yield 950
    review = ui.review
    assert review and not requests and not ui.jobs and not os.listdir(temp)
    assert review.path.get_text() == os.path.join(root, 'Audio')
    assert review.name.get_text() == 'Studio session.flac'
    assert review.url.get_text() == url+'/file'
    review.name.set_text('sample.zip')
    assert review.path.get_text() == os.path.join(root, 'Compressed')
    review.name.set_text('opaque.unknown')
    assert review.path.get_text() == temp
    ui.resume_jobs()
    yield 300
    assert not requests
    review.dialog.response(m.Gtk.ResponseType.CANCEL)
    yield 350
    assert not ui.pending and not ui.jobs and not requests
    ui.enqueue([url+'/one.mp4',url+'/two.zzzzz'])
    yield 350
    assert ui.review.path.get_text() == os.path.join(root, 'Video')
    ui.review.url.set_text(url+'/edited.pdf')
    assert ui.review.name.get_text() == 'edited.pdf'
    assert ui.review.path.get_text() == os.path.join(root, 'Documents')
    ui.review.name.set_text('../forbidden')
    ui.review.start.clicked()
    assert ui.review.error.get_visible() and not ui.jobs
    ui.review.name.set_text('Renamed.pdf')
    custom = os.path.join(os.environ['HOME'], 'Elsewhere')
    ui.review.path.set_text(custom)
    ui.review.name.set_text('Renamed.txt')
    assert ui.review.path.get_text() == custom
    ui.review.start.clicked()
    yield 420
    assert any(f.endswith('.part') for f in os.listdir(temp))
    assert os.listdir(custom) == [] and requests == ['/edited.pdf']
    assert ui.review.path.get_text() == temp
    yield 1100
    assert ui.jobs[0]['state'] == 'Finished', ui.jobs
    with open(os.path.join(custom, 'Renamed.txt'), 'rb') as out:
        assert out.read() == data
    assert not os.listdir(temp)
    ui.review.start.clicked()
    yield 1450
    assert os.listdir(temp)==['two.zzzzz']
    assert not ui.pending and ui.jobs[1]['state'] == 'Finished'
    assert requests == ['/edited.pdf', '/two.zzzzz']
    assert not engine.load(ui.path, {})['pending']
    print('Confirmation, cancellation, editing, queue isolation, temp staging and final moves passed')


def step():
    try:
        m.GLib.timeout_add(next(steps), step)
    except StopIteration:
        results.append(True)
        m.Gtk.main_quit()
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
    data = os.urandom(256*1024)
    requests = []
    http = HTTPServer(('127.0.0.1', 0), TestServer)
    url = 'http://127.0.0.1:{}'.format(http.server_port)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    old = engine.new_job(url+'/old', os.environ['HOME'])
    engine.save(os.path.join(bridge.DATA,'queue.json'),
                dict(folder=os.environ['HOME'], jobs=[old], parallel=2, connections=4))
    ui = m.Manager(server)
    results = []
    steps = exercise()
    m.GLib.timeout_add(100,step)
    m.Gtk.main()
    http.shutdown()
    server.close()
    assert results
