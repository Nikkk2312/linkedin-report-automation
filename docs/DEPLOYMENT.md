# Deployment Guide

## Table of Contents

- [Dashboard on your own computer](#dashboard-on-your-own-computer)
- [Public read-only demo](#public-read-only-demo)
- [Manual Deployment](#manual-deployment)
- [Docker Deployment](#docker-deployment)
- [HTTPS Setup with Nginx](#https-setup-with-nginx)
- [Environment Variables Reference](#environment-variables-reference)

---

## Dashboard on your own computer

```bash
pip install -r requirements.txt
python app.py
```

Open http://localhost:5000. The app listens on your own computer only (127.0.0.1) and starts with a sample report on made-up data.

| Variable | Default | What it does |
|----------|---------|--------------|
| `FLASK_PORT` | `5000` | Port for the dashboard |
| `FLASK_HOST` | `127.0.0.1` | Address to listen on. `0.0.0.0` opens the app to your network |
| `FLASK_DEBUG` | `false` | `true` turns on the Flask debugger. It only works when the app listens on 127.0.0.1 |
| `DEMO_MODE` | `false` | `true` makes the app read-only |
| `ALLOWED_HOSTS` | _(empty)_ | Extra addresses the app is opened under, comma separated. Changes are refused from any other address |

The app has no login. Anyone who can reach it can read the reports and change the settings, so do not open it to a network you do not trust.

Changes (POST, PUT, PATCH, DELETE) are accepted only from pages the app serves itself. The browser's `Origin` header must name a trusted address and the request must carry the CSRF token of the session. Trusted addresses are `localhost`, `127.0.0.1` and `[::1]` on the app port, plus `ALLOWED_HOSTS`. On Render and in GitHub Codespaces the public address is read from the platform's own environment variables. The `Host` and `X-Forwarded-Host` request headers are never used for this.

If you put the app behind a reverse proxy or open it from another computer, set for example `ALLOWED_HOSTS=reports.example.org` or `ALLOWED_HOSTS=192.168.1.20:5000`.

## Public read-only demo

`render.yaml` deploys the dashboard on Render's free plan with `DEMO_MODE=true` and no secrets.

In demo mode:

- Every change is refused: settings, uploads, deletes, schedules, alerts, email, Slack and LinkedIn calls.
- The sample report and its PowerPoint deck are made at start-up from `samples/demo_report.json`.
- The Flask debugger is always off, whatever `FLASK_DEBUG` says.

Demo mode is on by default whenever the `RENDER` environment variable is present. Keep it on for any address other people can reach.

To check a deployment the same way the tests do:

```bash
python scripts/smoke_check.py
```

---

## Manual Deployment

### Prerequisites

- Python 3.9+
- pip
- LibreOffice (optional, for PDF export)

### Steps

1. **Clone the repository:**

   ```bash
   git clone <repo-url>
   cd linkedin-report-automation
   ```

2. **Create a virtual environment:**

   ```bash
   python -m venv venv
   source venv/bin/activate  # Linux/macOS
   # or
   venv\Scripts\activate     # Windows
   ```

3. **Install dependencies:**

   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables:**

   Create a `.env` file in the project root:

   ```env
   LINKEDIN_ACCESS_TOKEN=your_token_here
   LINKEDIN_ACCOUNT_ID=your_account_id
   BRAND_NAME=Your Company
   THEME=linkedin
   ```

5. **Run the report generator:**

   ```bash
   python run.py --env .env --campaigns active
   ```

6. **Output** is saved to the `output/` directory by default.

### Install LibreOffice (for PDF export)

- **Ubuntu/Debian:** `sudo apt install libreoffice`
- **macOS:** `brew install --cask libreoffice`
- **Windows:** Download from [libreoffice.org](https://www.libreoffice.org/)

---

## Docker Deployment

The repository ships a `Dockerfile` and a `docker-compose.yml` that run the dashboard (port 5000) and n8n (port 5678) together:

```bash
cp .env.example .env
docker compose up --build
```

The image listens on `0.0.0.0`, so the Flask debugger stays off inside it. The notes below describe a smaller image that only runs the command-line report generator. Use them if you do not want the dashboard or n8n.

### Dockerfile

A minimal `Dockerfile` for the command-line generator only:

```dockerfile
FROM python:3.11-slim

# Install LibreOffice for PDF export
RUN apt-get update && \
    apt-get install -y --no-install-recommends libreoffice-impress && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p output

ENTRYPOINT ["python", "run.py"]
```

### Build and Run

```bash
# Build
docker build -t linkedin-report .

# Run with environment variables
docker run --rm \
  -e LINKEDIN_ACCESS_TOKEN=your_token \
  -e LINKEDIN_ACCOUNT_ID=your_account_id \
  -v $(pwd)/output:/app/output \
  linkedin-report --campaigns active --pdf

# Run with .env file
docker run --rm \
  --env-file .env \
  -v $(pwd)/output:/app/output \
  linkedin-report --campaigns all
```

### Docker Compose

A minimal `docker-compose.yml` for the command-line generator only:

```yaml
version: '3.8'
services:
  report:
    build: .
    env_file: .env
    volumes:
      - ./output:/app/output
      - ./assets:/app/assets
    command: ["--campaigns", "active", "--pdf"]
```

Run with:

```bash
docker-compose run report
```

---

## HTTPS Setup with Nginx

If you put the report generator on a server other people reach (e.g., via n8n webhook), set up HTTPS with nginx.

### Prerequisites

- A domain name pointing to your server
- nginx installed
- certbot installed (for Let's Encrypt)

### 1. Install nginx and certbot

```bash
sudo apt update
sudo apt install nginx certbot python3-certbot-nginx
```

### 2. Create nginx configuration

Create `/etc/nginx/sites-available/linkedin-report`:

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://127.0.0.1:5678;  # n8n default port
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_cache_bypass $http_upgrade;

        # Increase timeouts for report generation
        proxy_read_timeout 300s;
        proxy_connect_timeout 75s;
    }
}
```

### 3. Enable the site and obtain SSL certificate

```bash
sudo ln -s /etc/nginx/sites-available/linkedin-report /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx

# Obtain SSL certificate
sudo certbot --nginx -d your-domain.com
```

### 4. Auto-renewal

Certbot sets up auto-renewal automatically. Verify with:

```bash
sudo certbot renew --dry-run
```

---

## Environment Variables Reference

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `LINKEDIN_ACCESS_TOKEN` | Yes | - | LinkedIn Marketing API access token |
| `LINKEDIN_ACCOUNT_ID` | Yes | - | LinkedIn Ad Account ID (numeric) |
| `BRAND_NAME` | No | `LinkedIn Report Automation` | Brand name displayed in reports |
| `BRAND_TAGLINE` | No | `Automated Ad Campaign Reporting` | Tagline displayed on title slide |
| `COMPANY_NAME` | No | _(empty)_ | Company name for reports |
| `REPORT_FOOTER` | No | `Generated with LinkedIn Report Automation` | Footer text on slides |
| `SLIDE_FOOTER_ENABLED` | No | `true` | Enable/disable slide footers (`true`/`false`) |
| `THEME` | No | `linkedin` | Color theme: `linkedin`, `dark`, or `corporate` |
| `PROGRAMFILES` | No | _(system)_ | Used to locate LibreOffice on Windows |
