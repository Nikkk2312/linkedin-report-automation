#!/usr/bin/env python3
"""
Flask web dashboard for LinkedIn Report Automation.
One local page for making, viewing and managing reports.

Usage:
    python app.py
    Open http://localhost:5000

Works with no LinkedIn account: a bundled sample report (made-up data) is
loaded on first start, and the Import page builds a report from a CSV file.
"""

import csv
import hmac
import io
import json
import logging
import os
import re
import secrets
import shutil
import sys
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from flask import (
    Flask, Response, render_template, request, redirect, url_for,
    flash, send_file, jsonify, send_from_directory, session,
)
from werkzeug.exceptions import HTTPException

from src.metrics import (
    DEMOGRAPHIC_PIVOTS, aggregate, display_campaigns, merge_demographics,
    month_sort_key, normalize_report, regroup_trends,
)

# Project root
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / 'output'
ASSETS_DIR = BASE_DIR / 'assets'
SAMPLES_DIR = BASE_DIR / 'samples'
ENV_PATH = BASE_DIR / '.env'
STATE_PATH = BASE_DIR / 'data' / 'dashboard_state.json'

DEMO_REPORT_NAME = 'report_data_demo'
REPORT_EXTENSIONS = ('.pptx', '.json', '.html', '.pdf', '.csv')

try:
    APP_VERSION = (BASE_DIR / 'VERSION').read_text(encoding='utf-8').strip() or 'dev'
except OSError:
    APP_VERSION = 'dev'


def _read_env_file(path):
    """Read KEY=VALUE lines from a .env file. A missing file gives {}."""
    values = {}
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, val = line.split('=', 1)
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in '"\'':
            val = val[1:-1]
        values[key.strip()] = val
    return values


# Settings saved from the dashboard live in .env. Load them before anything
# below reads the environment. Empty values are skipped so defaults still apply.
for _key, _value in _read_env_file(ENV_PATH).items():
    if _value != '':
        os.environ[_key] = _value


def _flag(name, default=False):
    """Read an on/off environment variable."""
    value = os.environ.get(name, '').strip().lower()
    if value in ('1', 'true', 'yes', 'on'):
        return True
    if value in ('0', 'false', 'no', 'off'):
        return False
    return default


def _is_set(value):
    """True for a real setting. Empty text and .env.example placeholders do not count."""
    text = str(value or '').strip().lower()
    if not text:
        return False
    return not (text.startswith('your_') or text.startswith('your-')
                or text.endswith('_here') or 'your/webhook/url' in text)


def demo_mode():
    """Read-only demo mode.

    On when DEMO_MODE=true, and by default on a hosted demo (Render sets
    RENDER). In demo mode nothing can be changed, deleted, sent or fetched
    from LinkedIn. Set DEMO_MODE=false to turn it off on your own server.
    """
    if 'DEMO_MODE' in app.config:
        return bool(app.config['DEMO_MODE'])
    return _flag('DEMO_MODE', default=bool(os.environ.get('RENDER')))


def _logo_path():
    return str(ASSETS_DIR / 'logo.png')


def _ensure_demo_data():
    """Copy the bundled sample report into the output folder when it has no report.

    This is what makes a fresh clone or a hosted demo show something right
    away. The sample is made-up data. Real reports work as usual once a
    LinkedIn token is saved or a CSV file is imported.
    Returns the sample report name when it was copied, else None.
    """
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        has_report = any(f.suffix == '.json' for f in OUTPUT_DIR.iterdir() if f.is_file())
        demo = SAMPLES_DIR / 'demo_report.json'
        if not has_report and demo.is_file():
            shutil.copy2(demo, OUTPUT_DIR / f'{DEMO_REPORT_NAME}.json')
            logging.getLogger(__name__).info('Loaded the bundled sample report.')
            return DEMO_REPORT_NAME
    except Exception as exc:  # never block startup on this
        logging.getLogger(__name__).warning('Sample report not loaded: %s', exc)
    return None


_ensure_demo_data()

app = Flask(__name__, template_folder=str(BASE_DIR / 'templates'),
            static_folder=str(BASE_DIR / 'static'))
app.secret_key = os.environ.get('FLASK_SECRET_KEY') or secrets.token_hex(32)
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024  # uploads: 8 MB is plenty for a CSV
# The session cookie carries the CSRF token. Scripts on a page cannot read it,
# and browsers do not send it with requests made by other sites.
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Kept in memory only (cleared on restart)
_jobs = {}
_insights_cache = {}
_notifications = []
_undo_stack = []
_report_cache = {}

# Saved to data/dashboard_state.json so they survive a restart
_comments = {}
_versions = {}
_account_profiles = []
_schedules = []
_alerts = []
_activity_log = []
_favorites = set()
_notes = {}
_shared_links = {}

_state_lock = threading.Lock()
_deck_lock = threading.Lock()

# AI insights: at most one run per report per minute, and a few per minute in all.
INSIGHT_GAP_SECONDS = 60
INSIGHT_MAX_PER_MINUTE = 6
_insight_runs = {}
_insight_recent = []
_insight_lock = threading.Lock()


def _state_snapshot():
    return {
        'comments': _comments, 'versions': _versions, 'profiles': _account_profiles,
        'schedules': _schedules, 'alerts': _alerts, 'activity': _activity_log,
        'favorites': sorted(_favorites), 'notes': _notes, 'shared_links': _shared_links,
    }


def _save_state():
    """Write schedules, alerts, notes and the rest to disk. Never raises."""
    if demo_mode():
        return False
    try:
        with _state_lock:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = STATE_PATH.with_name(STATE_PATH.name + '.tmp')
            tmp.write_text(json.dumps(_state_snapshot(), indent=2, default=str), encoding='utf-8')
            os.replace(tmp, STATE_PATH)
        return True
    except Exception as exc:
        logger.warning('Could not save dashboard state: %s', exc)
        return False


def _reset_state():
    """Forget everything kept in memory (used by tests)."""
    for box in (_comments, _versions, _notes, _shared_links, _jobs, _insights_cache, _report_cache,
                _insight_runs):
        box.clear()
    for box in (_account_profiles, _schedules, _alerts, _activity_log, _notifications, _undo_stack,
                _insight_recent):
        del box[:]
    _favorites.clear()


def _load_state():
    """Read the saved state back. Returns True when a state file was loaded."""
    try:
        saved = json.loads(STATE_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if not isinstance(saved, dict):
        return False
    for box, key in ((_comments, 'comments'), (_versions, 'versions'),
                     (_notes, 'notes'), (_shared_links, 'shared_links')):
        box.clear()
        if isinstance(saved.get(key), dict):
            box.update(saved[key])
    for box, key in ((_account_profiles, 'profiles'), (_schedules, 'schedules'),
                     (_alerts, 'alerts'), (_activity_log, 'activity')):
        del box[:]
        if isinstance(saved.get(key), list):
            box.extend(item for item in saved[key] if isinstance(item, dict))
    _favorites.clear()
    if isinstance(saved.get('favorites'), list):
        _favorites.update(str(name) for name in saved['favorites'])
    return True


_load_state()


def _add_notification(title, detail='', ntype='info'):
    _notifications.insert(0, {
        'id': f"notif_{int(time.time())}_{len(_notifications)}",
        'title': title,
        'detail': detail,
        'type': ntype,
        'time': datetime.now().strftime('%d %b, %I:%M %p'),
        'read': False,
    })
    if len(_notifications) > 50:
        _notifications.pop()


# --- Request guards and error pages ------------------------------------------

_SAFE_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.()\-]{0,180}$')

DEMO_MESSAGE = 'This is a read-only demo. Run the app on your own computer to do this.'
# Harmless writes that stay open in demo mode.
_DEMO_OPEN_WRITES = {'mark_notifications_read', 'clear_notifications'}
# GET routes that write files or show settings.
_DEMO_BLOCKED_READS = {'export_pdf', 'export_settings'}
_WRITE_METHODS = ('POST', 'PUT', 'PATCH', 'DELETE')
CSRF_HEADER = 'X-CSRF-Token'


def _listen_port():
    """The port this app answers on: PORT on a host, else FLASK_PORT, else 5000."""
    try:
        return int(os.environ.get('PORT') or os.environ.get('FLASK_PORT') or 5000)
    except ValueError:
        return 5000


def _trusted_hosts():
    """The host[:port] values this app's own pages are served from.

    The list is built from the app's settings only: localhost and 127.0.0.1
    on the app's port, plus ALLOWED_HOSTS (comma separated) for a deployed
    address. Render and Codespaces name their own public host in the
    environment, so those are added too. Nothing here is read from the
    request, because the caller controls every request header.
    """
    port = _listen_port()
    names = [f'{name}:{port}' for name in ('localhost', '127.0.0.1', '[::1]')]
    names += os.environ.get('ALLOWED_HOSTS', '').split(',')
    # Render sets both of these to the public address of the app. Either one is enough.
    names.append(os.environ.get('RENDER_EXTERNAL_HOSTNAME', ''))
    names.append(os.environ.get('RENDER_EXTERNAL_URL', ''))
    codespace = os.environ.get('CODESPACE_NAME', '').strip()
    forward_domain = os.environ.get('GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN', '').strip()
    if codespace and forward_domain:
        names.append(f'{codespace}-{port}.{forward_domain}')
    hosts = set()
    for name in names:
        name = name.strip().lower()
        if '://' in name:
            name = name.split('://', 1)[1]
        name = name.split('/', 1)[0]
        if not name:
            continue
        hosts.add(name)
        for default_port in (':80', ':443'):  # browsers leave the default port out
            if name.endswith(default_port):
                hosts.add(name[:-len(default_port)])
    return hosts


def _site_of(url):
    """host[:port] of an Origin or Referer value, in lower case. '' when it is not a web address."""
    try:
        parts = urlsplit(str(url or '').strip())
        host = (parts.hostname or '').lower()
        port = parts.port
    except ValueError:
        return ''
    if parts.scheme not in ('http', 'https') or not host:
        return ''
    if ':' in host:  # an IPv6 address
        host = f'[{host}]'
    default_port = 443 if parts.scheme == 'https' else 80
    return host if port in (None, default_port) else f'{host}:{port}'


def _same_site_request():
    """True when a write request was sent by one of this app's own pages.

    The Origin header decides. A missing Origin, or the value "null", counts
    as another site unless the Referer names a trusted host.
    """
    trusted = _trusted_hosts()
    origin = request.headers.get('Origin', '').strip()
    if origin and origin.lower() != 'null':
        return _site_of(origin) in trusted
    referer = request.headers.get('Referer', '').strip()
    return bool(referer) and _site_of(referer) in trusted


