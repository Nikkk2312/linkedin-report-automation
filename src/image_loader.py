"""
Safe loading of creative images for the slides.

An image address in report data is untrusted text. It comes from the LinkedIn
API, or from a JSON file somebody imported. Loading it blindly would let a
report file make this computer call any address on the local network, or read
any file in the project. So the rules are strict.

Remote addresses
- https only, on the standard port, with no user name in the address
- only LinkedIn media hosts (LINKEDIN_MEDIA_HOSTS). REPORT_IMAGE_HOSTS in the
  environment can add exact host names if LinkedIn starts using a new one
- the host must resolve to public addresses only: no loopback, private or
  link-local address
- redirects are not followed
- the answer must say it is an image, and be at most MAX_IMAGE_BYTES

Local paths
- only files inside samples/creatives (the bundled sample images)
- the real path, with links resolved, must stay inside that folder
- only image file extensions

Anything else gives None, and the slide shows a placeholder card instead.
"""

import ipaddress
import os
import socket
import sys
from io import BytesIO
from urllib.parse import urlsplit

import requests

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The one folder local creative images may come from.
CREATIVES_DIR = os.path.join(PROJECT_ROOT, 'samples', 'creatives')

# Hosts LinkedIn serves creative images and thumbnails from.
LINKEDIN_MEDIA_HOSTS = frozenset({
    'media.licdn.com',
    'media-exp1.licdn.com',
    'media-exp2.licdn.com',
    'media-exp3.licdn.com',
    'dms.licdn.com',
    'static.licdn.com',
})

IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff')
IMAGE_CONTENT_TYPES = frozenset({
    'image/png', 'image/jpeg', 'image/jpg', 'image/gif', 'image/bmp',
    'image/x-ms-bmp', 'image/tiff',
})
# Image formats PowerPoint can embed.
IMAGE_FORMATS = frozenset({'PNG', 'JPEG', 'GIF', 'BMP', 'TIFF'})

MAX_IMAGE_BYTES = 10 * 1024 * 1024


def remote_images_allowed():
    """Creative images on the web are fetched unless REPORT_FETCH_IMAGES=false."""
    return os.environ.get('REPORT_FETCH_IMAGES', 'true').strip().lower() != 'false'


def allowed_hosts():
    """The media hosts images may be fetched from."""
    extra = os.environ.get('REPORT_IMAGE_HOSTS', '')
    added = {h.strip().lower().rstrip('.') for h in extra.split(',') if h.strip()}
    return LINKEDIN_MEDIA_HOSTS | added


def is_public_host(host):
    """True when every address the host name resolves to is a public one."""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return False
    if not infos:
        return False
    for info in infos:
        try:
            address = ipaddress.ip_address(str(info[4][0]).split('%', 1)[0])
        except ValueError:
            return False
        mapped = getattr(address, 'ipv4_mapped', None)
        if mapped is not None:
            address = mapped
        if (address.is_private or address.is_loopback or address.is_link_local
                or address.is_multicast or address.is_reserved
                or address.is_unspecified or not address.is_global):
            return False
    return True


def _fetch_remote(url, timeout):
    """The bytes of a remote image, or None when the address or the answer is refused."""
    if not remote_images_allowed():
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').lower().rstrip('.')
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != 'https' or parts.username or parts.password:
        return None
    if port not in (None, 443) or host not in allowed_hosts():
        return None
    if not is_public_host(host):
        return None

    with requests.get(url, timeout=timeout, allow_redirects=False, stream=True,
                      headers={'Accept': 'image/*'}) as response:
        if response.status_code != 200:  # a redirect (3xx) is refused too
            return None
        content_type = response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
        if content_type not in IMAGE_CONTENT_TYPES:
            return None
        declared = response.headers.get('Content-Length', '')
        if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
            return None
        chunks = []
        total = 0
        for chunk in response.iter_content(64 * 1024):
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                return None
            chunks.append(chunk)
    return b''.join(chunks)


def _inside(path, folder):
    """True when path is the folder or sits inside it. Both must be real paths."""
    path = os.path.normcase(path)
    folder = os.path.normcase(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # different drives on Windows
        return False


def _read_local(reference):
    """The bytes of a bundled sample image, or None when the path is refused."""
    if '://' in reference or '\x00' in reference:
        return None
    if os.path.splitext(reference)[1].lower() not in IMAGE_EXTENSIONS:
        return None
    folder = os.path.realpath(CREATIVES_DIR)
    path = os.path.realpath(os.path.join(PROJECT_ROOT, reference))
    if not _inside(path, folder) or not os.path.isfile(path):
        return None
    if os.path.getsize(path) > MAX_IMAGE_BYTES:
        return None
    with open(path, 'rb') as handle:
        return handle.read()


def load_image(reference, timeout=10):
    """Load a creative image and return (BytesIO, width, height), or None.

    ``reference`` is an https address on a LinkedIn media host, or a path
    inside samples/creatives. See the module text for the rules. Anything
    that is not a picture PowerPoint can embed (an SVG, an HTML error page, a
    missing file) gives None, so one bad image can never break the deck.
    """
    if not reference or not isinstance(reference, str):
        return None
    reference = reference.strip()
    try:
        if reference.lower().startswith(('http://', 'https://')):
            raw = _fetch_remote(reference, timeout)
        else:
            raw = _read_local(reference)
        if not raw:
            return None
        from PIL import Image
        with Image.open(BytesIO(raw)) as img:
            if img.format not in IMAGE_FORMATS:
                return None
            width, height = img.size
        if not width or not height:
            return None
        return BytesIO(raw), width, height
    except Exception as exc:
        print(f"  Warning: Could not load image: {exc}", file=sys.stderr)
    return None
