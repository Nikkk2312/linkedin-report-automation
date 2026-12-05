#!/usr/bin/env python3
"""Build the bundled sample report: samples/demo_report.json.

Everything here is made up. No number, name or id comes from a real ad
account. The data is built from fixed totals and fixed weights, so running the
script again gives the same file.

Usage:
    python scripts/make_sample_data.py
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, 'samples')
CREATIVE_DIR = os.path.join(SAMPLES, 'creatives')

ACCOUNT_NAME = 'Fictional Sample Co (made-up demo data)'
REPORT_DATE = '30-11-2026'
DATE_RANGE = {'start': '2026-06-01', 'end': '2026-11-30'}
MONTHS = ['Jun 2026', 'Jul 2026', 'Aug 2026', 'Sep 2026', 'Oct 2026', 'Nov 2026']


def split(total, weights):
    """Split a whole number by weights so the parts add up exactly."""
    weight_sum = float(sum(weights))
    raw = [total * w / weight_sum for w in weights]
    parts = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: raw[i] - parts[i], reverse=True)
    for i in order[:total - sum(parts)]:
        parts[i] += 1
    return parts


def split_money(total, weights):
    cents = split(int(round(total * 100)), weights)
    return [c / 100 for c in cents]


INDUSTRIES = ['Software Development', 'Financial Technology', 'Health Care',
              'Higher Education', 'Retail', 'Manufacturing', 'Telecommunications',
              'Banking', 'Insurance', 'Logistics', 'Media Production', 'Renewable Energy']
SENIORITIES = ['Senior', 'Manager', 'Entry', 'Director', 'VP', 'CXO', 'Owner',
               'Partner', 'Training', 'Unpaid']
FUNCTIONS = ['Marketing', 'Sales', 'Engineering', 'Information Technology',
             'Operations', 'Finance', 'Business Development', 'Product Management',
             'Human Resources', 'Education']
TITLES = ['Marketing Manager', 'Software Engineer', 'Sales Manager', 'Product Manager',
          'Chief Executive Officer', 'Data Analyst', 'Operations Manager',
          'Account Executive', 'Head of Marketing', 'Chief Technology Officer']
SIZES = ['1,001 - 5,000', '201 - 500', '51 - 200', '10,001+', '501 - 1,000',
         '11 - 50', '5,001 - 10,000', '2 - 10']
COMPANIES = ['Sample Company %s' % letter for letter in 'ABCDEFGHIJKL']
REGIONS = ['New York City Area', 'San Francisco Bay Area', 'Greater Toronto Area',
           'London Area', 'Greater Chicago Area', 'Greater Boston',
           'Greater Seattle Area', 'Greater Manchester Area', 'Sydney Area', 'Berlin Area']
COUNTRIES = ['United States', 'Canada', 'United Kingdom', 'Germany', 'Australia',
             'Netherlands', 'Singapore', 'France']

PIVOTS = [
    ('MEMBER_INDUSTRY', INDUSTRIES, 'industry'),
    ('MEMBER_SENIORITY', SENIORITIES, 'seniority'),
    ('MEMBER_JOB_FUNCTION', FUNCTIONS, 'function'),
    ('MEMBER_JOB_TITLE', TITLES, 'title'),
    ('MEMBER_COMPANY_SIZE', SIZES, 'size'),
    ('MEMBER_COMPANY', COMPANIES, 'organization'),
    ('MEMBER_REGION_V2', REGIONS, 'region'),
    ('MEMBER_COUNTRY_V2', COUNTRIES, 'country'),
]

# Share of impressions LinkedIn would attribute to named demographic values.
COVERAGE = {'MEMBER_INDUSTRY': 0.86, 'MEMBER_SENIORITY': 0.93, 'MEMBER_JOB_FUNCTION': 0.90,
            'MEMBER_JOB_TITLE': 0.38, 'MEMBER_COMPANY_SIZE': 0.88, 'MEMBER_COMPANY': 0.12,
            'MEMBER_REGION_V2': 0.74, 'MEMBER_COUNTRY_V2': 0.97}


# For these two, only the four biggest groups trade places between campaigns,
# so small groups such as "Unpaid" or "2 - 10" never end up on top.
STABLE_TAIL = ('MEMBER_SENIORITY', 'MEMBER_COMPANY_SIZE')


def weights_for(count, tilt, head=None):
    """A falling weight curve. ``tilt`` moves the order around per campaign.

    With ``head`` set, only the first ``head`` weights are rotated.
    """
    base = [1.0 / (i + 1.6) for i in range(count)]
    if not tilt:
        return base
    span = min(head or count, count)
    shift = tilt % span
    return base[shift:span] + base[:shift] + base[span:]


def demographics(impressions, clicks, tilt):
    result = {}
    for pivot, names, kind in PIVOTS:
        w = weights_for(len(names), tilt if pivot != 'MEMBER_COUNTRY_V2' else 0,
                        head=4 if pivot in STABLE_TAIL else None)
        imp_parts = split(int(impressions * COVERAGE[pivot]), w)
        # Senior audiences click a little more: tilt the click weights.
        click_w = [x * (1.0 + 0.08 * (i % 4)) for i, x in enumerate(w)]
        clk_parts = split(int(clicks * COVERAGE[pivot]), click_w)
        rows = []
        for i, name in enumerate(names):
            rows.append({'pivotValue': 'sample:%s:%d' % (kind, i + 1),
                         'impressions': imp_parts[i], 'clicks': clk_parts[i],
                         'displayName': name})
        rows.sort(key=lambda r: r['impressions'], reverse=True)
        result[pivot] = rows
    return result


def campaign(spec, number):
    imp, clicks, cost = spec['impressions'], spec['clicks'], spec['cost_usd']
    month_names = MONTHS[-len(spec['month_weights']):]
    m_imp = split(imp, spec['month_weights'])
    m_clk = split(clicks, spec['month_weights'])
    m_cost = split_money(cost, spec['month_weights'])
    m_eng = split(spec['engagements'], spec['month_weights'])
    monthly = [{'month': month_names[i], 'impressions': m_imp[i], 'clicks': m_clk[i],
                'cost': m_cost[i], 'engagements': m_eng[i]} for i in range(len(month_names))]

    cr_w = spec['creative_weights']
    c_imp = split(imp, cr_w)
    c_clk = split(clicks, [w * (1.15 - 0.1 * i) for i, w in enumerate(cr_w)])
    creatives = []
    for i, label in enumerate(spec['creatives']):
        image_no = (number * 2 + i) % 6 + 1
        creatives.append({'id': 'sample-creative-%d%d' % (number, i + 1), 'name': label,
                          'impressions': c_imp[i], 'clicks': c_clk[i],
                          'image_url': 'samples/creatives/creative-%02d.png' % image_no})

    d_imp = split(imp, [46, 43, 11])
    d_clk = split(clicks, [41, 50, 9])
    d_cost = split_money(cost, [44, 46, 10])
    devices = [{'name': n, 'impressions': d_imp[i], 'clicks': d_clk[i], 'cost': d_cost[i]}
               for i, n in enumerate(['MOBILE_APP', 'DESKTOP_WEB', 'MOBILE_WEB'])]
    s_imp = split(imp, [91, 9])
    s_clk = split(clicks, [94, 6])
    s_cost = split_money(cost, [92, 8])
    serving = [{'name': n, 'impressions': s_imp[i], 'clicks': s_clk[i], 'cost': s_cost[i]}
               for i, n in enumerate(['ON_SITE', 'OFF_SITE'])]

    row = {
        'id': 'sample-%d' % (1000 + number),
        'name': 'Sample: %s' % spec['name'],
        'display_name': spec['name'],
        'campaign_type': spec['type'],
        'status': spec.get('status', 'ACTIVE'),
        'start_date': spec['start_date'],
        'geo_urns': [],
        'geo_display': spec['geo'],
        'impressions': imp, 'clicks': clicks, 'cost_usd': cost,
        'cost_in_local_currency': cost,
        'engagements': spec['engagements'],
        'frequency': spec.get('frequency', 0),
        'monthly_trends': monthly,
        'creatives': creatives,
        'demographics': demographics(imp, clicks, number),
        'device_breakdown': devices,
        'serving_location': serving,
    }
    row.update(spec.get('extra', {}))
    # A like is one kind of reaction, so count reactions (not likes) here.
    social = sum(row.get(k, 0) for k in ('reactions', 'comments', 'shares', 'follows'))
    row['other_engagements'] = max(row['engagements'] - clicks - social, 0)
    return row


SPECS = [
    {'name': 'Brand Awareness Video', 'type': 'Brand Awareness', 'geo': 'US, Canada',
     'start_date': '2026-06-01', 'impressions': 480000, 'clicks': 2160, 'cost_usd': 9600.00,
     'engagements': 7900, 'frequency': 3.4, 'month_weights': [14, 17, 19, 18, 17, 15],
     'creatives': ['Product film, 30 seconds', 'Founder story, 15 seconds',
                   'Customer quote cut', 'Feature teaser'],
     'creative_weights': [40, 28, 20, 12],
     'extra': {'likes': 1450, 'reactions': 1620, 'comments': 96, 'shares': 148, 'follows': 310,
               'landing_page_clicks': 1730, 'company_page_clicks': 430, 'video_starts': 410000, 'video_views': 152000, 'video_first_quartile': 98000,
               'video_midpoint': 61000, 'video_third_quartile': 44000,
               'video_completions': 33500, 'full_screen_plays': 2150,
               'viral_impressions': 21400, 'viral_clicks': 118, 'viral_total_engagements': 640,
               'viral_likes': 205, 'viral_comments': 14, 'viral_shares': 23,
               'viral_video_views': 6400}},
    {'name': 'Lead Gen Ebook Form', 'type': 'Lead Generation', 'geo': 'UK',
     'start_date': '2026-06-15', 'impressions': 126000, 'clicks': 1008, 'cost_usd': 8820.00,
     'engagements': 1640, 'frequency': 2.6, 'month_weights': [8, 18, 20, 19, 18, 17],
     'creatives': ['Ebook cover, blue', 'Ebook cover, dark', 'Checklist preview'],
     'creative_weights': [48, 32, 20],
     'extra': {'likes': 240, 'reactions': 262, 'comments': 31, 'shares': 22, 'follows': 64,
               'landing_page_clicks': 705, 'company_page_clicks': 87, 'one_click_lead_form_opens': 590, 'one_click_leads': 189, 'qualified_leads': 71,
               'valid_work_email_leads': 142,
               'document_first_quartile': 9800, 'document_midpoint': 6300,
               'document_third_quartile': 4100, 'document_completions': 2750,
               'download_clicks': 610}},
    {'name': 'Webinar Sign-ups', 'type': 'Website Conversions', 'geo': 'Germany, Netherlands',
     'start_date': '2026-07-06', 'impressions': 214000, 'clicks': 1498, 'cost_usd': 7490.00,
     'engagements': 2330, 'frequency': 2.9, 'month_weights': [16, 22, 23, 21, 18],
     'creatives': ['Speaker line-up card', 'Agenda carousel', 'Countdown banner'],
     'creative_weights': [45, 35, 20],
     'extra': {'likes': 388, 'reactions': 415, 'comments': 44, 'shares': 61, 'follows': 92,
               'landing_page_clicks': 1290, 'company_page_clicks': 118, 'conversions': 212, 'post_click_conversions': 171, 'post_view_conversions': 41,
               'registrations': 212}},
    {'name': 'Thought Leadership Posts', 'type': 'Engagement', 'geo': 'US',
     'start_date': '2026-08-03', 'impressions': 96500, 'clicks': 1255, 'cost_usd': 2895.00,
     'engagements': 3474, 'frequency': 2.1, 'month_weights': [22, 26, 27, 25],
     'creatives': ['Opinion post on planning', 'Chart of the week', 'Short how-to post'],
     'creative_weights': [42, 33, 25],
     'extra': {'likes': 1120, 'reactions': 1204, 'comments': 214, 'shares': 187, 'follows': 420,
               'landing_page_clicks': 640, 'company_page_clicks': 315, 'viral_impressions': 18300, 'viral_clicks': 242, 'viral_total_engagements': 905,
               'viral_likes': 388, 'viral_comments': 52, 'viral_shares': 61}},
    {'name': 'Event Invite Messages', 'type': 'Website Visits', 'geo': 'Australia, Singapore',
     'start_date': '2026-10-05', 'impressions': 24000, 'clicks': 1166, 'cost_usd': 4320.00,
     'engagements': 1166, 'frequency': 1.0, 'month_weights': [55, 45], 'status': 'PAUSED',
     'creatives': ['Invite message, short', 'Invite message, with agenda'],
     'creative_weights': [58, 42],
     'extra': {'sends': 24000, 'opens': 12960, 'action_clicks': 842, 'text_url_clicks': 324,
               'landing_page_clicks': 1166}},
]


def build():
    campaigns = [campaign(spec, i + 1) for i, spec in enumerate(SPECS)]
    return {
        'account_name': ACCOUNT_NAME,
        'is_sample_data': True,
        'report_date': REPORT_DATE,
        'date_range': DATE_RANGE,
        'campaigns': campaigns,
    }


def make_creative_images():
    """Draw six flat placeholder images so no outside image host is needed."""
    from PIL import Image, ImageDraw, ImageFont
    os.makedirs(CREATIVE_DIR, exist_ok=True)
    palette = [((10, 102, 194), (0, 75, 135)), ((5, 122, 66), (3, 84, 46)),
               ((245, 166, 35), (196, 122, 12)), ((86, 63, 163), (58, 41, 115)),
               ((204, 28, 57), (140, 18, 38)), ((52, 73, 94), (33, 47, 61))]
    try:
        big = ImageFont.load_default(size=44)
        small = ImageFont.load_default(size=24)
    except TypeError:  # older Pillow
        big = small = ImageFont.load_default()
    for i, (main, dark) in enumerate(palette, start=1):
        img = Image.new('RGB', (800, 800), main)
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 560, 800, 800], fill=dark)
        draw.ellipse([520, 90, 760, 330], fill=dark)
        draw.rectangle([60, 120, 420, 150], fill=(255, 255, 255))
        draw.rectangle([60, 180, 340, 200], fill=(255, 255, 255))
        draw.text((60, 610), 'Sample creative %d' % i, fill=(255, 255, 255), font=big)
        draw.text((60, 680), 'Made-up image for the demo', fill=(255, 255, 255), font=small)
        img.save(os.path.join(CREATIVE_DIR, 'creative-%02d.png' % i), optimize=True)


def main():
    os.makedirs(SAMPLES, exist_ok=True)
    make_creative_images()
    out = os.path.join(SAMPLES, 'demo_report.json')
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(build(), f, indent=1)
        f.write('\n')
    print(out)


if __name__ == '__main__':
    sys.exit(main())
