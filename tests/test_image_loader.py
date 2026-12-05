"""
Tests for the loading of creative images (src/image_loader.py).

An image address in report data is untrusted. These tests prove that only
LinkedIn media hosts and the bundled sample folder are ever read, and that
the usual tricks (other hosts, private addresses, redirects, path tricks)
are refused. The network is replaced in every test.
"""

import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import image_loader  # noqa: E402


def _tiny_png():
    """A 1x1 PNG made on the spot, so no binary file is needed in the tests."""
    from PIL import Image
    buffer = io.BytesIO()
    Image.new('RGB', (1, 1), (10, 102, 194)).save(buffer, 'PNG')
    return buffer.getvalue()


TINY_PNG = _tiny_png()


class ImageLoadingTests(unittest.TestCase):
    """Creative images come from LinkedIn media hosts or the sample folder, nowhere else."""

    GOOD_URL = 'https://media.licdn.com/dms/image/sample/creative.png'
    PUBLIC = [(2, 1, 6, '', ('93.184.216.34', 443))]

    def setUp(self):
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop('REPORT_IMAGE_HOSTS', None)
        os.environ.pop('REPORT_FETCH_IMAGES', None)

    def tearDown(self):
        self._env.stop()

    class Answer:
        def __init__(self, status=200, content_type='image/png', body=TINY_PNG, headers=None):
            self.status_code = status
            self.headers = {'Content-Type': content_type}
            self.headers.update(headers or {})
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def iter_content(self, size):
            for start in range(0, len(self.body), size):
                yield self.body[start:start + size]

    def fetch(self, url, answer=None, addresses=None):
        """Load url with the network replaced. Returns (result, the requests.get mock)."""
        with mock.patch.object(image_loader.requests, 'get',
                               return_value=answer or self.Answer()) as get, \
                mock.patch.object(image_loader.socket, 'getaddrinfo',
                                  return_value=addresses or self.PUBLIC):
            return image_loader.load_image(url), get

    def test_image_from_a_linkedin_media_host_is_loaded(self):
        result, get = self.fetch(self.GOOD_URL)
        self.assertIsNotNone(result)
        self.assertEqual(result[1:], (1, 1))
        self.assertEqual(get.call_count, 1)
        self.assertIs(get.call_args.kwargs['allow_redirects'], False)
        self.assertIs(get.call_args.kwargs['stream'], True)

    def test_other_hosts_schemes_and_ports_are_never_fetched(self):
        for url in ('http://media.licdn.com/a.png',            # not https
                    'https://example.com/a.png',               # not a LinkedIn media host
                    'https://media.licdn.com.evil.example/a.png',
                    'https://evil.example/media.licdn.com/a.png',
                    'https://licdn.com.evil.example/a.png',
                    'https://127.0.0.1/a.png', 'https://localhost/a.png',
                    'https://169.254.169.254/latest/meta-data/',
                    'https://[::1]/a.png',
                    'https://media.licdn.com:8443/a.png',      # odd port
                    'https://user:pw@media.licdn.com/a.png',   # user name in the address
                    'https://media.licdn.com@evil.example/a.png',
                    'ftp://media.licdn.com/a.png', 'file:///etc/passwd',
                    'gopher://media.licdn.com/a.png'):
            result, get = self.fetch(url)
            self.assertIsNone(result, url)
            get.assert_not_called()

    def test_host_that_resolves_to_a_private_address_is_refused(self):
        for address in ('127.0.0.1', '10.0.0.5', '172.16.4.4', '192.168.1.10', '169.254.169.254',
                        '0.0.0.0', '100.64.0.1', '::1', 'fe80::1', 'fd00::1', '::ffff:127.0.0.1'):
            family = 23 if ':' in address else 2
            mixed = [self.PUBLIC[0], (family, 1, 6, '', (address, 443))]
            for addresses in ([(family, 1, 6, '', (address, 443))], mixed):
                result, get = self.fetch(self.GOOD_URL, addresses=addresses)
                self.assertIsNone(result, address)
                get.assert_not_called()

    def test_host_that_does_not_resolve_is_refused(self):
        with mock.patch.object(image_loader.requests, 'get') as get, \
                mock.patch.object(image_loader.socket, 'getaddrinfo', side_effect=OSError('no such host')):
            self.assertIsNone(image_loader.load_image(self.GOOD_URL))
            get.assert_not_called()

    def test_redirects_are_not_followed(self):
        answer = self.Answer(status=302, headers={'Location': 'http://127.0.0.1:5000/api/export-settings'})
        result, get = self.fetch(self.GOOD_URL, answer=answer)
        self.assertIsNone(result)
        self.assertEqual(get.call_count, 1)  # one request, no second hop

    def test_answers_that_are_not_images_are_refused(self):
        for content_type in ('text/html', 'application/json', 'image/svg+xml', ''):
            result, _ = self.fetch(self.GOOD_URL, answer=self.Answer(content_type=content_type))
            self.assertIsNone(result, content_type)
        # Says image/png but is not a picture.
        result, _ = self.fetch(self.GOOD_URL, answer=self.Answer(body=b'<html>not a picture</html>'))
        self.assertIsNone(result)

    def test_oversized_answers_are_refused(self):
        with mock.patch.object(image_loader, 'MAX_IMAGE_BYTES', 40):
            result, _ = self.fetch(self.GOOD_URL)  # the tiny PNG is bigger than 40 bytes
            self.assertIsNone(result)
            result, _ = self.fetch(self.GOOD_URL, answer=self.Answer(
                body=b'', headers={'Content-Length': '999999'}))
            self.assertIsNone(result)

    def test_fetching_can_be_switched_off(self):
        os.environ['REPORT_FETCH_IMAGES'] = 'false'
        result, get = self.fetch(self.GOOD_URL)
        self.assertIsNone(result)
        get.assert_not_called()

    def test_extra_hosts_setting_is_exact_and_still_checked(self):
        os.environ['REPORT_IMAGE_HOSTS'] = 'images.example.org'
        result, _ = self.fetch('https://images.example.org/a.png')
        self.assertIsNotNone(result)
        result, get = self.fetch('https://sub.images.example.org/a.png')
        self.assertIsNone(result)
        get.assert_not_called()
        result, get = self.fetch('https://images.example.org/a.png',
                                 addresses=[(2, 1, 6, '', ('10.1.2.3', 443))])
        self.assertIsNone(result)
        get.assert_not_called()

    def test_bundled_sample_image_is_loaded(self):
        result = image_loader.load_image('samples/creatives/creative-01.png')
        self.assertIsNotNone(result)
        self.assertEqual(result[1:], (800, 800))

    def test_local_files_outside_the_creatives_folder_are_refused(self):
        root = Path(image_loader.PROJECT_ROOT)
        self.assertTrue((root / 'assets' / 'logo.png').is_file())  # a real image, wrong folder
        for path in ('assets/logo.png', 'samples/creatives/../../assets/logo.png',
                     '../assets/logo.png', str(root / 'assets' / 'logo.png'),
                     'samples/demo_report.json', 'samples/creatives/../demo_report.json',
                     'app.py', '.env', 'requirements.txt', 'samples/creatives',
                     'samples/creatives/missing.png', 'samples\\creatives\\..\\..\\assets\\logo.png',
                     '/etc/passwd', 'C:\\Windows\\win.ini', 'samples/creatives/creative-01.png\x00.txt'):
            self.assertIsNone(image_loader.load_image(path), path)

    def test_only_image_files_are_read_from_the_creatives_folder(self):
        folder = Path(tempfile.mkdtemp(prefix='lra_creatives_'))
        try:
            (folder / 'notes.txt').write_bytes(TINY_PNG)       # a picture with the wrong ending
            (folder / 'secret.json').write_text('{"key": "value"}', encoding='utf-8')
            (folder / 'fake.png').write_text('not a picture', encoding='utf-8')
            (folder / 'good.png').write_bytes(TINY_PNG)
            outside = folder.parent / (folder.name + '_outside.png')
            outside.write_bytes(TINY_PNG)
            with mock.patch.object(image_loader, 'CREATIVES_DIR', str(folder)):
                self.assertIsNotNone(image_loader.load_image(str(folder / 'good.png')))
                for name in ('notes.txt', 'secret.json', 'fake.png'):
                    self.assertIsNone(image_loader.load_image(str(folder / name)), name)
                self.assertIsNone(image_loader.load_image(str(outside)))
                link = folder / 'link.png'
                try:
                    os.symlink(str(outside), str(link))
                except (OSError, NotImplementedError):
                    link = None  # no permission to make links on this system
                if link is not None:
                    self.assertIsNone(image_loader.load_image(str(link)),
                                      'a link that leaves the folder must be refused')
            outside.unlink()
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_report_generator_uses_the_safe_loader(self):
        from src import report_generator
        self.assertIsNone(report_generator.download_image('assets/logo.png'))
        self.assertIsNotNone(report_generator.download_image('samples/creatives/creative-02.png'))
        with mock.patch.object(image_loader.requests, 'get') as get:
            self.assertIsNone(report_generator.download_image('http://127.0.0.1:5000/api/reports'))
            get.assert_not_called()


if __name__ == '__main__':
    unittest.main()
