#!/usr/bin/python3
"""Chrome native messaging and per-user desktop IPC. No TCP listener."""
import fcntl
import json
import os
import socket
import struct
import subprocess
import sys
import time

from engine import normalize, unlink

ROOT = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.expanduser('~/.local/share/swiftget')
SOCKET = os.path.join(DATA, 'manager.sock')
ORIGIN = 'chrome-extension://fnloammhflehhkifehngoifjeekmfngg/'
LIMIT = 128 * 1024


def prepare():
    os.umask(0o077)
    os.makedirs(DATA, mode=0o700, exist_ok=True)
    os.chmod(DATA, 0o700)


def receive(stream):
    header = stream.read(4)
    if len(header) != 4:
        raise ValueError('Missing message header.')
    size, = struct.unpack('=I', header)
    if not 0 < size <= LIMIT:
        raise ValueError('Invalid message size.')
    raw = stream.read(size)
    if len(raw) != size:
        raise ValueError('Incomplete message.')
    return json.loads(raw.decode('utf-8'))


def encode(message):
    payload = json.dumps(message).encode('utf-8')
    if len(payload) > LIMIT:
        raise ValueError('Message too large.')
    return struct.pack('=I', len(payload)) + payload


def listen():
    lock = open(os.path.join(DATA, 'lock'), 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    unlink(SOCKET)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCKET)
    server.listen(16)
    server.setblocking(False)
    return lock, server


def send(message, launch=True):
    body = encode(message)
    for i in range(80):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            try:
                client.connect(SOCKET)
            except (FileNotFoundError, ConnectionRefusedError):
                if i == 0 and launch:
                    with open(os.path.join(DATA, 'startup.log'), 'ab') as log:
                        subprocess.Popen([sys.executable, os.path.join(ROOT, 'manager.py'),
                                          '--from-browser'], start_new_session=True,
                                         stdin=subprocess.DEVNULL, stdout=log, stderr=log)
                time.sleep(0.075)
                continue
            client.sendall(body)
            with client.makefile('rb') as stream:
                return receive(stream)
    raise RuntimeError('Start SwiftGet on your desktop and try again.')


def native(message):
    if message.get('action') == 'ping':
        return {'ok': True, 'version': '1.3.0'}
    if message.get('action') == 'open':
        return send({'action': 'open'})
    if message.get('action') in ('review', 'add'):
        return send({'action': 'review', 'video': message.get('video') is True,
                     'title': message.get('title') if isinstance(message.get('title'), str) else '',
                     'urls': [normalize(message.get('url'))],
                     'filename': message.get('filename') if isinstance(message.get('filename'), str) else '',
                     'player': message.get('player') is True,
                     'automatic': message.get('automatic') is True})
    raise ValueError('Unknown action.')


if __name__ == '__main__':
    if sys.argv[1:] != [ORIGIN]:
        sys.exit(1)
    try:
        prepare()
        reply = native(receive(sys.stdin.buffer))
    except Exception as exc:
        reply = {'ok': False, 'error': str(exc)}
    sys.stdout.buffer.write(encode(reply))
    sys.stdout.buffer.flush()
