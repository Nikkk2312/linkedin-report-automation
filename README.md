<p align="center">
  <img src="assets/logo.png" alt="LinkedIn Report Automation" width="180"/>
</p>

<h1 align="center">LinkedIn Report Automation</h1>

<p align="center">
  <strong>Turn LinkedIn Ads data into a finished report in one click: a 24-page web dashboard and a ready-to-share PowerPoint deck.</strong>
</p>

<p align="center">
  <a href="https://github.com/Nikkk2312/linkedin-report-automation/actions/workflows/ci.yml"><img src="https://github.com/Nikkk2312/linkedin-report-automation/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.9+-3776AB?logo=python&logoColor=white" alt="Python 3.9+"></a>
  <a href="https://flask.palletsprojects.com/"><img src="https://img.shields.io/badge/Flask-Dashboard-000000?logo=flask&logoColor=white" alt="Flask"></a>
  <a href="https://learn.microsoft.com/en-us/linkedin/marketing/"><img src="https://img.shields.io/badge/LinkedIn-Marketing_API-0A66C2" alt="LinkedIn Marketing API"></a>
  <a href="https://ollama.com/"><img src="https://img.shields.io/badge/AI-Ollama%20%7C%20Claude%20%7C%20OpenAI-blueviolet" alt="AI insights"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green" alt="License MIT"></a>
  <img src="https://img.shields.io/badge/version-2.1.0-blue" alt="Version 2.1.0">
</p>

<p align="center">
  <a href="https://linkedin-report-automation.onrender.com">Live demo</a> (read-only, made-up data, the first load can take a minute) |
  <a href="#quick-start">Quick start</a> |
  <a href="#how-it-works">How it works</a> |
  <a href="#connect-a-real-linkedin-ads-account">Connect LinkedIn</a>
</p>

![The dashboard with the bundled sample report](docs/dashboard.png)

![Three slides from the PowerPoint deck made from the sample report](docs/deck-slides.png)

Every name and number in these pictures is made up. They come from the sample data that ships with the project.

## The problem

Ad reporting usually means copying numbers out of LinkedIn Campaign Manager into slides by hand, every week or month.
It is slow, and one wrong cell puts a wrong number in front of the people who read the report.

## What it does

It reads campaign data once, works out every rate in one place, and gives you:

- A **24-page web dashboard** with charts, filters and exports
- A **PowerPoint deck of 40 to 60+ slides**, built for you. The deck grows with the number of campaigns: the five-campaign sample makes 105 slides, one campaign makes about 30
- **90+ metrics** from the LinkedIn Marketing API: 84 raw fields fetched in 5 batches, plus rates and costs worked out from them (CTR, CPC, CPM, engagement rate, cost per lead and more)
- **Audience breakdowns across 8 dimensions**: industry, seniority, job function, job title, company size, company, region and country
- **AI-written insights** through Ollama (free and local), Claude or OpenAI. With no model set up, the app says so and shows findings from fixed rules instead
- **Exports and delivery**: PowerPoint, CSV, JSON, ZIP, HTML report, PDF (needs LibreOffice), email and Slack
- **Three ways to get data in**: the LinkedIn API, a CSV or JSON file, or the bundled sample

No paid SaaS. No vendor lock-in. Your data stays on your own computer.

<details>
<summary><strong>The dashboard pages</strong></summary>

| Page | What it does |
|---|---|
| **Dashboard** | KPI cards, top performers, campaigns that need attention, recent reports |
| **Generate Report** | Step-by-step form: connect the API, pick a date range, select campaigns, choose options |
| **Import Data** | Build a report from a CSV or JSON file, with no LinkedIn account |
| **Report Viewer** | Full report with toggleable sections, notes, comments and version history |
| **Campaign Detail** | One campaign in depth: health score, radar chart, engagement breakdown, audience |
| **Compare** | Side-by-side comparison of up to 5 reports with bar charts |
| **Demographics** | 8 audience breakdowns with distribution charts and CSV export |
| **Trends** | How the totals moved from one report to the next |
| **AI Insights** | Strategic insights, budget optimization, audience targeting, A/B tests |
| **Creatives** | Gallery of all creatives with sortable performance numbers |
| **Budget & Cost** | Spend analysis, CPC against benchmarks, efficiency scoring |
| **ROI Calculator** | Revenue settings and a per-campaign ROI and ROAS breakdown |
| **Funnel** | Impressions, engagements, clicks and leads as a funnel |
| **Pacing** | Budget pacing with a gauge chart and a projection |
| **What-If Simulator** | Budget sliders that update the projection as you move them |
| **Alerts** | Performance alerts, checked each time a report is made |
| **Schedules** | Daily, weekly, biweekly or monthly reports while the app is running |
| **Report Templates** | Ready-made option sets for quick report generation |
| **Shared Reports** | Read-only report links |
| **Job Status** | Progress of a report that is being built |
| **Activity Log** | Timeline of actions and report generations |
| **Settings** | LinkedIn API, AI provider, email and Slack, branding, account profiles |
| **API Docs** | The app's own endpoints |
| **Glossary** | Searchable reference for the metrics and benchmarks |

