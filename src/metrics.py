"""One place for metric maths and data clean-up.

Every consumer (web dashboard, PowerPoint deck, HTML report, CSV export) reads
report data through ``normalize_report`` so they all show the same numbers.

Rules:
- Counts and money are always numbers (missing or broken values become 0).
- Ratios are worked out again from the raw counts, so a file that carries only
  impressions, clicks and spend still gets CTR, CPC, CPM and the rest.
- A ratio that cannot be worked out (for example CPC with zero clicks) is
  ``None``. It is shown as "N/A", never as a made-up zero.
"""

import copy
import math
import re

# Whole-number counters reported per campaign.
COUNT_FIELDS = (
    'impressions', 'clicks', 'engagements', 'likes', 'reactions', 'comments',
    'shares', 'follows', 'landing_page_clicks', 'company_page_clicks',
    'other_engagements', 'conversions', 'one_click_leads', 'video_views',
    'video_completions', 'video_first_quartile', 'video_midpoint',
    'video_third_quartile', 'full_screen_plays',
    'viral_impressions', 'viral_clicks', 'viral_likes', 'viral_comments',
    'viral_shares', 'viral_follows', 'viral_reactions',
    'viral_total_engagements', 'viral_landing_page_clicks',
    'viral_company_page_clicks', 'viral_other_engagements',
    'viral_conversions', 'viral_one_click_leads', 'viral_video_views',
    'viral_video_completions',
    'one_click_lead_form_opens', 'qualified_leads', 'valid_work_email_leads',
    'talent_leads', 'lead_gen_mail_contact_shares',
    'lead_gen_mail_interested_clicks', 'appointments_scheduled',
    'sends', 'opens', 'text_url_clicks', 'action_clicks', 'ad_unit_clicks',
    'headline_clicks', 'headline_impressions',
    'post_click_conversions', 'post_view_conversions', 'job_applications',
    'job_apply_clicks', 'registrations',
    'document_completions', 'document_first_quartile', 'document_midpoint',
    'document_third_quartile', 'download_clicks',
    'video_starts', 'video_watch_time', 'average_dwell_time',
    'comment_likes', 'subscription_clicks', 'event_views', 'event_watch_time',
)

# Money and other decimal values.
DECIMAL_FIELDS = (
    'cost_usd', 'cost_in_local_currency', 'conversion_value_local',
    'cost_per_qualified_lead', 'average_video_watch_time',
)

# Ratios worked out from the counts above.
DERIVED_FIELDS = (
    'ctr', 'cpc', 'cpm', 'cost_per_engagement', 'engagement_rate',
    'cost_per_lead', 'conversion_rate', 'viral_amplification_rate',
    'frequency', 'video_view_rate', 'video_completion_rate',
    'lead_form_conversion_rate', 'open_rate',
)

# Older exports and hand-made files sometimes use these names.
ALIASES = {
    'oneClickLeads': 'one_click_leads',
    'leads': 'one_click_leads',
    'totalEngagements': 'engagements',
    'total_engagements': 'engagements',
    'costInUsd': 'cost_usd',
    'cost': 'cost_usd',
    'spend': 'cost_usd',
    'landingPageClicks': 'landing_page_clicks',
    'videoViews': 'video_views',
    'type': 'campaign_type',
}

DEMOGRAPHIC_PIVOTS = (
    ('MEMBER_INDUSTRY', 'Industry'),
    ('MEMBER_SENIORITY', 'Seniority'),
    ('MEMBER_JOB_FUNCTION', 'Job Function'),
    ('MEMBER_JOB_TITLE', 'Job Title'),
    ('MEMBER_COMPANY_SIZE', 'Company Size'),
    ('MEMBER_COMPANY', 'Company'),
    ('MEMBER_REGION_V2', 'Region'),
    ('MEMBER_COUNTRY_V2', 'Country'),
)

_NUMBER_JUNK = re.compile(r'[,\s$%]|USD|usd')


def to_number(value, default=0.0):
    """Turn anything into a float. Bad or missing values give ``default``.

    Accepts numbers and number-like text such as "1,234", "$12.50" or "0.8%".
    Negative, infinite and not-a-number values are treated as bad input.
    """
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = _NUMBER_JUNK.sub('', str(value))
        if not text:
            return default
        try:
            number = float(text)
        except ValueError:
            return default
    if math.isnan(number) or math.isinf(number) or number < 0:
        return default
    return number


