"""
LinkedIn Ad Campaign Report Generator
Generates a professional PPTX report with executive summary, cost analysis,
engagement breakdown, monthly trends, creative rankings, and demographic insights.
"""

import json
import sys
import os
import math
import requests
from datetime import datetime
from io import BytesIO
from collections import defaultdict

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.chart import XL_CHART_TYPE
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor

from .config import (
    SLIDE_WIDTH, SLIDE_HEIGHT, CLR_LINKEDIN_BLUE, CLR_ACCENT_DARK, CLR_ORANGE,
    CLR_BLACK, CLR_WHITE, CLR_ROW_LIGHT, CLR_BORDER, CLR_DARK_GRAY,
    CLR_SUBTLE_GRAY, CLR_LIGHT_GRAY, CLR_SUCCESS_GREEN, CLR_DANGER_RED,
    FONT_NAME, FONT_SIZE_TITLE, FONT_SIZE_HEADING, FONT_SIZE_BODY,
    FONT_SIZE_SMALL, FONT_SIZE_CAPTION, CTR_BENCHMARKS,
    LOGO_LEFT, LOGO_TOP, LOGO_WIDTH, LOGO_HEIGHT,
)
from .pptx_helpers import (
    set_cell_border, set_cell_fill, set_cell_text, add_logo, add_slide_bg,
    add_accent_bar, add_top_line, add_top_band, add_orange_accent,
    add_heading, add_hyperlink,
)
from .formatters import (
    format_number, format_ctr, calc_ctr_value, format_date_ordinal,
    abbreviate_number, format_currency, format_percentage,
)


_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Image formats PowerPoint can embed.
_IMAGE_FORMATS = {'PNG', 'JPEG', 'GIF', 'BMP', 'TIFF'}


def _remote_images_allowed():
    """Creative images on the web are fetched unless REPORT_FETCH_IMAGES=false."""
    return os.environ.get('REPORT_FETCH_IMAGES', 'true').strip().lower() != 'false'


def download_image(url, timeout=10):
    """Load a creative image and return (BytesIO, width, height), or None.

    ``url`` may be an http(s) address or a path inside the project folder
    (the bundled sample uses ``samples/creatives/...``). Anything that is not
    a picture PowerPoint can embed (an SVG, an HTML error page, a missing
    file) gives None, so one bad image can never break the whole deck.
    """
    if not url or not isinstance(url, str):
        return None
    try:
        if url.lower().startswith(('http://', 'https://')):
            if not _remote_images_allowed():
                return None
            r = requests.get(url, timeout=timeout)
            if r.status_code != 200:
                return None
            raw = r.content
        else:
            path = os.path.realpath(os.path.join(_PROJECT_ROOT, url))
            root = os.path.realpath(_PROJECT_ROOT)
            if os.path.commonpath([path, root]) != root or not os.path.isfile(path):
                return None
            with open(path, 'rb') as f:
                raw = f.read()
        from PIL import Image
        with Image.open(BytesIO(raw)) as img:
            if img.format not in _IMAGE_FORMATS:
                return None
            width, height = img.size
        if not width or not height:
            return None
        return BytesIO(raw), width, height
    except Exception as e:
        print(f"  Warning: Could not load image: {e}", file=sys.stderr)
    return None


