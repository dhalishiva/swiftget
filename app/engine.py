"""HTTP file transfers, compatible with the Python 3.5 standard library."""
import contextlib
import errno
import http.client
import json
import os
import re
import shutil
import stat
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

BLOCK = 65536
CHUNK = 1024 * 1024
MAX_CONNECTIONS = 64
BAD_CHARS = re.compile(r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069/\\]')


def normalize(value):
    if not isinstance(value, str) or len(value) > 16384:
        raise ValueError('Invalid or overly long link.')
    value = value.strip()
    if re.search(r'[\x00-\x20\x7f\\]', value):
        raise ValueError('Remove spaces and control characters from the link.')
    parts = urlsplit(value)
    if (parts.scheme not in ('http', 'https') or not parts.hostname or
            parts.username is not None or '%' in parts.netloc):
        raise ValueError('Use an HTTP or HTTPS link without embedded credentials.')
    host = parts.hostname.encode('idna').decode()
    if ':' in host:
        host = '[' + host + ']'
    # Python 3.5 silently drops out-of-range ports, so check raw authority.
    if not re.fullmatch(r'(?:\[[^\]]+\]|[^:\[\]]+)(?::[0-9]{1,5})?', parts.netloc):
        raise ValueError('Invalid host or port.')
    if ':' in parts.netloc.rsplit(']', 1)[-1]:
        port = int(parts.netloc.rsplit(':', 1)[1])
        if not 0 < port <= 65535:
            raise ValueError('Invalid port.')
        host += ':' + str(port)
    safe = "/%:@!$&'()*+,;=-._~"
    return urlunsplit((parts.scheme, host, quote(parts.path or '/', safe),
                       quote(parts.query, safe + '?'), ''))


class WebRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = normalize(newurl)
        if req.full_url.startswith('https:') and url.startswith('http:'):
            raise ValueError('Blocked an insecure redirect to HTTP.')
        return super().redirect_request(req, fp, code, msg, headers, url)


def filename(name):
    name = BAD_CHARS.sub('_', name).strip(' .') or 'download'
    return name.encode('utf8')[:200].decode('utf8', 'ignore').rstrip(' .') or 'download'


def new_job(value, folder):
    url = normalize(value)
    return dict(id=uuid.uuid4().hex, url=url, folder=folder,
                name=filename(unquote(urlsplit(url).path.split('/')[-1])),
                state='Queued', total=None, done=0, error='', resumable=False)


