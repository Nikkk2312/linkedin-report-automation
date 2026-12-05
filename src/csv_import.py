"""
Build a report from a CSV or JSON file, with no LinkedIn account needed.

The CSV needs one row per campaign, or one row per campaign per month.
Column names are matched loosely: capitals, spaces and underscores do not
matter, and common other names work too ("Campaign Name", "Total Spent").

Required columns:  campaign, impressions, clicks
Optional columns:  spend, engagements, likes, comments, shares, follows,
                   reactions, leads, conversions, video_views,
                   video_completions, landing_page_clicks, type, status, geo,
                   start_date, month

When a ``month`` column is present ("2026-06" or "Jun 2026"), rows of the
same campaign are added up and also kept as that campaign's monthly trend.

Every problem raises ``ValueError`` with a plain message that names the row.
"""

import csv
import io
import json
import re
from datetime import datetime

REQUIRED = ('campaign', 'impressions', 'clicks')

# canonical field -> accepted column names (already lower-cased, words joined by "_")
COLUMN_ALIASES = {
    'campaign': ('campaign', 'campaign_name', 'name', 'display_name'),
    'campaign_id': ('campaign_id', 'id'),
    'campaign_type': ('type', 'campaign_type', 'objective', 'objective_type'),
    'status': ('status', 'campaign_status'),
    'geo_display': ('geo', 'geo_display', 'location', 'locations', 'country'),
    'start_date': ('start_date', 'campaign_start_date'),
    'month': ('month', 'period'),
    'impressions': ('impressions',),
    'clicks': ('clicks',),
    'cost_usd': ('spend', 'cost', 'cost_usd', 'total_spent', 'amount_spent', 'total_spend'),
    'engagements': ('engagements', 'total_engagements'),
    'likes': ('likes',),
    'comments': ('comments',),
    'shares': ('shares',),
    'follows': ('follows',),
    'reactions': ('reactions',),
    'one_click_leads': ('leads', 'one_click_leads'),
    'conversions': ('conversions',),
    'video_views': ('video_views', 'views'),
    'video_completions': ('video_completions', 'video_completes', 'completed_views'),
    'landing_page_clicks': ('landing_page_clicks',),
}

TEXT_FIELDS = ('campaign', 'campaign_id', 'campaign_type', 'status', 'geo_display',
               'start_date', 'month')
COUNT_FIELDS = ('impressions', 'clicks', 'engagements', 'likes', 'comments', 'shares',
                'follows', 'reactions', 'one_click_leads', 'conversions', 'video_views',
                'video_completions', 'landing_page_clicks')
MONEY_FIELDS = ('cost_usd',)

_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
_NUMBER_JUNK = re.compile(r'[,\s$%]|USD|usd')


def _decode(raw):
    """Bytes to text. Spreadsheet exports come as UTF-8 (with or without a BOM) or UTF-16."""
    if isinstance(raw, str):
        return raw.lstrip(chr(0xFEFF))
    for encoding in ('utf-8-sig', 'utf-16'):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode('latin-1')


def _canonical(header):
    key = re.sub(r'[^a-z0-9]+', '_', str(header or '').strip().lower()).strip('_')
    for field, names in COLUMN_ALIASES.items():
        if key in names:
            return field
    return None


def _number(text, field, row_no):
    """A number from one cell. Empty means 0. Anything unreadable is an error."""
    cleaned = _NUMBER_JUNK.sub('', str(text or ''))
    if cleaned in ('', '-'):
        return 0.0
    try:
        value = float(cleaned)
    except ValueError:
        raise ValueError(f'Row {row_no}: {field} "{text}" is not a number.') from None
    if value < 0 or value != value or value in (float('inf'), float('-inf')):
        raise ValueError(f'Row {row_no}: {field} "{text}" must be zero or more.')
    return value


def _month(text, row_no):
    """Return (sort key, 'Jun 2026') for a month cell."""
    raw = str(text or '').strip()
    for pattern in ('%Y-%m', '%Y-%m-%d', '%Y/%m', '%Y/%m/%d', '%b %Y', '%B %Y', '%b-%Y', '%b-%y'):
        try:
            d = datetime.strptime(raw, pattern)
            return d.year * 12 + d.month, f'{_MONTHS[d.month - 1]} {d.year}'
        except ValueError:
            continue
    raise ValueError(f'Row {row_no}: cannot read the month "{raw}". '
                     'Use a form like 2026-06 or Jun 2026.')