def _add_fitted_picture(slide, image, left, top, box):
    """Place a picture inside a square box, centred, keeping its shape."""
    img_io, width, height = image
    scale = min(box / width, box / height)
    pic_w = int(width * scale)
    pic_h = int(height * scale)
    slide.shapes.add_picture(
        img_io, left + (box - pic_w) // 2, top + (box - pic_h) // 2, pic_w, pic_h)


def _add_creative_placeholder(slide, name, left, top, box):
    """Grey card with the creative name, used when there is no image."""
    card = slide.shapes.add_shape(1, left, top, box, box)
    card.fill.solid()
    card.fill.fore_color.rgb = CLR_LIGHT_GRAY
    card.line.color.rgb = CLR_BORDER
    card.line.width = Emu(12700)
    tf = card.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = str(name)[:80]
    r.font.name = FONT_NAME
    r.font.size = Pt(12)
    r.font.color.rgb = CLR_DARK_GRAY
    p2 = tf.add_paragraph()
    p2.alignment = PP_ALIGN.CENTER
    r2 = p2.add_run()
    r2.text = 'No preview image'
    r2.font.name = FONT_NAME
    r2.font.size = FONT_SIZE_CAPTION
    r2.font.color.rgb = CLR_SUBTLE_GRAY


def _safe_float(val):
    """Safely convert to float, returning None on failure."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def _add_kpi_card(slide, left, top, width, height, value_text, label_text,
                  subtitle_text='', value_color=None):
    """Add a KPI card shape with value, label, and optional subtitle."""
    if value_color is None:
        value_color = CLR_ACCENT_DARK

    card = slide.shapes.add_shape(1, left, top, width, height)
    card.fill.solid()
    card.fill.fore_color.rgb = CLR_LIGHT_GRAY
    card.line.color.rgb = CLR_BORDER
    card.line.width = Emu(12700)

    # Value
    txVal = slide.shapes.add_textbox(left + Emu(80000), top + Emu(200000),
                                      width - Emu(160000), Emu(450000))
    pv = txVal.text_frame.paragraphs[0]
    pv.alignment = PP_ALIGN.CENTER
    rv = pv.add_run()
    rv.text = value_text
    rv.font.name = FONT_NAME
    # Shrink long values so they stay inside the card.
    fit = int(width / 12700 / (max(len(str(value_text)), 1) * 0.62))
    rv.font.size = Pt(max(12, min(28, fit)))
    rv.font.bold = True
    rv.font.color.rgb = value_color

    # Label
    txLbl = slide.shapes.add_textbox(left + Emu(80000), top + Emu(680000),
                                      width - Emu(160000), Emu(280000))
    pl = txLbl.text_frame.paragraphs[0]
    pl.alignment = PP_ALIGN.CENTER
    rl = pl.add_run()
    rl.text = label_text
    rl.font.name = FONT_NAME
    rl.font.size = Pt(10)
    rl.font.bold = True
    rl.font.color.rgb = CLR_DARK_GRAY

    if subtitle_text:
        txSub = slide.shapes.add_textbox(left + Emu(80000), top + Emu(960000),
                                          width - Emu(160000), Emu(250000))
        ps = txSub.text_frame.paragraphs[0]
        ps.alignment = PP_ALIGN.CENTER
        rs = ps.add_run()
        rs.text = subtitle_text
        rs.font.name = FONT_NAME
        rs.font.size = FONT_SIZE_CAPTION
        rs.font.color.rgb = CLR_SUBTLE_GRAY


def _add_slide_number(slide, slide_num, total_slides):
    """Add 'Slide X of Y' in the bottom-right corner, below the accent bar."""
    tx = slide.shapes.add_textbox(
        Emu(7200000), Emu(6585000), Emu(1800000), Emu(250000)
    )
    p = tx.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.RIGHT
    r = p.add_run()
    r.text = f'Slide {slide_num} of {total_slides}'
    r.font.name = FONT_NAME
    r.font.size = FONT_SIZE_CAPTION
    r.font.color.rgb = CLR_SUBTLE_GRAY


def _shorten(text, limit):
    """Cut text to at most ``limit`` characters, ending with three dots."""
    text = str(text)
    if len(text) <= limit:
        return text
    return text[:max(limit - 3, 1)].rstrip() + '...'


def _pct(value):
    """A percentage as text: two decimals when small, one when 10 or more."""
    return f'{value:.1f}%' if abs(value) >= 10 else f'{value:.2f}%'


def _camp_name(campaign):
    return campaign.get('display_name') or campaign.get('name') or 'Unknown'


def _format_period(date_range):
    """'1 Jun 2026 to 30 Nov 2026' from {'start': 'YYYY-MM-DD', 'end': 'YYYY-MM-DD'}."""
    if not isinstance(date_range, dict):
        return ''
    parts = []
    for key in ('start', 'end'):
        raw = str(date_range.get(key) or '')[:10]
        try:
            d = datetime.strptime(raw, '%Y-%m-%d')
        except ValueError:
            return ''
        parts.append(f'{d.day} {d.strftime("%b %Y")}')
    return f'{parts[0]} to {parts[1]}'


def _add_note(slide, text, left, top, width, height=Emu(300000)):
    """Small grey italic note."""
    box = slide.shapes.add_textbox(left, top, width, height)
    box.text_frame.word_wrap = True
    run = box.text_frame.paragraphs[0].add_run()
    run.text = text
    run.font.name = FONT_NAME
    run.font.size = FONT_SIZE_CAPTION
    run.font.italic = True
    run.font.color.rgb = CLR_SUBTLE_GRAY
    return box


def _add_side_stats(slide, stats, left=Emu(6500000), top=Emu(1100000),
                    spacing=Emu(600000), width=Emu(2500000)):
    """Label and value pairs stacked down the right side of a slide."""
    for i, (label, value) in enumerate(stats):
        y = top + i * spacing
        tx_label = slide.shapes.add_textbox(left, y, width, Emu(200000))
        r = tx_label.text_frame.paragraphs[0].add_run()
        r.text = str(label)
        r.font.name = FONT_NAME
        r.font.size = Pt(10)
        r.font.bold = True
        r.font.color.rgb = CLR_SUBTLE_GRAY

        tx_value = slide.shapes.add_textbox(left, y + Emu(200000), width, Emu(300000))
        rv = tx_value.text_frame.paragraphs[0].add_run()
        rv.text = str(value)
        rv.font.name = FONT_NAME
        rv.font.size = Pt(20)
        rv.font.bold = True
        rv.font.color.rgb = CLR_ACCENT_DARK


FUNNEL_NOTE = 'Bar widths show the order of the steps, not the size of the numbers.'


def _draw_funnel(slide, stages, left, top, width, height):
    """Draw a funnel as stacked bars that get narrower step by step.

    ``stages`` is a list of (label, value). The widths show the order of the
    steps, not the size of the numbers, so a step with 200 results is as easy
    to read as one with 200,000. Every bar after the first also says what
    share of the step before it was kept.
    """
    stages = [(str(label), value or 0) for label, value in stages]
    count = len(stages)
    if not count:
        return
    gap = 80000
    bar_h = min(int((height - gap * (count - 1)) / count), 950000)
    min_w = int(width * 0.42)
    step = int((width - min_w) / max(count - 1, 1))
    for i, (label, value) in enumerate(stages):
        bar_w = width - step * i
        bar = slide.shapes.add_shape(
            1, left + (width - bar_w) // 2, top + i * (bar_h + gap), bar_w, bar_h)
        bar.fill.solid()
        bar.fill.fore_color.rgb = CLR_LINKEDIN_BLUE if i % 2 == 0 else CLR_ACCENT_DARK
        bar.line.fill.background()
        tf = bar.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        para = tf.paragraphs[0]
        para.alignment = PP_ALIGN.CENTER
        run = para.add_run()
        run.text = f'{label}: {format_number(value)}'
        run.font.name = FONT_NAME
        run.font.size = Pt(16)
        run.font.bold = True
        run.font.color.rgb = CLR_WHITE
        previous_label, previous_value = stages[i - 1] if i else ('', 0)
        if i and previous_value > 0:
            para2 = tf.add_paragraph()
            para2.alignment = PP_ALIGN.CENTER
            run2 = para2.add_run()
            run2.text = f'{_pct(value / previous_value * 100)} of {previous_label.lower()}'
            run2.font.name = FONT_NAME
            run2.font.size = Pt(11)
            run2.font.color.rgb = CLR_WHITE
    _add_note(slide, FUNNEL_NOTE, left, top + count * (bar_h + gap) + 40000, width)


def _polish_charts(prs):
    """Give big numbers on chart axes and labels a thousands separator."""
    for slide in prs.slides:
        for shape in slide.shapes:
            if not getattr(shape, 'has_chart', False):
                continue
            chart = shape.chart
            try:
                plot = chart.plots[0]
                biggest = max((v or 0) for s in plot.series for v in s.values)
            except Exception:
                continue
            if biggest < 1000:
                continue
            try:
                labels = chart.value_axis.tick_labels
                labels.number_format = '#,##0'
                labels.number_format_is_linked = False
                if labels.font.size is None:
                    labels.font.size = Pt(11)
            except Exception:
                continue  # pie charts have no value axis
            try:
                if plot.has_data_labels and plot.data_labels.number_format == 'General':
                    plot.data_labels.number_format = '#,##0'
                    plot.data_labels.number_format_is_linked = False
            except Exception:
                pass


def _move_last_slides_to(prs, count, index):
    """Move the last ``count`` slides of the deck so they start at ``index`` (0-based)."""
    id_list = prs.slides._sldIdLst
    tail = list(id_list)[-count:]
    for element in tail:
        id_list.remove(element)
    for offset, element in enumerate(tail):
        id_list.insert(index + offset, element)


# --- SLIDE GENERATORS --------------------------------------------------------


def create_title_slide(prs, report_date, logo_path, account_name='', date_range=None):
    """Slide 1: title slide with a blue band, the report date, period and account."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_top_band(slide)

    txBrand = slide.shapes.add_textbox(Emu(457200), Emu(350000), Emu(5000000), Emu(500000))
    pb = txBrand.text_frame.paragraphs[0]
    rb = pb.add_run()
    rb.text = 'LinkedIn'
    rb.font.name = FONT_NAME
    rb.font.size = Pt(28)
    rb.font.bold = True
    rb.font.color.rgb = CLR_WHITE

    txBox = slide.shapes.add_textbox(Emu(457200), Emu(2100000), Emu(8229600), Emu(914400))
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    run = p.add_run()
    run.text = 'Ad Campaign Performance Report'
    run.font.name = FONT_NAME
    run.font.size = FONT_SIZE_TITLE
    run.font.bold = True
    run.font.color.rgb = CLR_ACCENT_DARK

    add_orange_accent(slide, Emu(457200), Emu(2980000))

    lines = [(f'Report Date: {report_date}', Pt(20))]
    period = _format_period(date_range)
    if period:
        lines.append((f'Period: {period}', Pt(16)))
    if account_name:
        lines.append((f'Account: {_shorten(account_name, 70)}', Pt(16)))

    txBox2 = slide.shapes.add_textbox(Emu(457200), Emu(3050000), Emu(8229600), Emu(1400000))
    tf2 = txBox2.text_frame
    tf2.word_wrap = True
    for i, (text, size) in enumerate(lines):
        p2 = tf2.paragraphs[0] if i == 0 else tf2.add_paragraph()
        p2.alignment = PP_ALIGN.LEFT
        p2.space_after = Pt(4)
        run2 = p2.add_run()
        run2.text = text
        run2.font.name = FONT_NAME
        run2.font.size = size
        run2.font.color.rgb = CLR_SUBTLE_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_table_of_contents_slide(prs, entries, logo_path, per_column=20):
    """Table of contents with slide numbers.

    ``entries`` is a list of (title, slide_number, level). Level 1 rows are
    campaign names and are shown indented. A long list flows into a second
    column and then on to more slides, so it never runs off the page.
    Returns the number of slides added.
    """
    per_slide = per_column * 2
    pages = [entries[i:i + per_slide] for i in range(0, len(entries), per_slide)] or [[]]
    for page_no, page in enumerate(pages, start=1):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        add_slide_bg(slide)
        title = 'Table of Contents'
        if len(pages) > 1:
            title += f' ({page_no}/{len(pages)})'
        add_heading(slide, title)
        add_top_line(slide)

        for col_no in range(2):
            rows = page[col_no * per_column:(col_no + 1) * per_column]
            if not rows:
                continue
            left = Emu(400000) + col_no * Emu(4250000)
            shape = slide.shapes.add_table(
                len(rows), 2, left, Emu(900000), Emu(4050000), Emu(250000) * len(rows))
            table = shape.table
            table.first_row = False
            table.horz_banding = False
            table.columns[0].width = Emu(3450000)
            table.columns[1].width = Emu(600000)
            for i, (text, number, level) in enumerate(rows):
                name_cell, num_cell = table.cell(i, 0), table.cell(i, 1)
                size = Pt(11) if level else Pt(12)
                label = ('      ' if level else '') + _shorten(text, 40 if level else 44)
                for cell in (name_cell, num_cell):
                    set_cell_fill(cell, CLR_WHITE)
                    cell.margin_top = Emu(18000)
                    cell.margin_bottom = Emu(18000)
                set_cell_text(name_cell, label, font_size=size, bold=not level,
                              color=CLR_DARK_GRAY)
                set_cell_text(num_cell, str(number), font_size=size,
                              color=CLR_SUBTLE_GRAY, alignment=PP_ALIGN.RIGHT)

        add_accent_bar(slide)
        add_logo(slide, logo_path)
    return len(pages)


def create_executive_summary_slide(prs, campaigns, logo_path):
    """Slide 2: Executive summary with 5 KPI cards + top performer."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Executive Summary')
    add_top_line(slide)

    total_impressions = sum(c.get('impressions') or 0 for c in campaigns)
    total_clicks = sum(c.get('clicks') or 0 for c in campaigns)
    total_engagements = sum(c.get('engagements') or 0 for c in campaigns)
    total_spend = sum(_safe_float(c.get('cost_usd')) or 0 for c in campaigns)
    active_count = sum(1 for c in campaigns if c.get('status') == 'ACTIVE')
    overall_ctr = calc_ctr_value(total_impressions, total_clicks)

    top_campaign = max(campaigns, key=lambda c: c.get('impressions') or 0)

    # 5 KPI cards
    kpis = [
        ('Total Impressions', abbreviate_number(total_impressions), f'{len(campaigns)} campaigns'),
        ('Total Clicks', abbreviate_number(total_clicks), f'{active_count} active'),
        ('Overall CTR', f'{overall_ctr:.2f}%' if overall_ctr else 'NA', 'click-through rate'),
        ('Total Engagements', abbreviate_number(total_engagements), 'clicks, reactions, shares'),
        ('Total Spend', format_currency(total_spend) if total_spend > 0 else 'NA', 'USD'),
    ]

    card_width = Emu(1600000)
    card_height = Emu(1350000)
    card_gap = Emu(100000)
    start_left = Emu(250000)
    card_top = Emu(900000)

    for i, (label, value, subtitle) in enumerate(kpis):
        left = start_left + i * (card_width + card_gap)
        _add_kpi_card(slide, left, card_top, card_width, card_height,
                      value, label, subtitle)

    # Top performer callout
    callout_top = Emu(2550000)
    txCallout = slide.shapes.add_textbox(Emu(250000), callout_top, Emu(8600000), Emu(500000))
    tf = txCallout.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    r1 = p.add_run()
    r1.text = 'Top Performer (most impressions):  '
    r1.font.name = FONT_NAME
    r1.font.size = Pt(13)
    r1.font.bold = True
    r1.font.color.rgb = CLR_LINKEDIN_BLUE

    r2 = p.add_run()
    top_name = top_campaign.get('display_name', top_campaign.get('name', 'Unknown'))
    top_imp = format_number(top_campaign.get('impressions'))
    top_ctr_val = calc_ctr_value(top_campaign.get('impressions'), top_campaign.get('clicks'))
    top_ctr = f'{top_ctr_val:.2f}%' if top_ctr_val else 'NA'
    r2.text = f'{top_name}  |  {top_imp} impressions  |  {top_ctr} CTR'
    r2.font.name = FONT_NAME
    r2.font.size = Pt(13)
    r2.font.color.rgb = CLR_DARK_GRAY

    # Efficiency metrics row (if spend data exists)
    if total_spend > 0:
        overall_cpc = total_spend / total_clicks if total_clicks else None
        overall_cpm = (total_spend / total_impressions * 1000) if total_impressions else None
        overall_cpe = total_spend / total_engagements if total_engagements else None

        eff_top = Emu(3100000)
        eff_metrics = [
            ('Avg. CPC', format_currency(overall_cpc) if overall_cpc else 'NA'),
            ('Avg. CPM', format_currency(overall_cpm) if overall_cpm else 'NA'),
            ('Cost/Engagement', format_currency(overall_cpe) if overall_cpe else 'NA'),
        ]

        eff_card_w = Emu(2700000)
        eff_card_h = Emu(1000000)
        eff_gap = Emu(120000)
        eff_start = Emu(350000)

        for i, (label, value) in enumerate(eff_metrics):
            left = eff_start + i * (eff_card_w + eff_gap)
            _add_kpi_card(slide, left, eff_top, eff_card_w, eff_card_h,
                          value, label)

    # "vs" comparison for exactly 2 campaigns
    if len(campaigns) == 2:
        c1 = campaigns[0]
        c2 = campaigns[1]
        c1_name = c1.get('display_name', c1.get('name', 'Campaign 1'))[:18]
        c2_name = c2.get('display_name', c2.get('name', 'Campaign 2'))[:18]

        comparisons = []
        # CTR comparison
        ctr1 = calc_ctr_value(c1.get('impressions'), c1.get('clicks'))
        ctr2 = calc_ctr_value(c2.get('impressions'), c2.get('clicks'))
        if ctr1 is not None and ctr2 is not None:
            winner = c1_name if ctr1 >= ctr2 else c2_name
            comparisons.append(f'CTR: {winner}')

        # Impressions comparison
        imp1 = c1.get('impressions') or 0
        imp2 = c2.get('impressions') or 0
        winner = c1_name if imp1 >= imp2 else c2_name
        comparisons.append(f'Impressions: {winner}')

        # Engagement rate comparison
        er1 = _safe_float(c1.get('engagement_rate'))
        er2 = _safe_float(c2.get('engagement_rate'))
        if er1 is not None and er2 is not None:
            winner = c1_name if er1 >= er2 else c2_name
            comparisons.append(f'Eng. Rate: {winner}')

        # CPC comparison (lower is better)
        cpc1 = _safe_float(c1.get('cpc'))
        cpc2 = _safe_float(c2.get('cpc'))
        if cpc1 is not None and cpc2 is not None:
            winner = c1_name if cpc1 <= cpc2 else c2_name
            comparisons.append(f'CPC (lower): {winner}')

        if comparisons:
            vs_top = Emu(4300000) if total_spend > 0 else Emu(3200000)
            txVs = slide.shapes.add_textbox(Emu(250000), vs_top, Emu(8600000), Emu(500000))
            tf_vs = txVs.text_frame
            tf_vs.word_wrap = True
            p_vs = tf_vs.paragraphs[0]
            rv1 = p_vs.add_run()
            rv1.text = f'{c1_name} vs {c2_name}:  '
            rv1.font.name = FONT_NAME
            rv1.font.size = Pt(11)
            rv1.font.bold = True
            rv1.font.color.rgb = CLR_ORANGE
            rv2 = p_vs.add_run()
            rv2.text = '  |  '.join(comparisons)
            rv2.font.name = FONT_NAME
            rv2.font.size = Pt(11)
            rv2.font.color.rgb = CLR_DARK_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


_MONTH_ORDER = {m: i for i, m in enumerate(
    ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'])}


def _month_key(label):
    """Sort key for labels like 'Nov 2026' or 'Q4 2026'. Unknown labels sort first."""
    from src.metrics import month_sort_key
    return month_sort_key(label)


def _monthly_totals(campaigns):
    """Monthly figures added up across campaigns, oldest month first.

    Returns [(label, {'impressions', 'clicks', 'cost', 'engagements'}), ...].
    """
    totals = {}
    for camp in campaigns:
        for m in camp.get('monthly_trends') or []:
            label = m.get('month') or 'Unknown'
            slot = totals.setdefault(label, {'impressions': 0, 'clicks': 0, 'cost': 0.0, 'engagements': 0})
            slot['impressions'] += m.get('impressions') or 0
            slot['clicks'] += m.get('clicks') or 0
            slot['cost'] += _safe_float(m.get('cost')) or 0
            slot['engagements'] += m.get('engagements') or 0
    return sorted(totals.items(), key=lambda kv: _month_key(kv[0]))


def create_key_insights_slide(prs, campaigns, logo_path):
    """Key Insights slide with auto-generated data-driven observations."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Key Insights')
    add_top_line(slide)

    total_impressions = sum(c.get('impressions') or 0 for c in campaigns)
    total_clicks = sum(c.get('clicks') or 0 for c in campaigns)
    total_engagements = sum(c.get('engagements') or 0 for c in campaigns)
    total_spend = sum(_safe_float(c.get('cost_usd')) or 0 for c in campaigns)
    overall_ctr = calc_ctr_value(total_impressions, total_clicks)

    insights = []  # list of (text, is_positive)

    # 1. Highest CTR campaign
    campaigns_with_ctr = []
    for c in campaigns:
        ctr_val = calc_ctr_value(c.get('impressions'), c.get('clicks'))
        if ctr_val is not None:
            campaigns_with_ctr.append((c, ctr_val))
    if campaigns_with_ctr:
        best = max(campaigns_with_ctr, key=lambda x: x[1])
        best_name = best[0].get('display_name', best[0].get('name', 'Unknown'))
        camp_type = best[0].get('campaign_type', 'default')
        benchmark = CTR_BENCHMARKS.get(camp_type, CTR_BENCHMARKS['default'])
        diff = best[1] - benchmark
        above_below = 'above' if diff >= 0 else 'below'
        insights.append((
            f'{best_name} has the highest CTR at {best[1]:.2f}%, '
            f'{abs(diff):.2f} points {above_below} its {benchmark:.2f}% benchmark',
            diff >= 0
        ))

    # 2. Total spend efficiency
    if total_spend > 0 and total_clicks > 0:
        overall_cpc = total_spend / total_clicks
        insights.append((
            f'Total spend efficiency: {format_currency(overall_cpc)} CPC across all campaigns',
            overall_cpc < 5.0  # generally good if under $5
        ))

    # 3. Impression concentration
    if len(campaigns) >= 2 and total_impressions > 0:
        top_imp_camp = max(campaigns, key=lambda c: c.get('impressions') or 0)
        top_imp = top_imp_camp.get('impressions') or 0
        pct = top_imp / total_impressions * 100
        top_name = top_imp_camp.get('display_name', top_imp_camp.get('name', 'Unknown'))
        insights.append((
            f'{pct:.0f}% of total impressions come from {top_name}',
            True
        ))

    # 4. Video completion rate
    video_campaigns = [c for c in campaigns if c.get('video_views')]
    if video_campaigns:
        total_views = sum(c.get('video_views') or 0 for c in video_campaigns)
        total_completions = sum(c.get('video_completions') or 0 for c in video_campaigns)
        # Only when completion counts were supplied. A source with view counts
        # alone (a CSV import, for example) must not be reported as 0.0%.
        if total_views > 0 and total_completions > 0:
            avg_completion = total_completions / total_views * 100
            insights.append((
                f'Video completion rate averages {avg_completion:.1f}% across video campaigns',
                avg_completion >= 25.0
            ))

    # 5. Engagement rate vs industry average
    if total_impressions > 0 and total_engagements > 0:
        eng_rate = total_engagements / total_impressions * 100
        industry_avg = 0.5
        above_below = 'above' if eng_rate >= industry_avg else 'below'
        insights.append((
            f'Engagement rate of {eng_rate:.2f}% is {above_below} industry average of {industry_avg}%',
            eng_rate >= industry_avg
        ))

    # 6. Month-over-month impressions, added up across all campaigns
    months = _monthly_totals(campaigns)
    if len(months) >= 2:
        prev_label, prev_vals = months[-2]
        last_label, last_vals = months[-1]
        if prev_vals['impressions'] > 0:
            change = (last_vals['impressions'] - prev_vals['impressions']) / prev_vals['impressions'] * 100
            direction = 'grew' if change >= 0 else 'declined'
            insights.append((
                f'Impressions {direction} by {abs(change):.1f}% from {prev_label} to {last_label} '
                f'(all campaigns)',
                change >= 0
            ))

    # Render insights (max 6)
    insights = insights[:6]
    if not insights:
        insights = [('No significant insights could be generated from the available data.', True)]

    txBox = slide.shapes.add_textbox(Emu(500000), Emu(950000), Emu(8100000), Emu(4800000))
    tf = txBox.text_frame
    tf.word_wrap = True

    for i, (text, is_positive) in enumerate(insights):
        if i == 0:
            p = tf.paragraphs[0]
        else:
            p = tf.add_paragraph()
        p.space_before = Pt(8)
        p.space_after = Pt(8)

        # Bullet marker
        r_bullet = p.add_run()
        r_bullet.text = '  +  ' if is_positive else '  -  '
        r_bullet.font.name = FONT_NAME
        r_bullet.font.size = Pt(13)
        r_bullet.font.bold = True
        r_bullet.font.color.rgb = CLR_SUCCESS_GREEN if is_positive else CLR_DANGER_RED

        r_text = p.add_run()
        r_text.text = text
        r_text.font.name = FONT_NAME
        r_text.font.size = Pt(13)
        r_text.font.color.rgb = CLR_DARK_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_overall_metrics_slide(prs, campaigns, logo_path):
    """Campaign overview table. Twelve campaigns per slide, as many slides as needed."""
    per_slide = 12
    pages = [campaigns[i:i + per_slide] for i in range(0, len(campaigns), per_slide)] or [[]]
    for page_no, page in enumerate(pages, start=1):
        title = 'Campaign Overview'
        if len(pages) > 1:
            title += f' ({page_no}/{len(pages)})'
        _campaign_overview_page(prs, page, campaigns, logo_path, title)


def _campaign_overview_page(prs, campaigns, all_campaigns, logo_path, title):
    """One page of the campaign overview table."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, title)
    add_top_line(slide)

    has_spend = any(_safe_float(c.get('cost_usd')) for c in all_campaigns)
    use_heatmap = len(all_campaigns) >= 2

    if has_spend:
        headers = ['Campaign Name', 'Type', 'Geo', 'Status',
                   'Impressions', 'Clicks', 'CTR', 'Spend', 'CPC']
        col_widths = [Emu(1700000), Emu(950000), Emu(850000), Emu(750000),
                      Emu(950000), Emu(850000), Emu(800000), Emu(950000), Emu(840936)]
    else:
        headers = ['Campaign Name', 'Type', 'Geo', 'Start Date', 'Status',
                   'Impressions', 'Clicks', 'CTR']
        col_widths = [Emu(1900000), Emu(1050000), Emu(900000), Emu(1050000), Emu(850000),
                      Emu(1050000), Emu(1050000), Emu(990936)]

    rows = len(campaigns) + 1
    cols = len(headers)
    row_height = Emu(400000)
    table_height = row_height * rows

    table_shape = slide.shapes.add_table(
        rows, cols, Emu(151532), Emu(900000), Emu(8840936), table_height
    )
    table = table_shape.table

    for i, w in enumerate(col_widths):
        table.columns[i].width = w

    for j, header in enumerate(headers):
        cell = table.cell(0, j)
        set_cell_fill(cell, CLR_LINKEDIN_BLUE)
        set_cell_text(cell, header, font_size=FONT_SIZE_SMALL, bold=True,
                     color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell)

    for i, camp in enumerate(campaigns):
        row_idx = i + 1
        impressions = camp.get('impressions')
        clicks = camp.get('clicks')
        status = camp.get('status', 'NA')
        is_na = status in ('DRAFT', 'Yet to go Live') or impressions is None

        ctr_val = calc_ctr_value(impressions, clicks) if not is_na else None
        ctr_text = f'{ctr_val:.2f}%' if ctr_val is not None else 'NA'
        camp_type = camp.get('campaign_type', 'Engagement')
        benchmark = CTR_BENCHMARKS.get(camp_type, CTR_BENCHMARKS['default'])
        ctr_color = CLR_BLACK
        if ctr_val is not None and not use_heatmap:
            ctr_color = CLR_SUCCESS_GREEN if ctr_val >= benchmark else CLR_DANGER_RED

        status_display = 'Active' if status == 'ACTIVE' else status.replace('_', ' ').title()

        if has_spend:
            cost = _safe_float(camp.get('cost_usd'))
            cpc = _safe_float(camp.get('cpc'))
            data = [
                camp.get('display_name', camp.get('name', 'Unknown')),
                camp_type,
                camp.get('geo_display', 'NA'),
                status_display,
                format_number(impressions) if not is_na else 'NA',
                format_number(clicks) if not is_na else 'NA',
                ctr_text,
                format_currency(cost) if cost else 'NA',
                format_currency(cpc) if cpc else 'NA',
            ]
            ctr_col = 6
        else:
            data = [
                camp.get('display_name', camp.get('name', 'Unknown')),
                camp_type,
                camp.get('geo_display', 'NA'),
                format_date_ordinal(camp.get('start_date')),
                status_display,
                format_number(impressions) if not is_na else 'NA',
                format_number(clicks) if not is_na else 'NA',
                ctr_text,
            ]
            ctr_col = 7

        for j, val in enumerate(data):
            cell = table.cell(row_idx, j)
            row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE
            set_cell_fill(cell, row_color)
            is_name = (j == 0)
            color = ctr_color if j == ctr_col else CLR_BLACK
            set_cell_text(cell, val, font_size=FONT_SIZE_SMALL,
                         bold=(is_name or j == ctr_col),
                         color=color,
                         alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT)
            set_cell_border(cell)

    # Soft heatmap on impressions, clicks and CTR. Each column is scaled on
    # its own, across every campaign in the report (not just this page).
    if use_heatmap:
        if has_spend:
            heatmap_cols = {4: 'impressions', 5: 'clicks', 6: 'ctr'}
        else:
            heatmap_cols = {5: 'impressions', 6: 'clicks', 7: 'ctr'}

        def _metric(camp, metric):
            if metric == 'ctr':
                return calc_ctr_value(camp.get('impressions'), camp.get('clicks')) or 0
            return camp.get(metric) or 0

        for col_idx, metric in heatmap_cols.items():
            all_values = [_metric(camp, metric) for camp in all_campaigns]
            min_v, max_v = min(all_values), max(all_values)
            if max_v > min_v:
                for i, camp in enumerate(campaigns):
                    cell = table.cell(i + 1, col_idx)
                    set_cell_fill(cell, _heatmap_color(_metric(camp, metric), min_v, max_v))

        note = slide.shapes.add_textbox(
            Emu(151532), Emu(900000) + row_height * rows + Emu(60000), Emu(8840936), Emu(250000))
        rn = note.text_frame.paragraphs[0].add_run()
        rn.text = 'Shading: green is the highest value in the column, red is the lowest.'
        rn.font.name = FONT_NAME
        rn.font.size = FONT_SIZE_CAPTION
        rn.font.italic = True
        rn.font.color.rgb = CLR_SUBTLE_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_impressions_chart_slide(prs, campaigns, logo_path):
    """Bar chart comparing impressions across campaigns."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Impressions Comparison')
    add_top_line(slide)

    chart_data = CategoryChartData()
    chart_data.categories = [
        c.get('display_name', c.get('name', ''))[:20] for c in campaigns
    ]
    chart_data.add_series('Impressions', [c.get('impressions') or 0 for c in campaigns])

    chart_frame = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        Emu(500000), Emu(900000), Emu(8100000), Emu(5000000),
        chart_data
    )
    chart = chart_frame.chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 80
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE
    value_axis = chart.value_axis
    value_axis.has_title = False
    value_axis.major_gridlines.format.line.color.rgb = CLR_BORDER
    category_axis = chart.category_axis
    category_axis.tick_labels.font.size = FONT_SIZE_CAPTION

    add_logo(slide, logo_path)


