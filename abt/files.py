"""The two folders shown on /files/: what the agent saved from the shared browser (<state>/browser/files) and
images uploaded from the web terminal (<state>/uploads).

The browser container can write to the first one, so nothing in it is trusted: only regular files
directly inside it, opened without following symlinks. Only raster images are shown; anything else
is a download.
"""
import os
import re
import secrets
import stat
import time

from .config import BROWSER_DIR, UPLOADS_DIR

FILES_DIR = BROWSER_DIR / 'files'
FOLDERS = {'browser': FILES_DIR, 'upload': UPLOADS_DIR}
MAX_UPLOAD = 30_000_000
NAME_RE = re.compile(r'^(?!\.)[^/\\\x00-\x1f]{1,200}$')
IMAGES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif'}
MAX_LIST = 300


def image_type(name):
    return IMAGES.get(os.path.splitext(name)[1].lower())


def listing(folder=FILES_DIR):
    found = []
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        return []
    for e in entries:
        if not NAME_RE.match(e.name) or not e.is_file(follow_symlinks=False):
            continue
        st = e.stat(follow_symlinks=False)
        found.append({'name': e.name, 'size': st.st_size, 'time': st.st_mtime, 'image': bool(image_type(e.name))})
    found.sort(key=lambda f: f['time'], reverse=True)
    return found[:MAX_LIST]


def read(name, folder=FILES_DIR, limit=100_000_000):
    """The file's bytes, or None if there is no such regular file."""
    if not NAME_RE.match(name):
        return None
    try:
        fd = os.open(folder / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
        os.close(fd)
        return None
    with os.fdopen(fd, 'rb') as f:
        return f.read()


def delete(name, folder=FILES_DIR):
    if not NAME_RE.match(name):
        return False
    try:
        os.unlink(folder / name)   # removes a symlink itself, never its target
        return True
    except OSError:
        return False


def sniff(data):
    """Extension of a supported raster image, from its first bytes; None for anything else."""
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if data.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return '.gif'
    return None


def save_upload(data, folder=UPLOADS_DIR):
    """Store an uploaded image under a generated name and return its path."""
    ext = sniff(data)
    if ext is None:
        raise ValueError('只支援 PNG、JPEG、WebP、GIF 圖片')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f'{time.strftime("%m%d-%H%M%S")}-{secrets.token_hex(2)}{ext}'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    return path
