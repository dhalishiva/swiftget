import os
import sys
import subprocess
import tempfile
import unittest
from unittest import mock

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app')
sys.path.insert(0, APP)
import engine
import bridge
import video
import removal


class Features(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.job = engine.new_job('https://example.org/clip.webm', self.tmp.name)

    def test_replaced_file(self):
        self.job['state'] = 'Finished'
        path = removal.path(self.job)
        with open(path, 'wb') as f:
            f.write(b'original')
        identity = removal.identity(self.job)
        os.rename(path, path+'.old')
        with open(path, 'wb') as f:
            f.write(b'new')
        self.assertNotEqual(identity, removal.identity(self.job))
        self.job['name'] = '../foo'
        with self.assertRaises(ValueError):
            removal.path(self.job)

    def test_trash(self):
        # Keep GIO and Trash entirely inside a disposable home.
        env = dict(os.environ, HOME=self.tmp.name, XDG_DATA_HOME=self.tmp.name,
                   GIO_USE_VFS='local', PYTHONPATH=APP + os.pathsep + os.environ.get('PYTHONPATH',''))
        subprocess.check_call([sys.executable, '-c', """
import os, removal
j = dict(state='Finished', name='swiftget-sample', folder=os.environ['HOME'])
path = removal.path(j)
with open(path,'wb') as f:
    f.write(b'recoverable')
identity = removal.identity(j)
with open(path,'ab') as f:
    f.write(b'!')
try:
    removal.trash(j, identity)
    raise AssertionError('Replaced file was moved')
except ValueError:
    pass
removal.trash(j, removal.identity(j))
assert not os.path.exists(path)
with open(os.path.join(j['folder'],'Trash/files',j['name']),'rb') as f:
    assert f.read() == b'recoverable!'
"""], env=env)

    def test_video(self):
        link = 'https://www.youtube.com/watch?v=abcdefghijk'
        self.assertTrue(video.is_page(link))
        self.assertFalse(video.is_page('https://example.org/watch?v=x'))
        self.assertTrue(video.is_page('https://example.org/media.m3u8?q=1'))
        with mock.patch.object(bridge, 'send', side_effect=lambda m:m):
            for action in ('add', 'review'):
                request = bridge.native(dict(action=action,video=True,url=link))
                self.assertEqual(request['action'], 'review')
                self.assertTrue(request['video'])
        with mock.patch.object(video, 'executable', side_effect=lambda name:'/bin/'+name):
            args = video.command(dict(url=link))
            self.assertEqual(args[args.index('--concurrent-fragments')+1], '64')
            lower = video.command(dict(url=link), 8)
            self.assertEqual(lower[lower.index('--concurrent-fragments')+1], '8')
        self.assertEqual(args[-2:], ['--', link])
        self.assertIn('--no-playlist', args)
        self.assertIn('--js-runtimes', args)

    def test_progress(self):
        worker = video.VideoTransfer(self.job)
        worker.line(b'SGTITLE:"Test"')
        worker.line(b'SGPROG:600 1000 NA 12.5')
        self.assertEqual(worker.info['name'], 'Test')
        self.assertEqual(worker.info['done'], 600)
        self.assertEqual(worker.info['total'], 1000)
        self.assertEqual(worker.info['speed'], 12)


if __name__ == '__main__':
    unittest.main()