def create_campaign_ranking_slide(prs, campaigns, logo_path):
    """Campaign Ranking slide -- horizontal bar chart ranking by composite score."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Campaign Ranking')
    add_top_line(slide)

    # Compute composite scores: normalize CTR, engagement rate, impressions; weight equally
    scored = []
    ctrs = []
    eng_rates = []
    imps = []

    for c in campaigns:
        ctr_val = calc_ctr_value(c.get('impressions'), c.get('clicks')) or 0.0
        er_val = _safe_float(c.get('engagement_rate')) or 0.0
        imp_val = c.get('impressions') or 0
        ctrs.append(ctr_val)
        eng_rates.append(er_val)
        imps.append(imp_val)

    max_ctr = max(ctrs) if ctrs and max(ctrs) > 0 else 1
    max_er = max(eng_rates) if eng_rates and max(eng_rates) > 0 else 1
    max_imp = max(imps) if imps and max(imps) > 0 else 1

    for i, c in enumerate(campaigns):
        norm_ctr = ctrs[i] / max_ctr
        norm_er = eng_rates[i] / max_er
        norm_imp = imps[i] / max_imp
        composite = (norm_ctr + norm_er + norm_imp) / 3.0 * 100
        name = c.get('display_name', c.get('name', 'Unknown'))[:25]
        scored.append((name, composite))

    # Sort by score descending
    scored.sort(key=lambda x: x[1], reverse=True)

    # Add rank labels to names
    ranked_names = [f'#{i+1} {s[0]}' for i, s in enumerate(scored)]
    ranked_scores = [s[1] for s in scored]

    chart_data = CategoryChartData()
    chart_data.categories = ranked_names
    chart_data.add_series('Composite Score', ranked_scores)

    chart_frame = slide.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED,
        Emu(400000), Emu(900000), Emu(8300000), Emu(4800000),
        chart_data
    )
    chart = chart_frame.chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 60
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE
    plot.has_data_labels = True
    plot.data_labels.show_value = True
    plot.data_labels.font.size = FONT_SIZE_CAPTION
    plot.data_labels.number_format = '0.0'
    chart.value_axis.major_gridlines.format.line.color.rgb = CLR_BORDER
    chart.category_axis.tick_labels.font.size = FONT_SIZE_CAPTION

    # Subtitle
    txSub = slide.shapes.add_textbox(Emu(400000), Emu(5800000), Emu(8300000), Emu(300000))
    p = txSub.text_frame.paragraphs[0]
    r = p.add_run()
    r.text = 'Composite score: equal-weighted average of normalized CTR, Engagement Rate, and Impressions'
    r.font.name = FONT_NAME
    r.font.size = FONT_SIZE_CAPTION
    r.font.color.rgb = CLR_SUBTLE_GRAY

    add_logo(slide, logo_path)


def create_ctr_comparison_slide(prs, campaigns, logo_path):
    """CTR Comparison slide -- grouped bar chart showing actual CTR vs benchmark."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'CTR vs Benchmark')
    add_top_line(slide)

    names = []
    actual_ctrs = []
    benchmarks = []

    for c in campaigns:
        name = c.get('display_name', c.get('name', 'Unknown'))[:20]
        ctr_val = calc_ctr_value(c.get('impressions'), c.get('clicks')) or 0.0
        camp_type = c.get('campaign_type', 'default')
        benchmark = CTR_BENCHMARKS.get(camp_type, CTR_BENCHMARKS['default'])
        names.append(name)
        actual_ctrs.append(ctr_val)
        benchmarks.append(benchmark)

    chart_data = CategoryChartData()
    chart_data.categories = names
    chart_data.add_series('Actual CTR', actual_ctrs)
    chart_data.add_series('Benchmark', benchmarks)

    chart_frame = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        Emu(500000), Emu(900000), Emu(8100000), Emu(4800000),
        chart_data
    )
    chart = chart_frame.chart
    chart.has_legend = True
    chart.legend.include_in_layout = False
    chart.legend.font.size = FONT_SIZE_SMALL

    plot = chart.plots[0]
    plot.gap_width = 100
    plot.overlap = -20

    # Actual CTR series - LinkedIn blue
    series_actual = plot.series[0]
    series_actual.format.fill.solid()
    series_actual.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE

    # Benchmark series - light gray
    series_bench = plot.series[1]
    series_bench.format.fill.solid()
    series_bench.format.fill.fore_color.rgb = CLR_SUBTLE_GRAY

    plot.has_data_labels = True
    plot.data_labels.show_value = True
    plot.data_labels.font.size = FONT_SIZE_CAPTION
    plot.data_labels.number_format = '0.00"%"'

    chart.value_axis.major_gridlines.format.line.color.rgb = CLR_BORDER
    chart.category_axis.tick_labels.font.size = FONT_SIZE_CAPTION

    add_logo(slide, logo_path)


def create_engagement_breakdown_slide(prs, campaigns, logo_path):
    """Aggregate engagement breakdown -- pie chart + detail table."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Engagement Breakdown')
    add_top_line(slide)

    total_likes = sum(c.get('likes') or 0 for c in campaigns)
    total_comments = sum(c.get('comments') or 0 for c in campaigns)
    total_shares = sum(c.get('shares') or 0 for c in campaigns)
    total_reactions = sum(c.get('reactions') or 0 for c in campaigns)
    total_follows = sum(c.get('follows') or 0 for c in campaigns)
    total_other = sum(c.get('other_engagements') or 0 for c in campaigns)

    total_clicks = sum(c.get('clicks') or 0 for c in campaigns)
    reported_total = sum(c.get('engagements') or 0 for c in campaigns)
    # LinkedIn counts a like as one kind of reaction, so show one or the other.
    reaction_row = (('Reactions (incl. likes)', total_reactions) if total_reactions
                    else ('Likes', total_likes))
    engagement_items = [
        ('Clicks', total_clicks),
        reaction_row,
        ('Comments', total_comments),
        ('Shares', total_shares),
        ('Follows', total_follows),
        ('Other', total_other),
    ]
    pie_items = [(k, v) for k, v in engagement_items if v > 0]

    if pie_items:
        chart_data = CategoryChartData()
        chart_data.categories = [item[0] for item in pie_items]
        chart_data.add_series('Engagements', [item[1] for item in pie_items])

        chart_frame = slide.shapes.add_chart(
            XL_CHART_TYPE.PIE,
            Emu(300000), Emu(850000), Emu(4500000), Emu(4500000),
            chart_data
        )
        chart = chart_frame.chart
        chart.has_legend = True
        chart.legend.include_in_layout = False
        chart.legend.font.size = FONT_SIZE_SMALL
        plot = chart.plots[0]
        plot.has_data_labels = True
        data_labels = plot.data_labels
        data_labels.show_percentage = True
        data_labels.show_value = False
        data_labels.font.size = FONT_SIZE_CAPTION

    # Detail table on the right
    total_all = sum(v for _, v in engagement_items)
    table_items = [(k, v) for k, v in engagement_items]
    rows = len(table_items) + 2  # header + data + total
    table_shape = slide.shapes.add_table(
        rows, 3, Emu(5000000), Emu(900000), Emu(3800000), Emu(300000) * rows
    )
    table = table_shape.table
    table.columns[0].width = Emu(1400000)
    table.columns[1].width = Emu(1200000)
    table.columns[2].width = Emu(1200000)

    for j, header in enumerate(['Type', 'Count', '% Share']):
        cell = table.cell(0, j)
        set_cell_fill(cell, CLR_LINKEDIN_BLUE)
        set_cell_text(cell, header, font_size=FONT_SIZE_SMALL, bold=True,
                     color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell)

    for i, (label, count) in enumerate(table_items):
        row_idx = i + 1
        pct = f'{count / total_all * 100:.1f}%' if total_all > 0 else '0%'
        for j, val in enumerate([label, format_number(count), pct]):
            cell = table.cell(row_idx, j)
            row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE
            set_cell_fill(cell, row_color)
            set_cell_text(cell, val, font_size=FONT_SIZE_SMALL,
                         alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT)
            set_cell_border(cell)

    # Total row
    total_row = len(table_items) + 1
    for j, val in enumerate(['Total', format_number(total_all), '100%']):
        cell = table.cell(total_row, j)
        set_cell_fill(cell, CLR_LIGHT_GRAY)
        set_cell_text(cell, val, font_size=FONT_SIZE_SMALL, bold=True,
                     alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT)
        set_cell_border(cell)

    # Say so when the rows do not add up to LinkedIn's own total.
    if reported_total and reported_total != total_all:
        note = slide.shapes.add_textbox(
            Emu(5000000), Emu(900000) + Emu(300000) * rows + Emu(120000),
            Emu(3800000), Emu(600000))
        note.text_frame.word_wrap = True
        rn = note.text_frame.paragraphs[0].add_run()
        rn.text = (f'LinkedIn reports {format_number(reported_total)} total engagements. '
                   'The rows can add up to a little more or less, because LinkedIn '
                   'groups some interactions differently.')
        rn.font.name = FONT_NAME
        rn.font.size = FONT_SIZE_CAPTION
        rn.font.italic = True
        rn.font.color.rgb = CLR_SUBTLE_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_cost_analysis_slide(prs, campaigns, logo_path):
    """Cost analysis table -- spend, CPC, CPM, cost/engagement per campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Cost & Efficiency Analysis')
    add_top_line(slide)

    headers = ['Campaign', 'Spend (USD)', 'CPC', 'CPM', 'Cost/Eng.', 'Eng. Rate']
    rows = len(campaigns) + 1
    cols = len(headers)
    row_height = Emu(400000)
    table_height = min(row_height * rows, Emu(5200000))

    table_shape = slide.shapes.add_table(
        rows, cols, Emu(200000), Emu(900000), Emu(8700000), table_height
    )
    table = table_shape.table
    col_widths = [Emu(2200000), Emu(1300000), Emu(1200000), Emu(1200000), Emu(1400000), Emu(1400000)]
    for i, w in enumerate(col_widths):
        table.columns[i].width = w

    for j, header in enumerate(headers):
        cell = table.cell(0, j)
        set_cell_fill(cell, CLR_LINKEDIN_BLUE)
        set_cell_text(cell, header, font_size=FONT_SIZE_SMALL, bold=True,
                     color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell)

    for i, camp in enumerate(campaigns):
        row_idx = i + 1
        cost = _safe_float(camp.get('cost_usd'))
        cpc = _safe_float(camp.get('cpc'))
        cpm = _safe_float(camp.get('cpm'))
        cpe = _safe_float(camp.get('cost_per_engagement'))
        eng_rate = _safe_float(camp.get('engagement_rate'))

        data = [
            camp.get('display_name', camp.get('name', 'Unknown')),
            format_currency(cost) if cost else 'NA',
            format_currency(cpc) if cpc else 'NA',
            format_currency(cpm) if cpm else 'NA',
            format_currency(cpe) if cpe else 'NA',
            f'{eng_rate:.2f}%' if eng_rate else 'NA',
        ]

        for j, val in enumerate(data):
            cell = table.cell(row_idx, j)
            row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE
            set_cell_fill(cell, row_color)
            set_cell_text(cell, val, font_size=FONT_SIZE_SMALL,
                         bold=(j == 0),
                         alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT)
            set_cell_border(cell)

    add_logo(slide, logo_path)