def save(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def unlink(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def files(job, data):
    base = job.get('temp', job['folder'])
    prefix = 'swiftget-' if 'temp' in job else '.swiftget-'
    return (os.path.join(base, prefix + job['id'] + '.part'),
            os.path.join(data, job['id'] + '.json'))


def discard(job, data):
    for path in files(job, data):
        unlink(path)


def publish(path, folder, name):
    """Never replace an existing file, even with concurrent downloads."""
    base, ext = os.path.splitext(name)
    for i in range(10000):
        target = name if i == 0 else '{} ({}){}'.format(base, i, ext)
        dest = os.path.join(folder, target)
        try:
            try:
                os.link(path, dest, follow_symlinks=False)
            except OSError as exc:
                if exc.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS):
                    raise
                # Different mounts, FAT and some network shares need a copy.
                with open(path, 'rb') as src, open(dest, 'xb') as dst:
                    try:
                        shutil.copyfileobj(src, dst, CHUNK)
                        dst.flush()
                        os.fsync(dst.fileno())
                    except Exception:
                        unlink(dest)
                        raise
            unlink(path)
            return target
        except FileExistsError:
            continue
    raise FileExistsError('Too many files with this name.')


class Paused(Exception):
    pass


class RestartRequired(Exception):
    """Restarting would discard progress and requires explicit user approval."""


class RangeChanged(Exception):
    pass


def length(response):
    n = response.headers.get('Content-Length')
    if response.headers.get('Transfer-Encoding'):
        return None
    if n is None:
        return None
    if not n.isdigit():
        raise ValueError('Invalid Content-Length.')
    return int(n)


def validator(response):
    tag = response.headers.get('ETag', '')
    if tag.startswith('"') and tag.endswith('"'):
        return ('ETag', tag)
    modified = response.headers.get('Last-Modified')
    if modified:
        return ('Last-Modified', modified)
    return (None, None)


def connection_limit(value):
    return max(1, min(int(value), MAX_CONNECTIONS))


def plan_ranges(parts, connections):
    """Divide only unfinished intervals, preserving all checkpointed bytes."""
    pending = [[a, b] for a, b in parts if a < b]
    if not pending:
        return []
    target = min(connections, sum(b-a for a, b in pending) // CHUNK)
    counts = [1] * len(pending)
    # Give the next worker to the interval with the largest piece.
    for _ in range(target - len(pending)):
        i = max(range(len(pending)),
                key=lambda k: (pending[k][1] - pending[k][0]) // counts[k])
        counts[i] += 1
    return [[a + (b-a)*i//n, a + (b-a)*(i+1)//n]
            for (a, b), n in zip(pending, counts) for i in range(n)]


class Transfer(threading.Thread):
    """Only this thread publishes files. Workers write disjoint intervals."""
    def __init__(self, job, data, connections=MAX_CONNECTIONS):
        super().__init__(daemon=True)
        self.job = dict(job)
        self.part, self.meta = files(job, data)
        self.connections = connection_limit(connections)
        self.stop = threading.Event()
        self.abort = threading.Event()
        self.streaming = False
        self.hold = threading.Event()
        self.parked = threading.Event()
        self.lock = threading.Lock()
        self.info = dict(job, state='Connecting', error='', speed=0, restart_required=False)
        self.t0, self.received = time.monotonic(), 0
        self.last_save = 0

    def check(self):
        if self.stop.is_set() or self.abort.is_set():
            raise Paused()

    def get(self, extra):
        self.check()
        headers = {'User-Agent': 'SwiftGet/1.2', 'Accept-Encoding': 'identity'}
        headers.update(extra)
        response = build_opener(WebRedirect).open(Request(self.job['url'], headers=headers),
                                                   timeout=15)
        if self.job.get('player'):
            mime = response.headers.get_content_type()
            if mime in ('text/html', 'application/xhtml+xml'):
                response.close()
                raise ValueError('This video requires the original site or a signed-in session.')
            if (not self.job.get('confirmed') and mime.startswith('video/') and
                    not os.path.splitext(self.info['name'])[1]):
                suffix = {'video/webm': '.webm', 'video/mp4': '.mp4',
                          'video/quicktime': '.mov'}.get(mime, '')
                self.info['name'] = filename(self.info['name'] + suffix)
        if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
            response.close()
            raise ValueError('Server ignored the requested identity encoding.')
        return response

    def run(self):
        try:
            os.makedirs(self.job['folder'], exist_ok=True)
            os.makedirs(os.path.dirname(self.part), exist_ok=True)
            fd = os.open(self.part, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            with os.fdopen(fd, 'r+b', buffering=0):
                self.fd = fd
                st = os.fstat(fd)
                if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or
                        st.st_uid != os.getuid()):
                    raise ValueError('Unsafe partial file. Choose another folder.')
                for attempt in range(4):
                    self.check()
                    self.abort.clear()
                    try:
                        self.download()
                        break
                    except (OSError, http.client.HTTPException) as exc:
                        if self.hold.is_set() or self.stop.is_set():
                            if isinstance(exc, HTTPError):
                                exc.close()
                            raise Paused()
                        if isinstance(exc, HTTPError):
                            exc.close()
                            if exc.code not in (408, 429, 500, 502, 503, 504):
                                raise
                        if attempt == 3 or getattr(exc, 'errno', None) in (
                                errno.ENOSPC, errno.EACCES, errno.EROFS, errno.EDQUOT):
                            raise
                        self.info.update(state='Retrying', speed=0)
                        self.stop.wait(2 ** attempt)
                self.check()
                os.fsync(fd)
                if os.fstat(fd).st_size != self.info['done']:
                    raise ValueError('Unexpected file size.')
                if not os.path.samestat(os.fstat(fd), os.lstat(self.part)):
                    raise ValueError('The temporary file was moved.')
                name = publish(self.part, self.job['folder'], self.info['name'])
                self.info.update(state='Finished', name=name, total=self.info['done'])
                with contextlib.suppress(OSError):
                    unlink(self.meta)
        except Exception as exc:
            if isinstance(exc, RestartRequired):
                self.info.update(state='Failed', error=str(exc), restart_required=True)
            elif self.stop.is_set() or isinstance(exc, Paused):
                self.info.update(state='Paused')
            else:
                self.info.update(state='Failed', error=str(exc) or type(exc).__name__)
        finally:
            self.info['speed'] = 0

    def pause(self):
        # A single-stream server may not accept another request at an offset.
        # Suspend reads on the live response instead of closing that socket.
        if self.streaming:
            self.hold.set()
        else:
            self.stop.set()

    def unpause(self):
        self.hold.clear()

    def wait_if_held(self):
        if not self.hold.is_set():
            return
        self.checkpoint()
        self.info.update(state='Paused', speed=0)
        self.parked.set()
        try:
            while self.hold.is_set():
                if self.stop.wait(.1):
                    raise Paused()
            self.check()
            self.t0, self.received = time.monotonic(), 0
            self.info['state'] = 'Downloading'
        finally:
            self.parked.clear()

    def download(self):
        self.info.update(state='Connecting', speed=0)
        st = os.fstat(self.fd)
        try:
            old = load(self.meta, {})
        except ValueError:
            raise RestartRequired('The saved progress record is unreadable.')
        if old or st.st_size or self.info.get('done'):
            if self.restore(old, st):
                return
        self.check()
        try:
            response = self.get({'Range': 'bytes=0-0'})
        except HTTPError as exc:
            if exc.code not in (400, 403, 405, 416, 501):
                raise
            exc.close()
            return self.single()
        with response:
            if response.status == 200:
                return self.stream(response)
            match = re.fullmatch(r'bytes\s+0-0/(\d+)', response.headers.get('Content-Range', '').strip(), re.I)
            kind, tag = validator(response)
            if response.status == 206 and match and tag and int(match.group(1)) > 0:
                self.set_name(response)
                total = int(match.group(1))
                final_url = response.geturl()
                response.read(1)
            else:
                total = None
        if total:
            try:
                return self.ranges(total, final_url, kind, tag, [[0, total]])
            except RangeChanged as exc:
                if self.info['done']:
                    raise RestartRequired(str(exc))
                self.check()
        self.single()

    def restore(self, old, st):
        """Resume saved ranges directly. A range probe must never erase them."""
        if (not isinstance(old, dict) or not isinstance(old.get('identity'), list)
                or len(old['identity']) != 6):
            raise RestartRequired('The partial file has no matching progress record.')
        total, url, kind, tag, device, inode = old['identity']
        if (device, inode) != (st.st_dev, st.st_ino):
            raise RestartRequired('The partial file was moved or replaced.')
        if old.get('stream'):
            pos = st.st_size
            if pos < self.info.get('done', 0):
                raise RestartRequired('The saved part is shorter than expected.')
            if not pos:
                return False
            self.info.update(done=pos, total=total, resumable=False)
            if total == pos:
                return True
            if not tag or kind not in ('ETag', 'Last-Modified'):
                raise RestartRequired('The server cannot verify the saved file after disconnecting.')
            if total is not None and pos > total:
                raise RestartRequired('The size of the partial file changed.')
            try:
                with self.get({'Range': 'bytes={}-'.format(pos), 'If-Range': tag}) as response:
                    match = re.fullmatch(r'bytes\s+(\d+)-(\d+)/(\d+)',
                                         response.headers.get('Content-Range', '').strip(), re.I)
                    if not match or (total is not None and int(match.group(3)) != total):
                        raise RestartRequired('The server did not honor the saved download offset.')
                    end = int(match.group(3))
                    if end <= pos:
                        raise RestartRequired('The server returned an invalid file size.')
                    self.validate_range(response, url, kind, tag, pos, end, end)
                    self.stream(response, pos, end)
            except RangeChanged as exc:
                raise RestartRequired(str(exc))
            except HTTPError as exc:
                if exc.code not in (400, 405, 412, 416, 501):
                    raise
                exc.close()
                raise RestartRequired('The server rejected the saved download offset.')
            return True
        if (total != st.st_size or not tag or kind not in ('ETag', 'Last-Modified')
                or 'parts' not in old):
            raise RestartRequired('The partial file no longer matches its progress record.')
        pending = old['parts']
        last = 0
        for start, end in pending:
            if not last <= start <= end <= total:
                raise RestartRequired('The saved byte ranges are inconsistent.')
            last = end
        done = total - sum(end-start for start, end in pending)
        self.info.update(total=total, done=done, resumable=True)
        if not done:
            return False
        try:
            self.ranges(total, url, kind, tag, pending)
        except RangeChanged as exc:
            raise RestartRequired(str(exc))
        return True

    def validate_range(self, response, url, kind, tag, start, end, total):
        current = response.headers.get(kind)
        if current is not None and current != tag:
            raise RangeChanged('The server reports a different version of this file.')
        if response.status != 206:
            raise RangeChanged('The server returned the entire file instead of the requested range.')
        if response.geturl() != url:
            # Signed URLs can rotate. Require an explicit matching validator
            # and, for date-based validation, the same resource path.
            same_path = urlsplit(response.geturl())[:3] == urlsplit(url)[:3]
            if current != tag or (kind != 'ETag' and not same_path):
                raise RangeChanged('The redirected file could not be verified.')
        header = response.headers.get('Content-Range', '').strip()
        match = re.fullmatch(r'bytes\s+(\d+)-(\d+)/(\d+)', header, re.I)
        if (not match or tuple(map(int, match.groups())) != (start, end-1, total)
                or length(response) not in (None, end-start)):
            raise RangeChanged('The server returned a different byte range or file size.')

    def set_name(self, response):
        if self.job.get('confirmed'):
            return
        name = response.headers.get_filename()
        if name:
            self.info['name'] = filename(re.split(r'[/\\]', name)[-1])

    def single(self):
        with self.get({}) as response:
            if response.status != 200:
                raise ValueError('Expected a complete file from the server.')
            self.stream(response)

    def stream(self, response, pos=0, total=None):
        self.check()
        self.set_name(response)
        st = os.fstat(self.fd)
        if not pos:
            total = length(response)
            # Only an empty, preallocated range attempt may fall back here.
            if self.info.get('done'):
                raise RestartRequired('The server could not continue this download.')
            os.ftruncate(self.fd, 0)
        kind, tag = validator(response)
        self.record = dict(stream=True, identity=[total, response.geturl(), kind, tag,
                                                  st.st_dev, st.st_ino])
        self.checkpoint()
        self.streaming = True
        self.info.update(state='Downloading', total=total, done=pos, resumable=False)
        try:
            self.read(response, pos, total, None)
        finally:
            self.streaming = False

    def checkpoint(self):
        os.fdatasync(self.fd)
        save(self.meta, self.record)
        self.last_save = time.monotonic()

    def ranges(self, total, url, kind, tag, pending):
        self.check()
        st = os.fstat(self.fd)
        identity = [total, url, kind, tag, st.st_dev, st.st_ino]
        if st.st_size != total:
            os.ftruncate(self.fd, total)
        parts = plan_ranges(pending, self.connections)
        self.record = dict(identity=identity, parts=parts)
        self.checkpoint()
        done = total - sum(b-a for a, b in parts)
        self.info.update(state='Downloading', total=total, done=done, resumable=True)
        self.failure = None

        def receive(part):
            start, end = part
            try:
                with self.get({'Range': 'bytes={}-{}'.format(start, end-1),
                               'If-Range': tag}) as response:
                    self.validate_range(response, url, kind, tag, start, end, total)
                    self.read(response, start, end, part)
            except Exception as exc:
                with self.lock:
                    if self.failure is None:
                        if isinstance(exc, HTTPError) and exc.code in (400, 403, 412, 416):
                            exc.close()
                            exc = RangeChanged('The server rejected the requested byte range.')
                        self.failure = exc
                        self.abort.set()

        if parts:
            with ThreadPoolExecutor(max_workers=min(len(parts), self.connections)) as pool:
                list(pool.map(receive, parts))
        self.checkpoint()
        if self.failure:
            exc = self.failure
            self.abort.clear()
            raise exc
        if self.info['done'] != total:
            raise IOError('The transfer was incomplete.')

    def read(self, response, pos, end, part):
        while end is None or pos < end:
            self.check()
            if part is None:
                self.wait_if_held()
            data = response.read1(BLOCK if end is None else min(BLOCK, end-pos))
            if not data:
                if end is not None:
                    raise IOError('The server closed the connection early.')
                break
            count = os.pwrite(self.fd, data, pos)
            if count != len(data):
                raise IOError('Incomplete disk write. Check available space.')
            pos += count
            with self.lock:
                self.info['done'] += count
                self.received += count
                now = time.monotonic()
                if now - self.t0 >= 0.5:
                    self.info['speed'] = self.received / (now-self.t0)
                    self.t0, self.received = now, 0
                if part is not None:
                    part[0] = pos
                    if now - self.last_save >= 2:
                        self.checkpoint()
