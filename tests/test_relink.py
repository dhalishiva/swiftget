import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import engine
import relink
from test_engine import HTTP, Handler


class Relink(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = self.temp.name
        self.http = HTTP(('127.0.0.1', 0), Handler)
        self.url = 'http://127.0.0.1:{}'.format(self.http.server_port)
        self.http.payload = os.urandom(4*engine.CHUNK + 91)
        self.http.slow, self.http.ignore_range = True, False
        self.http.logs, self.http.tag = [], '"sample"'
        self.queue = os.path.join(self.dir, 'queue.json')
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def partial(self, path='/file?old'):
        job = engine.new_job(self.url + path, self.dir)
        job.update(name='My saved file.zip', confirmed=True)
        w = engine.Transfer(job, self.dir, 4)
        w.start()
        for _ in range(500):
            if w.info['done'] >= 600000:
                break
            time.sleep(.005)
        w.stop.set()
        w.join(5)
        self.assertEqual(w.info['state'], 'Paused')
        self.assertGreater(w.info['done'], 0)
        self.http.slow = False
        self.http.logs = []
        self.job = dict(w.info)
        self.part, self.meta = engine.files(self.job,self.dir)
        self.save()

    def save(self):
        engine.save(self.queue,self.job)

    def verify(self, path):
        check = relink.LinkCheck(self.job,self.dir,self.url+path)
        check.run()
        return check

    def complete(self):
        worker = engine.Transfer(engine.load(self.queue,None), self.dir)
        worker.run()
        self.assertEqual(worker.info['state'], 'Finished', worker.info)
        self.assertEqual(worker.info['name'], 'My saved file.zip')
        with open(os.path.join(self.dir, worker.info['name']), 'rb') as f:
            self.assertEqual(f.read(),self.http.payload)
        self.assertFalse(os.path.exists(self.part))
        self.assertFalse(os.path.exists(self.meta))

    def test_expired_to_renewed_link(self):
        self.partial()
        self.job.update(state='Failed', restart_required=True, error='expired')
        saved = self.job['done']
        check = self.verify('/file?new')
        self.assertFalse(check.error,check.error)
        self.assertEqual(len(self.http.logs),1)
        relink.apply(self.job,check,True,self.save)
        self.assertEqual(self.job['url'],self.url+'/file?new')
        self.assertEqual(self.job['state'],'Queued')
        self.assertFalse(self.job['restart_required'])
        self.assertEqual(self.job['done'],saved)
        self.http.logs = []
        self.complete()
        requested = 0
        for path, header, tag in self.http.logs:
            self.assertEqual(path,'/file?new')
            a,b = map(int,header[6:].split('-'))
            requested += b-a+1
        self.assertEqual(requested,len(self.http.payload)-saved)

    def test_changed_validator_identical_content(self):
        self.partial()
        self.http.tag = '"new-mirror"'
        check = self.verify('/mirror')
        self.assertFalse(check.error,check.error)
        relink.apply(self.job,check,False,self.save)
        self.assertEqual(engine.load(self.queue,None)['state'],'Paused')
        self.complete()

    def test_invalid_and_mismatched_links(self):
        self.partial()
        old = dict(self.job)
        with open(self.part,'rb') as f:
            data = f.read()
        record = engine.load(self.meta,None)
        with self.assertRaises(ValueError):
            relink.LinkCheck(self.job,self.dir,'file:///etc/passwd')
        for path in ('/missing','/plain','/no-tag'):
            self.assertTrue(self.verify(path).error)
        original = self.http.payload
        self.http.payload = original + b'x'
        self.assertIn('size',self.verify('/different').error)
        self.http.payload = original[:5000] + bytes([original[5000]^1]) + original[5001:]
        self.assertIn('differ',self.verify('/different').error)
        self.assertEqual(old,self.job)
        self.assertEqual(record,engine.load(self.meta,None))
        with open(self.part,'rb') as f:
            self.assertEqual(f.read(),data)

    def test_cancellation_and_failed_save(self):
        self.partial()
        before = dict(self.job)
        record = engine.load(self.meta,None)
        self.http.tag = '"changed"'
        check = self.verify('/different')
        def fail():
            raise OSError('simulated write failure')
        with self.assertRaises(OSError):
            relink.apply(self.job,check,True,fail)
        self.assertEqual(self.job,before)
        self.assertEqual(record,engine.load(self.meta,None))
        check.stop.set()
        with self.assertRaises(ValueError):
            relink.apply(self.job,check,False,self.save)
        self.assertEqual(self.job,before)

    def test_nonrange_to_range(self):
        self.partial('/plain')
        check = self.verify('/range')
        self.assertFalse(check.error,check.error)
        relink.apply(self.job,check,True,self.save)
        self.complete()

    def test_no_bytes_and_read_only_states(self):
        self.job = engine.new_job(self.url+'/missing',self.dir)
        for state in ('Queued','Finished','Downloading','Pausing'):
            self.job['state'] = state
            with self.assertRaises(ValueError):
                self.verify('/file')
        self.job.update(state='Failed',confirmed=True,name='My saved file.zip')
        self.http.slow = False
        check = self.verify('/file')
        self.assertFalse(check.error,check.error)
        relink.apply(self.job,check,False,self.save)
        self.assertEqual(self.job['done'],0)
        self.part, self.meta = engine.files(self.job,self.dir)
        self.complete()