def create_campaign_title_slide(prs, campaign_name, geo, logo_path):
    """Campaign section title slide with accent bar."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)

    accent_bar = slide.shapes.add_shape(1, Emu(274320), Emu(2200000), Emu(76200), Emu(1200000))
    accent_bar.fill.solid()
    accent_bar.fill.fore_color.rgb = CLR_ORANGE
    accent_bar.line.fill.background()

    txBox = slide.shapes.add_textbox(Emu(500000), Emu(2286000), Emu(8186600), Emu(700000))
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.LEFT
    run = p.add_run()
    run.text = campaign_name
    run.font.name = FONT_NAME
    run.font.size = Pt(32)
    run.font.bold = True
    run.font.color.rgb = CLR_ACCENT_DARK

    txBox2 = slide.shapes.add_textbox(Emu(500000), Emu(3000000), Emu(8186600), Emu(400000))
    tf2 = txBox2.text_frame
    tf2.word_wrap = True
    p2 = tf2.paragraphs[0]
    p2.alignment = PP_ALIGN.LEFT
    run2 = p2.add_run()
    run2.text = geo
    run2.font.name = FONT_NAME
    run2.font.size = Pt(18)
    run2.font.color.rgb = CLR_SUBTLE_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_performance_dashboard_slide(prs, campaign, logo_path):
    """Per-campaign performance dashboard with 8 KPI cards."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Performance Dashboard: {_camp_name(campaign)}')
    add_top_line(slide)

    imp = campaign.get('impressions')
    clicks = campaign.get('clicks')
    eng = campaign.get('engagements')
    cost = _safe_float(campaign.get('cost_usd'))
    ctr = _safe_float(campaign.get('ctr'))
    cpc = _safe_float(campaign.get('cpc'))
    cpm = _safe_float(campaign.get('cpm'))
    eng_rate = _safe_float(campaign.get('engagement_rate'))
    lpc = campaign.get('landing_page_clicks')
    conv = campaign.get('conversions')

    kpis = [
        ('Impressions', format_number(imp)),
        ('Clicks', format_number(clicks)),
        ('CTR', f'{ctr:.2f}%' if ctr else 'NA'),
        ('Engagements', format_number(eng)),
        ('Spend', format_currency(cost) if cost else 'NA'),
        ('CPC', format_currency(cpc) if cpc else 'NA'),
        ('CPM', format_currency(cpm) if cpm else 'NA'),
        ('Eng. Rate', f'{eng_rate:.2f}%' if eng_rate else 'NA'),
    ]

    card_w = Emu(2000000)
    card_h = Emu(1100000)
    gap_x = Emu(120000)
    gap_y = Emu(150000)
    start_left = Emu(300000)
    start_top = Emu(900000)

    for i, (label, value) in enumerate(kpis):
        col = i % 4
        row = i // 4
        left = start_left + col * (card_w + gap_x)
        top = start_top + row * (card_h + gap_y)
        _add_kpi_card(slide, left, top, card_w, card_h, value, label)

    # Additional metrics below cards
    extra_top = Emu(3500000)
    extras = []
    if lpc:
        extras.append(('Landing Page Clicks', format_number(lpc)))
    if conv:
        extras.append(('Conversions', format_number(conv)))
    if campaign.get('one_click_leads'):
        extras.append(('One-Click Leads', format_number(campaign.get('one_click_leads'))))
    if campaign.get('follows'):
        extras.append(('Follows', format_number(campaign.get('follows'))))

    if extras:
        txExtra = slide.shapes.add_textbox(Emu(300000), extra_top, Emu(8500000), Emu(600000))
        tf = txExtra.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        parts = []
        for label, val in extras:
            parts.append(f'{label}: {val}')
        r = p.add_run()
        r.text = '    |    '.join(parts)
        r.font.name = FONT_NAME
        r.font.size = Pt(11)
        r.font.color.rgb = CLR_DARK_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_general_metrics_slide(prs, campaign, sheet_url, logo_path):
    """General metrics table for a campaign + demographics link."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'General Metrics: {_camp_name(campaign)}')
    add_top_line(slide)

    impressions = campaign.get('impressions')
    clicks = campaign.get('clicks')
    engagements = campaign.get('engagements')
    status = campaign.get('status', 'NA')
    is_draft = status in ('DRAFT', 'Yet to go Live') or impressions is None
    cost = _safe_float(campaign.get('cost_usd'))

    metrics = [
        ('Campaign Type', campaign.get('campaign_type', 'NA')),
        ('Geo', campaign.get('geo_display', 'NA')),
        ('Start Date', format_date_ordinal(campaign.get('start_date'))),
        ('Status', 'Active' if status == 'ACTIVE' else status.replace('_', ' ').title()),
        ('Impressions', format_number(impressions) if not is_draft else 'NA'),
        ('Clicks', format_number(clicks) if not is_draft else 'NA'),
        ('Total Engagements', format_number(engagements) if not is_draft else 'NA'),
        ('Avg. CTR', format_ctr(impressions, clicks) if not is_draft else 'NA'),
    ]
    if cost:
        metrics.append(('Total Spend', format_currency(cost)))

    rows = len(metrics) + 1
    table_shape = slide.shapes.add_table(
        rows, 2, Emu(1200000), Emu(1000000), Emu(6744000), Emu(320000) * rows
    )
    table = table_shape.table
    table.columns[0].width = Emu(3372000)
    table.columns[1].width = Emu(3372000)

    for j, header in enumerate(['Campaign Parameters', 'Results']):
        cell = table.cell(0, j)
        set_cell_fill(cell, CLR_LINKEDIN_BLUE)
        set_cell_text(cell, header, font_size=Pt(14), bold=True,
                     color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell)

    for i, (param, value) in enumerate(metrics):
        row_idx = i + 1
        cell_param = table.cell(row_idx, 0)
        cell_value = table.cell(row_idx, 1)
        row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE
        set_cell_fill(cell_param, row_color)
        set_cell_fill(cell_value, row_color)
        set_cell_text(cell_param, param, font_size=FONT_SIZE_BODY, bold=True,
                     color=CLR_DARK_GRAY)

        val_color = CLR_BLACK
        if param == 'Avg. CTR' and not is_draft:
            ctr_val = calc_ctr_value(impressions, clicks)
            if ctr_val is not None:
                camp_type = campaign.get('campaign_type', 'Engagement')
                benchmark = CTR_BENCHMARKS.get(camp_type, CTR_BENCHMARKS['default'])
                val_color = CLR_SUCCESS_GREEN if ctr_val >= benchmark else CLR_DANGER_RED

        set_cell_text(cell_value, value, font_size=FONT_SIZE_BODY,
                     bold=(param == 'Avg. CTR'),
                     color=val_color, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell_param)
        set_cell_border(cell_value)

    # Demographics link
    if sheet_url:
        link_top = Emu(1000000 + 320000 * rows + 200000)
        txBox2 = slide.shapes.add_textbox(Emu(1200000), link_top, Emu(3917852), Emu(369332))
        tf2 = txBox2.text_frame
        p2 = tf2.paragraphs[0]
        run2 = p2.add_run()
        run2.text = 'View Professional Demographics'
        run2.font.name = FONT_NAME
        run2.font.size = Pt(13)
        run2.font.bold = True
        run2.font.color.rgb = CLR_LINKEDIN_BLUE
        run2.font.underline = True
        add_hyperlink(slide, run2, sheet_url)

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_engagement_detail_slide(prs, campaign, logo_path):
    """Per-campaign engagement breakdown table."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Engagement Details: {_camp_name(campaign)}')
    add_top_line(slide)

    items = [
        ('Likes', campaign.get('likes')),
        ('Comments', campaign.get('comments')),
        ('Shares', campaign.get('shares')),
        ('Reactions', campaign.get('reactions')),
        ('Follows', campaign.get('follows')),
        ('Landing Page Clicks', campaign.get('landing_page_clicks')),
        ('Company Page Clicks', campaign.get('company_page_clicks')),
        ('Other Engagements', campaign.get('other_engagements')),
        ('Conversions', campaign.get('conversions')),
        ('One-Click Leads', campaign.get('one_click_leads')),
    ]

    # Filter to items that have data
    items_with_data = [(k, v) for k, v in items if v is not None and v != 0]
    if not items_with_data:
        items_with_data = items[:6]

    rows = len(items_with_data) + 1
    table_shape = slide.shapes.add_table(
        rows, 2, Emu(2000000), Emu(1000000), Emu(5144000), Emu(320000) * rows
    )
    table = table_shape.table
    table.columns[0].width = Emu(3000000)
    table.columns[1].width = Emu(2144000)

    for j, header in enumerate(['Metric', 'Value']):
        cell = table.cell(0, j)
        set_cell_fill(cell, CLR_LINKEDIN_BLUE)
        set_cell_text(cell, header, font_size=Pt(12), bold=True,
                     color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell)

    for i, (label, value) in enumerate(items_with_data):
        row_idx = i + 1
        cell_l = table.cell(row_idx, 0)
        cell_v = table.cell(row_idx, 1)
        row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE
        set_cell_fill(cell_l, row_color)
        set_cell_fill(cell_v, row_color)
        set_cell_text(cell_l, label, font_size=FONT_SIZE_BODY, bold=True,
                     color=CLR_DARK_GRAY)
        set_cell_text(cell_v, format_number(value), font_size=FONT_SIZE_BODY,
                     alignment=PP_ALIGN.CENTER)
        set_cell_border(cell_l)
        set_cell_border(cell_v)

    add_logo(slide, logo_path)


def create_video_performance_slide(prs, campaign, logo_path):
    """Video metrics slide -- only if campaign has video data."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Video Performance: {_camp_name(campaign)}')
    add_top_line(slide)

    views = campaign.get('video_views') or 0
    q1 = campaign.get('video_first_quartile') or 0
    mid = campaign.get('video_midpoint') or 0
    q3 = campaign.get('video_third_quartile') or 0
    completions = campaign.get('video_completions') or 0
    full_screen = campaign.get('full_screen_plays') or 0

    funnel_items = [
        ('Views', views),
        ('25% Watched', q1),
        ('50% Watched', mid),
        ('75% Watched', q3),
        ('Completed', completions),
    ]

    # Watch depth (quartiles and completions) is only known when the data
    # source supplied it. View counts alone do not make a funnel.
    has_depth = (q1 + mid + q3 + completions) > 0

    if has_depth:
        chart_data = CategoryChartData()
        chart_data.categories = [item[0] for item in funnel_items]
        chart_data.add_series('Video Funnel', [item[1] for item in funnel_items])

        chart_frame = slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED,
            Emu(400000), Emu(850000), Emu(5500000), Emu(4500000),
            chart_data
        )
        chart = chart_frame.chart
        chart.has_legend = False
        plot = chart.plots[0]
        plot.gap_width = 60
        series = plot.series[0]
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE
        plot.has_data_labels = True
        plot.data_labels.show_value = True
        plot.data_labels.font.size = FONT_SIZE_CAPTION
    else:
        note = slide.shapes.add_textbox(Emu(500000), Emu(1700000), Emu(5200000), Emu(1200000))
        note.text_frame.word_wrap = True
        pn = note.text_frame.paragraphs[0]
        rn = pn.add_run()
        rn.text = ('This data has view counts only. How far people watched '
                   '(25%, 50%, 75% and complete) was not supplied, so the '
                   'watch-depth chart is left out.')
        rn.font.name = FONT_NAME
        rn.font.size = Pt(14)
        rn.font.color.rgb = CLR_SUBTLE_GRAY

    # Stats on the right
    completion_rate = (completions / views * 100) if views > 0 else 0
    stats = [
        ('Total Views', format_number(views)),
        ('Completions', format_number(completions) if has_depth else 'Not reported'),
        ('Completion Rate', f'{completion_rate:.1f}%' if has_depth else 'Not reported'),
        ('Full Screen Plays', format_number(full_screen) if (has_depth or full_screen) else 'Not reported'),
    ]

    stats_top = Emu(1000000)
    for i, (label, value) in enumerate(stats):
        y = stats_top + i * Emu(500000)
        txLbl = slide.shapes.add_textbox(Emu(6200000), y, Emu(2700000), Emu(200000))
        p = txLbl.text_frame.paragraphs[0]
        r = p.add_run()
        r.text = label
        r.font.name = FONT_NAME
        r.font.size = Pt(10)
        r.font.bold = True
        r.font.color.rgb = CLR_SUBTLE_GRAY

        txVal = slide.shapes.add_textbox(Emu(6200000), y + Emu(200000), Emu(2700000), Emu(250000))
        pv = txVal.text_frame.paragraphs[0]
        rv = pv.add_run()
        rv.text = value
        rv.font.name = FONT_NAME
        rv.font.size = Pt(22)
        rv.font.bold = True
        rv.font.color.rgb = CLR_ACCENT_DARK

    add_logo(slide, logo_path)


def create_monthly_trends_slide(prs, campaign, logo_path):
    """Monthly trends for a campaign: impressions and clicks, each on its own chart.

    The two are drawn separately because clicks are far smaller than
    impressions and would sit flat on the bottom of a shared axis.
    """
    trends = campaign.get('monthly_trends', [])
    if not trends or len(trends) < 2:
        return

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Monthly Trends: {_camp_name(campaign)}')
    add_top_line(slide)

    months = [str(t.get('month') or '') for t in trends]
    panels = [
        ('Impressions by month', [t.get('impressions') or 0 for t in trends], CLR_LINKEDIN_BLUE),
        ('Clicks by month', [t.get('clicks') or 0 for t in trends], CLR_ORANGE),
    ]
    for i, (title, values, colour) in enumerate(panels):
        chart_data = CategoryChartData()
        chart_data.categories = months
        chart_data.add_series(title, values)
        chart_frame = slide.shapes.add_chart(
            XL_CHART_TYPE.LINE_MARKERS,
            Emu(300000) + i * Emu(4300000), Emu(850000), Emu(4200000), Emu(3900000),
            chart_data
        )
        chart = chart_frame.chart
        chart.has_legend = False
        chart.has_title = True
        chart.chart_title.text_frame.text = title
        title_run = chart.chart_title.text_frame.paragraphs[0].runs[0]
        title_run.font.size = Pt(12)
        title_run.font.bold = True
        title_run.font.name = FONT_NAME
        series = chart.series[0]
        series.smooth = False
        series.format.line.color.rgb = colour
        series.format.line.width = Emu(25400)
        chart.value_axis.minimum_scale = 0
        chart.value_axis.major_gridlines.format.line.color.rgb = CLR_BORDER
        chart.value_axis.tick_labels.font.size = FONT_SIZE_CAPTION
        chart.value_axis.tick_labels.number_format = '#,##0'
        chart.value_axis.tick_labels.number_format_is_linked = False
        chart.category_axis.tick_labels.font.size = FONT_SIZE_CAPTION

    # Monthly spend below the charts (the latest 12 months at most)
    has_cost = any((t.get('cost') or 0) > 0 for t in trends)
    if has_cost:
        txSpend = slide.shapes.add_textbox(Emu(400000), Emu(4900000), Emu(8200000), Emu(500000))
        tf = txSpend.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        r1 = p.add_run()
        r1.text = 'Monthly Spend:  '
        r1.font.name = FONT_NAME
        r1.font.size = Pt(10)
        r1.font.bold = True
        r1.font.color.rgb = CLR_DARK_GRAY

        spend_parts = [f'{t.get("month", "")}: {format_currency(t.get("cost") or 0)}'
                       for t in trends[-12:]]
        r2 = p.add_run()
        r2.text = '   |   '.join(spend_parts)
        r2.font.name = FONT_NAME
        r2.font.size = Pt(9)
        r2.font.color.rgb = CLR_SUBTLE_GRAY

    # Highest and lowest month by impressions
    imp_by_month = [(t.get('month', ''), t.get('impressions') or 0) for t in trends]
    best_month = max(imp_by_month, key=lambda x: x[1])
    worst_month = min(imp_by_month, key=lambda x: x[1])
    note_top = Emu(5500000) if has_cost else Emu(4900000)
    txNote = slide.shapes.add_textbox(Emu(400000), note_top, Emu(8200000), Emu(400000))
    tf_note = txNote.text_frame
    tf_note.word_wrap = True
    p_note = tf_note.paragraphs[0]

    r_best = p_note.add_run()
    r_best.text = f'Best month: {best_month[0]} ({format_number(best_month[1])} impressions)'
    r_best.font.name = FONT_NAME
    r_best.font.size = Pt(10)
    r_best.font.bold = True
    r_best.font.color.rgb = CLR_SUCCESS_GREEN

    r_sep = p_note.add_run()
    r_sep.text = '    |    '
    r_sep.font.name = FONT_NAME
    r_sep.font.size = Pt(10)
    r_sep.font.color.rgb = CLR_SUBTLE_GRAY

    r_worst = p_note.add_run()
    r_worst.text = f'Lowest month: {worst_month[0]} ({format_number(worst_month[1])} impressions)'
    r_worst.font.name = FONT_NAME
    r_worst.font.size = Pt(10)
    r_worst.font.bold = True
    r_worst.font.color.rgb = CLR_DANGER_RED

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_creatives_slides(prs, creatives, campaign_name, logo_path):
    """Create creative ranking slides -- 2 per page."""
    if not creatives:
        return

    creatives_sorted = sorted(creatives, key=lambda c: c.get('impressions', 0), reverse=True)
    total = len(creatives_sorted)
    page_num = 0
    idx = 0

    while idx < total:
        page_num += 1
        remaining = total - idx

        if remaining >= 2:
            page_creatives = creatives_sorted[idx:idx+2]
            layout = 'two'
            idx += 2
        else:
            page_creatives = creatives_sorted[idx:idx+1]
            layout = 'one'
            idx += 1

        slide = prs.slides.add_slide(prs.slide_layouts[6])
        add_slide_bg(slide)

        total_pages = math.ceil(total / 2)
        add_heading(slide, f'Creatives By Rank: {campaign_name} ({page_num}/{total_pages})')
        add_top_line(slide)
        add_logo(slide, logo_path)

        if layout == 'two' and len(page_creatives) == 2:
            positions = [
                {'left': Emu(868678), 'top': Emu(1015636), 'size': Emu(3112227)},
                {'left': Emu(5262265), 'top': Emu(1015636), 'size': Emu(3112227)}
            ]
            label_positions = [
                {'left': Emu(1500000), 'top': Emu(4389120)},
                {'left': Emu(5900000), 'top': Emu(4389120)}
            ]
        else:
            positions = [
                {'left': Emu(3016000), 'top': Emu(1015636), 'size': Emu(3112227)}
            ]
            label_positions = [
                {'left': Emu(3700000), 'top': Emu(4389120)}
            ]

        for ci, creative in enumerate(page_creatives):
            if ci >= len(positions):
                break
            pos = positions[ci]
            rank = idx - len(page_creatives) + ci + 1

            lbl_pos = label_positions[ci]
            txRank = slide.shapes.add_textbox(
                lbl_pos['left'], lbl_pos['top'], Emu(2200000), Emu(600000)
            )
            tfr = txRank.text_frame
            tfr.word_wrap = True

            pr = tfr.paragraphs[0]
            pr.alignment = PP_ALIGN.CENTER
            rr = pr.add_run()
            rr.text = f'#{rank}'
            rr.font.name = FONT_NAME
            rr.font.size = Pt(16)
            rr.font.bold = True
            rr.font.color.rgb = CLR_ACCENT_DARK

            p_stats = tfr.add_paragraph()
            p_stats.alignment = PP_ALIGN.CENTER
            r_stats = p_stats.add_run()
            imp = format_number(creative.get('impressions'))
            clk = format_number(creative.get('clicks'))
            r_stats.text = f'{imp} imp  |  {clk} clicks'
            r_stats.font.name = FONT_NAME
            r_stats.font.size = FONT_SIZE_CAPTION
            r_stats.font.color.rgb = CLR_SUBTLE_GRAY

            image = download_image(creative.get('image_url'))
            if image:
                _add_fitted_picture(slide, image, pos['left'], pos['top'], pos['size'])
                # Add advertiser logo if available (#19)
                adv_logo = download_image(creative.get('advertiser_logo_url'))
                if adv_logo:
                    logo_size = Inches(0.5)
                    _add_fitted_picture(
                        slide, adv_logo,
                        pos['left'] + pos['size'] - logo_size, pos['top'], logo_size)
                continue

            _add_creative_placeholder(
                slide, creative.get('name') or f'Creative #{rank}',
                pos['left'], pos['top'], pos['size'])


def create_top_creatives_all_campaigns_slide(prs, campaigns, logo_path):
    """Top Creatives Across All Campaigns -- top 4 by impressions with campaign label."""
    # Collect all creatives from all campaigns
    all_creatives = []
    for camp in campaigns:
        camp_name = camp.get('display_name', camp.get('name', 'Unknown'))
        for creative in camp.get('creatives', []):
            entry = dict(creative)
            entry['_campaign_name'] = camp_name
            all_creatives.append(entry)

    if not all_creatives:
        return

    # Sort by impressions, take top 4
    all_creatives.sort(key=lambda c: c.get('impressions', 0), reverse=True)
    top_creatives = all_creatives[:4]

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Top Creatives Across All Campaigns')
    add_top_line(slide)

    count = len(top_creatives)
    if count <= 2:
        positions = [
            {'left': Emu(868678), 'top': Emu(1015636), 'size': Emu(3112227)},
            {'left': Emu(5262265), 'top': Emu(1015636), 'size': Emu(3112227)},
        ][:count]
        label_positions = [
            {'left': Emu(1000000), 'top': Emu(4389120)},
            {'left': Emu(5400000), 'top': Emu(4389120)},
        ][:count]
    else:
        # 4 in a 2x2 grid
        positions = [
            {'left': Emu(400000), 'top': Emu(950000), 'size': Emu(2200000)},
            {'left': Emu(5000000), 'top': Emu(950000), 'size': Emu(2200000)},
            {'left': Emu(400000), 'top': Emu(3500000), 'size': Emu(2200000)},
            {'left': Emu(5000000), 'top': Emu(3500000), 'size': Emu(2200000)},
        ][:count]
        label_positions = [
            {'left': Emu(2800000), 'top': Emu(950000)},
            {'left': Emu(7400000), 'top': Emu(950000)},
            {'left': Emu(2800000), 'top': Emu(3500000)},
            {'left': Emu(7400000), 'top': Emu(3500000)},
        ][:count]

    for ci, creative in enumerate(top_creatives):
        pos = positions[ci]
        lbl_pos = label_positions[ci]
        rank = ci + 1
        camp_name = creative.get('_campaign_name', '')

        # Label box
        txRank = slide.shapes.add_textbox(
            lbl_pos['left'], lbl_pos['top'], Emu(2200000), Emu(800000)
        )
        tfr = txRank.text_frame
        tfr.word_wrap = True

        pr = tfr.paragraphs[0]
        pr.alignment = PP_ALIGN.LEFT
        rr = pr.add_run()
        rr.text = f'#{rank}'
        rr.font.name = FONT_NAME
        rr.font.size = Pt(14)
        rr.font.bold = True
        rr.font.color.rgb = CLR_ACCENT_DARK

        # Campaign name
        p_camp = tfr.add_paragraph()
        p_camp.alignment = PP_ALIGN.LEFT
        rc = p_camp.add_run()
        rc.text = camp_name[:25]
        rc.font.name = FONT_NAME
        rc.font.size = Pt(9)
        rc.font.bold = True
        rc.font.color.rgb = CLR_LINKEDIN_BLUE

        # Stats
        p_stats = tfr.add_paragraph()
        p_stats.alignment = PP_ALIGN.LEFT
        r_stats = p_stats.add_run()
        imp_val = format_number(creative.get('impressions'))
        clk_val = format_number(creative.get('clicks'))
        r_stats.text = f'{imp_val} imp | {clk_val} clicks'
        r_stats.font.name = FONT_NAME
        r_stats.font.size = FONT_SIZE_CAPTION
        r_stats.font.color.rgb = CLR_SUBTLE_GRAY

        # Image, or a grey card when there is none
        image = download_image(creative.get('image_url'))
        if image:
            _add_fitted_picture(slide, image, pos['left'], pos['top'], pos['size'])
        else:
            _add_creative_placeholder(
                slide, creative.get('name') or f'Creative #{rank}',
                pos['left'], pos['top'], pos['size'])

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_thankyou_slide(prs, logo_path):
    """Final Thank You slide."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_top_band(slide)

    txBox = slide.shapes.add_textbox(Emu(457200), Emu(2400000), Emu(8229600), Emu(914400))
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    run = p.add_run()
    run.text = 'Thank You!'
    run.font.name = FONT_NAME
    run.font.size = Pt(44)
    run.font.bold = True
    run.font.color.rgb = CLR_ACCENT_DARK

    add_orange_accent(slide, Emu(3800000), Emu(3350000), Emu(1544000))

    txSub = slide.shapes.add_textbox(Emu(457200), Emu(3500000), Emu(8229600), Emu(500000))
    tf2 = txSub.text_frame
    tf2.word_wrap = True
    p2 = tf2.paragraphs[0]
    p2.alignment = PP_ALIGN.CENTER
    r2 = p2.add_run()
    r2.text = (os.environ.get('REPORT_FOOTER') or 'Generated with LinkedIn Report Automation')[:120]
    r2.font.name = FONT_NAME
    r2.font.size = Pt(14)
    r2.font.color.rgb = CLR_SUBTLE_GRAY

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- HEATMAP HELPER -----------------------------------------------------------


