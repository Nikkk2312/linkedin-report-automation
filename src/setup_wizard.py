"""
Setup wizard for LinkedIn Report Automation.
Run: python -m src.setup_wizard
Serves a web form at http://localhost:8899 for initial configuration.

The form shows and saves tokens and passwords, so the wizard listens on this
computer only, answers only under its own address, and takes changes only from
its own page.
"""

import http.server
import json
import os
import sys
import urllib.parse
import webbrowser
from html import escape
from pathlib import Path

# 127.0.0.1 means this computer only. Other computers on the network cannot open the form.
HOST = '127.0.0.1'
PORT = 8899
ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env')

# The settings this wizard writes, in the order they are written.
ENV_SECTIONS = (
    ("# LinkedIn API Credentials", (
        ('LINKEDIN_ACCESS_TOKEN', ''), ('LINKEDIN_ACCOUNT_ID', ''), ('LINKEDIN_CLIENT_ID', ''),
        ('LINKEDIN_CLIENT_SECRET', ''), ('LINKEDIN_REFRESH_TOKEN', ''))),
    ("# n8n Configuration", (
        ('N8N_ENCRYPTION_KEY', ''), ('N8N_PORT', '5678'), ('N8N_OWNER_EMAIL', ''),
        ('N8N_OWNER_PASSWORD', ''))),
    ("# AI Insights (Ollama - free, local)", (
        ('AI_PROVIDER', 'ollama'), ('AI_INSIGHTS_ENABLED', 'true'), ('OLLAMA_ENABLED', 'true'),
        ('OLLAMA_MODEL', 'llama3.1'), ('OLLAMA_BASE_URL', 'http://localhost:11434'),
        ('ANTHROPIC_API_KEY', ''), ('OPENAI_API_KEY', ''))),
    ("# Email Delivery", (
        ('EMAIL_SMTP_HOST', 'smtp.gmail.com'), ('EMAIL_SMTP_PORT', '587'), ('EMAIL_SENDER', ''),
        ('EMAIL_PASSWORD', ''))),
    ("# Slack", (('SLACK_WEBHOOK_URL', ''),)),
    ("# Branding", (
        ('BRAND_NAME', 'LinkedIn Report Automation'), ('COMPANY_NAME', ''), ('THEME', 'linkedin'))),
    ("# Webhook Security", (('WEBHOOK_API_KEY', ''),)),
)
WIZARD_KEYS = frozenset(key for _, pairs in ENV_SECTIONS for key, _ in pairs)


def _one_line(value):
    """A setting value as one line, so a value can never add a line of its own to the file."""
    return ' '.join(str(value).replace('\r', '\n').split('\n')).strip()


