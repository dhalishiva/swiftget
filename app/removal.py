"""Keep history removal separate from the desktop Trash operation."""
import os
import stat


def path(job):
    name = job['name']
    if (job['state'] != 'Finished' or name in ('', '.', '..') or
            os.path.basename(name) != name):
        raise ValueError('A finished file is required.')
    return os.path.join(job['folder'], name)


def identity(job):
    st = os.lstat(path(job))
    if not stat.S_ISREG(st.st_mode):
        raise ValueError('The download has been replaced. Check its folder.')
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]


def trash(job, expected):
    from gi.repository import Gio
    if not expected or identity(job) != expected:
        raise ValueError('This file has changed since it was downloaded. Check its folder.')
    if not Gio.File.new_for_path(path(job)).trash(None):
        raise OSError('Your file manager could not move this file to Trash.')