def _heatmap_color(value, min_val, max_val):
    """Return a soft tint on a red-yellow-green scale.

    Lowest value = light red, middle = light yellow, highest = light green.
    The tints are pale on purpose so black text stays easy to read.
    """
    low, mid, high = (0xF8, 0xD0, 0xD0), (0xFF, 0xF5, 0xC2), (0xCF, 0xEB, 0xD8)
    if max_val == min_val:
        return RGBColor(*mid)
    ratio = max(0.0, min(1.0, (value - min_val) / (max_val - min_val)))
    if ratio <= 0.5:
        a, b, w = low, mid, ratio / 0.5
    else:
        a, b, w = mid, high, (ratio - 0.5) / 0.5
    return RGBColor(*(int(a[i] + (b[i] - a[i]) * w) for i in range(3)))


# --- NEW SLIDE GENERATORS ----------------------------------------------------


def create_period_comparison_slide(prs, campaigns, logo_path):
    """Latest month against the month before, per campaign.

    Four campaigns fit on one slide. More campaigns get more slides, so no
    campaign is left out.
    """
    blocks = []
    for camp in campaigns:
        trends = camp.get('monthly_trends') or []
        if len(trends) < 2:
            continue
        prev_month = trends[-2]
        curr_month = trends[-1]
        name = (camp.get('display_name') or camp.get('name') or 'Unknown')[:24]
        label = f"{prev_month.get('month', '')} vs {curr_month.get('month', '')}".strip()

        def _ctr(month):
            imp = month.get('impressions') or 0
            return (month.get('clicks') or 0) / imp * 100 if imp else 0.0

        metrics = [
            ('Impressions', prev_month.get('impressions') or 0, curr_month.get('impressions') or 0),
            ('Clicks', prev_month.get('clicks') or 0, curr_month.get('clicks') or 0),
            ('CTR', _ctr(prev_month), _ctr(curr_month)),
            ('Spend', prev_month.get('cost') or 0, curr_month.get('cost') or 0),
        ]
        rows = []
        for metric_name, prev_val, curr_val in metrics:
            if prev_val > 0:
                pct_change = (curr_val - prev_val) / prev_val * 100
            elif curr_val > 0:
                pct_change = 100.0
            else:
                pct_change = 0.0
            rows.append((name, metric_name, prev_val, curr_val, pct_change))
        blocks.append((label, rows))

    if not blocks:
        return

    per_slide = 4
    pages = [blocks[i:i + per_slide] for i in range(0, len(blocks), per_slide)]
    headers = ['Campaign', 'Metric', 'Month before', 'Latest month', '% Change']
    col_widths = [Emu(2600000), Emu(1300000), Emu(1500000), Emu(1500000), Emu(1300000)]

    for page_no, page in enumerate(pages, start=1):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        add_slide_bg(slide)
        title = 'Month-over-Month Comparison'
        if len(pages) > 1:
            title += f' ({page_no}/{len(pages)})'
        add_heading(slide, title)
        add_top_line(slide)

        row_data = [row for _, rows in page for row in rows]
        month_labels = [label for label, rows in page for _ in rows]
        rows_n = len(row_data) + 1
        table_shape = slide.shapes.add_table(
            rows_n, len(headers), Emu(470000), Emu(900000), Emu(8200000),
            Emu(310000) * rows_n
        )
        table = table_shape.table
        for i, w in enumerate(col_widths):
            table.columns[i].width = w

        for j, header in enumerate(headers):
            cell = table.cell(0, j)
            set_cell_fill(cell, CLR_LINKEDIN_BLUE)
            set_cell_text(cell, header, font_size=FONT_SIZE_SMALL, bold=True,
                          color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
            set_cell_border(cell)

        for i, (name, metric, prev_val, curr_val, pct) in enumerate(row_data):
            row_idx = i + 1
            pct_color = CLR_SUCCESS_GREEN if pct >= 0 else CLR_DANGER_RED
            if metric == 'Spend':
                # Spending more is not good or bad on its own.
                pct_color = CLR_DARK_GRAY
                prev_display = format_currency(prev_val)
                curr_display = format_currency(curr_val)
            elif metric == 'CTR':
                prev_display = f'{prev_val:.2f}%'
                curr_display = f'{curr_val:.2f}%'
            else:
                prev_display = format_number(prev_val)
                curr_display = format_number(curr_val)

            first_of_block = (i % 4 == 0)
            name_cell = (name + chr(10) + month_labels[i]) if first_of_block else ' '
            data = [name_cell, metric, prev_display, curr_display, f'{pct:+.1f}%']
            block_no = i // 4
            row_color = CLR_ROW_LIGHT if block_no % 2 == 0 else CLR_WHITE
            for j, val in enumerate(data):
                cell = table.cell(row_idx, j)
                set_cell_fill(cell, row_color)
                color = pct_color if j == 4 else CLR_BLACK
                set_cell_text(cell, val, font_size=FONT_SIZE_CAPTION if j == 0 else FONT_SIZE_SMALL,
                              bold=(j == 0 or j == 4), color=color,
                              alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT)
                set_cell_border(cell)

        # One tall name cell per campaign (four metric rows each).
        for block_start in range(1, rows_n, 4):
            block_end = min(block_start + 3, rows_n - 1)
            if block_end > block_start:
                table.cell(block_start, 0).merge(table.cell(block_end, 0))

        add_accent_bar(slide)
        add_logo(slide, logo_path)


def _demo_rows(demo, pivot_key, legacy_key=None):
    """(name, impressions) pairs for one demographic pivot, biggest first.

    Reads the LinkedIn pivot keys (MEMBER_INDUSTRY and so on). The older
    plain keys (industries, companies, job_titles) are still accepted.
    """
    items = (demo or {}).get(pivot_key) or ((demo or {}).get(legacy_key) if legacy_key else None) or []
    rows = []
    for item in items:
        if isinstance(item, dict):
            name = item.get('displayName') or item.get('name') or 'Unknown'
            value = item.get('impressions', item.get('count', item.get('value', 0)))
            rows.append((str(name), _safe_float(value) or 0))
        elif isinstance(item, str):
            rows.append((item, 0))
    rows.sort(key=lambda x: x[1], reverse=True)
    return rows


def _join_names(names, limit):
    """Join names with commas. Past ``limit`` characters, say how many more there are."""
    shown, used = [], 0
    for name in names:
        extra = len(name) + (2 if shown else 0)
        if shown and used + extra > limit:
            break
        shown.append(name)
        used += extra
    text = ', '.join(shown)
    left = len(names) - len(shown)
    return f'{text} +{left} more' if left else text


def create_audience_overlap_slide(prs, campaigns, logo_path):
    """Audience overlap: industries and companies reached by more than one campaign."""
    industry_map = defaultdict(dict)  # industry -> {campaign name: impressions}
    company_map = defaultdict(dict)   # company -> {campaign name: impressions}

    for camp in campaigns:
        demo = camp.get('demographics', {}) or {}
        name = _camp_name(camp)
        for label, imp in _demo_rows(demo, 'MEMBER_INDUSTRY', 'industries'):
            industry_map[label][name] = industry_map[label].get(name, 0) + (imp or 0)
        for label, imp in _demo_rows(demo, 'MEMBER_COMPANY', 'companies'):
            company_map[label][name] = company_map[label].get(name, 0) + (imp or 0)

    # Keep only audiences that appear in 2 or more campaigns
    shared_industries = {k: v for k, v in industry_map.items() if len(v) >= 2}
    shared_companies = {k: v for k, v in company_map.items() if len(v) >= 2}

    if not shared_industries and not shared_companies:
        return  # nothing is shared, so there is nothing to show

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Audience Overlap Analysis')
    add_top_line(slide)

    total_campaigns = len(campaigns)
    row_h = Emu(300000)
    current_top = Emu(900000)

    for first_header, shared in (('Industry', shared_industries), ('Company', shared_companies)):
        if not shared:
            continue
        items = sorted(shared.items(),
                       key=lambda kv: (len(kv[1]), sum(kv[1].values())), reverse=True)[:6]
        rows = len(items) + 1
        table_shape = slide.shapes.add_table(
            rows, 4, Emu(300000), current_top, Emu(8400000), row_h * rows
        )
        table = table_shape.table
        for j, w in enumerate([Emu(2400000), Emu(3600000), Emu(1000000), Emu(1400000)]):
            table.columns[j].width = w

        for j, header in enumerate([first_header, 'Seen in', 'Campaigns', 'Impressions']):
            cell = table.cell(0, j)
            set_cell_fill(cell, CLR_LINKEDIN_BLUE)
            set_cell_text(cell, header, font_size=FONT_SIZE_SMALL, bold=True,
                         color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
            set_cell_border(cell)

        for i, (label, by_campaign) in enumerate(items):
            row_idx = i + 1
            names = sorted(by_campaign, key=by_campaign.get, reverse=True)
            if len(names) == total_campaigns and total_campaigns > 2:
                seen_in = f'All {total_campaigns} campaigns'
            else:
                seen_in = _join_names(names, 56)
            values = [_shorten(label, 38), seen_in, str(len(names)),
                      format_number(sum(by_campaign.values()))]
            row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE
            for j, val in enumerate(values):
                cell = table.cell(row_idx, j)
                set_cell_fill(cell, row_color)
                set_cell_text(cell, val, font_size=FONT_SIZE_SMALL,
                             alignment=PP_ALIGN.CENTER if j >= 2 else PP_ALIGN.LEFT)
                set_cell_border(cell)

        current_top = current_top + row_h * rows + Emu(150000)

    _add_note(slide, 'Shows the top 6 of each kind, by how many campaigns reached them '
              'and then by impressions.', Emu(300000), current_top, Emu(8400000))

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demographics_summary_slide(prs, campaign, logo_path):
    """Demographics summary: top 5 industries, job titles, companies as bar charts."""
    demo = campaign.get('demographics', {})
    if not demo:
        return

    industries = _demo_rows(demo, 'MEMBER_INDUSTRY', 'industries')
    job_titles = _demo_rows(demo, 'MEMBER_JOB_TITLE', 'job_titles')
    companies = _demo_rows(demo, 'MEMBER_COMPANY', 'companies')

    if not industries and not job_titles and not companies:
        return

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    camp_name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Audience Summary: {camp_name}')
    add_top_line(slide)

    chart_configs = []  # (title, labels, values)

    def _extract_top5(items):
        """Top 5 (name, impressions) pairs, listed so the biggest bar is on top."""
        top = [(name[:28], value) for name, value in items[:5]]
        return list(reversed(top))

    for chart_title, items in (('Top industries by impressions', industries),
                               ('Top job titles by impressions', job_titles),
                               ('Top companies by impressions', companies)):
        top5 = _extract_top5(items)
        if top5:
            chart_configs.append((chart_title, [x[0] for x in top5], [x[1] for x in top5]))

    if not chart_configs:
        return

    num_charts = len(chart_configs)
    chart_height = Emu(1780000) if num_charts == 3 else Emu(2600000)
    chart_width = Emu(8000000)
    start_top = Emu(850000)
    gap = Emu(100000)

    for i, (title, labels, values) in enumerate(chart_configs):
        top = start_top + i * (chart_height + gap)

        chart_data = CategoryChartData()
        chart_data.categories = labels
        chart_data.add_series(title, values)

        chart_frame = slide.shapes.add_chart(
            XL_CHART_TYPE.BAR_CLUSTERED,
            Emu(500000), top, chart_width, chart_height,
            chart_data
        )
        chart = chart_frame.chart
        chart.has_legend = False
        chart.has_title = True
        chart.chart_title.text_frame.text = title
        title_run = chart.chart_title.text_frame.paragraphs[0].runs[0]
        title_run.font.size = FONT_SIZE_SMALL
        title_run.font.bold = True
        title_run.font.name = FONT_NAME
        plot = chart.plots[0]
        plot.gap_width = 50
        series = plot.series[0]
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE
        plot.has_data_labels = True
        plot.data_labels.show_value = True
        plot.data_labels.number_format = '#,##0'
        plot.data_labels.number_format_is_linked = False
        plot.data_labels.font.size = FONT_SIZE_CAPTION
        chart.value_axis.major_gridlines.format.line.color.rgb = CLR_BORDER
        chart.value_axis.tick_labels.font.size = FONT_SIZE_CAPTION
        chart.category_axis.tick_labels.font.size = FONT_SIZE_CAPTION

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_campaign_funnel_slide(prs, campaign, logo_path):
    """Campaign funnel: Impressions -> Clicks -> Conversions, with the rates between them."""
    imp = campaign.get('impressions') or 0
    clicks = campaign.get('clicks') or 0
    eng = campaign.get('engagements') or 0
    conv = campaign.get('conversions') or 0

    if not conv:
        return  # only show if conversion data exists

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Campaign Funnel: {_camp_name(campaign)}')
    add_top_line(slide)

    stages = [('Impressions', imp), ('Clicks', clicks), ('Conversions', conv)]
    _draw_funnel(slide, stages, Emu(500000), Emu(1100000), Emu(5600000), Emu(4400000))

    stats = []
    if imp > 0:
        stats.append(('Click-through rate', f'{clicks / imp * 100:.2f}%'))
    if clicks > 0:
        stats.append(('Conversion rate (of clicks)', f'{conv / clicks * 100:.2f}%'))
    if imp > 0 and eng:
        stats.append(('Engagement rate', f'{eng / imp * 100:.2f}%'))
    cost = _safe_float(campaign.get('cost_usd'))
    if cost and conv:
        stats.append(('Cost per conversion', format_currency(cost / conv)))
    _add_side_stats(slide, stats)

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_ai_insights_slide(prs, campaigns, logo_path):
    """AI-written insights slide.

    Uses whichever AI provider is set up (Ollama, Claude or OpenAI, see
    ``src/ollama_insights.py``). When none is set up, or AI is switched off,
    no slide is added and the reason is printed. Returns True when a slide
    was added.
    """
    try:
        from .ollama_insights import ai_status, generate_insights
        status = ai_status()
        if not status['enabled']:
            print(f"    {status['message']}", file=sys.stderr)
            return False
        insights = [i for i in generate_insights(campaigns, allow_rules=False)
                    if isinstance(i, dict) and (i.get('insight') or i.get('title'))][:5]
        if not insights:
            print("    The AI model gave no usable insights. Slide skipped.", file=sys.stderr)
            return False

        slide = prs.slides.add_slide(prs.slide_layouts[6])
        add_slide_bg(slide)
        add_heading(slide, 'AI-Powered Insights')
        add_top_line(slide)

        txBox = slide.shapes.add_textbox(Emu(500000), Emu(900000), Emu(8100000), Emu(5000000))
        tf = txBox.text_frame
        tf.word_wrap = True

        for i, item in enumerate(insights):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.space_before = Pt(6)
            p.space_after = Pt(2)
            r_num = p.add_run()
            r_num.text = f"{i + 1}.  {str(item.get('title') or 'Insight')[:90]}"
            r_num.font.name = FONT_NAME
            r_num.font.size = Pt(12)
            r_num.font.bold = True
            r_num.font.color.rgb = CLR_LINKEDIN_BLUE

            body = ' '.join(str(item.get(k) or '').strip()
                            for k in ('insight', 'recommendation')).strip()
            if body:
                p_body = tf.add_paragraph()
                p_body.space_after = Pt(4)
                r_text = p_body.add_run()
                r_text.text = body[:330]
                r_text.font.name = FONT_NAME
                r_text.font.size = Pt(10)
                r_text.font.color.rgb = CLR_DARK_GRAY

        txNote = slide.shapes.add_textbox(Emu(500000), Emu(6050000), Emu(8100000), Emu(300000))
        pn = txNote.text_frame.paragraphs[0]
        rn = pn.add_run()
        rn.text = (f"Written by an AI model ({status['provider']}) from the campaign data. "
                   "Check it against the numbers before sharing.")
        rn.font.name = FONT_NAME
        rn.font.size = FONT_SIZE_CAPTION
        rn.font.color.rgb = CLR_SUBTLE_GRAY
        rn.font.italic = True

        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return True

    except Exception as e:
        print(f"    AI insights slide skipped: {e}", file=sys.stderr)
        return False


# --- BENCHMARKS 2026 ----------------------------------------------------------

BENCHMARKS_2026 = {
    'ctr_single_image': 0.56,
    'ctr_carousel': 0.40,
    'ctr_video': 0.44,
    'ctr_message': 3.0,
    'cpc_avg': 5.58,
    'cpm_avg': 33.80,
    'engagement_rate_non_video': 0.5,
    'engagement_rate_video': 1.6,
    'video_view_through_rate': 29.5,
    'lead_form_completion_rate': 10.0,
    'conversion_rate': 6.1,
}


# --- DEMOGRAPHIC SLIDES (PER-CAMPAIGN) --------------------------------------


def create_demo_companies_slide(prs, campaign, logo_path):
    """Top Companies by impressions for a single campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Top Companies: {name}')
    add_top_line(slide)

    demos = campaign.get('demographics', {})
    companies = demos.get('MEMBER_COMPANY', [])
    companies = sorted(companies, key=lambda x: x.get('impressions', 0), reverse=True)[:10]
    companies = list(reversed(companies))

    if not companies:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No company data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    chart_data = CategoryChartData()
    chart_data.categories = [c.get('displayName', 'Unknown')[:30] for c in companies]
    chart_data.add_series('Impressions', [c.get('impressions', 0) for c in companies])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Emu(400000), Emu(900000),
        Emu(8300000), Emu(5500000), chart_data
    ).chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 80
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demo_industries_slide(prs, campaign, logo_path):
    """Top Industries by impressions for a single campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Top Industries: {name}')
    add_top_line(slide)

    demos = campaign.get('demographics', {})
    industries = demos.get('MEMBER_INDUSTRY', [])
    industries = sorted(industries, key=lambda x: x.get('impressions', 0), reverse=True)[:10]
    industries = list(reversed(industries))

    if not industries:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No industry data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    chart_data = CategoryChartData()
    chart_data.categories = [c.get('displayName', 'Unknown')[:30] for c in industries]
    chart_data.add_series('Impressions', [c.get('impressions', 0) for c in industries])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Emu(400000), Emu(900000),
        Emu(8300000), Emu(5500000), chart_data
    ).chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 80
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demo_job_titles_slide(prs, campaign, logo_path):
    """Top Job Titles by impressions for a single campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Top Job Titles: {name}')
    add_top_line(slide)

    demos = campaign.get('demographics', {})
    titles = demos.get('MEMBER_JOB_TITLE', [])
    titles = sorted(titles, key=lambda x: x.get('impressions', 0), reverse=True)[:10]
    titles = list(reversed(titles))

    if not titles:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No job title data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    chart_data = CategoryChartData()
    chart_data.categories = [c.get('displayName', 'Unknown')[:30] for c in titles]
    chart_data.add_series('Impressions', [c.get('impressions', 0) for c in titles])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Emu(400000), Emu(900000),
        Emu(8300000), Emu(5500000), chart_data
    ).chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 80
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demo_job_functions_slide(prs, campaign, logo_path):
    """Top Job Functions by impressions for a single campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Top Job Functions: {name}')
    add_top_line(slide)

    demos = campaign.get('demographics', {})
    functions = demos.get('MEMBER_JOB_FUNCTION', [])
    functions = sorted(functions, key=lambda x: x.get('impressions', 0), reverse=True)[:10]
    functions = list(reversed(functions))

    if not functions:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No job function data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    chart_data = CategoryChartData()
    chart_data.categories = [c.get('displayName', 'Unknown')[:30] for c in functions]
    chart_data.add_series('Impressions', [c.get('impressions', 0) for c in functions])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Emu(400000), Emu(900000),
        Emu(8300000), Emu(5500000), chart_data
    ).chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 80
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demo_seniority_slide(prs, campaign, logo_path):
    """Seniority Distribution pie chart for a single campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Seniority Distribution: {name}')
    add_top_line(slide)

    demos = campaign.get('demographics', {})
    seniority_raw = demos.get('MEMBER_SENIORITY', [])

    # Merge duplicates (same displayName from different URNs)
    merged = {}
    for s in seniority_raw:
        dn = s.get('displayName', 'Unknown')
        merged[dn] = merged.get(dn, 0) + s.get('impressions', 0)
    seniority = [{'displayName': k, 'impressions': v} for k, v in merged.items()]
    seniority.sort(key=lambda x: x['impressions'], reverse=True)

    if not seniority:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No seniority data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    chart_data = CategoryChartData()
    chart_data.categories = [s.get('displayName', 'Unknown')[:30] for s in seniority]
    chart_data.add_series('Impressions', [s.get('impressions', 0) for s in seniority])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.PIE, Emu(1200000), Emu(900000),
        Emu(6500000), Emu(5200000), chart_data
    ).chart
    chart.has_legend = True
    chart.legend.position = 2  # RIGHT
    chart.legend.include_in_layout = False
    chart.legend.font.size = FONT_SIZE_SMALL
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.show_percentage = True
    plot.data_labels.show_value = False
    plot.data_labels.font.size = FONT_SIZE_CAPTION

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demo_company_size_slide(prs, campaign, logo_path):
    """Company Size Distribution pie chart for a single campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Company Size Distribution: {name}')
    add_top_line(slide)

    demos = campaign.get('demographics', {})
    sizes_raw = demos.get('MEMBER_COMPANY_SIZE', [])

    # Merge duplicates (same displayName from different URNs)
    merged = {}
    for s in sizes_raw:
        dn = s.get('displayName', 'Unknown')
        merged[dn] = merged.get(dn, 0) + s.get('impressions', 0)
    sizes = [{'displayName': k, 'impressions': v} for k, v in merged.items()]
    sizes.sort(key=lambda x: x['impressions'], reverse=True)

    if not sizes:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No company size data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    chart_data = CategoryChartData()
    chart_data.categories = [s.get('displayName', 'Unknown')[:30] for s in sizes]
    chart_data.add_series('Impressions', [s.get('impressions', 0) for s in sizes])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.PIE, Emu(1200000), Emu(900000),
        Emu(6500000), Emu(5200000), chart_data
    ).chart
    chart.has_legend = True
    chart.legend.position = 2  # RIGHT
    chart.legend.include_in_layout = False
    chart.legend.font.size = FONT_SIZE_SMALL
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.show_percentage = True
    plot.data_labels.show_value = False
    plot.data_labels.font.size = FONT_SIZE_CAPTION

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demo_geography_slide(prs, campaign, logo_path):
    """Geographic Distribution bar chart for a single campaign."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Geographic Distribution: {name}')
    add_top_line(slide)

    demos = campaign.get('demographics', {})
    geo_data = demos.get('MEMBER_REGION_V2', demos.get('MEMBER_COUNTRY_V2', []))
    geo_data = sorted(geo_data, key=lambda x: x.get('impressions', 0), reverse=True)[:10]
    geo_data = list(reversed(geo_data))

    if not geo_data:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No geographic data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    chart_data = CategoryChartData()
    chart_data.categories = [c.get('displayName', 'Unknown')[:30] for c in geo_data]
    chart_data.add_series('Impressions', [c.get('impressions', 0) for c in geo_data])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Emu(400000), Emu(900000),
        Emu(8300000), Emu(5500000), chart_data
    ).chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 80
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_demo_device_slide(prs, campaign, logo_path):
    """Device Breakdown pie chart for a single campaign."""
    device_data = campaign.get('device_breakdown', [])
    if not device_data:
        return  # skip if no device data

    # Map API device names to friendly display names
    DEVICE_NAMES = {
        'MOBILE_APP': 'Mobile App',
        'DESKTOP_WEB': 'Desktop',
        'MOBILE_WEB': 'Mobile Web',
        'TABLET': 'Tablet',
        'CONNECTED_TV': 'Connected TV',
    }

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    name = campaign.get('display_name', campaign.get('name', 'Unknown'))
    add_heading(slide, f'Device Breakdown: {name}')
    add_top_line(slide)

    chart_data = CategoryChartData()
    labels = []
    for d in device_data:
        raw = d.get('displayName') or d.get('name') or d.get('device') or 'Unknown'
        labels.append(DEVICE_NAMES.get(raw, raw.replace('_', ' ').title())[:30])
    chart_data.categories = labels
    chart_data.add_series('Impressions', [d.get('impressions', d.get('count', 0)) for d in device_data])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.PIE, Emu(1200000), Emu(900000),
        Emu(6500000), Emu(5200000), chart_data
    ).chart
    chart.has_legend = True
    chart.legend.position = 2  # RIGHT
    chart.legend.include_in_layout = False
    chart.legend.font.size = FONT_SIZE_SMALL
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.show_percentage = True
    plot.data_labels.show_value = False
    plot.data_labels.font.size = FONT_SIZE_CAPTION

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- AGGREGATE DEMOGRAPHIC SLIDES -------------------------------------------


def create_aggregate_industry_slide(prs, campaigns, logo_path):
    """Aggregate top 15 industries across all campaigns."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Top Industries: All Campaigns')
    add_top_line(slide)

    industry_totals = defaultdict(int)
    for camp in campaigns:
        demos = camp.get('demographics', {})
        for ind in demos.get('MEMBER_INDUSTRY', []):
            display = ind.get('displayName', 'Unknown')
            industry_totals[display] += ind.get('impressions', 0)

    if not industry_totals:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No industry data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    sorted_industries = sorted(industry_totals.items(), key=lambda x: x[1], reverse=True)[:15]
    sorted_industries = list(reversed(sorted_industries))

    chart_data = CategoryChartData()
    chart_data.categories = [ind[:30] for ind, _ in sorted_industries]
    chart_data.add_series('Impressions', [val for _, val in sorted_industries])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.BAR_CLUSTERED, Emu(400000), Emu(900000),
        Emu(8300000), Emu(5500000), chart_data
    ).chart
    chart.has_legend = False
    plot = chart.plots[0]
    plot.gap_width = 60
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_LINKEDIN_BLUE

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_aggregate_seniority_slide(prs, campaigns, logo_path):
    """Aggregate seniority distribution across all campaigns (pie chart)."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Seniority Distribution: All Campaigns')
    add_top_line(slide)

    seniority_totals = defaultdict(int)
    for camp in campaigns:
        demos = camp.get('demographics', {})
        for s in demos.get('MEMBER_SENIORITY', []):
            display = s.get('displayName', 'Unknown')
            seniority_totals[display] += s.get('impressions', 0)

    if not seniority_totals:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No seniority data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    sorted_seniority = sorted(seniority_totals.items(), key=lambda x: x[1], reverse=True)

    chart_data = CategoryChartData()
    chart_data.categories = [s[:30] for s, _ in sorted_seniority]
    chart_data.add_series('Impressions', [val for _, val in sorted_seniority])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.PIE, Emu(1200000), Emu(900000),
        Emu(6500000), Emu(5200000), chart_data
    ).chart
    chart.has_legend = True
    chart.legend.position = 2  # RIGHT
    chart.legend.include_in_layout = False
    chart.legend.font.size = FONT_SIZE_SMALL
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.show_percentage = True
    plot.data_labels.show_value = False
    plot.data_labels.font.size = FONT_SIZE_CAPTION

    add_accent_bar(slide)
    add_logo(slide, logo_path)


def create_aggregate_company_size_slide(prs, campaigns, logo_path):
    """Aggregate company size distribution across all campaigns (pie chart)."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Company Size Distribution: All Campaigns')
    add_top_line(slide)

    size_totals = defaultdict(int)
    for camp in campaigns:
        demos = camp.get('demographics', {})
        for s in demos.get('MEMBER_COMPANY_SIZE', []):
            display = s.get('displayName', 'Unknown')
            size_totals[display] += s.get('impressions', 0)

    if not size_totals:
        txNo = slide.shapes.add_textbox(Emu(2500000), Emu(3000000), Emu(4000000), Emu(400000))
        p = txNo.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = 'No company size data available'
        r.font.name = FONT_NAME
        r.font.size = Pt(14)
        r.font.color.rgb = CLR_SUBTLE_GRAY
        add_accent_bar(slide)
        add_logo(slide, logo_path)
        return

    sorted_sizes = sorted(size_totals.items(), key=lambda x: x[1], reverse=True)

    chart_data = CategoryChartData()
    chart_data.categories = [s[:30] for s, _ in sorted_sizes]
    chart_data.add_series('Impressions', [val for _, val in sorted_sizes])

    chart = slide.shapes.add_chart(
        XL_CHART_TYPE.PIE, Emu(1200000), Emu(900000),
        Emu(6500000), Emu(5200000), chart_data
    ).chart
    chart.has_legend = True
    chart.legend.position = 2  # RIGHT
    chart.legend.include_in_layout = False
    chart.legend.font.size = FONT_SIZE_SMALL
    plot = chart.plots[0]
    plot.has_data_labels = True
    plot.data_labels.show_percentage = True
    plot.data_labels.show_value = False
    plot.data_labels.font.size = FONT_SIZE_CAPTION

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- VIRAL PERFORMANCE SLIDE ------------------------------------------------


