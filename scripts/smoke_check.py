#!/usr/bin/env python3
"""
Start the dashboard the way a hosted demo runs it, then check the sample report.

Usage:
    python scripts/smoke_check.py

It needs no LinkedIn account, no AI model and no network. The app is started
on a spare port in read-only demo mode, the sample report and its PowerPoint
deck are fetched, and the app is stopped again. Exit code 1 means a check
failed.
"""

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = 'report_data_demo'


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def fetch(url, method='GET', timeout=180):
    """Return (status, body bytes). HTTP errors are returned, not raised."""
    request = urllib.request.Request(url, method=method, data=b'' if method == 'POST' else None)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def main():
    port = free_port()
    env = dict(os.environ, FLASK_PORT=str(port), DEMO_MODE='true', FLASK_DEBUG='true')
    for key in ('PORT', 'RENDER', 'FLASK_HOST'):
        env.pop(key, None)
    app = subprocess.Popen([sys.executable, 'app.py'], cwd=ROOT, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f'http://127.0.0.1:{port}'
    failures = []

    def check(label, ok, detail=''):
        print(('ok    ' if ok else 'FAIL  ') + label + (f'  ({detail})' if detail and not ok else ''))
        if not ok:
            failures.append(label)

    try:
        for _ in range(90):
            if app.poll() is not None:
                print('FAIL  the app stopped while starting')
                return 1
            try:
                fetch(base + '/', timeout=5)
                break
            except (urllib.error.URLError, OSError):
                time.sleep(1)
        else:
            print('FAIL  the app did not start within 90 seconds')
            return 1

        status, body = fetch(base + '/demo')
        check('the sample report opens', status == 200 and b'940,500' in body, f'status {status}')

        status, body = fetch(base + '/')
        check('the dashboard opens and says it is a read-only demo',
              status == 200 and b'Read-only demo' in body, f'status {status}')

        for page in ('report', 'budget', 'demographics', 'insights', 'funnel', 'roi',
                     'pacing', 'whatif', 'creatives'):
            status, body = fetch(f'{base}/{page}/{SAMPLE}')
            check(f'page /{page}/{SAMPLE}', status == 200 and b'Traceback' not in body,
                  f'status {status}')

        status, body = fetch(f'{base}/download/{SAMPLE}.pptx')
        check('the PowerPoint deck downloads',
              status == 200 and body[:2] == b'PK' and len(body) > 50000,
              f'status {status}, {len(body)} bytes')

        status, body = fetch(f'{base}/api/delete-report/{SAMPLE}', method='POST')
        check('demo mode refuses changes', status == 403, f'status {status}')

        status, body = fetch(base + '/no-such-page')
        check('an unknown page gives a plain 404 with no debugger',
              status == 404 and b'Werkzeug' not in body and b'Traceback' not in body,
              f'status {status}')

        # FLASK_DEBUG=true was passed on purpose: demo mode must ignore it.
        status, body = fetch(base + '/console')
        check('the Flask debugger console is not reachable', status == 404, f'status {status}')
    finally:
        app.terminate()
        try:
            app.wait(timeout=20)
        except subprocess.TimeoutExpired:
            app.kill()

    if failures:
        print(f'{len(failures)} check(s) failed')
        return 1
    print('All checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