def _load_env():
    """Load current .env values."""
    values = {}
    if os.path.isfile(ENV_PATH):
        with open(ENV_PATH, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if '=' in line and not line.startswith('#'):
                    key, val = line.split('=', 1)
                    values[key.strip()] = val.strip()
    return values


def _save_env(values):
    """Save values to the .env file.

    The wizard's own settings are written in sections. Every other setting
    already in the file (for example REPORT_RECIPIENTS or ALLOWED_HOSTS) is
    kept at the end, so running the wizard never throws settings away.
    """
    lines = []
    for heading, pairs in ENV_SECTIONS:
        if lines:
            lines.append("")
        lines.append(heading)
        for key, default in pairs:
            lines.append(f"{key}={_one_line(values.get(key, default))}")
    others = [key for key in values if key not in WIZARD_KEYS]
    if others:
        lines.append("")
        lines.append("# Other settings")
        for key in others:
            lines.append(f"{_one_line(key)}={_one_line(values[key])}")

    with open(ENV_PATH, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def _test_linkedin(token, account_id):
    """Test LinkedIn API connection."""
    import requests
    from .linkedin_client import api_version
    token = _one_line(token)
    account_id = _one_line(account_id)
    if not token:
        return False, "Enter an access token first"
    if not account_id.isdigit():
        return False, "The ad account ID is a number, for example 123456789"
    try:
        resp = requests.get(
            f'https://api.linkedin.com/rest/adAccounts/{account_id}/adCampaigns?q=search&count=1',
            headers={
                'Authorization': f'Bearer {token}',
                # LinkedIn switches each monthly version off after about a year, so never a fixed one.
                'LinkedIn-Version': api_version(),
                'X-Restli-Protocol-Version': '2.0.0'
            },
            timeout=10
        )
        if resp.status_code == 200:
            return True, f"Connected! Found campaigns in account {account_id}"
        elif resp.status_code == 401:
            return False, "Invalid or expired access token"
        else:
            return False, f"API error: {resp.status_code}"
    except Exception as e:
        return False, str(e)


def _ollama_url():
    """Where Ollama runs: the saved setting, then the environment, then the usual local address."""
    return (_load_env().get('OLLAMA_BASE_URL') or os.environ.get('OLLAMA_BASE_URL')
            or 'http://localhost:11434').rstrip('/')


def _test_ollama():
    """Test Ollama connection."""
    import requests
    try:
        resp = requests.get(f'{_ollama_url()}/api/tags', timeout=5)
        if resp.status_code == 200:
            models = [m.get('name', '') for m in resp.json().get('models', [])]
            return True, f"Connected! Models: {', '.join(models[:5])}"
    except Exception:
        pass
    return False, "Ollama not running. Install from https://ollama.ai and run: ollama pull llama3.1"


# Build a complete HTML page for the setup wizard with:
# Step 1: LinkedIn API (token, account ID, client ID) with Test Connection button
# Step 2: AI Setup (Ollama vs Claude vs OpenAI) with Test button
# Step 3: Email delivery (optional)
# Step 4: Branding (name, theme dropdown)
# Step 5: Review & Save
# Use a clean, modern design with step indicators
# Form POSTs to /save, /test-linkedin, /test-ollama endpoints

WIZARD_HTML = """<!DOCTYPE html>
<html>
<head>
<title>LinkedIn Report Automation - Setup</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', sans-serif; background: #f0f4f8; color: #1e293b; }
  .container { max-width: 700px; margin: 40px auto; padding: 0 20px; }
  .header { background: linear-gradient(135deg, #0A66C2, #004B87); color: white; padding: 32px; border-radius: 12px 12px 0 0; text-align: center; }
  .header h1 { font-size: 24px; margin-bottom: 8px; }
  .header p { opacity: 0.85; font-size: 14px; }
  .steps { display: flex; justify-content: center; gap: 8px; margin: 20px 0 0; }
  .step-dot { width: 12px; height: 12px; border-radius: 50%; background: rgba(255,255,255,0.3); }
  .step-dot.active { background: white; }
  .step-dot.done { background: #22c55e; }
  .card { background: white; border-radius: 0 0 12px 12px; box-shadow: 0 4px 24px rgba(0,0,0,0.08); padding: 32px; }
  .section { margin-bottom: 24px; border-bottom: 1px solid #e2e8f0; padding-bottom: 24px; }
  .section:last-child { border-bottom: none; }
  .section h2 { font-size: 18px; color: #0A66C2; margin-bottom: 4px; }
  .section p.desc { font-size: 13px; color: #64748b; margin-bottom: 16px; }
  label { display: block; font-size: 13px; font-weight: 600; color: #334155; margin-bottom: 4px; }
  input, select { width: 100%; padding: 10px 14px; border: 1px solid #d1d5db; border-radius: 8px; font-size: 14px; margin-bottom: 12px; }
  input:focus, select:focus { outline: none; border-color: #0A66C2; box-shadow: 0 0 0 3px rgba(10,102,194,0.15); }
  .row { display: flex; gap: 12px; }
  .row > div { flex: 1; }
  .btn { padding: 10px 24px; border: none; border-radius: 8px; font-size: 14px; font-weight: 600; cursor: pointer; }
  .btn-primary { background: #0A66C2; color: white; }
  .btn-primary:hover { background: #004B87; }
  .btn-secondary { background: #e2e8f0; color: #334155; }
  .btn-secondary:hover { background: #cbd5e1; }
  .btn-test { background: #f0fdf4; color: #166534; border: 1px solid #86efac; font-size: 13px; padding: 8px 16px; }
  .btn-test:hover { background: #dcfce7; }
  .status { font-size: 13px; padding: 8px 12px; border-radius: 6px; margin-top: 8px; display: none; }
  .status.ok { display: block; background: #f0fdf4; color: #166534; border: 1px solid #86efac; }
  .status.err { display: block; background: #fef2f2; color: #991b1b; border: 1px solid #fca5a5; }
  .actions { display: flex; justify-content: flex-end; gap: 12px; margin-top: 24px; }
  .optional { font-size: 11px; color: #94a3b8; font-weight: normal; }
  .footer { text-align: center; padding: 20px; color: #94a3b8; font-size: 12px; }
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <h1>LinkedIn Report Automation</h1>
    <p>Initial Setup - Configure your connections</p>
    <div class="steps">
      <div class="step-dot active"></div>
      <div class="step-dot"></div>
      <div class="step-dot"></div>
      <div class="step-dot"></div>
    </div>
  </div>
  <div class="card">
    <form id="setupForm" method="POST" action="/save">

      <div class="section">
        <h2>Step 1: LinkedIn API</h2>
        <p class="desc">Enter your LinkedIn Marketing API credentials. <a href="https://www.linkedin.com/developers/apps" target="_blank">Get them here</a></p>
        <label>Access Token <span style="color:red">*</span></label>
        <input type="text" name="LINKEDIN_ACCESS_TOKEN" value="{LINKEDIN_ACCESS_TOKEN}" required placeholder="AQX...">
        <label>Ad Account ID <span style="color:red">*</span></label>
        <input type="text" name="LINKEDIN_ACCOUNT_ID" value="{LINKEDIN_ACCOUNT_ID}" required placeholder="123456789">
        <div class="row">
          <div><label>Client ID <span class="optional">(optional)</span></label><input type="text" name="LINKEDIN_CLIENT_ID" value="{LINKEDIN_CLIENT_ID}" placeholder="86xxx"></div>
          <div><label>Client Secret <span class="optional">(for token refresh)</span></label><input type="text" name="LINKEDIN_CLIENT_SECRET" value="{LINKEDIN_CLIENT_SECRET}" placeholder=""></div>
        </div>
        <button type="button" class="btn btn-test" onclick="testLinkedIn()">Test Connection</button>
        <div id="linkedinStatus" class="status"></div>
      </div>

      <div class="section">
        <h2>Step 2: AI Insights <span class="optional">(recommended)</span></h2>
        <p class="desc">Free AI insights via <a href="https://ollama.ai" target="_blank">Ollama</a> (local), or use Claude/OpenAI API</p>
        <label>AI Provider</label>
        <select name="AI_PROVIDER" onchange="toggleAI(this.value)">
          <option value="ollama" {ai_ollama}>Ollama (Free, Local, Private)</option>
          <option value="anthropic" {ai_anthropic}>Claude API (Paid, Best Quality)</option>
          <option value="openai" {ai_openai}>OpenAI API (Paid)</option>
          <option value="none" {ai_none}>Disable AI Insights</option>
        </select>
        <div id="ollamaFields">
          <label>Ollama Model</label>
          <input type="text" name="OLLAMA_MODEL" value="{OLLAMA_MODEL}" placeholder="llama3.1">
          <button type="button" class="btn btn-test" onclick="testOllama()">Test Ollama</button>
          <div id="ollamaStatus" class="status"></div>
        </div>
        <div id="anthropicFields" style="display:none">
          <label>Anthropic API Key</label>
          <input type="text" name="ANTHROPIC_API_KEY" value="{ANTHROPIC_API_KEY}" placeholder="sk-ant-...">
        </div>
        <div id="openaiFields" style="display:none">
          <label>OpenAI API Key</label>
          <input type="text" name="OPENAI_API_KEY" value="{OPENAI_API_KEY}" placeholder="sk-...">
        </div>
      </div>

      <div class="section">
        <h2>Step 3: Email Delivery <span class="optional">(optional)</span></h2>
        <p class="desc">Send reports via email when generated</p>
        <div class="row">
          <div><label>SMTP Host</label><input type="text" name="EMAIL_SMTP_HOST" value="{EMAIL_SMTP_HOST}" placeholder="smtp.gmail.com"></div>
          <div><label>SMTP Port</label><input type="text" name="EMAIL_SMTP_PORT" value="{EMAIL_SMTP_PORT}" placeholder="587"></div>
        </div>
        <div class="row">
          <div><label>Sender Email</label><input type="email" name="EMAIL_SENDER" value="{EMAIL_SENDER}" placeholder="you@example.com"></div>
          <div><label>App Password</label><input type="password" name="EMAIL_PASSWORD" value="{EMAIL_PASSWORD}" placeholder="xxxx xxxx xxxx xxxx"></div>
        </div>
      </div>

      <div class="section">
        <h2>Step 4: Branding <span class="optional">(optional)</span></h2>
        <p class="desc">Customize the look of your reports</p>
        <div class="row">
          <div><label>Brand Name</label><input type="text" name="BRAND_NAME" value="{BRAND_NAME}" placeholder="Your Company"></div>
          <div><label>Company Name</label><input type="text" name="COMPANY_NAME" value="{COMPANY_NAME}" placeholder=""></div>
        </div>
        <label>Color Theme</label>
        <select name="THEME">
          <option value="linkedin" {theme_linkedin}>LinkedIn Blue</option>
          <option value="dark" {theme_dark}>Dark Mode</option>
          <option value="corporate" {theme_corporate}>Corporate</option>
        </select>
        <label>Webhook API Key <span class="optional">(for security)</span></label>
        <input type="text" name="WEBHOOK_API_KEY" value="{WEBHOOK_API_KEY}" placeholder="Leave empty for no auth">
      </div>

      <div class="actions">
        <button type="submit" class="btn btn-primary">Save Configuration</button>
      </div>
    </form>
  </div>
  <div class="footer">LinkedIn Report Automation v1.1.0</div>
</div>

<script>
function toggleAI(val) {
  document.getElementById('ollamaFields').style.display = val === 'ollama' ? 'block' : 'none';
  document.getElementById('anthropicFields').style.display = val === 'anthropic' ? 'block' : 'none';
  document.getElementById('openaiFields').style.display = val === 'openai' ? 'block' : 'none';
}
async function testLinkedIn() {
  const s = document.getElementById('linkedinStatus');
  s.className = 'status'; s.textContent = 'Testing...'; s.style.display = 'block';
  const token = document.querySelector('[name=LINKEDIN_ACCESS_TOKEN]').value;
  const acct = document.querySelector('[name=LINKEDIN_ACCOUNT_ID]').value;
  try {
    // A POST with the token in the body, so the token never shows up in an address or a log line.
    const r = await fetch('/test-linkedin', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({token: token, account: acct})
    });
    const d = await r.json();
    s.className = 'status ' + (d.ok ? 'ok' : 'err');
    s.textContent = d.message;
  } catch(e) { s.className = 'status err'; s.textContent = 'Test failed: ' + e; }
}
async function testOllama() {
  const s = document.getElementById('ollamaStatus');
  s.className = 'status'; s.textContent = 'Testing...'; s.style.display = 'block';
  try {
    const r = await fetch('/test-ollama');
    const d = await r.json();
    s.className = 'status ' + (d.ok ? 'ok' : 'err');
    s.textContent = d.message;
  } catch(e) { s.className = 'status err'; s.textContent = 'Test failed: ' + e; }
}
toggleAI(document.querySelector('[name=AI_PROVIDER]').value);
</script>
</body>
</html>"""

# Build the SUCCESS page HTML (shown after saving)
SUCCESS_HTML = """<!DOCTYPE html>
<html><head><title>Setup Complete</title>
<style>body{font-family:'Segoe UI',sans-serif;background:#f0f4f8;display:flex;justify-content:center;align-items:center;min-height:100vh}
.card{background:white;border-radius:12px;padding:48px;text-align:center;box-shadow:0 4px 24px rgba(0,0,0,0.08);max-width:500px}
.check{font-size:64px;margin-bottom:16px}h1{color:#166534;margin-bottom:8px}p{color:#64748b;margin-bottom:24px}
a{color:#0A66C2;text-decoration:none;font-weight:600}a:hover{text-decoration:underline}
</style></head><body><div class="card">
<div class="check">&#10004;</div>
<h1>Setup Complete!</h1>
<p>Your configuration has been saved to .env</p>
<p><a href="http://localhost:{n8n_port}/webhook/linkedin-report-v2">Open Report Generator</a></p>
<p style="font-size:13px;color:#94a3b8">You can re-run this wizard anytime:<br><code>python -m src.setup_wizard</code></p>
</div></body></html>"""


AI_PROVIDERS = ('ollama', 'anthropic', 'openai', 'none')
MAX_BODY_BYTES = 64 * 1024


class SetupHandler(http.server.BaseHTTPRequestHandler):
    def _own_addresses(self):
        """The addresses this wizard is opened under: localhost and 127.0.0.1 on its own port."""
        port = self.server.server_address[1]
        return {f'localhost:{port}', f'127.0.0.1:{port}'}

    def _host_ok(self):
        """True when the request names this wizard. Stops other web sites that point a name at 127.0.0.1."""
        return (self.headers.get('Host') or '').strip().lower() in self._own_addresses()

    def _from_own_page(self):
        """True when a write comes from the wizard's own page.

        The Origin header decides. Without one, or with "null", the Referer
        must name the wizard. A request with neither is refused.
        """
        allowed = {f'http://{address}' for address in self._own_addresses()}
        origin = (self.headers.get('Origin') or '').strip().lower()
        if origin and origin != 'null':
            return origin.rstrip('/') in allowed
        parts = urllib.parse.urlsplit((self.headers.get('Referer') or '').strip().lower())
        return f'{parts.scheme}://{parts.netloc}' in allowed

    def _send(self, code, body, content_type='text/html; charset=utf-8'):
        data = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, code, payload):
        self._send(code, json.dumps(payload), 'application/json')

    def _read_body(self):
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return ''
        if length > MAX_BODY_BYTES:
            # Far more than the form can send. Do not read it, and close the connection afterwards.
            self.close_connection = True
            return ''
        return self.rfile.read(length).decode('utf-8', errors='replace')

    def do_GET(self):
        if not self._host_ok():
            self._send(403, 'This page only opens as http://localhost on this computer.', 'text/plain; charset=utf-8')
            return
        path = urllib.parse.urlsplit(self.path).path

        if path == '/':
            env = _load_env()
            html = WIZARD_HTML
            # Replace placeholders. Values are escaped so a quote in a saved value cannot break the page.
            for key in ['LINKEDIN_ACCESS_TOKEN', 'LINKEDIN_ACCOUNT_ID', 'LINKEDIN_CLIENT_ID',
                        'LINKEDIN_CLIENT_SECRET', 'OLLAMA_MODEL', 'ANTHROPIC_API_KEY', 'OPENAI_API_KEY',
                        'EMAIL_SMTP_HOST', 'EMAIL_SMTP_PORT', 'EMAIL_SENDER', 'EMAIL_PASSWORD',
                        'BRAND_NAME', 'COMPANY_NAME', 'WEBHOOK_API_KEY']:
                html = html.replace('{' + key + '}', escape(env.get(key, ''), quote=True))
            theme = env.get('THEME', 'linkedin')
            html = html.replace('{theme_linkedin}', 'selected' if theme == 'linkedin' else '')
            html = html.replace('{theme_dark}', 'selected' if theme == 'dark' else '')
            html = html.replace('{theme_corporate}', 'selected' if theme == 'corporate' else '')
            provider = (env.get('AI_PROVIDER') or 'ollama').strip().lower()
            provider = {'claude': 'anthropic'}.get(provider, provider)
            if provider not in AI_PROVIDERS:
                provider = 'ollama'
            for name in AI_PROVIDERS:
                html = html.replace('{ai_' + name + '}', 'selected' if name == provider else '')
            self._send(200, html)

        elif path == '/test-ollama':
            ok, msg = _test_ollama()
            self._send_json(200, {'ok': ok, 'message': msg})

        elif path == '/test-linkedin':
            # The token goes in the body of a POST, never in an address.
            self._send_json(405, {'ok': False, 'message': 'Use the Test Connection button on the page.'})

        else:
            self._send(404, 'Not found', 'text/plain; charset=utf-8')

    def do_POST(self):
        # Read what was sent before answering, so a refusal reaches the caller as a clean 403.
        sent = self._read_body()
        if not self._host_ok() or not self._from_own_page():
            self._send(403, 'Changes are accepted only from the setup page itself.', 'text/plain; charset=utf-8')
            return
        path = urllib.parse.urlsplit(self.path).path

        if path == '/save':
            params = urllib.parse.parse_qs(sent)

            # Only the wizard's own settings are taken from the form. Other names are ignored.
            env = _load_env()
            for key, vals in params.items():
                if key in WIZARD_KEYS:
                    env[key] = _one_line(vals[0])

            # Handle AI provider selection
            ai_provider = _one_line(params.get('AI_PROVIDER', ['ollama'])[0]).lower()
            if ai_provider not in AI_PROVIDERS:
                ai_provider = 'ollama'
            env['AI_PROVIDER'] = ai_provider
            if ai_provider == 'none':
                env['AI_INSIGHTS_ENABLED'] = 'false'
                env['OLLAMA_ENABLED'] = 'false'
            elif ai_provider == 'ollama':
                env['AI_INSIGHTS_ENABLED'] = 'true'
                env['OLLAMA_ENABLED'] = 'true'
            else:
                env['AI_INSIGHTS_ENABLED'] = 'true'
                env['OLLAMA_ENABLED'] = 'false'

            _save_env(env)

            n8n_port = env.get('N8N_PORT', '5678')
            if not n8n_port.isdigit():
                n8n_port = '5678'
            self._send(200, SUCCESS_HTML.replace('{n8n_port}', n8n_port))

        elif path == '/test-linkedin':
            try:
                body = json.loads(sent or '{}')
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            ok, msg = _test_linkedin(str(body.get('token') or ''), str(body.get('account') or ''))
            self._send_json(200, {'ok': ok, 'message': msg})

        else:
            self._send(404, 'Not found', 'text/plain; charset=utf-8')

    def log_message(self, format, *args):
        # Method and path only. Anything after "?" is left out of the log.
        line = str(args[0]) if args else ''
        print(f"  [Setup] {line.split('?', 1)[0]}", file=sys.stderr)


def main():
    print(f"Starting setup wizard at http://localhost:{PORT}", file=sys.stderr)
    print(f"Opening browser...", file=sys.stderr)
    server = http.server.HTTPServer((HOST, PORT), SetupHandler)
    try:
        webbrowser.open(f'http://localhost:{PORT}')
    except Exception:
        pass
    print(f"Setup wizard running at http://localhost:{PORT}", file=sys.stderr)
    print(f"Press Ctrl+C to stop", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nSetup wizard stopped.", file=sys.stderr)


if __name__ == '__main__':
    main()