def create_viral_performance_slide(prs, campaign, logo_path):
    """Viral performance: what people's shares added on top of the paid results.

    LinkedIn reports viral impressions, clicks and engagements separately
    from the paid ones. They are extra results, not a part of the paid
    totals, so nothing is subtracted here.
    """
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Viral Performance: {_camp_name(campaign)}')
    add_top_line(slide)

    rows = [
        ('Impressions', campaign.get('impressions') or 0, campaign.get('viral_impressions') or 0),
        ('Clicks', campaign.get('clicks') or 0, campaign.get('viral_clicks') or 0),
        ('Engagements', campaign.get('engagements') or 0,
         campaign.get('viral_total_engagements') or 0),
    ]
    shares = [(viral / paid * 100) if paid > 0 else None for _, paid, viral in rows]

    # Table: paid next to viral
    table_shape = slide.shapes.add_table(
        len(rows) + 1, 4, Emu(400000), Emu(950000), Emu(5800000), Emu(360000) * (len(rows) + 1)
    )
    table = table_shape.table
    for j, w in enumerate([Emu(1600000), Emu(1400000), Emu(1400000), Emu(1400000)]):
        table.columns[j].width = w
    for j, header in enumerate(['Metric', 'Paid', 'Viral', 'Viral as % of paid']):
        cell = table.cell(0, j)
        set_cell_fill(cell, CLR_LINKEDIN_BLUE)
        set_cell_text(cell, header, font_size=FONT_SIZE_SMALL, bold=True,
                     color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell)
    for i, ((label, paid, viral), share) in enumerate(zip(rows, shares)):
        row_idx = i + 1
        row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE
        values = [label, format_number(paid), format_number(viral),
                  _pct(share) if share is not None else 'N/A']
        for j, val in enumerate(values):
            cell = table.cell(row_idx, j)
            set_cell_fill(cell, row_color)
            set_cell_text(cell, val, font_size=Pt(11), bold=(j == 0),
                         alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT)
            set_cell_border(cell)

    # Chart: viral as a share of paid, so all three bars share one scale
    chart_data = CategoryChartData()
    chart_data.categories = [label for label, _, _ in rows]
    chart_data.add_series('Viral as % of paid', [round(s, 2) if s is not None else 0 for s in shares])
    chart_frame = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        Emu(400000), Emu(2600000), Emu(5800000), Emu(3100000),
        chart_data
    )
    chart = chart_frame.chart
    chart.has_legend = False
    chart.has_title = True
    chart.chart_title.text_frame.text = 'Viral results as a share of paid results (%)'
    title_run = chart.chart_title.text_frame.paragraphs[0].runs[0]
    title_run.font.size = Pt(12)
    title_run.font.bold = True
    title_run.font.name = FONT_NAME
    plot = chart.plots[0]
    plot.gap_width = 100
    series = plot.series[0]
    series.format.fill.solid()
    series.format.fill.fore_color.rgb = CLR_ORANGE
    plot.has_data_labels = True
    plot.data_labels.show_value = True
    plot.data_labels.number_format = '0.00"%"'
    plot.data_labels.number_format_is_linked = False
    plot.data_labels.font.size = FONT_SIZE_CAPTION
    chart.value_axis.minimum_scale = 0
    chart.value_axis.major_gridlines.format.line.color.rgb = CLR_BORDER
    chart.value_axis.tick_labels.font.size = FONT_SIZE_CAPTION
    chart.category_axis.tick_labels.font.size = FONT_SIZE_SMALL

    _add_note(slide, 'Viral results come from people sharing the ad. LinkedIn counts them '
              'separately, so they are on top of the paid numbers.',
              Emu(400000), Emu(5750000), Emu(5800000), Emu(450000))

    stats = [
        ('Viral Impressions', format_number(rows[0][2])),
        ('Viral Clicks', format_number(rows[1][2])),
        ('Viral Engagements', format_number(rows[2][2])),
    ]
    if shares[0] is not None:
        stats.append(('Amplification Rate', f'{shares[0]:.2f}%'))
    _add_side_stats(slide, stats, spacing=Emu(550000))

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- LEAD GEN FUNNEL SLIDE --------------------------------------------------