def _csrf_token():
    """The token of this browser session. Pages send it back with every write."""
    token = session.get('csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['csrf_token'] = token
    return token


def _csrf_ok():
    """True when the request carries this session's token (header or form field)."""
    expected = str(session.get('csrf_token') or '')
    sent = request.headers.get(CSRF_HEADER, '') or request.form.get('csrf_token', '')
    return bool(expected) and bool(sent) and hmac.compare_digest(expected, str(sent))


def _refuse_write(code, message):
    """Answer 403 to a write that did not come from this app's own pages."""
    if _wants_json() or request.is_json:
        return jsonify({'ok': False, 'error': code, 'message': message}), 403
    return render_template('error.html', code=403, message=message), 403


def _safe_report_name(name):
    """Return the name when it is safe to use in a file path, else None."""
    text = str(name or '')
    if not _SAFE_NAME.match(text) or '..' in text:
        return None
    return text


def _wants_json():
    return request.path.startswith('/api/')


def _body():
    """The JSON body of a request as a dict. Missing or broken JSON gives {}."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@app.before_request
def _guard_request():
    # 1. Report and file names go into file paths, so only plain names pass.
    args = request.view_args or {}
    for key in ('report_name', 'filename'):
        if key in args and _safe_report_name(args[key]) is None:
            if _wants_json():
                return jsonify({'ok': False, 'error': 'not found',
                                'message': 'That report name is not valid.'}), 404
            flash('Report not found.', 'error')
            return redirect(url_for('dashboard'))

    writing = request.method in _WRITE_METHODS

    # 2. The hosted demo is read-only.
    if demo_mode():
        blocked_write = writing and request.endpoint not in _DEMO_OPEN_WRITES
        if blocked_write or request.endpoint in _DEMO_BLOCKED_READS:
            if _wants_json():
                return jsonify({'ok': False, 'demo': True, 'error': DEMO_MESSAGE,
                                'message': DEMO_MESSAGE}), 403
            flash(DEMO_MESSAGE, 'error')
            # Go back to the page that was posted to, when it can be opened with a GET.
            rule = request.url_rule
            reopen = blocked_write and rule is not None and 'GET' in rule.methods
            return redirect(request.path if reopen else url_for('dashboard'))

    # 3. A write must come from one of this app's own pages. Two checks:
    #    the Origin (or Referer) must be a trusted host, and the request must
    #    carry the CSRF token of the browser session.
    if writing:
        if not _same_site_request():
            return _refuse_write('cross_site', 'Cross-site requests are not allowed.')
        if not _csrf_ok():
            return _refuse_write('csrf', 'This page is out of date. Reload it and try again.')
    return None


@app.after_request
def _after_request(response):
    if request.method in _WRITE_METHODS and response.status_code < 400:
        _save_state()
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    return response


@app.context_processor
def _template_globals():
    return {'demo_mode': demo_mode(), 'app_version': APP_VERSION, 'csrf_token': _csrf_token}


@app.route('/api/csrf-token')
def api_csrf_token():
    """The CSRF token of this session, for scripts.

    A script keeps the session cookie from this answer and sends the token
    back in the X-CSRF-Token header, together with an Origin header that
    names this app (for example http://localhost:5000), on every write.
    """
    response = jsonify({'ok': True, 'csrf_token': _csrf_token(), 'header': CSRF_HEADER})
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.errorhandler(404)
def _not_found(error):
    if _wants_json():
        return jsonify({'ok': False, 'error': 'not found'}), 404
    return render_template('error.html', code=404,
                           message='That page does not exist.'), 404


@app.errorhandler(413)
def _too_large(error):
    message = 'That file is too large. The limit is 8 MB.'
    if _wants_json():
        return jsonify({'ok': False, 'error': message}), 413
    flash(message, 'error')
    return redirect(url_for('import_data'))


@app.errorhandler(Exception)
def _server_error(error):
    if isinstance(error, HTTPException):
        return error
    logger.exception('Unhandled error on %s', request.path)
    if app.debug and not demo_mode():
        raise error
    message = 'Something went wrong on the server. The details are in the server log.'
    if _wants_json():
        return jsonify({'ok': False, 'error': message, 'message': message}), 500
    return render_template('error.html', code=500, message=message), 500


# --- Helpers -----------------------------------------------------------------

def _load_env():
    return _read_env_file(ENV_PATH)


SETTINGS_SECTIONS = [
    ("# LinkedIn API Credentials", [
        'LINKEDIN_ACCESS_TOKEN', 'LINKEDIN_ACCOUNT_ID',
        'LINKEDIN_CLIENT_ID', 'LINKEDIN_CLIENT_SECRET', 'LINKEDIN_REFRESH_TOKEN',
        'LINKEDIN_API_VERSION']),
    ("# AI Insights", [
        'AI_INSIGHTS_ENABLED', 'AI_PROVIDER', 'OLLAMA_ENABLED', 'OLLAMA_MODEL',
        'OLLAMA_BASE_URL', 'ANTHROPIC_API_KEY', 'ANTHROPIC_MODEL',
        'OPENAI_API_KEY', 'OPENAI_MODEL']),
    ("# Email Delivery", [
        'EMAIL_SMTP_HOST', 'EMAIL_SMTP_PORT', 'EMAIL_SENDER', 'EMAIL_PASSWORD',
        'REPORT_RECIPIENTS']),
    ("# Slack", ['SLACK_WEBHOOK_URL']),
    ("# Branding", ['BRAND_NAME', 'COMPANY_NAME', 'THEME', 'REPORT_FOOTER']),
    ("# Report Options", ['PDF_EXPORT', 'SLIDE_FOOTER_ENABLED']),
    ("# Webhook Security", ['WEBHOOK_API_KEY']),
]
SETTINGS_KEYS = [key for _, keys in SETTINGS_SECTIONS for key in keys]
SECRET_SETTINGS = {'LINKEDIN_ACCESS_TOKEN', 'LINKEDIN_CLIENT_SECRET', 'LINKEDIN_REFRESH_TOKEN',
                   'ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'EMAIL_PASSWORD', 'WEBHOOK_API_KEY'}
# Settings always written to .env, even when empty (the old file layout).
_ALWAYS_WRITTEN = {
    'LINKEDIN_ACCESS_TOKEN', 'LINKEDIN_ACCOUNT_ID', 'LINKEDIN_CLIENT_ID',
    'LINKEDIN_CLIENT_SECRET', 'LINKEDIN_REFRESH_TOKEN', 'ANTHROPIC_API_KEY',
    'OPENAI_API_KEY', 'EMAIL_SENDER', 'EMAIL_PASSWORD', 'REPORT_RECIPIENTS',
    'SLACK_WEBHOOK_URL', 'COMPANY_NAME', 'WEBHOOK_API_KEY',
}


def _clean_setting(value):
    """One line of text. Line breaks would add extra settings to the file."""
    return str('' if value is None else value).replace('\r', ' ').replace('\n', ' ').strip()


def _save_env(values):
    """Write settings to .env. Settings this page does not know are kept."""
    lines = []
    for header, keys in SETTINGS_SECTIONS:
        lines.append(header)
        for k in keys:
            value = _clean_setting(values.get(k, ''))
            if value or k in _ALWAYS_WRITTEN:
                lines.append(f"{k}={value}")
        lines.append("")
    extra = [(k, _clean_setting(v)) for k, v in values.items()
             if k not in SETTINGS_KEYS and re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', str(k))]
    if extra:
        lines.append("# Other settings")
        for k, v in extra:
            lines.append(f"{k}={v}")
        lines.append("")
    ENV_PATH.write_text('\n'.join(lines), encoding='utf-8')


def _apply_env(values):
    """Make saved settings take effect in this running app."""
    for k in SETTINGS_KEYS:
        value = _clean_setting(values.get(k, ''))
        if value:
            os.environ[k] = value
        else:
            os.environ.pop(k, None)


def _get_reports_list():
    reports = []
    if not OUTPUT_DIR.is_dir():
        return reports
    groups = {}
    for f in OUTPUT_DIR.iterdir():
        if (f.is_file() and f.suffix in ('.pptx', '.json', '.html', '.pdf')
                and _safe_report_name(f.stem)):
            stem = f.stem
            if stem not in groups:
                groups[stem] = {'name': stem, 'files': {}, 'mtime': 0}
            groups[stem]['files'][f.suffix] = f.name
            groups[stem]['mtime'] = max(groups[stem]['mtime'], f.stat().st_mtime)

    for stem, grp in groups.items():
        if '.pptx' in grp['files'] or '.json' in grp['files']:
            grp['date'] = datetime.fromtimestamp(grp['mtime']).strftime('%d %b %Y, %I:%M %p')
            grp['timestamp'] = grp['mtime']
            grp.update({'campaign_count': '?', 'total_impressions': 0, 'total_clicks': 0,
                        'total_spend': 0.0, 'total_engagements': 0, 'overall_ctr': 0.0,
                        'is_sample': False, 'account_name': ''})
            if '.json' in grp['files']:
                data = _load_report(stem)
                if data is not None:
                    totals = aggregate(data['campaigns'])
                    grp['campaign_count'] = len(data['campaigns'])
                    grp['total_impressions'] = totals['total_imp']
                    grp['total_clicks'] = totals['total_clicks']
                    grp['total_spend'] = totals['total_spend']
                    grp['total_engagements'] = totals['total_eng']
                    grp['overall_ctr'] = round(totals['overall_ctr'], 2)
                    grp['is_sample'] = bool(data.get('is_sample_data'))
                    grp['account_name'] = data.get('account_name', '')
            reports.append(grp)

    reports.sort(key=lambda x: x['timestamp'], reverse=True)
    return reports


def _load_report(report_name):
    """A saved report with every metric cleaned and worked out again.

    Ratios that cannot be worked out (for example CTR with no impressions)
    are None here. Returns None when the report is missing or unreadable.
    """
    name = _safe_report_name(report_name)
    if not name:
        return None
    path = OUTPUT_DIR / f"{name}.json"
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _report_cache.get(name)
    if cached and cached[0] == key:
        return cached[1]
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    report = normalize_report(raw)
    _report_cache[name] = (key, report)
    return report


def _get_report_data(report_name):
    """A saved report ready for pages and charts.

    Same as _load_report, but ratios that could not be worked out are 0 and
    each campaign carries "<ratio>_available" flags, so a page can print
    N/A instead of a misleading zero.
    """
    report = _load_report(report_name)
    if report is None:
        return None
    data = dict(report)
    data['campaigns'] = display_campaigns(report['campaigns'])
    return data


def _aggregate_campaigns(campaigns):
    """Totals and overall ratios, always from the summed raw counts."""
    return aggregate(campaigns)


def _get_latest_report_data():
    reports = _get_reports_list()
    for r in reports:
        if '.json' in r.get('files', {}):
            data = _get_report_data(r['name'])
            if data and data.get('campaigns'):
                return r, data
    return None, None


def _report_as_of(data, fallback_timestamp):
    """The date a report's figures run up to."""
    text = str((data or {}).get('report_date') or '').strip()
    for pattern in ('%d-%m-%Y', '%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return datetime.fromtimestamp(fallback_timestamp).date()


def _get_trend_data_from_reports():
    """One row per saved report, oldest first (last 20 reports)."""
    rows = []
    for r in _get_reports_list():
        if '.json' not in r['files']:
            continue
        data = _load_report(r['name'])
        if data is None:
            continue
        totals = aggregate(data['campaigns'])
        as_of = _report_as_of(data, r['timestamp'])
        rows.append({
            'label': as_of.strftime('%d %b %Y'),
            'date': as_of.isoformat(),
            'name': r['name'],
            'impressions': totals['total_imp'],
            'clicks': totals['total_clicks'],
            'spend': round(totals['total_spend'], 2),
            'ctr': round(totals['overall_ctr'], 2),
            'campaigns': len(data['campaigns']),
            '_order': (as_of.isoformat(), r['timestamp']),
        })
    rows.sort(key=lambda row: row['_order'])
    rows = rows[-20:]
    for row in rows:
        del row['_order']
    return rows


# --- Routes: Dashboard -------------------------------------------------------

@app.route('/')
def dashboard():
    reports = _get_reports_list()
    env = _load_env()
    has_token = _is_set(env.get('LINKEDIN_ACCESS_TOKEN'))
    has_account = _is_set(env.get('LINKEDIN_ACCOUNT_ID'))

    # Get latest report KPIs
    latest_meta, latest_data = _get_latest_report_data()
    kpis = None
    prev_kpis = None
    top_campaigns = []
    bottom_campaigns = []
    if latest_data:
        campaigns = latest_data.get('campaigns', [])
        kpis = _aggregate_campaigns(campaigns)
        sorted_by_ctr = sorted(
            [c for c in campaigns if (c.get('impressions', 0) or 0) > 100],
            key=lambda c: c.get('ctr', 0) or 0, reverse=True
        )
        top_campaigns = sorted_by_ctr[:3]
        # The lowest ones, never repeating a campaign already shown as a top performer.
        bottom_campaigns = sorted_by_ctr[3:][-3:][::-1]

    # Period-over-period: compare with second-latest report
    if len(reports) >= 2:
        second_name = reports[1]['name']
        second_data = _get_report_data(second_name)
        if second_data and second_data.get('campaigns'):
            prev_kpis = _aggregate_campaigns(second_data['campaigns'])

    # Trend sparkline data
    trends = _get_trend_data_from_reports()

    # Detect first-run (no credentials configured)
    needs_onboarding = not has_token and not has_account and len(reports) == 0

    return render_template('dashboard.html',
                           reports=reports, has_token=has_token, has_account=has_account,
                           total_reports=len(reports), jobs=_jobs,
                           kpis=kpis, prev_kpis=prev_kpis, latest_meta=latest_meta,
                           top_campaigns=top_campaigns, bottom_campaigns=bottom_campaigns,
                           trends=trends, needs_onboarding=needs_onboarding)


# --- Routes: Report Generation -----------------------------------------------

def _period_from_form(date_range, start_text='', end_text='', today=None):
    """Turn the date range picked on the form into (start, end) dates.

    start is None for "all time", which means "since each campaign began".
    Raises ValueError with a plain message for a bad custom range.
    """
    today = today or date.today()

    def parse(text):
        try:
            return datetime.strptime(str(text or '').strip(), '%Y-%m-%d').date()
        except ValueError:
            return None

    if date_range == 'custom':
        start, end = parse(start_text), parse(end_text)
        if not start or not end:
            raise ValueError('Pick both a start date and an end date for a custom range.')
        if start > end:
            raise ValueError('The start date is after the end date.')
        if start > today:
            raise ValueError('The start date is in the future.')
        return start, min(end, today)
    if date_range == 'last_7':
        return today - timedelta(days=6), today
    if date_range == 'last_30':
        return today - timedelta(days=29), today
    if date_range == 'last_90':
        return today - timedelta(days=89), today
    first_of_month = today.replace(day=1)
    if date_range == 'this_month':
        return first_of_month, today
    if date_range == 'last_month':
        last_day = first_of_month - timedelta(days=1)
        return last_day.replace(day=1), last_day
    if date_range == 'this_quarter':
        return date(today.year, 3 * ((today.month - 1) // 3) + 1, 1), today
    return None, today


def _safe_base_name(title, fallback=''):
    """A file-safe report name made from a title. Returns fallback when nothing usable is left."""
    name = ''.join(ch for ch in str(title or '')
                   if ch.isascii() and (ch.isalnum() or ch in ' _-')).strip()
    name = name.replace(' ', '_')[:120]
    return name if _safe_report_name(name) else fallback


def _unique_base_name(name):
    """Add _2, _3 ... when a report with this name already exists."""
    if not (OUTPUT_DIR / f'{name}.json').exists():
        return name
    number = 2
    while (OUTPUT_DIR / f'{name}_{number}.json').exists():
        number += 1
    return f'{name}_{number}'


def _new_job(message='Starting report generation...'):
    job_id = f"job_{int(time.time() * 1000)}_{secrets.token_hex(2)}"
    _jobs[job_id] = {
        'status': 'running', 'progress': 0, 'message': message,
        'output_pptx': None, 'output_html': None, 'error': None, 'warnings': [],
        'started': datetime.now().strftime('%I:%M %p'),
    }
    return job_id


def _build_deck(report_name, include_ai=None, force=False):
    """Build the PowerPoint for a saved report and return its path.

    Does nothing when the file is already there, unless force is True.
    """
    json_path = OUTPUT_DIR / f'{report_name}.json'
    pptx_path = OUTPUT_DIR / f'{report_name}.pptx'
    with _deck_lock:
        if pptx_path.is_file() and not force:
            return pptx_path
        from src.report_generator import generate_report
        generate_report(str(json_path), str(pptx_path), logo_path=_logo_path(),
                        include_ai=include_ai)
    return pptx_path


_EMAIL_RE = re.compile(r'^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$')


def _send_report_email(report_name, data, recipients_text, subject=None):
    """Email a report. Returns (ok, message) and never raises."""
    recipients = [r for r in re.split(r'[,;\s]+', str(recipients_text or '')) if r]
    if not recipients:
        return False, 'No recipients given.'
    bad = [r for r in recipients if not _EMAIL_RE.match(r)]
    if bad:
        return False, 'These do not look like email addresses: ' + ', '.join(bad[:3])
    if not (_is_set(os.environ.get('EMAIL_SENDER')) and _is_set(os.environ.get('EMAIL_PASSWORD'))):
        return False, ('Email is not set up. Add the sender address and its app password '
                       'under Settings, then try again.')
    try:
        from src.email_sender import send_report_email, format_report_email_body
        attachments = []
        pptx = OUTPUT_DIR / f"{report_name}.pptx"
        if pptx.is_file():
            attachments.append(str(pptx))
        ok = send_report_email(
            recipient_emails=recipients,
            subject=subject or f"LinkedIn Campaign Report - {report_name}",
            body_html=format_report_email_body(data),
            attachment_paths=attachments,
        )
    except Exception as exc:
        logger.warning("Email failed: %s", exc)
        return False, f'The email could not be sent: {exc}'
    if not ok:
        return False, 'The email could not be sent. Check the email settings and the server log.'
    return True, f'Report sent to {len(recipients)} recipient(s).'


# Alert metric -> (key in the totals, label, how to print a value)
ALERT_METRICS = {
    'ctr': ('overall_ctr', 'CTR', '{:.2f}%'),
    'cpc': ('overall_cpc', 'CPC', '${:.2f}'),
    'cpm': ('overall_cpm', 'CPM', '${:.2f}'),
    'spend': ('total_spend', 'Total spend', '${:,.2f}'),
    'impressions': ('total_imp', 'Impressions', '{:,.0f}'),
    'clicks': ('total_clicks', 'Clicks', '{:,.0f}'),
    'engagements': ('total_eng', 'Engagements', '{:,.0f}'),
    'eng_rate': ('eng_rate', 'Engagement rate', '{:.2f}%'),
}
ALERT_CONDITIONS = ('below', 'above', 'changes_by')


def _check_alert(alert, totals, previous_totals=None):
    """Return a sentence when the alert fires for these totals, else None."""
    spec = ALERT_METRICS.get(alert.get('metric'))
    if not spec:
        return None
    key, label, pattern = spec
    try:
        value = float(totals.get(key) or 0)
        threshold = float(alert.get('threshold') or 0)
    except (TypeError, ValueError):
        return None
    condition = alert.get('condition')
    if condition == 'below' and value < threshold:
        return f'{label} is {pattern.format(value)}, below {pattern.format(threshold)}.'
    if condition == 'above' and value > threshold:
        return f'{label} is {pattern.format(value)}, above {pattern.format(threshold)}.'
    if condition == 'changes_by' and previous_totals:
        before = float(previous_totals.get(key) or 0)
        if before:
            change = (value - before) / before * 100
            if abs(change) > threshold:
                return (f'{label} changed by {change:+.1f}% against the previous report '
                        f'(limit {threshold:g}%).')
    return None


def _evaluate_alerts(report_name, only=None):
    """Check alerts against a report. Returns the sentences of the alerts that fired."""
    data = _load_report(report_name)
    if data is None:
        return []
    totals = aggregate(data['campaigns'])
    previous_totals = None
    names = [r['name'] for r in _get_reports_list() if '.json' in r['files']]
    if report_name in names:
        for older in names[names.index(report_name) + 1:]:
            older_data = _load_report(older)
            if older_data and older_data['campaigns']:
                previous_totals = aggregate(older_data['campaigns'])
                break
    fired = []
    for alert in (only if only is not None else _alerts):
        if not alert.get('enabled', True):
            continue
        sentence = _check_alert(alert, totals, previous_totals)
        if not sentence:
            continue
        alert['last_triggered'] = datetime.now().strftime('%d %b %Y, %I:%M %p')
        alert['last_message'] = sentence
        _add_notification(f"Alert: {alert.get('name', 'Unnamed Alert')}",
                          f'{sentence} Report: {report_name}', 'warning')
        fired.append(sentence)
        if alert.get('notify_email'):
            ok, message = _send_report_email(
                report_name, _get_report_data(report_name), alert['notify_email'],
                subject=f"LinkedIn alert: {alert.get('name', 'Unnamed Alert')}")
            if not ok:
                logger.info('Alert email not sent: %s', message)
        if alert.get('notify_slack') and _is_set(os.environ.get('SLACK_WEBHOOK_URL')):
            try:
                from src.slack_notifier import send_slack_notification
                send_slack_notification(_get_report_data(report_name))
            except Exception as exc:
                logger.info('Alert Slack message not sent: %s', exc)
    return fired


def _publish_report(base_name, data, do_html=False, include_ai=None, emails='',
                    job=None, kind='full_generate'):
    """Save a new report and do everything that follows: the PowerPoint, the
    HTML page, history, email, the activity log, versions and alerts.
    Returns a list of warnings (things that did not work but did not stop it).
    """
    def step(message, progress):
        if job is not None:
            job['message'] = message
            job['progress'] = progress

    warnings = []
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUTPUT_DIR / f'{base_name}.json'
    json_path.write_text(json.dumps(data, indent=2, default=str), encoding='utf-8')
    _report_cache.pop(base_name, None)
    _insights_cache.pop(base_name, None)
    view = _get_report_data(base_name)
    if view is None or not view['campaigns']:
        json_path.unlink(missing_ok=True)
        raise ValueError('This report has no campaigns, so there is nothing to show.')

    step('Building the PowerPoint...', 55)
    pptx_path = _build_deck(base_name, include_ai=include_ai, force=True)
    if job is not None:
        job['output_pptx'] = pptx_path.name

    if do_html:
        step('Building the HTML report...', 75)
        try:
            from src.html_report import generate_html_report
            generate_html_report(view, str(OUTPUT_DIR / f'{base_name}.html'))
            if job is not None:
                job['output_html'] = f'{base_name}.html'
        except Exception as exc:
            logger.warning("HTML report failed: %s", exc)
            warnings.append(f'The HTML report could not be made: {exc}')

    try:
        from src.data_store import DataStore
        DataStore(os.environ.get('DATA_STORE_PATH') or 'data/reports.db').save_report(view)
    except Exception as exc:
        logger.warning("DataStore save failed: %s", exc)

    if str(emails or '').strip():
        step('Sending the email...', 90)
        ok, message = _send_report_email(
            base_name, view, emails,
            subject=f"LinkedIn Campaign Report - {view.get('report_date', '')}")
        if not ok:
            warnings.append(message)

    _log_activity('Report generated', base_name)
    _versions.setdefault(base_name, []).append({
        'version': len(_versions.get(base_name, [])) + 1,
        'time': datetime.now().strftime('%d %b %Y, %I:%M %p'),
        'campaigns': len(view['campaigns']),
        'type': kind,
    })
    _evaluate_alerts(base_name)
    _save_state()
    return warnings


def _run_report_job(jid, opts):
    """Fetch data from LinkedIn and build a report. Runs in a background thread."""
    job = _jobs[jid]
    try:
        job['message'] = 'Connecting to LinkedIn API...'
        job['progress'] = 10
        from src.linkedin_client import LinkedInClient
        client = LinkedInClient(access_token=opts['token'], account_id=opts['account_id'])

        job['message'] = 'Resolving campaigns...'
        job['progress'] = 20
        campaign_ids = client.get_campaign_ids(opts.get('campaigns') or 'active')
        if not campaign_ids:
            job['status'] = 'error'
            job['error'] = 'No campaigns found.'
            job['message'] = 'Error: No campaigns found.'
            return

        job['message'] = f'Fetching data for {len(campaign_ids)} campaigns...'
        job['progress'] = 30

        def progress(message):
            job['message'] = str(message).strip()[:200]

        data = client.fetch_all_campaign_data(
            campaign_ids, progress_callback=progress,
            start_date=opts.get('start'), end_date=opts.get('end'))
        if not data or not data.get('campaigns'):
            job['status'] = 'error'
            job['error'] = 'LinkedIn returned no data for these campaigns.'
            job['message'] = 'Error: ' + job['error']
            return

        granularity = opts.get('granularity') or 'monthly'
        regroup_trends(data['campaigns'], granularity)
        data['trend_granularity'] = granularity

        ts = datetime.now().strftime('%d-%m-%Y_%H-%M-%S')
        base_name = _safe_base_name(opts.get('title'), f'LinkedIn_Report_{ts}')
        warnings = _publish_report(
            base_name, data, do_html=bool(opts.get('do_html')),
            include_ai=bool(opts.get('do_ai')), emails=opts.get('emails', ''), job=job)

        job['warnings'] = warnings
        job['status'] = 'done'
        job['progress'] = 100
        job['message'] = 'Report generated successfully!'
        if warnings:
            job['message'] += ' Note: ' + ' '.join(warnings)
        job['report_name'] = base_name
    except Exception as e:
        job['status'] = 'error'
        job['error'] = str(e)
        job['message'] = f'Error: {e}'
        logger.exception("Report generation failed")


# --- Schedules ---------------------------------------------------------------

def _schedule_due(schedule, now):
    """True when this schedule should run at `now`."""
    if not schedule.get('enabled'):
        return False
    try:
        hour, minute = [int(part) for part in str(schedule.get('time') or '09:00').split(':')[:2]]
        slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    except ValueError:
        return False
    if now < slot:
        return False
    frequency = schedule.get('frequency', 'weekly')
    weekday = str(schedule.get('day') or 'monday').lower()
    if frequency in ('weekly', 'biweekly', 'monthly') and now.strftime('%A').lower() != weekday:
        return False
    if frequency == 'monthly' and now.day > 7:
        return False  # monthly means the first chosen weekday of the month
    last = schedule.get('last_run_at')
    if last:
        try:
            last_dt = datetime.fromisoformat(last)
        except ValueError:
            last_dt = None
        if last_dt:
            if last_dt >= slot:
                return False
            if frequency == 'biweekly' and slot - last_dt < timedelta(days=13):
                return False
    return True


def _run_due_schedules(now=None, runner=None):
    """Run every schedule that is due. Returns the ids of the jobs started."""
    now = now or datetime.now()
    started = []
    changed = False
    for schedule in list(_schedules):
        if not _schedule_due(schedule, now):
            continue
        changed = True
        schedule['last_run_at'] = now.isoformat(timespec='seconds')
        schedule['last_run'] = now.strftime('%d %b %Y, %I:%M %p')
        env = _load_env()
        token = env.get('LINKEDIN_ACCESS_TOKEN') or os.environ.get('LINKEDIN_ACCESS_TOKEN', '')
        account = env.get('LINKEDIN_ACCOUNT_ID') or os.environ.get('LINKEDIN_ACCOUNT_ID', '')
        if not (_is_set(token) and _is_set(account)):
            schedule['last_status'] = ('Skipped: save a LinkedIn access token and account ID '
                                       'in Settings first.')
            continue
        job_id = _new_job('Starting scheduled report...')
        name = _safe_base_name(schedule.get('name'), 'Scheduled_Report')
        opts = {
            'token': token, 'account_id': account,
            'campaigns': schedule.get('campaigns') or 'active',
            'do_html': bool(schedule.get('generate_html')),
            'do_ai': bool(schedule.get('include_ai')),
            'title': f"{name}_{now.strftime('%d-%m-%Y')}",
            'emails': schedule.get('email_recipients', ''),
            'start': None, 'end': now.date(), 'granularity': 'monthly',
        }
        (runner or _run_report_job)(job_id, opts)
        job = _jobs.get(job_id, {})
        if job.get('status') == 'done':
            schedule['last_status'] = f"Done: {job.get('report_name', '')}"
        else:
            schedule['last_status'] = f"Failed: {job.get('error') or 'unknown error'}"
        started.append(job_id)
    if changed:
        _save_state()
    return started


def _scheduler_loop():
    while True:
        try:
            _run_due_schedules()
        except Exception:
            logger.exception('Scheduler error')
        time.sleep(60)


def start_scheduler():
    """Start the background thread that runs schedules. Off in demo mode."""
    if demo_mode() or not _flag('SCHEDULER_ENABLED', True):
        return None
    thread = threading.Thread(target=_scheduler_loop, name='report-scheduler', daemon=True)
    thread.start()
    return thread


@app.route('/generate', methods=['GET', 'POST'])
def generate():
    env = _load_env()
    if request.method == 'POST':
        token = request.form.get('token') or env.get('LINKEDIN_ACCESS_TOKEN', '')
        account_id = request.form.get('account_id') or env.get('LINKEDIN_ACCOUNT_ID', '')
        campaigns = request.form.get('campaigns', 'active').strip()
        # Handle selected campaign IDs from the picker
        selected_ids = request.form.get('selected_campaign_ids', '').strip()
        custom_ids = request.form.get('custom_campaign_ids', '').strip()
        if campaigns == 'custom' and (selected_ids or custom_ids):
            campaigns = selected_ids or custom_ids

        if not _is_set(token) or not _is_set(account_id):
            flash('Access token and Account ID are required. No LinkedIn account? '
                  'Use Import Data, or open the sample report.', 'error')
            return redirect(url_for('generate'))
        try:
            start, end = _period_from_form(
                request.form.get('date_range', 'last_30').strip(),
                request.form.get('start_date', ''), request.form.get('end_date', ''))
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('generate'))

        job_id = _new_job()
        opts = {
            'token': token.strip(), 'account_id': account_id.strip(), 'campaigns': campaigns,
            'do_html': request.form.get('generate_html') == 'on',
            'do_ai': request.form.get('include_ai') == 'on',
            'title': request.form.get('report_title', '').strip(),
            'emails': request.form.get('email_recipients', '').strip(),
            'start': start, 'end': end,
            'granularity': request.form.get('granularity', 'monthly').strip(),
        }
        thread = threading.Thread(target=_run_report_job, args=(job_id, opts), daemon=True)
        thread.start()
        return redirect(url_for('job_status_page', job_id=job_id))

    return render_template('generate.html', env=env)


@app.route('/demo')
def load_demo():
    """Open the bundled sample report (made-up data). No LinkedIn account needed."""
    target = OUTPUT_DIR / f'{DEMO_REPORT_NAME}.json'
    sample = SAMPLES_DIR / 'demo_report.json'
    if not target.is_file():
        if not sample.is_file():
            flash('The sample report file is missing from the samples folder.', 'error')
            return redirect(url_for('dashboard'))
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample, target)
        _log_activity('Sample report loaded', DEMO_REPORT_NAME)
    try:
        _build_deck(DEMO_REPORT_NAME, include_ai=False)
    except Exception as exc:
        logger.warning('Sample PowerPoint not built: %s', exc)
    return redirect(url_for('view_report', report_name=DEMO_REPORT_NAME))


@app.route('/import', methods=['GET', 'POST'])
def import_data():
    """Make a report from a CSV or JSON file. No LinkedIn account needed."""
    if request.method == 'POST':
        upload = request.files.get('file')
        if upload is None or not upload.filename:
            flash('Choose a CSV or JSON file first.', 'error')
            return redirect(url_for('import_data'))
        try:
            from src.csv_import import report_from_upload
            data = report_from_upload(
                upload.filename, upload.read(),
                account_name=request.form.get('account_name', '').strip()[:80])
        except ValueError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('import_data'))

        ts = datetime.now().strftime('%d-%m-%Y_%H-%M-%S')
        stem = Path(upload.filename).stem
        base_name = _unique_base_name(_safe_base_name(
            request.form.get('report_title') or f'Imported_{stem}', f'Imported_Report_{ts}'))
        try:
            warnings = _publish_report(
                base_name, data, do_html=request.form.get('generate_html') == 'on',
                include_ai=request.form.get('include_ai') == 'on', kind='import')
        except Exception as exc:
            logger.exception('Import failed')
            flash(f'The file was read, but the report could not be built: {exc}', 'error')
            return redirect(url_for('import_data'))
        count = len(data.get('campaigns', []))
        flash(f'Report created from {upload.filename}: {count} campaign(s).', 'success')
        for warning in warnings:
            flash(warning, 'error')
        return redirect(url_for('view_report', report_name=base_name))

    return render_template('import.html')


@app.route('/samples/<path:sample_path>')
def sample_file(sample_path):
    """Serve a bundled sample file (the sample CSV and the sample creative images)."""
    if Path(sample_path).suffix.lower() not in ('.png', '.jpg', '.jpeg', '.csv', '.json'):
        return jsonify({'error': 'not found'}), 404
    return send_from_directory(str(SAMPLES_DIR), sample_path)


@app.route('/regenerate/<report_name>', methods=['POST'])
def regenerate_from_data(report_name):
    """Rebuild the PowerPoint from the saved report data (no LinkedIn call).

    POST only: a rebuild rewrites a file and can call the AI model.
    """
    data = _load_report(report_name)
    if data is None:
        flash('JSON data not found for this report.', 'error')
        return redirect(url_for('dashboard'))

    try:
        _build_deck(report_name, force=True)
        _versions.setdefault(report_name, []).append({
            'version': len(_versions.get(report_name, [])) + 1,
            'time': datetime.now().strftime('%d %b %Y, %I:%M %p'),
            'campaigns': len(data['campaigns']),
            'type': 'rebuild',
        })
        _save_state()
        flash(f'PowerPoint rebuilt: {report_name}.pptx', 'success')
    except Exception as e:
        flash(f'Regeneration failed: {e}', 'error')

    return redirect(url_for('view_report', report_name=report_name))


# --- Routes: Job Status ------------------------------------------------------

@app.route('/job/<job_id>')
def job_status_page(job_id):
    job = _jobs.get(job_id)
    if not job:
        flash('Job not found.', 'error')
        return redirect(url_for('dashboard'))
    return render_template('job_status.html', job=job, job_id=job_id)


@app.route('/api/job/<job_id>')
def job_status_api(job_id):
    job = _jobs.get(job_id)
    if not job:
        return jsonify({'error': 'not found'}), 404
    return jsonify(job)


# --- Routes: Report Viewer ---------------------------------------------------

@app.route('/report/<report_name>')
def view_report(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))

    campaigns = data.get('campaigns', [])
    report_date = data.get('report_date') or 'N/A'
    agg = _aggregate_campaigns(campaigns)

    # Campaign types for filter
    campaign_types = sorted(set(c.get('campaign_type', 'Other') for c in campaigns))

    # Monthly trends, added up across campaigns, oldest period first
    totals = {}
    for c in campaigns:
        for m in c.get('monthly_trends', []):
            label = m.get('month', 'Unknown')
            slot = totals.setdefault(label, {'impressions': 0, 'clicks': 0, 'spend': 0})
            slot['impressions'] += m.get('impressions', 0)
            slot['clicks'] += m.get('clicks', 0)
            slot['spend'] += m.get('cost', 0)
    monthly = {label: totals[label] for label in sorted(totals, key=month_sort_key)}

    # Engagement breakdown
    engagement_data = []
    for c in campaigns:
        engagement_data.append({
            'name': (c.get('display_name') or c.get('name', 'Unknown'))[:25],
            'likes': c.get('likes', 0) or 0,
            'comments': c.get('comments', 0) or 0,
            'shares': c.get('shares', 0) or 0,
        })

    # Which files can be downloaded. The PowerPoint is built on first download.
    files = {'.pptx': True}
    for ext in ['.json', '.html', '.pdf']:
        if (OUTPUT_DIR / f"{report_name}{ext}").is_file():
            files[ext] = True

    return render_template('report_view.html',
                           report_name=report_name, report_date=report_date,
                           campaigns=campaigns, agg=agg,
                           campaign_types=campaign_types,
                           monthly=monthly, engagement_data=engagement_data,
                           files=files, report=data)


# --- Routes: Demographics ----------------------------------------------------

@app.route('/demographics/<report_name>')
def demographics(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))

    campaigns = data.get('campaigns', [])
    campaign_names = [c.get('display_name', c.get('name', 'Unknown')) for c in campaigns]

    # Add each audience breakdown up across all campaigns
    pivot_types = list(DEMOGRAPHIC_PIVOTS)
    aggregated = {}
    for pivot_key, label in pivot_types:
        rows = merge_demographics(campaigns, pivot_key)
        if rows:
            aggregated[label] = rows[:20]  # Top 20

    # Per-campaign selector
    selected_campaign = request.args.get('campaign', '')

    return render_template('demographics.html',
                           report_name=report_name,
                           campaigns=campaigns,
                           campaign_names=campaign_names,
                           aggregated=aggregated,
                           pivot_types=pivot_types,
                           selected_campaign=selected_campaign)