def report_from_csv(raw, account_name='', report_date=None):
    """Turn CSV text (or bytes) into a report dict the dashboard and deck can use."""
    text = _decode(raw)
    if not text.strip():
        raise ValueError('The file is empty.')

    first_line = text.lstrip().splitlines()[0]
    delimiter = max((',', ';', '\t'), key=first_line.count)
    rows = [r for r in csv.reader(io.StringIO(text.lstrip()), delimiter=delimiter)
            if any(str(cell).strip() for cell in r)]
    if not rows:
        raise ValueError('The file is empty.')

    columns = {}
    for position, header in enumerate(rows[0]):
        field = _canonical(header)
        if field and field not in columns:
            columns[field] = position
    missing = [f for f in REQUIRED if f not in columns]
    if missing:
        raise ValueError(
            'The CSV needs these columns: campaign, impressions, clicks. '
            f'Missing: {", ".join(missing)}. '
            f'Found: {", ".join(str(h).strip() for h in rows[0]) or "nothing"}.')
    if len(rows) < 2:
        raise ValueError('The file has a header row but no campaign rows.')

    campaigns = {}
    order = []
    for row_no, row in enumerate(rows[1:], start=2):
        def cell(field):
            position = columns.get(field)
            return row[position].strip() if position is not None and position < len(row) else ''

        name = cell('campaign')
        if not name:
            raise ValueError(f'Row {row_no}: the campaign name is empty.')
        camp = campaigns.get(name)
        if camp is None:
            camp = {'name': name, 'display_name': name, '_months': {}}
            for field in COUNT_FIELDS:
                camp[field] = 0
            camp['cost_usd'] = 0.0
            campaigns[name] = camp
            order.append(name)

        for field in ('campaign_id', 'campaign_type', 'status', 'geo_display', 'start_date'):
            value = cell(field)
            if value and not camp.get(field):
                camp[field] = value

        values = {}
        for field in COUNT_FIELDS:
            values[field] = int(round(_number(cell(field), field, row_no)))
            camp[field] += values[field]
        values['cost_usd'] = _number(cell('cost_usd'), 'spend', row_no)
        camp['cost_usd'] += values['cost_usd']

        if 'month' in columns and cell('month'):
            key, label = _month(cell('month'), row_no)
            slot = camp['_months'].setdefault(
                key, {'month': label, 'impressions': 0, 'clicks': 0, 'cost': 0.0, 'engagements': 0})
            slot['impressions'] += values['impressions']
            slot['clicks'] += values['clicks']
            slot['cost'] += values['cost_usd']
            slot['engagements'] += values['engagements']

    result = []
    for number, name in enumerate(order, start=1):
        camp = campaigns[name]
        months = camp.pop('_months')
        camp['id'] = str(camp.pop('campaign_id', '') or f'csv-{number}')
        camp['campaign_type'] = camp.get('campaign_type') or 'Other'
        camp['status'] = (camp.get('status') or 'UNKNOWN').upper()
        camp['geo_display'] = camp.get('geo_display') or ''
        camp['start_date'] = camp.get('start_date') or None
        camp['cost_usd'] = round(camp['cost_usd'], 2)
        camp['monthly_trends'] = [dict(months[k], cost=round(months[k]['cost'], 2))
                                  for k in sorted(months)]
        result.append(camp)

    return {
        'account_name': account_name or 'Imported from CSV',
        'source': 'csv',
        'report_date': report_date or datetime.now().strftime('%d-%m-%Y'),
        'campaigns': result,
    }


def report_from_json(raw):
    """Check a JSON report file. It must be an object with a list of campaigns."""
    text = _decode(raw)
    if not text.strip():
        raise ValueError('The file is empty.')
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f'The file is not valid JSON: {exc}') from None
    if not isinstance(data, dict) or not isinstance(data.get('campaigns'), list):
        raise ValueError('The JSON file needs a top-level "campaigns" list. '
                         'See samples/demo_report.json for the shape.')
    if not [c for c in data['campaigns'] if isinstance(c, dict)]:
        raise ValueError('The JSON file has no campaigns in it.')
    if not data.get('report_date'):
        data['report_date'] = datetime.now().strftime('%d-%m-%Y')
    return data


def report_from_upload(filename, raw, account_name=''):
    """Pick the right reader from the file name."""
    lower = str(filename or '').lower()
    if lower.endswith('.json'):
        return report_from_json(raw)
    if lower.endswith(('.csv', '.tsv', '.txt')):
        return report_from_csv(raw, account_name=account_name)
    raise ValueError('Please choose a .csv or .json file.')