def clean_text(value, default=''):
    """Text that is safe to show anywhere, including inside page scripts.

    Angle brackets are dropped so a name can never be read as HTML.
    """
    if value in (None, ''):
        return default
    text = str(value).replace('<', '').replace('>', '').strip()
    return text or default


def to_count(value):
    """Turn anything into a whole number that is zero or more."""
    return int(round(to_number(value, 0.0)))


def safe_div(numerator, denominator, scale=1.0):
    """Divide, or return ``None`` when the bottom number is zero."""
    if not denominator:
        return None
    return numerator / denominator * scale


def _clean_list(value):
    """Keep only the dict entries of a list. Anything else becomes []."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _clean_breakdown(value):
    rows = []
    for item in _clean_list(value):
        row = dict(item)
        row['name'] = clean_text(row.get('name') or row.get('displayName'), 'Unknown')
        row['impressions'] = to_count(row.get('impressions'))
        row['clicks'] = to_count(row.get('clicks'))
        row['cost'] = to_number(row.get('cost'))
        rows.append(row)
    return rows


def normalize_campaign(campaign, index=0):
    """Return a cleaned copy of one campaign with every metric filled in."""
    source = campaign if isinstance(campaign, dict) else {}
    c = copy.deepcopy(source)

    for old, new in ALIASES.items():
        if c.get(new) in (None, '') and c.get(old) not in (None, ''):
            c[new] = c[old]

    # Identity and labels.
    cid = c.get('id')
    c['id'] = clean_text(cid).replace('/', '-') or f'campaign-{index + 1}'
    name = c.get('name')
    display = c.get('display_name')
    name = clean_text(name)
    display = clean_text(display)
    c['name'] = name or display or f'Campaign {index + 1}'
    c['display_name'] = display or c['name']
    c['campaign_type'] = clean_text(c.get('campaign_type'), 'Other')
    c['status'] = clean_text(c.get('status'), 'UNKNOWN')
    c['geo_display'] = clean_text(c.get('geo_display'))
    c['start_date'] = c.get('start_date') or None

    # Raw numbers.
    for field in COUNT_FIELDS:
        c[field] = to_count(c.get(field))
    for field in DECIMAL_FIELDS:
        c[field] = to_number(c.get(field))

    imp = c['impressions']
    clicks = c['clicks']
    eng = c['engagements']
    cost = c['cost_usd']
    leads = c['one_click_leads']

    # Ratios, always from the raw counts so every screen agrees.
    c['ctr'] = safe_div(clicks, imp, 100)
    c['engagement_rate'] = safe_div(eng, imp, 100)
    c['cpc'] = safe_div(cost, clicks) if cost else None
    c['cpm'] = safe_div(cost, imp, 1000) if cost else None
    c['cost_per_engagement'] = safe_div(cost, eng) if cost else None
    c['cost_per_lead'] = safe_div(cost, leads) if cost else None
    c['conversion_rate'] = safe_div(c['conversions'], clicks, 100)
    c['viral_amplification_rate'] = round(safe_div(c['viral_impressions'], imp, 100) or 0, 2)
    c['video_view_rate'] = round(safe_div(c['video_views'], imp, 100) or 0, 2)
    c['video_completion_rate'] = round(
        safe_div(c['video_completions'], c['video_views'], 100) or 0, 2)
    c['lead_form_conversion_rate'] = round(
        safe_div(leads, c['one_click_lead_form_opens'], 100) or 0, 2)
    c['open_rate'] = round(safe_div(c['opens'], c['sends'], 100) or 0, 2)
    c['frequency'] = round(to_number(c.get('frequency')), 2)

    # Nested lists.
    months = []
    for item in _clean_list(c.get('monthly_trends')):
        row = dict(item)
        row['month'] = clean_text(row.get('month'), 'Unknown')
        row['impressions'] = to_count(row.get('impressions'))
        row['clicks'] = to_count(row.get('clicks'))
        row['cost'] = to_number(row.get('cost'))
        row['engagements'] = to_count(row.get('engagements'))
        row['ctr'] = safe_div(row['clicks'], row['impressions'], 100)
        months.append(row)
    c['monthly_trends'] = months

    creatives = []
    for n, item in enumerate(_clean_list(c.get('creatives'))):
        row = dict(item)
        rid = row.get('id')
        row['id'] = clean_text(rid) or f'creative-{n + 1}'
        row['name'] = clean_text(row.get('name'), f'Creative {n + 1}')
        row['impressions'] = to_count(row.get('impressions'))
        row['clicks'] = to_count(row.get('clicks'))
        row['ctr'] = safe_div(row['clicks'], row['impressions'], 100)
        row['image_url'] = row.get('image_url') or None
        creatives.append(row)
    c['creatives'] = creatives

    demographics = {}
    raw_demo = c.get('demographics')
    if isinstance(raw_demo, dict):
        for pivot, entries in raw_demo.items():
            rows = []
            for item in _clean_list(entries):
                row = dict(item)
                label = row.get('displayName') or row.get('name') or row.get('pivotValue')
                row['displayName'] = clean_text(label, 'Unknown')
                row['impressions'] = to_count(row.get('impressions'))
                row['clicks'] = to_count(row.get('clicks'))
                rows.append(row)
            if rows:
                demographics[str(pivot)] = rows
    c['demographics'] = demographics

    c['device_breakdown'] = _clean_breakdown(c.get('device_breakdown'))
    c['serving_location'] = _clean_breakdown(c.get('serving_location'))
    geo_urns = c.get('geo_urns')
    c['geo_urns'] = geo_urns if isinstance(geo_urns, list) else []
    return c


def normalize_report(data):
    """Return a cleaned copy of a whole report dict.

    Anything that is not a usable report (for example a list or a string)
    becomes an empty report, so callers never have to guard against it.
    """
    source = data if isinstance(data, dict) else {}
    report = {k: v for k, v in source.items() if k != 'campaigns'}
    raw = source.get('campaigns')
    if not isinstance(raw, list):
        raw = []
    report['campaigns'] = [
        normalize_campaign(c, i) for i, c in enumerate(raw) if isinstance(c, dict)
    ]
    report['report_date'] = clean_text(source.get('report_date'))
    report['account_name'] = clean_text(source.get('account_name'))
    return report


def aggregate(campaigns):
    """Totals and overall ratios for a list of normalized campaigns."""
    def total(field):
        return sum(to_number(c.get(field)) for c in campaigns)

    total_imp = int(total('impressions'))
    total_clicks = int(total('clicks'))
    total_spend = total('cost_usd')
    total_eng = int(total('engagements'))
    total_leads = int(total('one_click_leads'))
    # Cost per lead uses only the spend of campaigns that brought leads.
    # Dividing all spend by the leads would charge video or traffic
    # campaigns to the lead form.
    lead_spend = sum(to_number(c.get('cost_usd')) for c in campaigns
                     if to_number(c.get('one_click_leads')) > 0)
    total_conv = int(total('conversions'))
    return {
        'total_imp': total_imp,
        'total_clicks': total_clicks,
        'total_spend': total_spend,
        'total_eng': total_eng,
        'total_likes': int(total('likes')),
        'total_comments': int(total('comments')),
        'total_shares': int(total('shares')),
        'total_follows': int(total('follows')),
        'total_video': int(total('video_views')),
        'total_leads': total_leads,
        'total_conversions': total_conv,
        'total_viral': int(total('viral_impressions')),
        # Overall ratios use the summed counts, never an average of ratios.
        'overall_ctr': safe_div(total_clicks, total_imp, 100) or 0,
        'overall_cpc': (safe_div(total_spend, total_clicks) or 0) if total_spend else 0,
        'overall_cpm': (safe_div(total_spend, total_imp, 1000) or 0) if total_spend else 0,
        'eng_rate': safe_div(total_eng, total_imp, 100) or 0,
        'lead_spend': lead_spend,
        'cost_per_lead': (safe_div(lead_spend, total_leads) or 0) if lead_spend else 0,
        'campaign_count': len(campaigns),
    }


def merge_demographics(campaigns, pivot):
    """Add up one demographic pivot across campaigns, biggest first."""
    merged = {}
    for c in campaigns:
        for entry in (c.get('demographics') or {}).get(pivot, []):
            name = entry.get('displayName') or 'Unknown'
            slot = merged.setdefault(name, {'impressions': 0, 'clicks': 0})
            slot['impressions'] += to_count(entry.get('impressions'))
            slot['clicks'] += to_count(entry.get('clicks'))
    rows = []
    for name, vals in merged.items():
        ctr = safe_div(vals['clicks'], vals['impressions'], 100) or 0
        rows.append({'name': name, 'impressions': vals['impressions'],
                     'clicks': vals['clicks'], 'ctr': round(ctr, 2)})
    rows.sort(key=lambda r: r['impressions'], reverse=True)
    return rows


def count_metrics():
    """How many metrics the report schema carries (used by docs and tests)."""
    return len(COUNT_FIELDS) + len(DECIMAL_FIELDS) + len(DERIVED_FIELDS)


def display_copy(campaign):
    """A copy of a normalized campaign that is safe for templates and charts.

    Ratios that could not be worked out (``None``) become 0, because the
    dashboard templates and chart code expect plain numbers. The
    ``*_available`` flags say which ratios are real, so a page can print
    "N/A" instead of a misleading zero.
    """
    c = dict(campaign)
    for field in DERIVED_FIELDS:
        c[field + '_available'] = c.get(field) is not None
        if c.get(field) is None:
            c[field] = 0
    c['monthly_trends'] = [dict(m, ctr=m.get('ctr') or 0) for m in c.get('monthly_trends') or []]
    c['creatives'] = [dict(cr, ctr=cr.get('ctr') or 0) for cr in c.get('creatives') or []]
    return c


def display_campaigns(campaigns):
    """``display_copy`` for a whole list."""
    return [display_copy(c) for c in campaigns or []]
_MONTH_NUMBERS = {name: number for number, name in enumerate(
    ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), start=1)}

TREND_GRANULARITIES = ('monthly', 'quarterly', 'all_time')


def month_sort_key(label):
    """Sort key for period labels such as "Nov 2026" or "Q4 2026".

    Labels that cannot be read sort first and keep their original order.
    """
    parts = str(label or '').split()
    if len(parts) == 2 and parts[1].isdigit():
        head = parts[0].lower()
        if head[:3] in _MONTH_NUMBERS:
            return int(parts[1]) * 12 + _MONTH_NUMBERS[head[:3]]
        if len(head) == 2 and head[0] == 'q' and head[1] in '1234':
            return int(parts[1]) * 12 + int(head[1]) * 3
    return -1


def _quarter_label(label):
    parts = str(label or '').split()
    if len(parts) == 2 and parts[1].isdigit() and parts[0][:3].lower() in _MONTH_NUMBERS:
        month = _MONTH_NUMBERS[parts[0][:3].lower()]
        return f'Q{(month - 1) // 3 + 1} {parts[1]}'
    return None


def regroup_trends(campaigns, granularity='monthly'):
    """Regroup each campaign's monthly trend rows in place.

    "monthly" keeps the rows as they are, "quarterly" adds the months of a
    quarter together, and "all_time" drops the trend so the report shows
    one figure for the whole period. Anything else is treated as monthly.
    """
    if granularity not in ('quarterly', 'all_time'):
        return campaigns
    for camp in campaigns or []:
        if not isinstance(camp, dict):
            continue
        if granularity == 'all_time':
            camp['monthly_trends'] = []
            continue
        quarters = {}
        order = []
        for row in _clean_list(camp.get('monthly_trends')):
            label = _quarter_label(row.get('month')) or str(row.get('month') or 'Unknown')
            if label not in quarters:
                quarters[label] = {'month': label, 'impressions': 0, 'clicks': 0,
                                   'cost': 0.0, 'engagements': 0}
                order.append(label)
            slot = quarters[label]
            slot['impressions'] += to_count(row.get('impressions'))
            slot['clicks'] += to_count(row.get('clicks'))
            slot['cost'] += to_number(row.get('cost'))
            slot['engagements'] += to_count(row.get('engagements'))
        order.sort(key=month_sort_key)
        camp['monthly_trends'] = [dict(quarters[label], cost=round(quarters[label]['cost'], 2))
                                  for label in order]
    return campaigns