def create_lead_gen_funnel_slide(prs, campaign, logo_path):
    """Lead generation funnel with the rate between each step and the cost per lead."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Lead Generation Funnel: {_camp_name(campaign)}')
    add_top_line(slide)

    impressions = campaign.get('impressions') or 0
    clicks = campaign.get('clicks') or 0
    form_opens = campaign.get('one_click_lead_form_opens') or 0
    leads = campaign.get('one_click_leads') or 0
    qualified = campaign.get('qualified_leads') or 0

    stages = [('Impressions', impressions)]
    if clicks > 0:
        stages.append(('Clicks', clicks))
    if form_opens > 0:
        stages.append(('Form opens', form_opens))
    stages.append(('Leads', leads))
    if qualified > 0:
        stages.append(('Qualified leads', qualified))

    _draw_funnel(slide, stages, Emu(500000), Emu(1000000), Emu(5600000), Emu(4700000))

    stats = []
    if impressions > 0 and clicks > 0:
        stats.append(('Click-through rate', f'{clicks / impressions * 100:.2f}%'))
    if form_opens > 0:
        stats.append(('Form completion rate', f'{leads / form_opens * 100:.2f}%'))
    elif clicks > 0:
        stats.append(('Leads per click', f'{leads / clicks * 100:.2f}%'))
    cost = _safe_float(campaign.get('cost_usd'))
    if cost and leads > 0:
        stats.append(('Cost per lead', format_currency(cost / leads)))
    if cost and qualified > 0:
        stats.append(('Cost per qualified lead', format_currency(cost / qualified)))
    _add_side_stats(slide, stats)

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- MESSAGING PERFORMANCE SLIDE --------------------------------------------


def create_messaging_performance_slide(prs, campaign, logo_path):
    """Messaging ads funnel: Sends -> Opens -> Clicks -> Conversions."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Messaging Performance: {_camp_name(campaign)}')
    add_top_line(slide)

    sends = campaign.get('sends') or 0
    opens = campaign.get('opens') or 0
    clicks = campaign.get('clicks') or 0
    conv = campaign.get('conversions') or 0

    stages = [('Sends', sends), ('Opens', opens), ('Clicks', clicks)]
    if conv > 0:
        stages.append(('Conversions', conv))

    _draw_funnel(slide, stages, Emu(500000), Emu(1100000), Emu(5600000), Emu(4400000))

    stats = []
    if sends > 0:
        stats.append(('Open rate', f'{opens / sends * 100:.2f}%'))
    if opens > 0:
        stats.append(('Click rate (of opens)', f'{clicks / opens * 100:.2f}%'))
    if sends > 0:
        stats.append(('Click rate (of sends)', f'{clicks / sends * 100:.2f}%'))
    cost = _safe_float(campaign.get('cost_usd'))
    if cost and sends > 0:
        stats.append(('Cost per send', format_currency(cost / sends)))
    _add_side_stats(slide, stats)

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- DOCUMENT PERFORMANCE SLIDE ---------------------------------------------