# --- Routes: AI Insights -----------------------------------------------------

@app.route('/insights/<report_name>')
def insights(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))

    campaigns = data.get('campaigns', [])
    ai = _ai_status()
    # The page opens with what is stored, or with the findings that need no AI model.
    initial = _insights_cache.get(report_name)
    if initial is None:
        initial = _local_analysis(data)
        initial['ai'] = ai
    return render_template('insights.html',
                           report_name=report_name,
                           campaigns=campaigns,
                           agg=_aggregate_campaigns(campaigns), ai=ai, initial=initial)


def _ai_status():
    """Which AI model is set up, in the shape the pages expect. Never raises."""
    try:
        from src.ollama_insights import ai_status
        return ai_status()
    except Exception as exc:
        return {'enabled': False, 'provider': None, 'notes': [],
                'message': f'AI insights are off: {exc}'}


def _local_analysis(data):
    """The parts of the insights page that need no AI model.

    Findings from fixed rules, the budget suggestions, the audience
    recommendations and the A/B checks. Everything is worked out on this
    computer from the report file. No AI provider is called.
    """
    campaigns = data.get('campaigns', [])
    result = {'insights': [], 'insights_source': 'none', 'executive_summary': ''}
    try:
        from src.ollama_insights import rule_based_insights, rule_based_summary
        result['insights'] = rule_based_insights(campaigns)
        result['insights_source'] = 'rules'
        result['executive_summary'] = rule_based_summary(campaigns)
    except Exception as e:
        logger.warning("Rule-based insights failed: %s", e)

    try:
        from src.budget_optimizer import optimize_budget
        result['budget'] = optimize_budget(campaigns)
    except Exception as e:
        logger.warning("Budget optimizer failed: %s", e)
        result['budget'] = []

    try:
        from src.audience_recommender import generate_all_recommendations
        result['audience'] = generate_all_recommendations(data)
    except Exception as e:
        logger.warning("Audience recommender failed: %s", e)
        result['audience'] = {}

    try:
        from src.ab_test_analyzer import analyze_campaign_creatives
        ab_results = {}
        for c in campaigns:
            ab = analyze_campaign_creatives(c)
            if ab and not ab.get('error'):
                ab_results[c.get('id', '')] = ab
        result['ab_tests'] = ab_results
    except Exception as e:
        logger.warning("A/B analysis failed: %s", e)
        result['ab_tests'] = {}

    result['campaign_names'] = {str(c.get('id', '')): c.get('display_name') or c.get('name', '')
                                for c in campaigns}
    return result


