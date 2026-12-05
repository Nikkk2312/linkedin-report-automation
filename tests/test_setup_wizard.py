"""Tests for the setup wizard (python -m src.setup_wizard).

The wizard shows and saves tokens and passwords, so it must listen on this
computer only, answer only under its own address, and take changes only from
its own page. Each test starts the wizard on a spare local port with a
temporary settings file. No browser is opened and no test needs the network.
"""
import http.client
import http.server
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock

from src import setup_wizard
from src.linkedin_client import api_version

REAL_LOG = setup_wizard.SetupHandler.log_message


class SetupWizardTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.env_path = os.path.join(self.folder, 'settings.env')
        for patcher in (
                mock.patch.object(setup_wizard, 'ENV_PATH', self.env_path),
                mock.patch.object(setup_wizard.SetupHandler, 'log_message', lambda *args, **kwargs: None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.server = http.server.HTTPServer(('127.0.0.1', 0), setup_wizard.SetupHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop)
        self.own = 'http://localhost:%d' % self.port

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def write_env(self, text):
        with open(self.env_path, 'w', encoding='utf-8') as handle:
            handle.write(text)

    def read_env(self):
        with open(self.env_path, encoding='utf-8') as handle:
            return handle.read()

    def call(self, method, path, body=None, headers=None):
        """One request to the wizard. The Host header is the wizard's own unless a test sets another."""
        send = {'Host': 'localhost:%d' % self.port}
        send.update(headers or {})
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=send)
            response = conn.getresponse()
            return response.status, response.read().decode('utf-8')
        finally:
            conn.close()

    def save(self, fields, headers):
        send = {'Content-Type': 'application/x-www-form-urlencoded'}
        send.update(headers)
        return self.call('POST', '/save', urllib.parse.urlencode(fields), send)

    def test_wizard_listens_on_this_computer_only(self):
        self.assertEqual(setup_wizard.HOST, '127.0.0.1')
        with mock.patch.object(setup_wizard.http.server, 'HTTPServer') as server:
            with mock.patch.object(setup_wizard.webbrowser, 'open') as browser:
                server.return_value.serve_forever.side_effect = KeyboardInterrupt
                setup_wizard.main()
        self.assertEqual(server.call_args[0][0], ('127.0.0.1', setup_wizard.PORT))
        browser.assert_called_once()

    def test_page_shows_saved_values_safely(self):
        self.write_env('COMPANY_NAME=A "quoted" <b>name</b>\nAI_PROVIDER=openai\n')
        status, html = self.call('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn('value="A &quot;quoted&quot; &lt;b&gt;name&lt;/b&gt;"', html)
        self.assertIn('<option value="openai" selected>', html)
        self.assertNotIn('{ai_', html)

    def test_page_is_refused_under_another_host_name(self):
        self.write_env('LINKEDIN_ACCESS_TOKEN=made-up-token-value\n')
        for host in ('elsewhere.example', 'elsewhere.example:%d' % self.port,
                     '192.168.1.20:%d' % self.port, 'localhost:%d' % (self.port + 1)):
            status, html = self.call('GET', '/', headers={'Host': host})
            self.assertEqual(status, 403, host)
            self.assertNotIn('made-up-token-value', html)
        status, html = self.call('GET', '/', headers={'Host': '127.0.0.1:%d' % self.port})
        self.assertEqual(status, 200)
        self.assertIn('made-up-token-value', html)

    def test_save_from_another_site_is_refused(self):
        self.write_env('LINKEDIN_ACCOUNT_ID=111\n')
        before = self.read_env()
        for headers in ({},
                        {'Origin': 'null'},
                        {'Origin': 'https://elsewhere.example'},
                        {'Origin': 'http://localhost:%d' % (self.port + 1)},
                        {'Origin': 'http://localhost.elsewhere.example:%d' % self.port},
                        {'Origin': 'https://localhost:%d' % self.port},
                        {'Referer': 'https://elsewhere.example/page'},
                        {'Origin': 'null', 'Referer': 'https://elsewhere.example/page'},
                        {'Origin': self.own, 'Host': 'elsewhere.example'}):
            status, _ = self.save({'LINKEDIN_ACCOUNT_ID': '999'}, headers)
            self.assertEqual(status, 403, headers)
        self.assertEqual(self.read_env(), before)

    def test_save_from_the_wizard_page_keeps_other_settings(self):
        self.write_env('REPORT_RECIPIENTS=team@example.com\nALLOWED_HOSTS=reports.example.org\n'
                       'LINKEDIN_ACCOUNT_ID=111\n')
        status, html = self.save({
            'LINKEDIN_ACCOUNT_ID': '123456',
            'AI_PROVIDER': 'none',
            'COMPANY_NAME': 'Sample Co\nFLASK_DEBUG=true',   # a value may not add a line of its own
            'PATH': '/somewhere',                             # not one of the wizard's settings
            'FLASK_DEBUG': 'true',
        }, {'Origin': self.own})
        self.assertEqual(status, 200)
        self.assertIn('Setup Complete', html)
        saved = setup_wizard._load_env()
        self.assertEqual(saved['LINKEDIN_ACCOUNT_ID'], '123456')
        self.assertEqual(saved['REPORT_RECIPIENTS'], 'team@example.com')
        self.assertEqual(saved['ALLOWED_HOSTS'], 'reports.example.org')
        self.assertEqual(saved['AI_PROVIDER'], 'none')
        self.assertEqual(saved['AI_INSIGHTS_ENABLED'], 'false')
        self.assertEqual(saved['OLLAMA_ENABLED'], 'false')
        self.assertEqual(saved['COMPANY_NAME'], 'Sample Co FLASK_DEBUG=true')
        self.assertNotIn('PATH', saved)
        self.assertNotIn('FLASK_DEBUG', saved)

    def test_own_page_may_save_with_origin_or_referer(self):
        status, _ = self.save({'LINKEDIN_ACCOUNT_ID': '42'}, {'Referer': self.own + '/'})
        self.assertEqual(status, 200)
        self.assertEqual(setup_wizard._load_env()['LINKEDIN_ACCOUNT_ID'], '42')
        status, _ = self.save({'LINKEDIN_ACCOUNT_ID': '43'},
                              {'Origin': 'http://127.0.0.1:%d' % self.port,
                               'Host': '127.0.0.1:%d' % self.port})
        self.assertEqual(status, 200)
        self.assertEqual(setup_wizard._load_env()['LINKEDIN_ACCOUNT_ID'], '43')

    def test_linkedin_test_is_a_post_with_the_current_api_version(self):
        answer = mock.Mock(status_code=200)
        answer.json.return_value = {'elements': []}
        body = json.dumps({'token': 'made-up-token', 'account': '123456'})
        with mock.patch('requests.get', return_value=answer) as get:
            status, _ = self.call('GET', '/test-linkedin?token=made-up-token&account=123456')
            self.assertEqual(status, 405)
            status, _ = self.call('POST', '/test-linkedin', body, {'Content-Type': 'application/json'})
            self.assertEqual(status, 403)   # no Origin: not the wizard's own page
            get.assert_not_called()
            status, text = self.call('POST', '/test-linkedin', body,
                                     {'Content-Type': 'application/json', 'Origin': self.own})
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(text)['ok'])
            self.assertEqual(get.call_count, 1)
            self.assertIn('/adAccounts/123456/', get.call_args[0][0])
            sent = get.call_args[1]['headers']
            self.assertEqual(sent['LinkedIn-Version'], api_version())
            self.assertNotEqual(sent['LinkedIn-Version'], '202503')

    def test_account_id_must_be_a_number(self):
        with mock.patch('requests.get') as get:
            for account in ('', 'abc', '123/../../me', '12 34'):
                self.assertFalse(setup_wizard._test_linkedin('made-up-token', account)[0], account)
            self.assertFalse(setup_wizard._test_linkedin('', '123456')[0])
            get.assert_not_called()

    def test_ollama_test_uses_the_saved_address(self):
        self.write_env('OLLAMA_BASE_URL=http://127.0.0.1:9/\n')
        with mock.patch('requests.get', side_effect=OSError('nothing there')) as get:
            ok, message = setup_wizard._test_ollama()
        self.assertFalse(ok)
        self.assertIn('Ollama', message)
        self.assertEqual(get.call_args[0][0], 'http://127.0.0.1:9/api/tags')

    def test_log_line_leaves_out_the_query(self):
        handler = setup_wizard.SetupHandler.__new__(setup_wizard.SetupHandler)
        with mock.patch('sys.stderr', new_callable=io.StringIO) as written:
            REAL_LOG(handler, '"%s" %s %s', 'GET /test-linkedin?token=made-up-token HTTP/1.1', '405', '-')
        self.assertIn('/test-linkedin', written.getvalue())
        self.assertNotIn('made-up-token', written.getvalue())


if __name__ == '__main__':
    unittest.main()