def create_document_performance_slide(prs, campaign, logo_path):
    """Document ads funnel: Impressions -> 25% -> 50% -> 75% -> read to the end."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, f'Document Performance: {_camp_name(campaign)}')
    add_top_line(slide)

    impressions = campaign.get('impressions') or 0
    q1 = campaign.get('document_first_quartile') or 0
    mid = campaign.get('document_midpoint') or 0
    q3 = campaign.get('document_third_quartile') or 0
    completions = campaign.get('document_completions') or 0

    stages = [
        ('Impressions', impressions),
        ('Read 25%', q1),
        ('Read 50%', mid),
        ('Read 75%', q3),
        ('Read to the end', completions),
    ]
    _draw_funnel(slide, stages, Emu(500000), Emu(1000000), Emu(5600000), Emu(4700000))

    stats = []
    if impressions > 0:
        stats.append(('Started reading (of impressions)', f'{q1 / impressions * 100:.2f}%'))
        stats.append(('Read to the end (of impressions)', f'{completions / impressions * 100:.2f}%'))
    if q1 > 0:
        stats.append(('Finished, of those who started', f'{completions / q1 * 100:.1f}%'))
    _add_side_stats(slide, stats)

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- DETAILED BENCHMARKS SLIDE ----------------------------------------------


def create_detailed_benchmarks_slide(prs, campaigns, logo_path):
    """Performance vs 2026 Industry Benchmarks table with color-coding."""
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    add_slide_bg(slide)
    add_heading(slide, 'Performance vs 2026 Industry Benchmarks')
    add_top_line(slide)

    total_impressions = sum(c.get('impressions') or 0 for c in campaigns)
    total_clicks = sum(c.get('clicks') or 0 for c in campaigns)
    total_engagements = sum(c.get('engagements') or 0 for c in campaigns)
    total_spend = sum(_safe_float(c.get('cost_usd')) or 0 for c in campaigns)
    total_video_views = sum(c.get('video_views') or 0 for c in campaigns)
    total_video_completions = sum(c.get('video_completions') or 0 for c in campaigns)

    overall_ctr = (total_clicks / total_impressions * 100) if total_impressions > 0 else 0
    overall_cpc = (total_spend / total_clicks) if total_clicks > 0 else 0
    overall_cpm = (total_spend / total_impressions * 1000) if total_impressions > 0 else 0
    overall_eng_rate = (total_engagements / total_impressions * 100) if total_impressions > 0 else 0
    video_vtr = (total_video_completions / total_video_views * 100) if total_video_views > 0 else 0

    # Build rows: (Metric, Your Performance, Benchmark, is_beating)
    rows_data = []

    # Overall CTR
    rows_data.append(('Overall CTR', f'{overall_ctr:.2f}%',
                      f'{BENCHMARKS_2026["ctr_single_image"]:.2f}%',
                      overall_ctr >= BENCHMARKS_2026['ctr_single_image']))

    # CPC
    if total_spend > 0 and total_clicks > 0:
        rows_data.append(('Avg. CPC', format_currency(overall_cpc),
                          format_currency(BENCHMARKS_2026['cpc_avg']),
                          overall_cpc <= BENCHMARKS_2026['cpc_avg']))  # lower is better

    # CPM
    if total_spend > 0 and total_impressions > 0:
        rows_data.append(('Avg. CPM', format_currency(overall_cpm),
                          format_currency(BENCHMARKS_2026['cpm_avg']),
                          overall_cpm <= BENCHMARKS_2026['cpm_avg']))  # lower is better

    # Engagement Rate
    if total_engagements > 0:
        bench_eng = BENCHMARKS_2026['engagement_rate_non_video']
        rows_data.append(('Engagement Rate', f'{overall_eng_rate:.2f}%',
                          f'{bench_eng:.1f}%',
                          overall_eng_rate >= bench_eng))

    # Video View Through Rate (only when completion counts were supplied)
    if total_video_views > 0 and total_video_completions > 0:
        rows_data.append(('Video View-Through Rate', f'{video_vtr:.1f}%',
                          f'{BENCHMARKS_2026["video_view_through_rate"]:.1f}%',
                          video_vtr >= BENCHMARKS_2026['video_view_through_rate']))

    if not rows_data:
        rows_data.append(('Overall CTR', f'{overall_ctr:.2f}%',
                          f'{BENCHMARKS_2026["ctr_single_image"]:.2f}%',
                          overall_ctr >= BENCHMARKS_2026['ctr_single_image']))

    headers = ['Metric', 'Your Performance', 'Industry Benchmark', 'Compared']
    rows = len(rows_data) + 1
    cols = len(headers)
    col_widths = [Emu(2500000), Emu(2000000), Emu(2200000), Emu(1500000)]
    row_height = Emu(400000)
    table_height = min(row_height * rows, Emu(5200000))

    table_shape = slide.shapes.add_table(
        rows, cols, Emu(500000), Emu(1000000), Emu(8200000), table_height
    )
    table = table_shape.table
    for i, w in enumerate(col_widths):
        table.columns[i].width = w

    for j, header in enumerate(headers):
        cell = table.cell(0, j)
        set_cell_fill(cell, CLR_LINKEDIN_BLUE)
        set_cell_text(cell, header, font_size=FONT_SIZE_SMALL, bold=True,
                     color=CLR_WHITE, alignment=PP_ALIGN.CENTER)
        set_cell_border(cell)

    for i, (metric, perf, bench, beating) in enumerate(rows_data):
        row_idx = i + 1
        status_text = 'Better' if beating else 'Behind'
        status_color = CLR_SUCCESS_GREEN if beating else CLR_DANGER_RED
        row_color = CLR_ROW_LIGHT if row_idx % 2 == 1 else CLR_WHITE

        for j, val in enumerate([metric, perf, bench, status_text]):
            cell = table.cell(row_idx, j)
            if j == 3:
                set_cell_fill(cell, row_color)
                set_cell_text(cell, val, font_size=FONT_SIZE_SMALL, bold=True,
                             color=status_color, alignment=PP_ALIGN.CENTER)
            else:
                set_cell_fill(cell, row_color)
                set_cell_text(cell, val, font_size=FONT_SIZE_SMALL,
                             bold=(j == 0),
                             alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT)
            set_cell_border(cell)

    # Footer note
    note_top = Emu(1000000) + row_height * rows + Emu(100000)
    txNote = slide.shapes.add_textbox(Emu(500000), note_top, Emu(8200000), Emu(300000))
    pn = txNote.text_frame.paragraphs[0]
    rn = pn.add_run()
    rn.text = ('Benchmarks are rough 2026 averages for LinkedIn ads and vary by industry and '
               'region. For CPC and CPM, lower is better.')
    rn.font.name = FONT_NAME
    rn.font.size = FONT_SIZE_CAPTION
    rn.font.color.rgb = CLR_SUBTLE_GRAY
    rn.font.italic = True

    add_accent_bar(slide)
    add_logo(slide, logo_path)


# --- MAIN ---------------------------------------------------------------------


def _env_flag(name, default=False):
    """Read a true/false setting from the environment."""
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def generate_report(input_json_path, output_pptx_path,
                    logo_path='assets/logo.png', csv_dir=None,
                    include_ai=None, export_pdf_too=None):
    """Generate the full PPTX report from JSON input.

    include_ai: True or False to force the AI insights slide on or off.
        None (default) follows the AI_INSIGHTS_ENABLED setting.
    export_pdf_too: True to also save a PDF next to the deck (needs
        LibreOffice). None (default) follows the PDF_EXPORT setting.

    Returns a dict: {'pptx', 'pdf', 'slides', 'campaigns', 'sheet_url'}.
    Raises ValueError when the input has no campaigns.
    """
    with open(input_json_path, 'r', encoding='utf-8') as f:
        raw_data = json.load(f)

    # Clean the data and work out every ratio in one place, so the deck shows
    # the same numbers as the dashboard.
    from .metrics import normalize_report
    data = normalize_report(raw_data)
    campaigns = data['campaigns']
    if not campaigns:
        raise ValueError(
            'This report has no campaigns, so there is nothing to put in a deck. '
            'Check the input file or the campaign selection.')

    report_date = data.get('report_date') or datetime.now().strftime('%d-%m-%Y')
    sheet_url = data.get('google_sheet_url', '') or ''

    # Upload demographics to Google Sheets if csv_dir is provided
    if csv_dir and os.path.isdir(csv_dir) and not sheet_url:
        try:
            from .sheets_uploader import upload_to_sheets
            sheet_url = upload_to_sheets(csv_dir, report_date) or ''
            if sheet_url and isinstance(raw_data, dict):
                raw_data['google_sheet_url'] = sheet_url
                with open(input_json_path, 'w', encoding='utf-8') as f:
                    json.dump(raw_data, f, indent=2)
        except Exception as e:
            print(f"Google Sheets upload failed: {e}", file=sys.stderr)
            sheet_url = ''

    prs = Presentation()
    prs.slide_width = SLIDE_WIDTH
    prs.slide_height = SLIDE_HEIGHT

    # Sections for the table of contents: (title, first slide, level).
    # The slide numbers are worked out without the contents pages, which are
    # added at the end and then moved up to sit right after the title slide.
    toc = []

    def section(title, builder, *args, level=0):
        """Run one slide builder. List it in the contents if it added a slide."""
        before = len(prs.slides)
        builder(*args)
        if len(prs.slides) > before:
            toc.append((title, before + 1, level))

    # 1. Title slide
    print("  Creating title slide...", file=sys.stderr)
    create_title_slide(prs, report_date, logo_path,
                       account_name=os.environ.get('COMPANY_NAME') or data.get('account_name', ''),
                       date_range=data.get('date_range'))

    # 2. Executive summary
    print("  Creating executive summary...", file=sys.stderr)
    section('Executive Summary', create_executive_summary_slide, prs, campaigns, logo_path)

    # 3. Key Insights
    print("  Creating key insights...", file=sys.stderr)
    section('Key Insights', create_key_insights_slide, prs, campaigns, logo_path)

    # 3b. AI-written insights (only when an AI model is set up and switched on)
    if include_ai is None:
        include_ai = _env_flag('AI_INSIGHTS_ENABLED', True)
    if include_ai:
        print("  Creating AI insights (if a model is set up)...", file=sys.stderr)
        section('AI-Powered Insights', create_ai_insights_slide, prs, campaigns, logo_path)
    else:
        print("  AI insights are off. Skipping the AI slide.", file=sys.stderr)

    # 4. Campaign overview table
    print("  Creating campaign overview...", file=sys.stderr)
    section('Campaign Overview', create_overall_metrics_slide, prs, campaigns, logo_path)

    # 5-7. Comparison charts (need 2 or more campaigns)
    if len(campaigns) >= 2:
        print("  Creating impressions chart...", file=sys.stderr)
        section('Impressions Comparison', create_impressions_chart_slide, prs, campaigns, logo_path)
        print("  Creating campaign ranking...", file=sys.stderr)
        section('Campaign Ranking', create_campaign_ranking_slide, prs, campaigns, logo_path)
        print("  Creating CTR comparison...", file=sys.stderr)
        section('CTR Comparison', create_ctr_comparison_slide, prs, campaigns, logo_path)

    # 8. Engagement breakdown (aggregate)
    has_engagement_data = any(
        (c.get('likes') or 0) + (c.get('comments') or 0) + (c.get('shares') or 0)
        + (c.get('reactions') or 0) > 0
        for c in campaigns
    )
    if has_engagement_data:
        print("  Creating engagement breakdown...", file=sys.stderr)
        section('Engagement Breakdown', create_engagement_breakdown_slide, prs, campaigns, logo_path)

    # 9. Cost analysis (if any campaign has spend data)
    has_spend = any(_safe_float(c.get('cost_usd')) for c in campaigns)
    if has_spend:
        print("  Creating cost analysis...", file=sys.stderr)
        section('Cost & Efficiency Analysis', create_cost_analysis_slide, prs, campaigns, logo_path)

    # 10. Month-over-month comparison
    print("  Creating period comparison...", file=sys.stderr)
    section('Month-over-Month Comparison', create_period_comparison_slide, prs, campaigns, logo_path)

    # 11. Per-campaign sections
    toc.append(('Per-Campaign Deep Dives', len(prs.slides) + 1, 0))
    for camp in campaigns:
        name = camp.get('display_name', camp.get('name', 'Unknown'))
        geo = camp.get('geo_display', '')
        print(f"  Creating section for: {name} ({geo})...", file=sys.stderr)

        # Campaign title
        section(name, create_campaign_title_slide, prs, name, geo, logo_path, level=1)

        # Performance dashboard (KPI cards)
        create_performance_dashboard_slide(prs, camp, logo_path)

        # General metrics table
        create_general_metrics_slide(prs, camp, sheet_url, logo_path)

        # Engagement details
        has_eng = any(camp.get(k) for k in ['likes', 'comments', 'shares', 'reactions',
                                              'landing_page_clicks', 'conversions'])
        if has_eng:
            create_engagement_detail_slide(prs, camp, logo_path)

        # Campaign funnel (if conversion data exists)
        if camp.get('conversions'):
            print(f"    Adding campaign funnel for: {name}...", file=sys.stderr)
            create_campaign_funnel_slide(prs, camp, logo_path)

        # Demographics summary (if demographics data exists)
        if camp.get('demographics'):
            print(f"    Adding demographics summary for: {name}...", file=sys.stderr)
            create_demographics_summary_slide(prs, camp, logo_path)

        # Video performance (if campaign has video data)
        if camp.get('video_views'):
            print(f"    Adding video performance for: {name}...", file=sys.stderr)
            create_video_performance_slide(prs, camp, logo_path)

        # Monthly trends (if 2+ months of data)
        if len(camp.get('monthly_trends', [])) >= 2:
            print(f"    Adding monthly trends for: {name}...", file=sys.stderr)
            create_monthly_trends_slide(prs, camp, logo_path)

        # Creatives
        creatives = camp.get('creatives', [])
        if creatives:
            create_creatives_slides(prs, creatives, name, logo_path)

        # Demographics slides
        demos = camp.get('demographics', {})
        if demos:
            if demos.get('MEMBER_COMPANY'):
                print(f"    Adding top companies for: {name}...", file=sys.stderr)
                create_demo_companies_slide(prs, camp, logo_path)
            if demos.get('MEMBER_INDUSTRY'):
                print(f"    Adding top industries for: {name}...", file=sys.stderr)
                create_demo_industries_slide(prs, camp, logo_path)
            if demos.get('MEMBER_JOB_TITLE'):
                print(f"    Adding top job titles for: {name}...", file=sys.stderr)
                create_demo_job_titles_slide(prs, camp, logo_path)
            if demos.get('MEMBER_JOB_FUNCTION'):
                print(f"    Adding top job functions for: {name}...", file=sys.stderr)
                create_demo_job_functions_slide(prs, camp, logo_path)
            if demos.get('MEMBER_SENIORITY'):
                print(f"    Adding seniority distribution for: {name}...", file=sys.stderr)
                create_demo_seniority_slide(prs, camp, logo_path)
            if demos.get('MEMBER_COMPANY_SIZE'):
                print(f"    Adding company size distribution for: {name}...", file=sys.stderr)
                create_demo_company_size_slide(prs, camp, logo_path)
            if demos.get('MEMBER_REGION_V2') or demos.get('MEMBER_COUNTRY_V2'):
                print(f"    Adding geographic distribution for: {name}...", file=sys.stderr)
                create_demo_geography_slide(prs, camp, logo_path)
        if camp.get('device_breakdown'):
            print(f"    Adding device breakdown for: {name}...", file=sys.stderr)
            create_demo_device_slide(prs, camp, logo_path)

        # Viral performance (skip when viral data is negligible)
        viral_imp = camp.get('viral_impressions', 0) or 0
        if viral_imp >= 10:
            print(f"    Adding viral performance for: {name}...", file=sys.stderr)
            create_viral_performance_slide(prs, camp, logo_path)

        # Lead gen funnel
        if camp.get('one_click_lead_form_opens') or camp.get('one_click_leads'):
            print(f"    Adding lead gen funnel for: {name}...", file=sys.stderr)
            create_lead_gen_funnel_slide(prs, camp, logo_path)

        # Messaging performance
        if camp.get('sends'):
            print(f"    Adding messaging performance for: {name}...", file=sys.stderr)
            create_messaging_performance_slide(prs, camp, logo_path)

        # Document performance
        if camp.get('document_completions') or camp.get('document_first_quartile'):
            print(f"    Adding document performance for: {name}...", file=sys.stderr)
            create_document_performance_slide(prs, camp, logo_path)

    # 12. Audience overlap analysis
    print("  Creating audience overlap analysis...", file=sys.stderr)
    section('Audience Overlap Analysis', create_audience_overlap_slide, prs, campaigns, logo_path)

    # 13. Aggregate demographics
    has_demos = any(camp.get('demographics') for camp in campaigns)
    if has_demos:
        before = len(prs.slides)
        print("  Creating aggregate industry slide...", file=sys.stderr)
        create_aggregate_industry_slide(prs, campaigns, logo_path)
        print("  Creating aggregate seniority slide...", file=sys.stderr)
        create_aggregate_seniority_slide(prs, campaigns, logo_path)
        print("  Creating aggregate company size slide...", file=sys.stderr)
        create_aggregate_company_size_slide(prs, campaigns, logo_path)
        if len(prs.slides) > before:
            toc.append(('Audience: All Campaigns', before + 1, 0))

    # 14. Detailed benchmarks
    print("  Creating detailed benchmarks slide...", file=sys.stderr)
    section('Performance vs Benchmarks', create_detailed_benchmarks_slide, prs, campaigns, logo_path)

    # 15. Top Creatives Across All Campaigns
    has_any_creatives = any(camp.get('creatives') for camp in campaigns)
    if has_any_creatives:
        print("  Creating top creatives across all campaigns...", file=sys.stderr)
        section('Top Creatives Across All Campaigns',
                create_top_creatives_all_campaigns_slide, prs, campaigns, logo_path)

    # 16. Thank You slide
    print("  Creating Thank You slide...", file=sys.stderr)
    create_thankyou_slide(prs, logo_path)

    # 17. Table of contents, built last so it can show real slide numbers,
    # then moved up to sit right after the title slide.
    print("  Creating table of contents...", file=sys.stderr)
    per_slide = 40
    toc_pages = max(1, math.ceil(len(toc) / per_slide))
    entries = [(title, number + toc_pages, level) for title, number, level in toc]
    create_table_of_contents_slide(prs, entries, logo_path, per_column=per_slide // 2)
    _move_last_slides_to(prs, toc_pages, 1)

    _polish_charts(prs)

    # Slide numbers on every slide except the title (first) and thank you (last)
    total_slides = len(prs.slides)
    if _env_flag('SLIDE_FOOTER_ENABLED', True):
        for i, slide in enumerate(prs.slides):
            if i == 0 or i == total_slides - 1:
                continue
            _add_slide_number(slide, i + 1, total_slides)

    # Save
    out_dir = os.path.dirname(os.path.abspath(output_pptx_path))
    os.makedirs(out_dir, exist_ok=True)
    prs.save(output_pptx_path)
    print(f"  Report saved to: {output_pptx_path}", file=sys.stderr)

    # PDF export, only when asked for (PDF_EXPORT=true or export_pdf_too=True)
    pdf_result = ''
    if export_pdf_too is None:
        export_pdf_too = _env_flag('PDF_EXPORT', False)
    if export_pdf_too:
        try:
            from .pdf_exporter import export_pdf
            pdf_result = export_pdf(output_pptx_path) or ''
            if pdf_result:
                print(f"  PDF also saved to: {pdf_result}", file=sys.stderr)
            else:
                print("  PDF not created: LibreOffice was not found.", file=sys.stderr)
        except Exception as e:
            print(f"  PDF export skipped: {e}", file=sys.stderr)

    # The n8n workflow reads these two lines from stdout.
    print(output_pptx_path)
    print(sheet_url if sheet_url else '')
    return {
        'pptx': output_pptx_path,
        'pdf': pdf_result,
        'slides': total_slides,
        'campaigns': len(campaigns),
        'sheet_url': sheet_url,
    }


if __name__ == '__main__':
    if len(sys.argv) < 3:
        print("Usage: python -m src.report_generator <input.json> <output.pptx> [logo_path] [csv_dir]",
              file=sys.stderr)
        sys.exit(1)

    input_path = sys.argv[1]
    output_path = sys.argv[2]
    logo = sys.argv[3] if len(sys.argv) > 3 else 'assets/logo.png'
    csv_dir = sys.argv[4] if len(sys.argv) > 4 else None

    generate_report(input_path, output_path, logo, csv_dir)