def _insight_wait(report_name, now=None):
    """Seconds to wait before an AI model may be asked again. 0 means go ahead.

    One run per report per minute, and INSIGHT_MAX_PER_MINUTE runs per minute
    across all reports. A run that is let through is counted.
    """
    now = time.time() if now is None else now
    with _insight_lock:
        last = _insight_runs.get(report_name)
        if last is not None and now - last < INSIGHT_GAP_SECONDS:
            return int(INSIGHT_GAP_SECONDS - (now - last)) + 1
        recent = [t for t in _insight_recent if now - t < 60]
        _insight_recent[:] = recent
        if len(recent) >= INSIGHT_MAX_PER_MINUTE:
            return int(60 - (now - recent[0])) + 1
        _insight_recent.append(now)
        _insight_runs[report_name] = now
        return 0


@app.route('/api/insights/<report_name>', methods=['GET', 'POST'])
def api_generate_insights(report_name):
    """Insights for a report.

    GET returns what is already stored and nothing else. It takes no prompt
    and no force flag, and it never calls an AI model, so a link or an image
    tag on another site cannot start a paid AI call.

    POST works the insights out again. The JSON body may carry "prompt"
    (extra instructions, cut at 1,000 characters) and "force" (ignore what is
    stored). POST passes the cross-site and CSRF checks like every other
    write, and AI runs are rate limited.
    """
    if request.method == 'GET':
        stored = _insights_cache.get(report_name)
        if stored is not None:
            return jsonify(dict(stored, stored=True))
        if _load_report(report_name) is None:
            return jsonify({'error': 'not found'}), 404
        return jsonify({'ok': True, 'stored': False, 'insights': [],
                        'message': 'No insights are stored for this report yet. Open its '
                                   'Insights page, or send a POST to this address.'})

    body = _body()
    force = body.get('force') in (True, 1, '1', 'true')
    extra = str(body.get('prompt') or '').strip()[:1000]
    if not force and not extra and report_name in _insights_cache:
        return jsonify(dict(_insights_cache[report_name], stored=True))

    data = _get_report_data(report_name)
    if not data:
        return jsonify({'error': 'not found'}), 404

    campaigns = data.get('campaigns', [])
    status = _ai_status()
    if status.get('enabled'):
        wait = _insight_wait(report_name)
        if wait:
            message = (f'The AI model was asked a moment ago. Try again in {wait} seconds.')
            response = jsonify({'ok': False, 'error': 'rate_limited', 'message': message,
                                'retry_after': wait})
            response.status_code = 429
            response.headers['Retry-After'] = str(wait)
            return response

    result = _local_analysis(data)
    result['ai'] = status
    if status.get('enabled'):
        try:
            from src.ollama_insights import generate_insights, generate_executive_summary
            found = generate_insights(campaigns, extra_instructions=extra)
            if found:
                result['insights'] = found
                result['insights_source'] = 'ai'
            result['executive_summary'] = generate_executive_summary(campaigns)
        except Exception as e:
            logger.warning("AI insights failed: %s", e)
            result['ai'] = {'enabled': False, 'provider': None, 'notes': [],
                            'message': f'The AI model could not be reached: {e}'}

    result['cached_at'] = datetime.now().strftime('%d %b %Y, %I:%M %p')
    result['stored'] = not extra
    if not extra:
        _insights_cache[report_name] = result
    _add_notification('Insights ready', f'Insights worked out for {report_name}', 'success')

    return jsonify(result)


