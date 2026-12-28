"""Plan download destinations without fetching the link or starting a worker."""
import os
from urllib.parse import urlsplit

import engine
import video

GROUPS = (
    ('Audio', 'music', 'mp3 m4a aac wav flac alac ogg oga opus aiff aif wma amr mid midi ac3 dts mka ape au'),
    ('Video', 'video', 'mp4 m4v mkv avi mov webm mpg mpeg wmv flv 3gp ogv ts m2ts vob mts m3u8 mpd'),
    ('Compressed', 'archive', 'zip zipx rar 7z tar gz tgz bz2 tbz tbz2 xz txz lz lzma zst tzst z iso cab arj sit'),
    ('Images', 'image', 'jpg jpeg jpe png gif webp avif heic heif bmp svg svgz tif tiff ico psd raw dng jxl'),
    ('Documents', 'file', 'pdf doc docx docm xls xlsx xlsm ppt pptx odt ods odp txt rtf csv tsv md tex epub mobi azw azw3 pages'),
    ('Programs', 'file', 'deb rpm appimage exe msi apk dmg pkg snap flatpak flatpakref run jar'),
)
TYPES = {ext: (directory, icon) for directory, icon, types in GROUPS for ext in types.split()}
TEMP = 'temp'


def classify(name):
    return TYPES.get(os.path.splitext(name.strip())[1][1:].lower(), (TEMP, 'file'))


def setup(root):
    for directory in [TEMP] + [row[0] for row in GROUPS]:
        os.makedirs(os.path.join(root, directory), mode=0o700, exist_ok=True)


def draft(url, as_video=False, hint='', player=False, title=''):
    url = engine.normalize(url)
    return dict(url=url, video=bool(as_video), player=bool(player),
                hint=engine.filename(os.path.basename(hint)) if hint else '',
                title=engine.filename(title) if title else '')


def suggest(item, url):
    url = engine.normalize(url)
    original = url == item['url']
    stream = (original and item['video']) or video.is_page(url)
    if stream:
        name = (item.get('title') if original else '') or 'Video from ' + urlsplit(url).hostname
    else:
        name = (item['hint'] if original else '') or engine.new_job(url, '')['name']
    return name, stream


def category(item, url, name):
    try:
        url = engine.normalize(url)
    except ValueError:
        return classify(name)[0]
    if (url == item['url'] and (item['video'] or item['player'])) or video.is_page(url):
        return 'Video'
    return classify(name)[0]


def confirm(item, root, url, name, directory):
    url = engine.normalize(url)
    if not name or name != engine.filename(name):
        raise ValueError('Enter a filename up to 200 bytes without slashes or leading or trailing dots or spaces.')
    if not directory.strip() or '\x00' in directory:
        raise ValueError('Choose a destination folder.')
    dest = os.path.expanduser(directory.strip())
    if not os.path.isabs(dest):
        raise ValueError('Enter a full folder path, or browse for a folder.')
    dest = os.path.normpath(dest)
    temp = os.path.join(root, TEMP)
    job = engine.new_job(url, dest)
    job.update(name=name, temp=temp, confirmed=True)
    if suggest(item, url)[1]:
        if not video.executable('yt-dlp'):
            raise ValueError('Install yt-dlp to download from video pages.')
        job['video'] = True
    elif item['player'] and url == item['url']:
        job['player'] = True
    for folder in (temp, dest):
        os.makedirs(folder, mode=0o700, exist_ok=True)
        if not os.access(folder, os.W_OK | os.X_OK):
            raise ValueError('Cannot write to ' + folder)
    return job
