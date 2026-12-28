import errno
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import destinations as dest
import engine
import video


class Destinations(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, 'SwiftGet')
        self.tempdir = os.path.join(self.root, 'temp')
        self.url = 'https://example.org/file'
        self.item = dest.draft(self.url)
        dest.setup(self.root)

    def test_types(self):
        for name, category in [('a.MP3','Audio'), ('a.mKv','Video'), ('bundle.tar.gz','Compressed'),
                               ('preview.avif','Images'), ('a.deb','Programs'), ('a.docx','Documents'),
                               ('a.foo','temp'), ('a','temp'), ('folder.mp4.xyz','temp')]:
            self.assertEqual(dest.category(self.item, self.url, name), category)
            self.assertTrue(os.path.isdir(os.path.join(self.root, category)))

    def test_suggestions(self):
        item = dest.draft(self.url, hint='../../report.docx')
        self.assertEqual(dest.suggest(item, self.url), ('report.docx', False))
        self.assertEqual(dest.suggest(item, self.url+'/A%20B.zip?key=123'), ('A B.zip', False))
        page = dest.draft('https://www.youtube.com/watch?v=abcdefghijk', True, player=True, title='Part 1')
        self.assertEqual(dest.suggest(page, page['url']), ('Part 1', True))
        self.assertEqual(dest.category(page, page['url'], 'Part 1'), 'Video')
        self.assertEqual(dest.category(page, self.url, 'Part 1'), 'temp')

    def test_temp_store(self):
        job = dest.confirm(self.item, self.root, self.url, 'data', self.temp.name)
        self.assertEqual(os.path.dirname(engine.files(job, self.temp.name)[0]), self.tempdir)
        self.assertEqual(os.path.dirname(video.folder(job)), self.tempdir)
        self.assertEqual(job['folder'], self.temp.name)
        self.assertEqual(os.listdir(self.tempdir), [])
        old = engine.new_job(self.url, self.temp.name)
        self.assertEqual(os.path.dirname(engine.files(old, self.root)[0]), self.temp.name)

    def test_invalid_values(self):
        for name, directory in [('',self.root),('../bad',self.root), ('..',self.root),
                                ('good', 'relative'), ('good', ''), ('bad/name.txt',self.root)]:
            with self.assertRaises(ValueError):
                dest.confirm(self.item, self.root, self.url, name, directory)

    def test_cross_mount_and_collision(self):
        path = os.path.join(self.tempdir,'swiftget-example.part')
        final = os.path.join(self.root,'Documents')
        with open(path,'wb') as f:
            f.write(b'new')
        with open(os.path.join(final,'report.txt'),'wb') as f:
            f.write(b'old')
        with mock.patch.object(os, 'link', side_effect=OSError(errno.EXDEV, 'different filesystem')):
            name = engine.publish(path, final, 'report.txt')
        self.assertEqual(name,'report (1).txt')
        with open(os.path.join(final,name),'rb') as f:
            self.assertEqual(f.read(), b'new')
        with open(os.path.join(final,'report.txt'),'rb') as f:
            self.assertEqual(f.read(), b'old')
        self.assertFalse(os.path.exists(path))


if __name__ == '__main__':
    unittest.main()