# --- Routes: Budget Analysis -------------------------------------------------

@app.route('/budget/<report_name>')
def budget_analysis(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))

    campaigns = data.get('campaigns', [])
    agg = _aggregate_campaigns(campaigns)

    # Run budget optimizer
    budget_suggestions = []
    try:
        from src.budget_optimizer import optimize_budget
        budget_suggestions = optimize_budget(campaigns)
    except Exception as e:
        logger.warning("Budget optimizer failed: %s", e)

    return render_template('budget.html',
                           report_name=report_name,
                           campaigns=campaigns,
                           agg=agg,
                           budget_suggestions=budget_suggestions)


# --- Routes: Historical Trends -----------------------------------------------

@app.route('/trends')
def trends_page():
    trends = _get_trend_data_from_reports()

    # Also try DataStore
    ds_trends = {}
    try:
        from src.data_store import DataStore
        ds = DataStore(os.environ.get('DATA_STORE_PATH') or 'data/reports.db')
        for metric in ['total_impressions', 'total_clicks', 'total_spend', 'overall_ctr']:
            ds_trends[metric] = ds.get_trend(metric, limit=30)
    except Exception:
        pass

    return render_template('trends.html', trends=trends, ds_trends=ds_trends)


# --- Routes: File Downloads --------------------------------------------------

@app.route('/download/<filename>')
def download_file(filename):
    path = OUTPUT_DIR / filename
    if path.suffix.lower() not in REPORT_EXTENSIONS:
        flash('File not found.', 'error')
        return redirect(url_for('dashboard'))
    # The PowerPoint is built the first time it is asked for.
    if (path.suffix.lower() == '.pptx' and not path.is_file()
            and (OUTPUT_DIR / f'{path.stem}.json').is_file()):
        try:
            # A download is a GET, so it must not call an AI model.
            _build_deck(path.stem, include_ai=False)
        except Exception as exc:
            logger.exception('PowerPoint build failed')
            flash(f'The PowerPoint could not be built: {exc}', 'error')
            return redirect(url_for('view_report', report_name=path.stem))
    if not path.is_file():
        flash('File not found.', 'error')
        return redirect(url_for('dashboard'))
    return send_file(path, as_attachment=True)


@app.route('/view-html/<filename>')
def view_html_report(filename):
    safe_path = OUTPUT_DIR / filename
    if not safe_path.is_file() or not filename.endswith('.html'):
        flash('File not found.', 'error')
        return redirect(url_for('dashboard'))
    return send_from_directory(str(OUTPUT_DIR), filename)


def _csv_response(header, rows, filename):
    """A CSV download built in memory with proper quoting."""
    def cell(value):
        # Text that starts like a formula would run in a spreadsheet, so it gets a quote mark.
        if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
            return "'" + value
        return '' if value is None else value

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator='\n')
    writer.writerow(header)
    for row in rows:
        writer.writerow([cell(v) for v in row])
    return Response(
        buf.getvalue(), mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'})


def _ratio_text(campaign, field):
    """A ratio with two decimals, or empty text when it could not be worked out."""
    if not campaign.get(field + '_available', True):
        return ''
    return f"{campaign.get(field) or 0:.2f}"


@app.route('/api/export-csv/<report_name>')
def export_csv(report_name):
    data = _get_report_data(report_name)
    if not data:
        return jsonify({'error': 'not found'}), 404

    rows = []
    for c in data.get('campaigns', []):
        rows.append([
            c.get('display_name') or c.get('name', 'Unknown'),
            c.get('campaign_type', ''), c.get('status', ''),
            c.get('impressions', 0), c.get('clicks', 0),
            _ratio_text(c, 'ctr'), _ratio_text(c, 'cpc'),
            f"{c.get('cost_usd') or 0:.2f}", c.get('engagements', 0),
            c.get('likes', 0), c.get('comments', 0), c.get('shares', 0),
        ])
    return _csv_response(
        ['Campaign', 'Type', 'Status', 'Impressions', 'Clicks', 'CTR', 'CPC', 'Spend',
         'Engagements', 'Likes', 'Comments', 'Shares'],
        rows, f"{report_name}.csv")


# --- Routes: Settings --------------------------------------------------------

@app.route('/settings', methods=['GET', 'POST'])
def settings():
    if request.method == 'POST':
        env = _load_env()
        for key in SETTINGS_KEYS:
            if key in request.form:
                env[key] = _clean_setting(request.form[key])
        ai = request.form.get('AI_PROVIDER', 'ollama')
        if ai == 'none':
            env['AI_INSIGHTS_ENABLED'] = 'false'
            env['OLLAMA_ENABLED'] = 'false'
        elif ai == 'ollama':
            env['AI_INSIGHTS_ENABLED'] = 'true'
            env['OLLAMA_ENABLED'] = 'true'
        else:
            env['AI_INSIGHTS_ENABLED'] = 'true'
            env['OLLAMA_ENABLED'] = 'false'

        _save_env(env)
        _apply_env(env)
        flash('Settings saved successfully!', 'success')
        return redirect(url_for('settings'))

    env = _load_env()

    # Which AI provider is picked. Older .env files have no AI_PROVIDER line.
    ai_provider = (env.get('AI_PROVIDER') or '').lower()
    if ai_provider == 'claude':
        ai_provider = 'anthropic'
    if env.get('AI_INSIGHTS_ENABLED') == 'false':
        ai_provider = 'none'
    elif ai_provider not in ('ollama', 'anthropic', 'openai', 'none'):
        if env.get('OLLAMA_ENABLED', 'true') != 'false':
            ai_provider = 'ollama'
        elif _is_set(env.get('ANTHROPIC_API_KEY')):
            ai_provider = 'anthropic'
        elif _is_set(env.get('OPENAI_API_KEY')):
            ai_provider = 'openai'
        else:
            ai_provider = 'ollama'

    # Is Ollama running at the address in the settings?
    ollama_ok = False
    try:
        from src.ollama_insights import check_ollama_available
        ollama_ok = check_ollama_available(timeout=2)[0]
    except Exception:
        pass

    return render_template('settings.html', env=env, ollama_ok=ollama_ok,
                           ai_provider=ai_provider)


# --- API Routes --------------------------------------------------------------

def _linkedin_args():
    """Token, account and status from the JSON body. Never from the address,
    so a token cannot end up in a server log or the browser history."""
    body = _body()
    token = str(body.get('token') or '').strip()
    account = str(body.get('account') or '').strip()
    status = str(body.get('status') or '').strip()
    return token, account, status


def _linkedin_problem(resp):
    """A plain sentence for a failed LinkedIn API answer."""
    from src.linkedin_client import api_version
    code = resp.status_code
    if code == 401:
        return 'Invalid or expired access token.'
    if code == 403:
        return ('The token works but may not open this ad account. It needs the r_ads and '
                'r_ads_reporting permissions, and your user needs access to the account.')
    if code == 404:
        return 'Ad account not found. Check the Account ID.'
    if code == 426 or 'version' in resp.text[:400].lower():
        return (f'LinkedIn did not accept API version {api_version()}. Set '
                'LINKEDIN_API_VERSION in Settings to a current version, for example 202611.')
    return f'LinkedIn API error {code}: {resp.text[:200]}'


@app.route('/api/test-linkedin', methods=['POST'])
def test_linkedin():
    """Check a LinkedIn access token against an ad account."""
    token, account, _ = _linkedin_args()
    if not _is_set(token) or not _is_set(account):
        return jsonify({'ok': False, 'message': 'Token and Account ID required'})
    if not account.isdigit():
        return jsonify({'ok': False, 'message': 'The Account ID is numbers only, for example 123456789.'})
    try:
        import requests as req
        from src.linkedin_client import LinkedInClient
        resp = req.get(
            f'https://api.linkedin.com/rest/adAccounts/{account}/adCampaigns?q=search&count=1',
            headers=LinkedInClient(token, account)._rest_headers, timeout=10)
        if resp.status_code == 200:
            return jsonify({'ok': True, 'message': f'Connected to account {account}!'})
        return jsonify({'ok': False, 'message': _linkedin_problem(resp)})
    except Exception as e:
        return jsonify({'ok': False, 'message': f'Could not reach LinkedIn: {e}'})


@app.route('/api/list-campaigns', methods=['POST'])
def api_list_campaigns():
    """Fetch campaigns from LinkedIn for the campaign picker."""
    token, account, status = _linkedin_args()  # status: 'active' or 'all'
    if not _is_set(token) or not _is_set(account):
        return jsonify({'ok': False, 'campaigns': [], 'message': 'Token and Account ID required'})
    if not account.isdigit():
        return jsonify({'ok': False, 'campaigns': [],
                        'message': 'The Account ID is numbers only, for example 123456789.'})
    try:
        import requests as req
        from src.linkedin_client import LinkedInClient
        url = f'https://api.linkedin.com/rest/adAccounts/{account}/adCampaigns?q=search&count=100'
        resp = req.get(url, headers=LinkedInClient(token, account)._rest_headers, timeout=15)
        if resp.status_code != 200:
            return jsonify({'ok': False, 'campaigns': [], 'message': _linkedin_problem(resp)})
        elements = resp.json().get('elements', [])
        campaigns = []
        for c in elements:
            s = c.get('status', 'UNKNOWN')
            if s == 'REMOVED':
                continue
            if status == 'active' and s != 'ACTIVE':
                continue
            campaigns.append({
                'id': str(c.get('id', '')),
                'name': c.get('name', f"Campaign {c.get('id', '?')}"),
                'status': s,
                'type': c.get('type', ''),
                'objective': c.get('objectiveType', c.get('objective', '')),
                'costType': c.get('costType', ''),
            })
        campaigns.sort(key=lambda x: (0 if x['status'] == 'ACTIVE' else 1, x['name']))
        return jsonify({'ok': True, 'campaigns': campaigns, 'count': len(campaigns)})
    except Exception as e:
        return jsonify({'ok': False, 'campaigns': [], 'message': f'Could not reach LinkedIn: {e}'})


@app.route('/api/test-ollama')
def test_ollama():
    """Check whether Ollama is running at the address in the settings."""
    try:
        from src.ollama_insights import check_ollama_available, _ollama_url, _ollama_model
        running, models = check_ollama_available(timeout=5)
        if running and models:
            return jsonify({'ok': True, 'message': f'Connected! Models: {", ".join(models[:5])}'})
        if running:
            return jsonify({'ok': False, 'message': 'Ollama is running but has no model yet. '
                            f'Run: ollama pull {_ollama_model()}'})
        return jsonify({'ok': False, 'message': f'Ollama is not running at {_ollama_url()}. '
                        'AI insights stay off until a model is set up. Everything else works.'})
    except Exception as e:
        return jsonify({'ok': False, 'message': f'Ollama check failed: {e}'})


@app.route('/api/reports')
def api_reports():
    return jsonify(_get_reports_list())


@app.route('/api/campaign/<report_name>/<campaign_id>')
def api_campaign_detail(report_name, campaign_id):
    data = _get_report_data(report_name)
    if not data:
        return jsonify({'error': 'not found'}), 404
    for c in data.get('campaigns', []):
        if str(c.get('id', '')) == campaign_id:
            return jsonify(c)
    return jsonify({'error': 'campaign not found'}), 404


# --- Routes: Funnel Visualization --------------------------------------------

@app.route('/funnel/<report_name>')
def funnel_page(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))
    campaigns = data.get('campaigns', [])
    agg = _aggregate_campaigns(campaigns)
    return render_template('funnel.html', report_name=report_name, campaigns=campaigns, agg=agg)


# --- Routes: Compare Reports -------------------------------------------------

@app.route('/compare')
def compare_page():
    reports = _get_reports_list()
    selected = request.args.getlist('reports')
    comparison = []
    if selected:
        for name in selected[:5]:
            data = _get_report_data(name)
            if data and data.get('campaigns'):
                agg = _aggregate_campaigns(data['campaigns'])
                comparison.append({
                    'name': name,
                    'campaigns': len(data['campaigns']),
                    **agg,
                })
    return render_template('compare.html', reports=reports, selected=selected, comparison=comparison)


# --- Routes: Schedule Manager ------------------------------------------------