</details>

<details>
<summary><strong>What is in the deck</strong></summary>

| Slide | Description |
|---|---|
| Title Slide | Report title, date, account name |
| Table of Contents | Sections with slide numbers |
| Executive Summary | KPI cards: impressions, clicks, CTR, engagements, cost |
| Key Insights | The main findings in plain sentences |
| Campaign Overview | All campaigns in one table, with colour-coded CTR |
| Impressions, Ranking and CTR charts | Campaigns compared with each other and with benchmarks |
| Engagement Breakdown | Clicks, likes, comments, shares and follows |
| Cost and Efficiency | Spend, CPC, CPM, cost per engagement |
| Month-over-Month | The latest month against the one before |
| Campaign Detail (per campaign) | Dashboard, general metrics, engagement details, monthly trends |
| Creative Rankings (per campaign) | Top creatives with thumbnails and numbers |
| Demographics (per campaign) | Companies, industries, job titles, job functions, seniority, company size, geography, device |
| Aggregate Demographics | Industry, seniority and company size across all campaigns |
| Viral Performance | Viral impressions, clicks, likes, comments, shares |
| Lead Gen Funnel | Form opens, leads, cost per lead |
| Video Analytics | Views, watch depth, completion rate |
| Messaging and Document Ads | Sends, opens and clicks; document read depth |
| A/B Test Results | Creative variants compared, with statistical significance |
| AI Insights | AI-written analysis and recommendations, when a model is set up |
| Budget Optimization | Suggested budget moves between campaigns |
| 2026 Benchmarks | Your numbers against rough industry averages |
| Closing Slide | Thank-you slide |

</details>

More detail: [docs/FEATURES.md](docs/FEATURES.md) and [docs/API_REFERENCE.md](docs/API_REFERENCE.md).

## Quick start

You need Python 3.9 or newer. You do not need a LinkedIn account, an API key or an AI model.

**1. Get the code and install**

```bash
git clone https://github.com/Nikkk2312/linkedin-report-automation.git
cd linkedin-report-automation
python -m venv .venv
```

Turn the environment on. On macOS and Linux:

```bash
source .venv/bin/activate
```

On Windows:

```bash
.venv\Scripts\activate
```

Then install:

```bash
pip install -r requirements.txt
```

**2. Run the tests** (about a minute, nothing leaves your computer)

```bash
python -m unittest discover tests
```

**3. Start the dashboard**

```bash
python app.py
```

Open http://localhost:5000. On a fresh clone the dashboard already holds a sample report on made-up data.
Click `report_data_demo`, look around the pages, then press **PPTX** at the top of the report to download the deck.

**4. Or make a deck from the command line**

```bash
python run.py --demo
```

The file path is printed at the end. It is saved in the `output` folder.

**5. Use your own numbers without the API**

Export or type your campaign totals into a CSV file and import it on the **Import Data** page, or run:

```bash
python run.py --input samples/sample_campaigns.csv
```

Only three columns are needed: `campaign`, `impressions`, `clicks`. The Import Data page lists the optional ones.
[samples/sample_campaigns.csv](samples/sample_campaigns.csv) is a small example.

**6. Check everything in one go** (optional)

```bash
python scripts/smoke_check.py
```

This starts the app on a spare port in demo mode, opens the sample report, downloads the deck and stops the app.

### Demo mode

`DEMO_MODE=true` makes the app read-only: nothing can be changed, uploaded, emailed or fetched from LinkedIn.
It is how the public demo runs, and it is on by default when the app runs on Render.
The Flask debugger is off unless you set `FLASK_DEBUG=true` on your own computer, and it is never on in demo mode, on a hosted server or in the Docker image.

### Safety checks

