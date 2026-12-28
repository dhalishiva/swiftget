"""Single-video jobs, using a locally installed yt-dlp executable."""
import json
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import threading
from urllib.parse import urlsplit

import engine


def executable(name):
    for root in ('~/.local/bin', '~/.deno/bin', '/usr/local/bin', '/usr/bin', '/snap/bin'):
        path = os.path.expanduser(os.path.join(root, name))
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return shutil.which(name)


def folder(job):
    prefix = 'swiftget-' if 'temp' in job else '.swiftget-'
    return os.path.join(job.get('temp', job['folder']), prefix + job['id'] + '.video')


def discard(job):
    path = folder(job)
    if os.path.exists(path):
        shutil.rmtree(path)


def youtube(url):
    host = urlsplit(url).hostname or ''
    return any(host == name or host.endswith('.'+name)
               for name in ('youtube.com', 'youtube-nocookie.com', 'youtu.be'))


def is_page(url):
    p = urlsplit(url)
    return (youtube(url) and (p.hostname == 'youtu.be' or p.path == '/watch' or
            p.path.startswith(('/shorts/', '/live/', '/embed/')))) or (
            p.path.lower().endswith(('.mpd', '.m3u8')))


def command(job, connections=engine.MAX_CONNECTIONS):
    tool = executable('yt-dlp')
    if not tool:
        raise ValueError('Install yt-dlp for video pages, then retry.')
    args = [tool, '--ignore-config', '--no-playlist', '--playlist-end', '1',
            '--no-simulate', '--newline', '--progress', '--no-color',
            '--concurrent-fragments', str(engine.connection_limit(connections)),
            '--socket-timeout', '15', '--retries', '3', '--no-mtime',
            '--abort-on-unavailable-fragments', '--no-overwrites',
            '--match-filter', '!is_live', '--output', 'clip.%(ext)s',
            '--print', 'before_dl:SGTITLE:%(title)j',
            '--print', 'after_move:SGEND:%(filepath)j',
            '--progress-template', 'download:SGPROG:%(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s %(progress.speed)s']
    if youtube(job['url']):
        for runtime, name in [('deno', 'deno'), ('quickjs', 'qjs'), ('node', 'node')]:
            path = executable(name)
            if path:
                args.extend(['--js-runtimes', runtime + ':' + path])
                break
    return args + ['--', job['url']]


def number(value):
    try:
        return max(0, int(float(value)))
    except (ValueError, OverflowError):
        return 0


class VideoTransfer(threading.Thread):
    def __init__(self, job, connections=engine.MAX_CONNECTIONS):
        super().__init__(daemon=True)
        self.job = dict(job)
        self.connections = connections
        self.info = dict(job, state='Connecting', speed=0, error='', resumable=True)
        self.stop = threading.Event()
        self.directory = folder(job)
        self.title = job['name'] if job.get('confirmed') else 'Video'
        self.result = None
        self.error = ''

    def line(self, raw):
        line = raw.decode('utf8', 'replace').strip()
        if line.startswith('SGTITLE:') and not self.job.get('confirmed'):
            self.title = engine.filename(str(json.loads(line[8:])))
            self.info.update(name=self.title, state='Downloading')
        elif line.startswith('SGEND:'):
            self.result = json.loads(line[6:])
        elif line.startswith('SGPROG:'):
            fields = line[7:].split()
            if len(fields) == 4:
                done, size, estimate, speed = map(number, fields)
                self.info.update(done=done, total=max(size or estimate, done) if size or estimate else None,
                                 speed=speed, state='Downloading')
        elif line.startswith('ERROR:'):
            self.error = re.sub(r'https?://\S+', '[link]', line[6:].strip())[:400]

    def run(self):
        try:
            args = command(self.job, self.connections)
            os.makedirs(self.job['folder'], exist_ok=True)
            os.makedirs(self.directory, mode=0o700, exist_ok=True)
            st = os.lstat(self.directory)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o022:
                raise ValueError('Unsafe video staging folder. Choose a private folder.')
            env = dict(os.environ, PYTHONIOENCODING='utf-8')
            with subprocess.Popen(args, cwd=self.directory, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  start_new_session=True) as child:
                try:
                    self.read(child)
                finally:
                    if child.poll() is None:
                        try:
                            os.killpg(child.pid, signal.SIGINT)
                            child.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
            if self.stop.is_set():
                raise engine.Paused()
            if child.returncode or not self.result:
                raise ValueError(self.error or 'No supported video found. Check yt-dlp and the video link.')
            path = os.path.abspath(os.path.join(self.directory, self.result))
            if (os.path.dirname(path) != os.path.abspath(self.directory) or
                    not re.fullmatch(r'clip\.[A-Za-z0-9]{1,12}', os.path.basename(path))):
                raise ValueError('Unexpected file returned by the video helper.')
            st = os.lstat(path)
            if not stat.S_ISREG(st.st_mode) or not st.st_size:
                raise ValueError('The video file is missing or empty.')
            ext = os.path.splitext(path)[1]
            title = self.title
            if title.lower().endswith(ext.lower()):
                name = title
            else:
                stem, supplied = os.path.splitext(title)
                if supplied.lower() in ('.mp4', '.webm', '.mkv', '.mov', '.avi', '.m4v'):
                    title = stem
                name = title.encode('utf8')[:200-len(ext)].decode('utf8', 'ignore') + ext
            name = engine.publish(path, self.job['folder'], engine.filename(name))
            self.info.update(name=name, state='Finished', total=st.st_size, done=st.st_size)
            try:
                discard(self.job)
            except OSError:
                pass
        except Exception as exc:
            if self.stop.is_set():
                self.info.update(state='Paused')
            else:
                self.info.update(state='Failed', error=str(exc) or type(exc).__name__)
        finally:
            self.info['speed'] = 0

    def read(self, child):
        pending = b''
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            while not self.stop.is_set():
                if not selector.select(0.2):
                    continue
                data = os.read(child.stdout.fileno(), 16384)
                if not data:
                    self.line(pending)
                    while child.poll() is None and not self.stop.wait(.1):
                        pass
                    break
                lines = (pending + data).split(b'\n')
                pending = lines.pop()[-65536:]
                for line in lines:
                    self.line(line)