@app.route('/schedules', methods=['GET', 'POST'])
def schedule_page():
    if request.method == 'POST':
        run_time = request.form.get('time', '09:00').strip()
        if not re.match(r'^([01]?\d|2[0-3]):[0-5]\d$', run_time):
            run_time = '09:00'
        frequency = request.form.get('frequency', 'weekly')
        if frequency not in ('daily', 'weekly', 'biweekly', 'monthly'):
            frequency = 'weekly'
        schedule = {
            'id': f"sched_{int(time.time() * 1000)}",
            'name': request.form.get('name', '').strip()[:80] or 'Unnamed Schedule',
            'frequency': frequency,
            'day': request.form.get('day', 'monday').lower(),
            'time': run_time,
            'campaigns': request.form.get('campaigns', 'active'),
            'email_recipients': request.form.get('email_recipients', '').strip(),
            'generate_html': request.form.get('generate_html') == 'on',
            'include_ai': request.form.get('include_ai') == 'on',
            'enabled': True,
            'last_run': None,
            'last_status': None,
            'created': datetime.now().strftime('%d %b %Y'),
        }
        _schedules.append(schedule)
        _log_activity('Schedule created', schedule['name'], notify=False)
        flash('Schedule created! It runs while this app is running.', 'success')
        return redirect(url_for('schedule_page'))

    env = _load_env()
    has_credentials = (_is_set(env.get('LINKEDIN_ACCESS_TOKEN'))
                       and _is_set(env.get('LINKEDIN_ACCOUNT_ID')))
    return render_template('schedules.html', schedules=_schedules,
                           has_credentials=has_credentials)


@app.route('/api/schedule/<schedule_id>/toggle', methods=['POST'])
def toggle_schedule(schedule_id):
    for s in _schedules:
        if s['id'] == schedule_id:
            s['enabled'] = not s['enabled']
            return jsonify({'ok': True, 'enabled': s['enabled']})
    return jsonify({'error': 'not found'}), 404


@app.route('/api/schedule/<schedule_id>/delete', methods=['POST'])
def delete_schedule(schedule_id):
    _schedules[:] = [s for s in _schedules if s['id'] != schedule_id]
    return jsonify({'ok': True})


# --- Routes: Alerts Configuration --------------------------------------------

@app.route('/alerts', methods=['GET', 'POST'])
def alerts_page():
    if request.method == 'POST':
        try:
            threshold = float(request.form.get('threshold', 0) or 0)
        except ValueError:
            flash('The threshold must be a number.', 'error')
            return redirect(url_for('alerts_page'))
        metric = request.form.get('metric', 'ctr')
        condition = request.form.get('condition', 'below')
        alert = {
            'id': f"alert_{int(time.time() * 1000)}",
            'name': request.form.get('name', '').strip()[:80] or 'Unnamed Alert',
            'metric': metric if metric in ALERT_METRICS else 'ctr',
            'condition': condition if condition in ALERT_CONDITIONS else 'below',
            'threshold': threshold,
            'notify_email': request.form.get('notify_email', '').strip(),
            'notify_slack': request.form.get('notify_slack') == 'on',
            'enabled': True,
            'created': datetime.now().strftime('%d %b %Y'),
            'last_triggered': None,
            'last_message': None,
        }
        _alerts.append(alert)
        # Check it against the newest report straight away, so the result is visible.
        latest_meta, _ = _get_latest_report_data()
        fired = _evaluate_alerts(latest_meta['name'], only=[alert]) if latest_meta else []
        if fired:
            flash(f'Alert created. It matches the latest report right now: {fired[0]}', 'success')
        else:
            flash('Alert created. It is checked every time a new report is made.', 'success')
        return redirect(url_for('alerts_page'))

    return render_template('alerts.html', alerts=_alerts)


@app.route('/api/alert/<alert_id>/toggle', methods=['POST'])
def toggle_alert(alert_id):
    for a in _alerts:
        if a['id'] == alert_id:
            a['enabled'] = not a['enabled']
            return jsonify({'ok': True, 'enabled': a['enabled']})
    return jsonify({'error': 'not found'}), 404


@app.route('/api/alert/<alert_id>/delete', methods=['POST'])
def delete_alert(alert_id):
    _alerts[:] = [a for a in _alerts if a['id'] != alert_id]
    return jsonify({'ok': True})


# --- Routes: Report Management -----------------------------------------------

@app.route('/api/delete-report/<report_name>', methods=['POST'])
def delete_report(report_name):
    deleted = []
    for ext in REPORT_EXTENSIONS:
        path = OUTPUT_DIR / f"{report_name}{ext}"
        if path.is_file():
            path.unlink()
            deleted.append(ext)
    if deleted:
        _report_cache.pop(report_name, None)
        _insights_cache.pop(report_name, None)
        _favorites.discard(report_name)
        _log_activity('Report deleted', report_name, notify=False)
        return jsonify({'ok': True, 'deleted': deleted})
    return jsonify({'ok': False, 'message': 'No files found'}), 404


@app.route('/api/export-pdf/<report_name>')
def export_pdf(report_name):
    """Convert the report's PowerPoint to PDF and download it (needs LibreOffice)."""
    if _load_report(report_name) is None:
        return jsonify({'error': 'not found'}), 404
    pdf_path = OUTPUT_DIR / f"{report_name}.pdf"
    result = ''
    try:
        pptx_path = _build_deck(report_name, include_ai=False)  # a GET never calls an AI model
        from src.pdf_exporter import export_pdf as gen_pdf
        result = gen_pdf(str(pptx_path), str(pdf_path))
    except Exception as e:
        logger.warning('PDF export failed: %s', e)
    if not result or not pdf_path.is_file():
        message = ('The PDF could not be made. PDF export needs LibreOffice installed on this '
                   'computer. Without it, open the PowerPoint file and use Save as PDF.')
        return jsonify({'ok': False, 'error': message, 'message': message}), 501
    return send_file(pdf_path, as_attachment=True, download_name=f"{report_name}.pdf")


@app.route('/api/email-report/<report_name>', methods=['POST'])
def email_report(report_name):
    """Send report via email from the report viewer."""
    recipients = str(_body().get('recipients', '') or '').strip()
    if not recipients:
        return jsonify({'ok': False, 'message': 'No recipients provided'})

    data = _get_report_data(report_name)
    if not data:
        return jsonify({'ok': False, 'message': 'Report not found'})

    ok, message = _send_report_email(report_name, data, recipients)
    if ok:
        _log_activity('Report emailed', report_name, notify=False)
    return jsonify({'ok': ok, 'message': message})


@app.route('/api/refresh-token', methods=['POST'])
def refresh_token():
    """Attempt to refresh the LinkedIn access token."""
    env = _load_env()
    client_id = env.get('LINKEDIN_CLIENT_ID')
    client_secret = env.get('LINKEDIN_CLIENT_SECRET')
    refresh_tok = env.get('LINKEDIN_REFRESH_TOKEN')

    if not all(_is_set(v) for v in (client_id, client_secret, refresh_tok)):
        return jsonify({'ok': False, 'message': 'Client ID, Client Secret, and Refresh Token are required. '
                        'Add them in Settings first.'})

    try:
        from src.token_refresh import refresh_access_token
        result = refresh_access_token(client_id, client_secret, refresh_tok)
    except Exception as e:
        return jsonify({'ok': False, 'message': f'Token refresh failed: {e}'})

    # refresh_access_token returns a dict: success, access_token, refresh_token, expires_in, error
    if isinstance(result, dict) and result.get('success') and result.get('access_token'):
        env['LINKEDIN_ACCESS_TOKEN'] = result['access_token']
        if result.get('refresh_token'):
            env['LINKEDIN_REFRESH_TOKEN'] = result['refresh_token']
        _save_env(env)
        _apply_env(env)
        days = int(result.get('expires_in') or 0) // 86400
        message = 'Token refreshed successfully!'
        if days:
            message += f' The new token lasts about {days} days.'
        return jsonify({'ok': True, 'message': message})
    error = result.get('error') if isinstance(result, dict) else ''
    return jsonify({'ok': False, 'message': error or 'LinkedIn did not return a new token.'})


@app.route('/api/health-scores/<report_name>')
def api_health_scores(report_name):
    """Calculate health scores for all campaigns in a report."""
    data = _get_report_data(report_name)
    if not data:
        return jsonify({'error': 'not found'}), 404

    campaigns = data.get('campaigns', [])
    scores = []
    for c in campaigns:
        ctr = c.get('ctr', 0) or 0
        cpc = c.get('cpc', 0) or 0
        imp = c.get('impressions', 0) or 0
        eng = c.get('engagements', 0) or 0
        eng_rate = (eng / imp * 100) if imp else 0

        ctr_score = min(ctr / 0.56 * 50, 100)
        cpc_score = min(5.58 / cpc * 50, 100) if cpc > 0 else 50
        eng_score = min(eng_rate / 0.5 * 50, 100)
        total = round(ctr_score * 0.4 + cpc_score * 0.35 + eng_score * 0.25)

        label = 'Excellent' if total >= 75 else 'Good' if total >= 50 else 'Fair' if total >= 25 else 'Poor'
        scores.append({
            'id': c.get('id'),
            'name': c.get('display_name', c.get('name', 'Unknown')),
            'score': total,
            'label': label,
            'breakdown': {
                'ctr': round(ctr_score),
                'cpc': round(cpc_score),
                'engagement': round(eng_score),
            }
        })

    return jsonify(scores)


@app.route('/api/compare-data')
def api_compare_data():
    """Return comparison data for selected reports."""
    names = request.args.getlist('reports')
    result = []
    for name in names[:5]:
        data = _get_report_data(name)
        if data and data.get('campaigns'):
            agg = _aggregate_campaigns(data['campaigns'])
            result.append({'name': name, 'campaigns': len(data['campaigns']), **agg})
    return jsonify(result)


# --- Routes: Campaign Detail -------------------------------------------------

@app.route('/campaign/<report_name>/<campaign_id>')
def campaign_detail(report_name, campaign_id):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))
    campaign = None
    for c in data.get('campaigns', []):
        if str(c.get('id', '')) == campaign_id:
            campaign = c
            break
    if not campaign:
        flash('Campaign not found.', 'error')
        return redirect(url_for('view_report', report_name=report_name))
    return render_template('campaign_detail.html',
                           report_name=report_name, campaign=campaign)


# --- Routes: Budget What-If Simulator ----------------------------------------

@app.route('/whatif/<report_name>')
def whatif_page(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))
    campaigns = data.get('campaigns', [])
    agg = _aggregate_campaigns(campaigns)
    return render_template('whatif.html', report_name=report_name,
                           campaigns=campaigns, agg=agg)


# --- Routes: Glossary / Help -------------------------------------------------

@app.route('/glossary')
def glossary_page():
    return render_template('glossary.html')


# --- Routes: Activity Log ----------------------------------------------------

def _log_activity(action, detail='', notify=True):
    _activity_log.insert(0, {
        'time': datetime.now().strftime('%d %b %Y, %I:%M %p'),
        'action': action,
        'detail': detail,
    })
    if len(_activity_log) > 200:
        _activity_log.pop()
    if notify:
        _add_notification(action, detail)

@app.route('/activity')
def activity_page():
    return render_template('activity.html', log=_activity_log)


# --- Routes: Report Templates ------------------------------------------------

_templates = [
    {'id': 'weekly_active', 'name': 'Weekly Active Campaigns',
     'campaigns': 'active', 'html': True, 'ai': True,
     'description': 'Standard weekly report for all active campaigns'},
    {'id': 'monthly_all', 'name': 'Monthly Full Report',
     'campaigns': 'all', 'html': True, 'ai': True,
     'description': 'Comprehensive monthly report for all campaigns'},
    {'id': 'quick_active', 'name': 'Quick Active Summary',
     'campaigns': 'active', 'html': False, 'ai': False,
     'description': 'Fast PPTX-only report without HTML or AI'},
]

@app.route('/templates')
def templates_page():
    env = _load_env()
    return render_template('report_templates.html', templates=_templates, env=env)


# --- API: Favorites / Starring -----------------------------------------------

@app.route('/api/favorite/<report_name>', methods=['POST'])
def toggle_favorite(report_name):
    if report_name in _favorites:
        _favorites.discard(report_name)
        return jsonify({'ok': True, 'favorited': False})
    _favorites.add(report_name)
    return jsonify({'ok': True, 'favorited': True})


@app.route('/api/favorites')
def get_favorites():
    return jsonify(list(_favorites))


# --- API: Report Notes / Annotations -----------------------------------------

@app.route('/api/notes/<report_name>', methods=['GET', 'POST'])
def report_notes(report_name):
    if request.method == 'POST':
        note = str(_body().get('note', '') or '').strip()[:2000]
        if not note:
            return jsonify({'ok': False, 'message': 'Note text required'}), 400
        if report_name not in _notes:
            _notes[report_name] = []
        _notes[report_name].insert(0, {
            'text': note,
            'time': datetime.now().strftime('%d %b %Y, %I:%M %p'),
        })
        _log_activity('Note added', f'{report_name}: {note[:50]}')
        return jsonify({'ok': True})
    return jsonify(_notes.get(report_name, []))


# --- API: Data Quality Check -------------------------------------------------