- **Changes come from the app's own pages only.** Every write (POST, PUT, PATCH, DELETE) must carry an `Origin` that names the app and the CSRF token of the browser session. The pages do this for you. A page on another site cannot change settings, delete reports or start an AI run.
- **Trusted addresses are fixed.** `localhost` and `127.0.0.1` on the app port, plus anything you list in `ALLOWED_HOSTS`. Request headers are never trusted for this.
- **A GET never calls an AI model.** Only the button on the Insights page (a POST) does, at most once per report per minute.
- **Creative images are fetched from LinkedIn media hosts only**, over https, with no redirects. Local images are read from `samples/creatives` only.
- **Scripts**: reading needs nothing extra. For a write, get a token from `/api/csrf-token`, keep the cookie, and send the token in `X-CSRF-Token` with an `Origin` header. The **API Docs** page in the app shows a full `curl` example.

## How it works

```mermaid
flowchart LR
    A[LinkedIn Marketing API] --> N
    B[CSV or JSON file] --> N
    C[Bundled sample data] --> N
    N["Clean the data and work out the rates<br/>src/metrics.py"] --> D["Web dashboard<br/>app.py, 24 pages"]
    N --> P["PowerPoint deck<br/>src/report_generator.py"]
    N --> I["Insights<br/>AI model or fixed rules"]
    I --> D
    I --> P
    D --> X[CSV, ZIP, HTML, PDF, email, Slack]
```

Every report is one JSON file in the `output` folder. Rates and costs are never trusted from the file.
They are worked out again from the raw counts in `src/metrics.py`, so the dashboard, the CSV export and the deck always show the same numbers.

## Connect a real LinkedIn Ads account

What to create:

1. A LinkedIn developer app at https://www.linkedin.com/developers/apps, linked to your company page.
2. On the app's **Products** tab, ask for the **Advertising API**. LinkedIn reviews the request, which can take a few days.
3. An access token with the `r_ads` and `r_ads_reporting` permissions. The token generator is at https://www.linkedin.com/developers/tools/oauth.
4. Your ad account ID. It is the number in the Campaign Manager address, after `/accounts/`.

Which environment variables to set (in a `.env` file, or on the **Settings** page):

| Variable | What it is | Needed |
|---|---|---|
| `LINKEDIN_ACCESS_TOKEN` | The access token from step 3 | Yes |
| `LINKEDIN_ACCOUNT_ID` | The ad account number from step 4 | Yes |
| `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`, `LINKEDIN_REFRESH_TOKEN` | For the **Refresh Token** button. Access tokens last about 60 days | No |
| `LINKEDIN_API_VERSION` | API version as `YYYYMM`. Empty means a recent one is picked for you | No |

```bash
cp .env.example .env
```

On Windows use `copy .env.example .env`. Fill in the two needed values, start the app, press **Test Connection** on the Settings page, then use **Generate Report**.

From the command line:

```bash
python run.py --env .env --campaigns active
python run.py --env .env --campaigns 123,456 --output output/my_report.pptx
python run.py --env .env --campaigns all --pdf
```

<details>
<summary><strong>LinkedIn endpoints the app calls</strong></summary>

| Endpoint | Purpose |
|---|---|
| `GET /rest/adAccounts/{id}/adCampaigns` | Campaign details |
| `GET /rest/adAnalytics` | Performance numbers (5 batches, 84 fields). `LINKEDIN_LEGACY_ANALYTICS=true` switches back to `/v2/adAnalyticsV2` |
| `GET /rest/adAccounts/{id}/creatives/{urn}` | Creative details |
| `GET /v2/shares/{id}` | Creative images and text |
| `GET /rest/organizationsLookup` | Company names (batch) |
| `GET /v2/titles` | Job titles (batch) |
| `GET /v2/industries` | Industries (batch). LinkedIn Industry Taxonomy v2 (434 industries); 287 names are bundled for ids the API does not resolve |
| `GET /v2/functions/{id}` | Job functions |
| `GET /v2/seniorities/{id}` | Seniority levels |
| `GET /v2/geo` | Locations (batch) |

</details>

## Project layout

