"""Read-only checks for switching an existing download to a fresh URL."""
import copy
import os
import re
import stat
from urllib.error import HTTPError
from urllib.parse import urlsplit

import engine


def editable(job):
    return job['state'] in ('Paused', 'Failed') and not job.get('video')


def completed_intervals(record, st):
    """A multipart file is preallocated, so size alone is not progress."""
    identity = record.get('identity')
    if not isinstance(identity, list) or len(identity) != 6:
        raise ValueError('The saved progress record is missing or unreadable.')
    total = identity[0]
    if [st.st_dev, st.st_ino] != identity[4:]:
        raise ValueError('The partial file was moved or replaced.')
    if record.get('stream'):
        if total is not None and st.st_size > total:
            raise ValueError('The partial file is larger than expected.')
        return [(0, st.st_size)] if st.st_size else []
    if st.st_size != total or not isinstance(record.get('parts'), list):
        raise ValueError('The saved size does not match the partial file.')
    spans = []
    pos = 0
    for a, b in record['parts']:
        if not pos <= a <= b <= total:
            raise ValueError('Invalid saved byte ranges.')
        if a > pos:
            spans.append((pos, a))
        pos = b
    if pos < total:
        spans.append((pos, total))
    return spans


class LinkCheck(engine.Transfer):
    """Use the normal HTTP transport without starting or writing a download."""
    def __init__(self, job, data, value):
        if not editable(job):
            raise ValueError('Pause a direct file download before changing its link.')
        self.url = engine.normalize(value)
        super().__init__(dict(job, url=self.url), data, 1)
        self.message = 'Checking the new download link…'
        self.error = ''
        self.result = None

    def run(self):
        try:
            self.result = self.verify()
        except HTTPError as exc:
            exc.close()
            self.error = 'The server returned HTTP {}. Try a fresh direct link.'.format(exc.code)
        except engine.Paused:
            self.error = 'Check canceled.'
        except Exception as exc:
            self.error = str(exc) or 'Unable to verify this link.'

    def verify(self):
        old = engine.load(self.meta, None)
        try:
            fd = os.open(self.part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            if self.job['done'] or old:
                raise ValueError('The partial file is missing. Check the temp folder.')
            return self.probe(None, [], None)
        with os.fdopen(fd, 'rb', buffering=0):
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
                raise ValueError('Unexpected partial file. Check the temp folder.')
            if not old and not st.st_size and not self.job['done']:
                return self.probe(None, [], None)
            if not old:
                raise ValueError('The saved progress record is missing.')
            spans = completed_intervals(old, st)
            if old.get('stream') and st.st_size < self.job['done']:
                raise ValueError('The partial file is shorter than expected.')
            if not spans and self.job['done']:
                raise ValueError('The partial file does not contain the expected progress.')
            result = self.probe(old, spans, fd)
            now = os.lstat(self.part)
            if (not os.path.samestat(st, now) or st.st_size != now.st_size or
                    st.st_mtime_ns != now.st_mtime_ns):
                raise ValueError('The partial file changed while checking the link.')
            return result

    def probe(self, old, spans, fd):
        done = sum(b-a for a,b in spans)
        expected = old['identity'][0] if old else self.job.get('total')
        # Check a small sample of saved data, not a hole in the sparse file.
        a, b = spans[0] if spans else (0, 1)
        b = min(b, a + 4096)
        with self.get({'Range': 'bytes={}-{}'.format(a, b-1)}) as response:
            if (response.headers.get_content_type() in ('text/html', 'application/xhtml+xml')
                    and not self.job['name'].lower().endswith(('.htm', '.html'))):
                raise ValueError('This link returned a web page. Paste the direct file URL.')
            if response.status == 200 and not done:
                total = engine.length(response)
            else:
                match = re.fullmatch(r'bytes\s+(\d+)-(\d+)/(\d+)',
                                     response.headers.get('Content-Range', '').strip(), re.I)
                if response.status != 206 or not match:
                    raise ValueError('This server cannot resume at a saved position. Try another link.')
                start, last, total = map(int, match.groups())
                if (start, last) != (a,b-1) or last >= total:
                    raise ValueError('The server returned an unexpected byte range.')
            if expected is not None and total != expected:
                raise ValueError('The file size differs. Choose a link to the same file.')
            if not done:
                return dict(done=0, total=total, record=None)
            kind, tag = engine.validator(response)
            url = response.geturl()
            if not tag:
                raise ValueError('The server cannot identify the file version. Try another link.')
            if response.read(b-a) != os.pread(fd, b-a, a):
                raise ValueError('File contents differ. Your saved data is unchanged.')

        old_total, old_url, old_kind, old_tag = old['identity'][:4]
        same_resource = urlsplit(url)[:3] == urlsplit(old_url)[:3]
        if not (same_resource and old_total == total and kind == old_kind == 'ETag'
                and tag == old_tag):
            # Validators can be local to a server. For a different resource
            # or validator, verify every saved byte before changing identity.
            checked = b-a
            for start, end in spans:
                start = max(start, b)
                if start >= end:
                    continue
                with self.get({'Range': 'bytes={}-{}'.format(start, end-1),
                               'If-Range': tag}) as response:
                    self.validate_range(response, url, kind, tag, start, end, total)
                    while start < end:
                        self.check()
                        count = min(engine.BLOCK, end-start)
                        block = response.read(count)
                        if len(block) != count or block != os.pread(fd, count, start):
                            raise ValueError('File contents differ. Your saved data is unchanged.')
                        checked += count
                        start += count
                        self.message = 'Verifying saved data… {:.0%}'.format(checked/done)
        record = copy.deepcopy(old)
        record['identity'][:4] = [total, url, kind, tag]
        return dict(done=done, total=total, record=record)


def apply(job, check, resume, save_queue):
    """Commit only after verification. Leave the old link intact on failure."""
    if not editable(job) or job['id'] != check.job['id'] or not check.result or check.stop.is_set():
        raise ValueError('The download changed. Open Properties again.')
    previous = dict(job)
    result = check.result
    record = result['record']
    old = engine.load(check.meta, None)
    if record:
        engine.save(check.meta, record)
    try:
        job.update(url=check.url, state='Queued' if resume else 'Paused', error='', speed=0,
                   restart_required=False, confirmed=True, done=result['done'], total=result['total'],
                   resumable=bool(record))
        save_queue()
    except Exception:
        job.clear()
        job.update(previous)
        if record:
            engine.save(check.meta, old)
        raise