@app.route('/api/data-quality/<report_name>')
def data_quality(report_name):
    data = _get_report_data(report_name)
    if not data:
        return jsonify({'error': 'not found'}), 404

    campaigns = data.get('campaigns', [])
    issues = []
    score = 100

    # Check for campaigns with zero impressions
    zero_imp = [c for c in campaigns if not c.get('impressions')]
    if zero_imp:
        issues.append({'severity': 'warning', 'message': f'{len(zero_imp)} campaign(s) with zero impressions'})
        score -= len(zero_imp) * 5

    # Check for missing names
    no_name = [c for c in campaigns if not c.get('display_name') and not c.get('name')]
    if no_name:
        issues.append({'severity': 'warning', 'message': f'{len(no_name)} campaign(s) missing display names'})
        score -= len(no_name) * 3

    # Check for missing demographics
    no_demo = [c for c in campaigns if not c.get('demographics')]
    if no_demo:
        issues.append({'severity': 'info', 'message': f'{len(no_demo)} campaign(s) without demographic data'})
        score -= len(no_demo) * 2

    # Check for unusually high CPC
    high_cpc = [c for c in campaigns if (c.get('cpc', 0) or 0) > 20]
    if high_cpc:
        issues.append({'severity': 'danger', 'message': f'{len(high_cpc)} campaign(s) with CPC > $20'})
        score -= len(high_cpc) * 5

    # Check for unusually low CTR
    low_ctr = [c for c in campaigns if (c.get('impressions', 0) or 0) > 1000 and (c.get('ctr', 0) or 0) < 0.1]
    if low_ctr:
        issues.append({'severity': 'warning', 'message': f'{len(low_ctr)} campaign(s) with CTR below 0.1%'})
        score -= len(low_ctr) * 5

    # Check for missing creatives
    no_creatives = [c for c in campaigns if not c.get('creatives')]
    if no_creatives and len(no_creatives) < len(campaigns):
        issues.append({'severity': 'info', 'message': f'{len(no_creatives)} campaign(s) without creative data'})
        score -= 2

    # Missing report date
    if not data.get('report_date'):
        issues.append({'severity': 'info', 'message': 'Report date not set'})
        score -= 3

    if not issues:
        issues.append({'severity': 'success', 'message': 'All data quality checks passed'})

    score = max(0, min(100, score))
    return jsonify({'score': score, 'issues': issues, 'total_campaigns': len(campaigns)})


# --- API: Dashboard Summary Stats --------------------------------------------

@app.route('/api/dashboard-summary')
def dashboard_summary():
    """Quick summary for auto-refresh."""
    reports = _get_reports_list()
    _, latest_data = _get_latest_report_data()
    kpis = _aggregate_campaigns(latest_data.get('campaigns', [])) if latest_data else None
    running_jobs = sum(1 for j in _jobs.values() if j.get('status') == 'running')
    return jsonify({
        'total_reports': len(reports),
        'running_jobs': running_jobs,
        'kpis': kpis,
        'favorites': list(_favorites),
    })


# --- API: Export Table as CSV ------------------------------------------------

@app.route('/api/export-demographics-csv/<report_name>/<pivot>')
def export_demographics_csv(report_name, pivot):
    data = _get_report_data(report_name)
    if not data or pivot not in dict(DEMOGRAPHIC_PIVOTS):
        return jsonify({'error': 'not found'}), 404

    rows = [[row['name'], row['impressions'], row['clicks'], f"{row['ctr']:.2f}"]
            for row in merge_demographics(data.get('campaigns', []), pivot)]
    return _csv_response(['Name', 'Impressions', 'Clicks', 'CTR'], rows,
                         f'{report_name}_{pivot}.csv')


# --- API: Export / Import Settings -------------------------------------------

@app.route('/api/export-settings')
def export_settings():
    env = _load_env()
    # Secrets never leave the app
    safe = {}
    for k, v in env.items():
        safe[k] = '***REDACTED***' if k in SECRET_SETTINGS and v else v
    return Response(
        json.dumps(safe, indent=2),
        mimetype='application/json',
        headers={'Content-Disposition': 'attachment; filename=settings_export.json'}
    )


@app.route('/api/import-settings', methods=['POST'])
def import_settings():
    data = _body()
    if not data:
        return jsonify({'ok': False, 'message': 'Send a JSON object of settings.'}), 400
    env = _load_env()
    imported = 0
    skipped = []
    for k, v in data.items():
        if k not in SETTINGS_KEYS:
            skipped.append(str(k))
            continue
        if v in (None, '') or v == '***REDACTED***':
            continue
        env[k] = _clean_setting(v)
        imported += 1
    _save_env(env)
    _apply_env(env)
    message = f'Imported {imported} settings'
    if skipped:
        message += f' ({len(skipped)} unknown skipped)'
    return jsonify({'ok': True, 'message': message, 'skipped': skipped[:20]})


# --- API: Bulk Report Operations ---------------------------------------------

@app.route('/api/bulk-delete', methods=['POST'])
def bulk_delete_reports():
    names = _body().get('names', [])
    if not isinstance(names, list):
        return jsonify({'ok': False, 'message': 'names must be a list'}), 400
    deleted = 0
    reports = 0
    for raw in names:
        name = _safe_report_name(raw)
        if not name:
            continue
        found = False
        for ext in REPORT_EXTENSIONS:
            path = OUTPUT_DIR / f"{name}{ext}"
            if path.is_file():
                path.unlink()
                deleted += 1
                found = True
        if found:
            reports += 1
            _report_cache.pop(name, None)
            _insights_cache.pop(name, None)
            _favorites.discard(name)
    _log_activity('Bulk delete', f'{reports} reports deleted')
    return jsonify({'ok': True, 'deleted_files': deleted, 'reports': reports})


@app.route('/api/bulk-export', methods=['POST'])
def bulk_export_csv():
    """Export multiple reports to a single CSV."""
    names = _body().get('names', [])
    if not isinstance(names, list):
        return jsonify({'ok': False, 'message': 'names must be a list'}), 400
    rows = []
    for name in names:
        data = _get_report_data(name)
        if not data:
            continue
        for c in data.get('campaigns', []):
            rows.append([
                name, c.get('display_name') or c.get('name', 'Unknown'),
                c.get('campaign_type', ''), c.get('status', ''),
                c.get('impressions', 0), c.get('clicks', 0),
                _ratio_text(c, 'ctr'), _ratio_text(c, 'cpc'),
                f"{c.get('cost_usd') or 0:.2f}", c.get('engagements', 0),
            ])
    return _csv_response(
        ['Report', 'Campaign', 'Type', 'Status', 'Impressions', 'Clicks', 'CTR', 'CPC',
         'Spend', 'Engagements'], rows, 'bulk_export.csv')


# --- API: Trends with Date Range ---------------------------------------------

@app.route('/api/trends')
def api_trends():
    """Return trend data, optionally filtered by date range (start and end as YYYY-MM-DD)."""
    trends = _get_trend_data_from_reports()
    start = request.args.get('start', '').strip()
    end = request.args.get('end', '').strip()
    for text in (start, end):
        if text:
            try:
                datetime.strptime(text, '%Y-%m-%d')
            except ValueError:
                return jsonify({'error': 'Dates must look like 2026-11-30.'}), 400
    # Each row carries the report date as an ISO date, so text comparison is date order.
    return jsonify([t for t in trends
                    if (not start or t['date'] >= start) and (not end or t['date'] <= end)])


@app.route('/api/trends-csv')
def api_trends_csv():
    """Export trend data as CSV."""
    rows = [[t['name'], t['date'], t['campaigns'], t['impressions'], t['clicks'], t['ctr'], t['spend']]
            for t in _get_trend_data_from_reports()]
    return _csv_response(['Report', 'Report date', 'Campaigns', 'Impressions', 'Clicks', 'CTR', 'Spend'],
                         rows, 'trends_export.csv')


# --- API: Notification Center ------------------------------------------------

@app.route('/api/notifications')
def api_notifications():
    return jsonify(_notifications[:30])


@app.route('/api/notifications/read', methods=['POST'])
def mark_notifications_read():
    for n in _notifications:
        n['read'] = True
    return jsonify({'ok': True})


@app.route('/api/notifications/clear', methods=['POST'])
def clear_notifications():
    _notifications.clear()
    return jsonify({'ok': True})


# --- API: Global Search ------------------------------------------------------

@app.route('/api/search')
def api_search():
    """Search reports and campaigns."""
    q = request.args.get('q', '').lower().strip()
    if not q or len(q) < 2:
        return jsonify([])

    results = []
    # Search reports
    for r in _get_reports_list()[:20]:
        if q in r['name'].lower():
            results.append({
                'type': 'report',
                'title': r['name'],
                'subtitle': r.get('date', ''),
                'url': url_for('view_report', report_name=r['name']),
            })

    # Search campaigns within latest report
    latest_meta, latest = _get_latest_report_data()
    if latest:
        for c in latest.get('campaigns', []):
            name = c.get('display_name') or c.get('name', '')
            if q in name.lower():
                results.append({
                    'type': 'campaign',
                    'title': name,
                    'subtitle': f"CTR: {(c.get('ctr') or 0):.2f}% | Spend: ${(c.get('cost_usd') or 0):,.0f}",
                    'url': url_for('campaign_detail', report_name=latest_meta['name'],
                                   campaign_id=c.get('id', '')),
                })

    # Search pages
    pages = [
        ('Dashboard', url_for('dashboard'), 'home overview'),
        ('Generate Report', url_for('generate'), 'create new report'),
        ('Import Data', url_for('import_data'), 'import csv json upload file'),
        ('Trends', url_for('trends_page'), 'historical trends charts'),
        ('Compare', url_for('compare_page'), 'compare reports side by side'),
        ('Schedules', url_for('schedule_page'), 'schedule automated reports'),
        ('Alerts', url_for('alerts_page'), 'alert notifications'),
        ('Settings', url_for('settings'), 'configuration api credentials'),
        ('Glossary', url_for('glossary_page'), 'help definitions metrics'),
        ('Activity Log', url_for('activity_page'), 'activity history'),
        ('Templates', url_for('templates_page'), 'report templates presets'),
    ]
    for title, url, keywords in pages:
        if q in title.lower() or q in keywords:
            results.append({'type': 'page', 'title': title, 'subtitle': 'Page', 'url': url})

    return jsonify(results[:15])


# --- API: Download Report as ZIP ---------------------------------------------

@app.route('/api/download-zip/<report_name>')
def download_zip(report_name):
    """Bundle all report files into a ZIP for download."""
    import zipfile
    import io
    buf = io.BytesIO()
    found = False
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for ext in ['.pptx', '.json', '.html', '.pdf', '.csv']:
            path = OUTPUT_DIR / f"{report_name}{ext}"
            if path.is_file():
                zf.write(str(path), f"{report_name}{ext}")
                found = True
    if not found:
        return jsonify({'error': 'No files found'}), 404
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"{report_name}.zip", mimetype='application/zip')


# --- API: Reset Settings to Defaults -----------------------------------------

@app.route('/api/reset-settings', methods=['POST'])
def reset_settings():
    defaults = {
        'LINKEDIN_ACCESS_TOKEN': '', 'LINKEDIN_ACCOUNT_ID': '',
        'LINKEDIN_CLIENT_ID': '', 'LINKEDIN_CLIENT_SECRET': '', 'LINKEDIN_REFRESH_TOKEN': '',
        'AI_INSIGHTS_ENABLED': 'true', 'OLLAMA_ENABLED': 'true',
        'OLLAMA_MODEL': 'llama3.1', 'OLLAMA_BASE_URL': 'http://localhost:11434',
        'ANTHROPIC_API_KEY': '', 'OPENAI_API_KEY': '',
        'EMAIL_SMTP_HOST': 'smtp.gmail.com', 'EMAIL_SMTP_PORT': '587',
        'EMAIL_SENDER': '', 'EMAIL_PASSWORD': '', 'REPORT_RECIPIENTS': '',
        'SLACK_WEBHOOK_URL': '', 'BRAND_NAME': 'LinkedIn Report Automation',
        'COMPANY_NAME': '', 'THEME': 'linkedin', 'WEBHOOK_API_KEY': '',
    }
    _save_env(defaults)
    _apply_env(defaults)
    _log_activity('Settings reset', 'All settings reset to defaults')
    return jsonify({'ok': True, 'message': 'Settings reset to defaults'})


# --- Routes: Report Rename ---------------------------------------------------

@app.route('/api/rename-report', methods=['POST'])
def rename_report():
    body = _body()
    old_name = _safe_report_name(body.get('old_name', ''))
    new_name = _safe_base_name(str(body.get('new_name', '') or ''))
    if not old_name or not new_name:
        return jsonify({'ok': False, 'message': 'Both old and new names required'})
    if old_name == new_name:
        return jsonify({'ok': False, 'message': 'Names are the same'})
    if any((OUTPUT_DIR / f"{new_name}{ext}").exists() for ext in REPORT_EXTENSIONS):
        return jsonify({'ok': False, 'message': 'A report with that name already exists'})

    renamed = []
    for ext in REPORT_EXTENSIONS:
        old_path = OUTPUT_DIR / f"{old_name}{ext}"
        new_path = OUTPUT_DIR / f"{new_name}{ext}"
        if old_path.is_file():
            old_path.rename(new_path)
            renamed.append(ext)

    if renamed:
        # Notes, comments and the rest follow the report to its new name.
        for box in (_comments, _notes, _versions, _insights_cache):
            if old_name in box:
                box[new_name] = box.pop(old_name)
        if old_name in _favorites:
            _favorites.discard(old_name)
            _favorites.add(new_name)
        _report_cache.pop(old_name, None)
        _push_undo('rename_report', {'old_name': old_name, 'new_name': new_name})
        _log_activity('Report renamed', f'{old_name} -> {new_name}')
        return jsonify({'ok': True, 'renamed': renamed, 'new_name': new_name})
    return jsonify({'ok': False, 'message': 'No files found'}), 404