```
app.py                  The web dashboard (Flask): pages, exports, schedules, alerts
run.py                  Command line: sample deck, file input, or a live LinkedIn fetch
src/
  metrics.py            One place that cleans the data and works out every rate
  csv_import.py         CSV and JSON import
  linkedin_client.py    Talks to the LinkedIn Marketing API
  report_generator.py   The PowerPoint deck
  ollama_insights.py    AI insights (Ollama, Claude, OpenAI) and the rule-based fallback
  html_report.py        Self-contained HTML report
  budget_optimizer.py, audience_recommender.py, ab_test_analyzer.py
  email_sender.py, slack_notifier.py, webhook_callbacks.py
  sheets_uploader.py, slides_exporter.py, pdf_exporter.py
  token_refresh.py, scheduled_report.py, data_store.py, archiver.py
  config.py, formatters.py, pptx_helpers.py, setup_wizard.py
templates/              The dashboard pages (Jinja2, Chart.js)
samples/                Made-up sample data: a full report, a CSV, creative images
scripts/                smoke_check.py, make_sample_data.py, google_auth.py and helpers
tests/                  Unit tests
docs/                   Feature list, API reference, deployment notes, screenshots
workflow.json           Optional n8n workflow
Dockerfile, docker-compose.yml, render.yaml, Procfile
```

## Configuration

Everything is set through environment variables. Copy `.env.example` to `.env`, or use the Settings page. Nothing is needed for the sample report or for CSV import.

<details>
<summary><strong>Full configuration reference</strong></summary>

| Variable | Description | Required |
|---|---|---|
| `LINKEDIN_ACCESS_TOKEN` | LinkedIn API OAuth token | For live data |
| `LINKEDIN_ACCOUNT_ID` | LinkedIn ad account ID | For live data |
| `LINKEDIN_CLIENT_ID` | LinkedIn app client ID | No |
| `LINKEDIN_CLIENT_SECRET` | LinkedIn app client secret | No |
| `LINKEDIN_REFRESH_TOKEN` | LinkedIn OAuth refresh token | No |
| `LINKEDIN_API_VERSION` | LinkedIn API version, `YYYYMM` | No |
| `DEMO_MODE` | `true` makes the app read-only | No |
| `FLASK_DEBUG` | `true` turns on the Flask debugger, local runs only | No |
| `FLASK_PORT` | Port for the dashboard, default 5000 | No |
| `FLASK_SECRET_KEY` | Session key. A random one is made when empty | No |
| `ALLOWED_HOSTS` | Extra addresses the app is opened under, comma separated, for example `192.168.1.20:5000`. localhost is always trusted | No |
| `REPORT_IMAGE_HOSTS` | Extra exact host names creative images may be fetched from. LinkedIn media hosts are built in | No |
| `REPORT_FETCH_IMAGES` | `false` stops the deck from fetching creative images | No |
| `AI_PROVIDER` | `ollama`, `anthropic`, `openai` or `none` | No |
| `AI_INSIGHTS_ENABLED` | `false` turns AI insights off | No |
| `OLLAMA_ENABLED` | Use Ollama for AI insights | No |
| `OLLAMA_MODEL` | Ollama model name | No |
| `OLLAMA_BASE_URL` | Ollama server address | No |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Anthropic API key and model (Claude) | No |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | OpenAI API key and model | No |
| `EMAIL_SMTP_HOST`, `EMAIL_SMTP_PORT` | SMTP server | No |
| `EMAIL_SENDER`, `EMAIL_PASSWORD` | Sender address and its app password | No |
| `REPORT_RECIPIENTS` | Comma-separated recipient emails | No |
| `SLACK_WEBHOOK_URL` | Slack incoming webhook address | No |
| `COMPANY_NAME` | Name shown in the deck | No |
| `THEME` | Deck colour theme: `linkedin`, `dark`, `corporate` | No |
| `REPORT_FOOTER` | Footer text on slides | No |
| `PDF_EXPORT` | Also make a PDF (needs LibreOffice) | No |
| `DATA_STORE_PATH` | SQLite file for report history | No |
| `WEBHOOK_CALLBACK_URL` | Address called after a scheduled report | No |

</details>

### AI insights (optional)

With Ollama, which is free and runs on your computer:

```bash
ollama pull llama3.1
```

Install Ollama from https://ollama.com first. The app finds it on port 11434 by itself.

With a cloud model, put one of these in `.env`:

```bash
ANTHROPIC_API_KEY=your_key
OPENAI_API_KEY=your_key
```

The order is Ollama, then Claude, then OpenAI, then rule-based analysis. With nothing set up the insights page shows "AI insights are off" and still gives the rule-based findings, the budget suggestions and the A/B checks.

### Themes

Three deck colour themes. Set `THEME` in `.env`:

