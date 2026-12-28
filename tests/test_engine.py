import base64
import hashlib
import io
import json
import os
import re
import shutil
import socketserver
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import engine
import bridge


class HTTP(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    request_queue_size = 128


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server
        data, tag = s.payload, s.tag
        header = self.headers.get('Range')
        s.logs.append((self.path, header, self.headers.get('If-Range')))
        if self.path == '/wide' and self.headers.get('If-Range'):
            # No request is answered until 64 separate sockets are in flight.
            try:
                s.rendezvous.wait(timeout=8)
            except threading.BrokenBarrierError:
                return self.send_error(400)
        if self.path == '/chunked':
            self.send_response(200)
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            self.wfile.write(b'3\r\nabc\r\n4\r\ndefg\r\n0\r\n\r\n')
            return
        if self.path == '/missing':
            return self.send_error(404)
        if self.path in ('/redirect','/rotating'):
            self.send_response(302)
            self.send_header('Location', '/blob' if self.path == '/redirect' else
                             '/object?signature=' + str(time.monotonic()))
            self.end_headers()
            return
        if self.path == '/empty':
            data = b''
            if header:
                return self.send_error(416)
        if self.path == '/transient' and len(s.logs) == 1:
            return self.send_error(503)
        ranged = header and self.path not in ('/plain', '/unknown')
        if s.ignore_range or (self.path == '/bad-range' and header != 'bytes=0-0'):
            ranged = False
        if ranged:
            first, last = header.split('=')[1].split('-')
            a = int(first)
            b = int(last) if last else len(data)-1
            self.send_response(206)
            self.send_header('Content-Range', 'bytes {}-{}/{}'.format(a, b, len(data)))
            data = data[a:b+1]
        else:
            self.send_response(200)
        if self.path == '/weak':
            self.send_header('ETag', 'W/' + tag)
            self.send_header('Last-Modified', 'Wed, 01 Apr 2020 10:00:00 GMT')
        elif self.path != '/no-tag':
            self.send_header('ETag', tag)
        if self.path != '/unknown':
            self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Disposition', 'attachment; filename="../../saved.zip"')
        self.end_headers()
        if self.path == '/short' and len(data) > 1:
            data = data[:len(data)//2]
        try:
            for i in range(0, len(data), 32768):
                self.wfile.write(data[i:i+32768])
                if s.slow:
                    time.sleep(.012)
        except (ConnectionResetError, BrokenPipeError):
            pass


class TestDownloads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = HTTP(('127.0.0.1', 0), Handler)
        cls.url = 'http://127.0.0.1:{}'.format(cls.http.server_port)
        cls.data = os.urandom(5 * engine.CHUNK + 17)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()

    def setUp(self):
        self.http.logs, self.http.slow = [], False
        self.http.ignore_range = False
        self.http.tag, self.http.payload = '"original"', self.data
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def run_job(self, path=None, job=None, expected=None, connections=engine.MAX_CONNECTIONS):
        job = job or engine.new_job(self.url + path, self.dir)
        w = engine.Transfer(job, self.dir, connections)
        w.start()
        w.join(15)
        self.assertEqual(w.info['state'], 'Finished', w.info)
        with open(os.path.join(self.dir, w.info['name']), 'rb') as f:
            self.assertEqual(f.read(), self.http.payload if expected is None else expected)
        self.assertFalse(any(os.path.exists(p) for p in engine.files(job, self.dir)))
        return w.info

    def test_64_simultaneous_connections(self):
        reached = threading.Event()
        self.http.rendezvous = threading.Barrier(64, action=reached.set)
        self.http.payload = os.urandom(64 * engine.CHUNK + 83)
        self.run_job('/wide')
        self.assertTrue(reached.is_set())
        ranges = [h for path, h, tag in self.http.logs if tag]
        self.assertEqual(len(set(ranges)), 64)
        self.assertEqual(len(ranges), 64)

    def test_resume_repartitions_only_missing_bytes(self):
        unit = engine.CHUNK
        old = [[(20*i + 3)*unit, (20*i + 20)*unit] for i in range(4)]
        parts = engine.plan_ranges(old, 64)
        self.assertEqual(len(parts), 64)
        for i, (a, b) in enumerate(old):
            section = parts[16*i:16*(i+1)]
            self.assertEqual((section[0][0], section[-1][1]), (a,b))
            self.assertTrue(all(x[1]==y[0] for x,y in zip(section,section[1:])))
        self.assertEqual(engine.plan_ranges([[100,100]],64), [])
        self.assertEqual(engine.plan_ranges([[0,512]],64), [[0,512]])
        self.assertEqual(engine.connection_limit(65),64)
        self.assertEqual(engine.connection_limit(0),1)

    def test_ranges_redirect_collision(self):
        j = self.run_job('/redirect', connections=4)
        self.assertEqual(j['name'], 'saved.zip')
        self.assertEqual(len([l for l in self.http.logs if l[0] == '/blob' and l[2]]), 4)
        self.assertEqual(self.run_job('/blob')['name'], 'saved (1).zip')

    def test_fallback(self):
        for path in ('/plain', '/unknown', '/no-tag', '/bad-range'):
            self.assertFalse(self.run_job(path)['resumable'])

    def test_chunked(self):
        self.run_job('/chunked', expected=b'abcdefg')

    def test_empty(self):
        self.run_job('/empty', expected=b'')

    def test_transient(self):
        self.run_job('/transient')

    def test_missing(self):
        w = engine.Transfer(engine.new_job(self.url + '/missing', self.dir), self.dir)
        w.run()
        self.assertEqual(w.info['state'], 'Failed')
        self.assertIn('404', w.info['error'])

    def test_short_read(self):
        w = engine.Transfer(engine.new_job(self.url + '/short', self.dir), self.dir, 1)
        w.run()
        self.assertEqual(w.info['state'], 'Failed')
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'saved.zip')))

    def paused(self, path="/blob", connections=64):
        self.http.slow = True
        w = engine.Transfer(engine.new_job(self.url + path, self.dir), self.dir, connections)
        w.start()
        for _ in range(500):
            if w.info['done'] > 500000:
                break
            time.sleep(.005)
        w.stop.set()
        w.join(5)
        self.assertEqual(w.info['state'], 'Paused')
        self.assertGreater(w.info['done'], 0)
        self.http.slow, self.http.logs = False, []
        return w.info

    def test_resume(self):
        j = self.paused()
        self.run_job(job=j)
        requested = [l[1] for l in self.http.logs if l[2]]
        self.assertFalse(any(r.startswith('bytes=0-') for r in requested))

    def assert_restart_blocked(self, job):
        part, meta = engine.files(job, self.dir)
        with open(part, 'rb') as f:
            saved = f.read()
        w = engine.Transfer(job, self.dir)
        w.run()
        self.assertEqual(w.info['state'], 'Failed', w.info)
        self.assertTrue(w.info['restart_required'])
        self.assertEqual(w.info['done'], job['done'])
        with open(part, 'rb') as f:
            self.assertEqual(f.read(), saved)
        self.assertTrue(os.path.exists(meta))
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'saved.zip')))

    def test_changed_etag_keeps_partial(self):
        j = self.paused()
        self.http.tag, self.http.payload = '"other"', self.data[::-1]
        self.assert_restart_blocked(j)

    def test_ignored_range_keeps_partial(self):
        j = self.paused()
        self.http.ignore_range = True
        self.assert_restart_blocked(j)
        self.http.ignore_range = False
        self.run_job(job=j)

    def test_rotating_redirect_and_weak_tag(self):
        for path in ('/rotating', '/weak'):
            j = self.paused(path, 1)
            self.assertTrue(j['resumable'])
            self.run_job(job=j)
            requests = [header for path, header, tag in self.http.logs
                        if path != '/rotating']
            self.assertTrue(all(h and not h.startswith('bytes=0-') for h in requests))
            got = sum(int(h.split('-')[1])-int(h[6:].split('-')[0])+1 for h in requests)
            self.assertEqual(got, len(self.data)-j['done'])

    def test_live_stream_pause(self):
        for path in ('/plain', '/no-tag', '/unknown'):
            self.http.slow = True
            w = engine.Transfer(engine.new_job(self.url+path, self.dir), self.dir)
            w.start()
            try:
                for _ in range(500):
                    if w.info['done'] > 100000:
                        break
                    time.sleep(.005)
                w.pause()
                self.assertTrue(w.parked.wait(3))
                self.assertEqual(w.info['state'], 'Paused')
                offset = w.info['done']
                self.assertGreater(offset, 0)
                saved = list(self.http.logs)
                time.sleep(.15)
                self.assertEqual(w.info['done'], offset)
                self.http.slow = False
                w.unpause()
                w.join(5)
                self.assertEqual(w.info['state'], 'Finished', w.info)
                self.assertEqual(self.http.logs, saved)
                with open(os.path.join(self.dir,w.info['name']), 'rb') as f:
                    self.assertEqual(f.read(), self.data)
            finally:
                w.stop.set()
                w.join(3)

    def test_disconnected_stream(self):
        self.http.ignore_range = True
        j = self.paused()
        self.assertFalse(j['resumable'])
        self.assert_restart_blocked(j)
        self.http.ignore_range = False
        self.http.logs = []
        self.run_job(job=j)
        self.assertEqual(self.http.logs, [('/blob','bytes={}-'.format(j['done']),'"original"')])

    def test_url_validation(self):
        for url in ('ftp://example.com', 'file:///etc/passwd', 'https://a:b@test',
                    'https://host\nHeader', 'https://x:65536', 'data:abc', 'https://'):
            with self.assertRaises(ValueError):
                engine.normalize(url)
        self.assertEqual(engine.filename('..'), 'download')

    def test_origin_and_protocol(self):
        with open(os.path.join(ROOT, 'extension', 'manifest.json')) as f:
            key = base64.b64decode(json.load(f)['key'])
        digest = hashlib.sha256(key).hexdigest()
        ident = ''.join(chr(97+int(i,16)) for i in digest[:32])
        self.assertEqual(bridge.ORIGIN, 'chrome-extension://{}/'.format(ident))
        self.assertTrue(bridge.native(bridge.receive(io.BytesIO(bridge.encode({'action':'ping'}))))['ok'])
        with self.assertRaises(ValueError):
            bridge.receive(io.BytesIO(b'\xff'*4))


if __name__ == '__main__':
    unittest.main()