# --- Routes: Duplicate Report ------------------------------------------------

@app.route('/api/duplicate-report/<report_name>', methods=['POST'])
def duplicate_report(report_name):
    import shutil
    ts = datetime.now().strftime('%H%M%S')
    new_name = f"{report_name}_copy_{ts}"
    if not _safe_report_name(new_name):
        return jsonify({'ok': False, 'message': 'That report name is too long to copy'}), 400
    copied = []
    for ext in ['.pptx', '.json', '.html', '.pdf']:
        src = OUTPUT_DIR / f"{report_name}{ext}"
        dst = OUTPUT_DIR / f"{new_name}{ext}"
        if src.is_file():
            shutil.copy2(str(src), str(dst))
            copied.append(ext)

    if copied:
        _log_activity('Report duplicated', f'{report_name} -> {new_name}')
        return jsonify({'ok': True, 'new_name': new_name, 'copied': copied})
    return jsonify({'ok': False, 'message': 'No files found'}), 404


# --- Routes: ROI Calculator --------------------------------------------------

@app.route('/roi/<report_name>')
def roi_calculator(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))
    campaigns = data.get('campaigns', [])
    agg = _aggregate_campaigns(campaigns)
    return render_template('roi.html', report_name=report_name,
                           campaigns=campaigns, agg=agg)


# --- Routes: Budget Pacing ---------------------------------------------------

@app.route('/pacing/<report_name>')
def budget_pacing(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))
    campaigns = data.get('campaigns', [])
    agg = _aggregate_campaigns(campaigns)
    return render_template('pacing.html', report_name=report_name,
                           campaigns=campaigns, agg=agg)


# --- Routes: Creative Gallery ------------------------------------------------

def _creative_image_url(value):
    """A link the browser can load for a creative image, or None."""
    text = str(value or '').strip()
    if text.lower().startswith(('http://', 'https://')):
        return text
    if text.startswith('samples/') and '..' not in text and (BASE_DIR / text).is_file():
        return url_for('sample_file', sample_path=text[len('samples/'):])
    return None


@app.route('/creatives/<report_name>')
def creative_gallery(report_name):
    data = _get_report_data(report_name)
    if not data:
        flash('Report data not found.', 'error')
        return redirect(url_for('dashboard'))
    campaigns = data.get('campaigns', [])
    creatives = []
    for c in campaigns:
        for cr in c.get('creatives', []):
            item = dict(cr)
            item['campaign_name'] = c.get('display_name', c.get('name', 'Unknown'))
            item['campaign_id'] = c.get('id', '')
            item['image_url'] = _creative_image_url(item.get('image_url'))
            item['thumbnail_url'] = _creative_image_url(item.get('thumbnail_url'))
            creatives.append(item)
    return render_template('creatives.html', report_name=report_name,
                           creatives=creatives, campaigns=campaigns)


# --- Routes: API Documentation -----------------------------------------------

@app.route('/api-docs')
def api_docs():
    routes = []
    for rule in app.url_map.iter_rules():
        if rule.endpoint == 'static':
            continue
        func = app.view_functions.get(rule.endpoint)
        doc = func.__doc__.strip() if func and func.__doc__ else ''
        routes.append({
            'path': rule.rule,
            'methods': sorted([m for m in rule.methods if m not in ('HEAD', 'OPTIONS')]),
            'endpoint': rule.endpoint,
            'doc': doc,
        })
    routes.sort(key=lambda r: r['path'])
    return render_template('api_docs.html', routes=routes)


# --- API: Report Comments ----------------------------------------------------

@app.route('/api/comments/<report_name>', methods=['GET', 'POST'])
def report_comments(report_name):
    if request.method == 'POST':
        body = _body()
        text = str(body.get('text', '') or '').strip()[:2000]
        author = str(body.get('author', '') or '').strip()[:60] or 'Anonymous'
        parent_id = body.get('parent_id')
        if not text:
            return jsonify({'ok': False, 'message': 'Comment text required'})
        comment = {
            'id': f"cmt_{int(time.time())}_{len(_comments.get(report_name, []))}",
            'text': text,
            'author': author,
            'time': datetime.now().strftime('%d %b %Y, %I:%M %p'),
            'parent_id': parent_id,
            'replies': [],
        }
        if report_name not in _comments:
            _comments[report_name] = []
        if parent_id:
            for c in _comments[report_name]:
                if c['id'] == parent_id:
                    c['replies'].append(comment)
                    break
        else:
            _comments[report_name].insert(0, comment)
        _log_activity('Comment added', f'{report_name}: {text[:40]}', notify=False)
        return jsonify({'ok': True, 'comment': comment})
    return jsonify(_comments.get(report_name, []))


@app.route('/api/comments/<report_name>/<comment_id>', methods=['DELETE'])
def delete_comment(report_name, comment_id):
    if report_name in _comments:
        _comments[report_name] = [c for c in _comments[report_name] if c['id'] != comment_id]
        for c in _comments[report_name]:
            c['replies'] = [r for r in c.get('replies', []) if r['id'] != comment_id]
    return jsonify({'ok': True})


# --- API: Report Versioning --------------------------------------------------

@app.route('/api/versions/<report_name>')
def report_versions(report_name):
    return jsonify(_versions.get(report_name, []))


# --- API: Account Profiles ---------------------------------------------------

def _public_profile(profile):
    """A saved profile without its access token."""
    return {
        'id': profile.get('id'), 'name': profile.get('name'),
        'account_id': profile.get('account_id'), 'created': profile.get('created'),
        'has_token': bool(profile.get('access_token')),
    }


@app.route('/api/profiles', methods=['GET', 'POST'])
def account_profiles():
    if request.method == 'POST':
        body = _body()
        name = str(body.get('name', '') or '').strip()[:60]
        account_id = str(body.get('account_id', '') or '').strip()
        if not name or not account_id:
            return jsonify({'ok': False, 'message': 'Name and Account ID required'}), 400
        profile = {
            'id': f"prof_{int(time.time() * 1000)}",
            'name': name,
            'access_token': str(body.get('access_token', '') or '').strip(),
            'account_id': account_id,
            'created': datetime.now().strftime('%d %b %Y'),
        }
        _account_profiles.append(profile)
        return jsonify({'ok': True, 'profile': _public_profile(profile)})
    return jsonify([_public_profile(p) for p in _account_profiles])


@app.route('/api/profiles/<profile_id>/activate', methods=['POST'])
def activate_profile(profile_id):
    for p in _account_profiles:
        if p['id'] == profile_id:
            env = _load_env()
            env['LINKEDIN_ACCESS_TOKEN'] = p.get('access_token', '')
            env['LINKEDIN_ACCOUNT_ID'] = p.get('account_id', '')
            _save_env(env)
            _apply_env(env)
            _log_activity('Profile activated', p['name'])
            return jsonify({'ok': True, 'message': f'Switched to profile: {p["name"]}'})
    return jsonify({'ok': False, 'message': 'Profile not found'}), 404


@app.route('/api/profiles/<profile_id>', methods=['DELETE'])
def delete_profile(profile_id):
    _account_profiles[:] = [p for p in _account_profiles if p['id'] != profile_id]
    return jsonify({'ok': True})


# --- API: Data Retention -----------------------------------------------------

@app.route('/api/data-retention', methods=['POST'])
def apply_data_retention():
    """Delete reports older than N days."""
    try:
        days = int(_body().get('days', 90))
    except (ValueError, TypeError):
        return jsonify({'ok': False, 'error': 'Invalid days value'}), 400
    if days < 1:
        return jsonify({'ok': False, 'error': 'Days must be at least 1'}), 400
    cutoff = time.time() - (days * 86400)
    deleted = 0
    if OUTPUT_DIR.is_dir():
        for f in OUTPUT_DIR.iterdir():
            # Only report files are removed, never anything else kept in the folder.
            if f.is_file() and f.suffix in REPORT_EXTENSIONS and f.stat().st_mtime < cutoff:
                f.unlink()
                deleted += 1
    _report_cache.clear()
    _log_activity('Data retention applied', f'Deleted {deleted} files older than {days} days')
    return jsonify({'ok': True, 'deleted': deleted, 'days': days})


# --- API: Report Sharing (Public Links) --------------------------------------

@app.route('/api/share/<report_name>', methods=['POST'])
def create_share_link(report_name):
    """Generate a shareable token for a report."""
    if _load_report(report_name) is None:
        return jsonify({'ok': False, 'message': 'Report not found'}), 404
    token = secrets.token_urlsafe(12)
    _shared_links[token] = {
        'report_name': report_name,
        'created': datetime.now().strftime('%d %b %Y, %I:%M %p'),
        'expires': None,
    }
    _log_activity('Report shared', f'{report_name} (token: {token[:8]}...)')
    return jsonify({
        'ok': True,
        'token': token,
        'url': url_for('view_shared_report', token=token, _external=True),
    })


@app.route('/shared/<token>')
def view_shared_report(token):
    link = _shared_links.get(token)
    if not link:
        flash('Invalid or expired share link.', 'error')
        return redirect(url_for('dashboard'))
    report_name = link['report_name']
    data = _get_report_data(report_name)
    if not data:
        flash('Report not found.', 'error')
        return redirect(url_for('dashboard'))
    campaigns = data.get('campaigns', [])
    agg = _aggregate_campaigns(campaigns)
    report_date = data.get('report_date', 'N/A')
    return render_template('shared_report.html',
                           report_name=report_name, report_date=report_date,
                           campaigns=campaigns, agg=agg, shared=True)


# --- API: Undo Operations ----------------------------------------------------

def _push_undo(action, data):
    _undo_stack.append({
        'action': action,
        'data': data,
        'time': datetime.now().strftime('%I:%M %p'),
    })
    if len(_undo_stack) > 20:
        _undo_stack.pop(0)


@app.route('/api/undo', methods=['POST'])
def undo_last():
    if not _undo_stack:
        return jsonify({'ok': False, 'message': 'Nothing to undo'})
    entry = _undo_stack.pop()
    action = entry['action']

    if action == 'delete_report':
        # Can't truly undo a file delete, but acknowledge
        return jsonify({'ok': False, 'message': 'File deletions cannot be undone'})
    elif action == 'rename_report':
        old_name = entry['data']['new_name']
        new_name = entry['data']['old_name']
        for ext in ['.pptx', '.json', '.html', '.pdf', '.csv']:
            old_path = OUTPUT_DIR / f"{old_name}{ext}"
            new_path = OUTPUT_DIR / f"{new_name}{ext}"
            if old_path.is_file():
                old_path.rename(new_path)
        return jsonify({'ok': True, 'message': f'Undid rename: restored to {new_name}'})
    elif action == 'delete_note':
        rn = entry['data']['report_name']
        note = entry['data']['note']
        if rn not in _notes:
            _notes[rn] = []
        _notes[rn].insert(0, note)
        return jsonify({'ok': True, 'message': 'Note restored'})

    return jsonify({'ok': False, 'message': f'Cannot undo action: {action}'})


@app.route('/api/undo-stack')
def undo_stack():
    return jsonify([{'action': u['action'], 'time': u['time']} for u in reversed(_undo_stack)])


def run_settings():
    """Host, port and debug switch for `python app.py`.

    The debugger is off unless FLASK_DEBUG=true is set on your own computer.
    It is never on in demo mode, on a hosted server, or when the app listens
    on a network address (FLASK_HOST, as in the Docker image), because the
    debugger page lets a visitor run code.
    """
    hosted = bool(os.environ.get('RENDER')) or bool(os.environ.get('PORT'))
    port = _listen_port()
    host = os.environ.get('FLASK_HOST') or ('0.0.0.0' if hosted else '127.0.0.1')
    local_only = host in ('127.0.0.1', 'localhost', '::1')
    debug = _flag('FLASK_DEBUG', False) and local_only and not hosted and not demo_mode()
    return host, port, debug


if __name__ == '__main__':
    OUTPUT_DIR.mkdir(exist_ok=True)
    host, port, debug = run_settings()
    # With the reloader on, only the child process should run background work.
    if not debug or os.environ.get('WERKZEUG_RUN_MAIN') == 'true':
        start_scheduler()
        if (OUTPUT_DIR / f'{DEMO_REPORT_NAME}.json').is_file():
            # Build the sample PowerPoint in the background so the download is instant.
            threading.Thread(target=lambda: _build_deck(DEMO_REPORT_NAME, include_ai=False),
                             name='sample-deck', daemon=True).start()
    print("\n  LinkedIn Report Automation Dashboard")
    print(f"  Open http://localhost:{port} in your browser")
    if demo_mode():
        print("  Demo mode: read-only, sample data only")
    print()
    app.run(host=host, port=port, debug=debug)