- **`linkedin`**: classic LinkedIn blue
- **`dark`**: deep navy with bright accents
- **`corporate`**: charcoal and emerald

### Email, Slack and Google Sheets (optional)

- **Email**: set the `EMAIL_*` values and `REPORT_RECIPIENTS`. Without them the Email button says "Email is not set up" and sends nothing.
- **Slack**: set `SLACK_WEBHOOK_URL`.
- **Google Sheets**: create OAuth credentials at https://console.cloud.google.com, save `client_secret.json` in `config/`, then run `python scripts/google_auth.py`. The uploader makes one worksheet per campaign and shares the sheet as "anyone with the link can view".

### Deploy

- **Render**: `render.yaml` starts the app as a read-only demo with no secrets. Use the [deploy link](https://render.com/deploy?repo=https://github.com/Nikkk2312/linkedin-report-automation), or create a web app there with build command `pip install -r requirements.txt` and start command `python app.py`.
- **Docker**: copy `.env.example` to `.env`, then run `docker compose up --build`. The dashboard is on port 5000 and n8n on port 5678.
- **Another address**: if you open the app as anything other than `localhost` or `127.0.0.1` (another computer on your network, your own domain), add that address to `ALLOWED_HOSTS`. Without it the pages open but changes are refused.
- **Other hosts**: the included `Procfile` (`web: python app.py`) works on hosts that read one.
- **Codespaces**: [open the repository in a codespace](https://codespaces.new/Nikkk2312/linkedin-report-automation). The dashboard starts by itself on port 5000.

The app has no login. Keep `DEMO_MODE=true` on any address other people can reach. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Tests

```bash
python -m unittest discover tests
```

235 tests. They cover the number maths against hand-worked figures, the sample report on every page, CSV import, empty and broken data, demo mode, the no-credentials paths for AI, email, LinkedIn and PDF, alerts and schedules, the deck, and the safety checks (writes from other sites, the insights API, image loading, the setup wizard). No test needs the network.
GitHub Actions runs them on Linux, Windows and macOS, builds a deck from the sample and from the CSV, and runs `scripts/smoke_check.py`.

## Honest limits

- **LinkedIn calls are not covered by the automated tests.** They need a real ad account. The code follows LinkedIn's current documentation, and the tests check how requests are built, not live answers.
- **The CSV import holds totals only.** Audience breakdowns, creatives, lead form steps and video watch depth stay empty for a CSV report.
- **The app has no login and is made for one person on one computer.** Do not put it on a public address unless demo mode is on.
- **Schedules run only while the app is running.** There is no separate background worker.
- **Google Sheets and Google Slides export are not wired into the dashboard.** The code is in `src/`, needs your own Google OAuth app, and runs from the n8n workflow and the scheduled-report script. It is not covered by tests.
- **Docker, n8n and PDF export were not re-tested for version 2.1.0.** PDF export needs LibreOffice. The n8n workflow (`workflow.json`) still sends the fixed LinkedIn API version `202503` in its code nodes. LinkedIn supports each monthly version for about a year, so change that value before you use the workflow.
- **Benchmarks are rough 2026 averages**, not figures for your industry or region.
- **Money is shown in US dollars** as LinkedIn reports it.

## Roadmap

- [x] LinkedIn Marketing API integration (90+ metrics, 5 batches)
- [x] PowerPoint reports (40 to 60+ slides)
- [x] Interactive web dashboard (24 pages)
- [x] AI insights via Ollama, Claude or OpenAI
- [x] Email and Slack delivery
- [x] A/B testing with statistical significance
- [x] Budget optimizer and audience recommender
- [x] ROI calculator and funnel
- [x] What-if budget simulator
- [x] Scheduled report automation
- [x] Historical data and trend analysis
- [x] Docker support
- [x] CI on Linux, Windows and macOS
- [x] Sample data, CSV import and a read-only hosted demo
- [ ] Google Sheets and Slides export from the dashboard
- [ ] Login for shared use
- [ ] Custom branding (your own logo and colours in the dashboard)
- [ ] Custom AI model fine-tuning

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup, module structure and code style. The change history is in [CHANGELOG.md](CHANGELOG.md).

## License

MIT License. See [LICENSE](LICENSE).

---

Personal open-source project.

<p align="center">
  Built by <strong><a href="https://www.linkedin.com/in/niketjain">Niket Jain</a></strong><br/>
  Python | Flask | LinkedIn Marketing API | Chart.js | Ollama
</p>
