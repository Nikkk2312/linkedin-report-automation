"""
AI-written insights, with a plain rule-based fallback.

Providers, tried in this order unless AI_PROVIDER names one to try first:
  1. Ollama   (free, runs on your own machine, default http://localhost:11434)
  2. Claude   (needs ANTHROPIC_API_KEY)
  3. OpenAI   (needs OPENAI_API_KEY)

Nothing here is required. With no provider set up, ``ai_status()`` says in
plain words that AI insights are off, and ``rule_based_insights()`` gives
insights worked out by simple rules from the numbers instead.

Settings (environment variables):
  AI_INSIGHTS_ENABLED  true/false, master switch (default true)
  AI_PROVIDER          ollama, claude, openai or none (optional preference)
  OLLAMA_ENABLED       true/false (default true)
  OLLAMA_MODEL         default llama3.1
  OLLAMA_BASE_URL      default http://localhost:11434
  ANTHROPIC_API_KEY, ANTHROPIC_MODEL
  OPENAI_API_KEY, OPENAI_MODEL
"""

import importlib.util
import json
import os
import sys

import requests

from .metrics import aggregate, normalize_campaign, to_number

BENCHMARK_CTR = 0.56      # percent
BENCHMARK_CPC = 5.58      # US dollars
BENCHMARK_ENG_RATE = 0.5  # percent

AI_OFF_NO_MODEL = (
    'AI insights are off: no AI model is set up. To turn AI on, start Ollama, '
    'or add an Anthropic or OpenAI API key in Settings.'
)
AI_OFF_SWITCHED = 'AI insights are switched off in Settings.'
RULES_NOTE = 'These insights come from simple rules on your numbers, not from an AI model.'


def _flag(name, default=True):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    return raw.strip().lower() in ('1', 'true', 'yes', 'on')


def _ollama_url():
    return (os.environ.get('OLLAMA_BASE_URL') or 'http://localhost:11434').rstrip('/')


def _ollama_model():
    return os.environ.get('OLLAMA_MODEL') or 'llama3.1'


def _real_key(name):
    """An API key counts only when it is not empty and not a placeholder."""
    value = (os.environ.get(name) or '').strip()
    if not value or value.lower().startswith('your_'):
        return ''
    return value


def check_ollama_available(timeout=3):
    """Check if Ollama is running. Returns (running, [model names])."""
    try:
        resp = requests.get(f'{_ollama_url()}/api/tags', timeout=timeout)
        if resp.status_code == 200:
            models = resp.json().get('models', [])
            return True, [m.get('name', '') for m in models]
    except Exception:
        pass
    return False, []


def _ollama_has_model(models, wanted):
    wanted_base = wanted.split(':')[0]
    return any(m == wanted or m.split(':')[0] == wanted_base for m in models)


def _provider_order():
    order = ['ollama', 'anthropic', 'openai']
    preferred = (os.environ.get('AI_PROVIDER') or '').strip().lower()
    preferred = {'claude': 'anthropic'}.get(preferred, preferred)
    if preferred in order:
        order.remove(preferred)
        order.insert(0, preferred)
    return order


def ai_status():
    """Say whether AI insights can run right now, and why not if they cannot.

    Returns {'enabled': bool, 'provider': str or None, 'message': str,
             'notes': [str]}.
    """
    notes = []
    preferred = (os.environ.get('AI_PROVIDER') or '').strip().lower()
    if not _flag('AI_INSIGHTS_ENABLED', True) or preferred == 'none':
        return {'enabled': False, 'provider': None, 'message': AI_OFF_SWITCHED, 'notes': notes}

    for provider in _provider_order():
        if provider == 'ollama':
            if not _flag('OLLAMA_ENABLED', True):
                continue
            running, models = check_ollama_available()
            if running and _ollama_has_model(models, _ollama_model()):
                return {'enabled': True, 'provider': 'ollama',
                        'message': f'AI insights are on (Ollama, model {_ollama_model()}).',
                        'notes': notes}
            if running:
                notes.append(f'Ollama is running but the model "{_ollama_model()}" is not '
                             f'downloaded. Run: ollama pull {_ollama_model()}')
        elif provider == 'anthropic':
            if _real_key('ANTHROPIC_API_KEY'):
                if importlib.util.find_spec('anthropic'):
                    return {'enabled': True, 'provider': 'claude',
                            'message': 'AI insights are on (Claude).', 'notes': notes}
                notes.append('ANTHROPIC_API_KEY is set but the "anthropic" package is not '
                             'installed. Run: pip install anthropic')
        elif provider == 'openai':
            if _real_key('OPENAI_API_KEY'):
                if importlib.util.find_spec('openai'):
                    return {'enabled': True, 'provider': 'openai',
                            'message': 'AI insights are on (OpenAI).', 'notes': notes}
                notes.append('OPENAI_API_KEY is set but the "openai" package is not '
                             'installed. Run: pip install openai')

    message = AI_OFF_NO_MODEL
    if notes:
        message += ' ' + ' '.join(notes)
    return {'enabled': False, 'provider': None, 'message': message, 'notes': notes}


def _try_ollama(prompt, model=None):
    """Try generating text with a local Ollama instance."""
    if not _flag('OLLAMA_ENABLED', True):
        return None
    try:
        resp = requests.post(
            f'{_ollama_url()}/api/generate',
            json={
                'model': model or _ollama_model(),
                'prompt': prompt,
                'stream': False,
                'options': {'temperature': 0.7, 'num_predict': 1500},
            },
            timeout=120,
        )
        if resp.status_code == 200:
            return resp.json().get('response', '') or None
        print(f"  Ollama answered with status {resp.status_code}", file=sys.stderr)
    except Exception as e:
        print(f"  Ollama not available: {e}", file=sys.stderr)
    return None


def _try_anthropic(prompt):
    """Try generating text with the Claude API."""
    api_key = _real_key('ANTHROPIC_API_KEY')
    if not api_key:
        return None
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        model = os.environ.get('ANTHROPIC_MODEL') or 'claude-sonnet-4-20250514'
        response = client.messages.create(
            model=model,
            max_tokens=1500,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text
    except Exception as e:
        print(f"  Claude API not available: {e}", file=sys.stderr)
    return None


def _try_openai(prompt):
    """Try generating text with the OpenAI API."""
    api_key = _real_key('OPENAI_API_KEY')
    if not api_key:
        return None
    try:
        import openai
        client = openai.OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=os.environ.get('OPENAI_MODEL') or 'gpt-4o-mini',
            messages=[{"role": "user", "content": prompt}],
            max_tokens=1500,
            temperature=0.7,
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"  OpenAI API not available: {e}", file=sys.stderr)
    return None


def _ask_ai(prompt):
    """Ask the first provider that answers. Returns text or None."""
    preferred = (os.environ.get('AI_PROVIDER') or '').strip().lower()
    if not _flag('AI_INSIGHTS_ENABLED', True) or preferred == 'none':
        return None
    for provider in _provider_order():
        # Looked up by name at call time so tests can swap a provider out.
        text = globals()['_try_' + provider](prompt)
        if text and text.strip():
            return text
    return None


def _clean(campaigns):
    return [normalize_campaign(c, i) for i, c in enumerate(campaigns or []) if isinstance(c, dict)]


def _build_campaign_summary(campaigns):
    """Build a text summary of campaign data for the AI prompt."""
    campaigns = _clean(campaigns)
    agg = aggregate(campaigns)
    lines = [
        f"OVERALL: {len(campaigns)} campaigns, {agg['total_imp']:,} impressions, "
        f"{agg['total_clicks']:,} clicks, CTR {agg['overall_ctr']:.2f}%, "
        f"${agg['total_spend']:,.2f} spend, {agg['total_eng']:,} engagements",
        "",
    ]
    for c in campaigns:
        line = (f"- {c['display_name']}: {c['impressions']:,} imp, {c['clicks']:,} clicks, "
                f"{to_number(c['ctr']):.2f}% CTR, ${c['cost_usd']:,.2f} spend, "
                f"{c['engagements']:,} engagements, {c['likes']} likes, "
                f"{c['comments']} comments, {c['shares']} shares")
        if c['viral_impressions']:
            line += f", {c['viral_impressions']:,} viral impressions"
        if c['video_views']:
            line += f", {c['video_views']:,} video views"
        if c['one_click_leads']:
            line += f", {c['one_click_leads']} leads"
        demos = c['demographics']
        for pivot, label in (('MEMBER_INDUSTRY', 'Top industries'),
                             ('MEMBER_SENIORITY', 'Top seniority')):
            top = sorted(demos.get(pivot, []), key=lambda x: x['impressions'], reverse=True)[:3]
            if top:
                line += f" | {label}: {', '.join(t['displayName'] for t in top)}"
        lines.append(line)
    return "\n".join(lines)


def rule_based_insights(campaigns):
    """Insights from simple rules on the numbers. Needs no AI and no network."""
    campaigns = _clean(campaigns)
    active = [c for c in campaigns if c['impressions'] > 0]
    if not active:
        return []
    agg = aggregate(campaigns)
    out = []

    def add(title, insight, recommendation):
        out.append({'title': title, 'insight': insight,
                    'recommendation': recommendation, 'source': 'rules'})

    verdict = 'above' if agg['overall_ctr'] >= BENCHMARK_CTR else 'below'
    add('Overall click-through rate',
        f"Across {len(campaigns)} campaign(s) the overall CTR is {agg['overall_ctr']:.2f}% "
        f"({agg['total_clicks']:,} clicks on {agg['total_imp']:,} impressions). That is "
        f"{verdict} the {BENCHMARK_CTR:.2f}% benchmark used in this report.",
        'Keep the current creative mix and test one new variant.' if verdict == 'above'
        else 'Refresh the weakest creatives and tighten the audience.')

    if len(active) >= 2:
        best = max(active, key=lambda c: c['ctr'] or 0)
        worst = min(active, key=lambda c: c['ctr'] or 0)
        if best['id'] != worst['id']:
            add('Best and weakest campaign by CTR',
                f"{best['display_name']} leads with a CTR of {best['ctr']:.2f}%. "
                f"{worst['display_name']} is lowest at {worst['ctr']:.2f}%.",
                f"Reuse what works in {best['display_name']} when you rework "
                f"{worst['display_name']}.")

    with_cpc = [c for c in active if c['cpc']]
    if with_cpc:
        priciest = max(with_cpc, key=lambda c: c['cpc'])
        cheapest = min(with_cpc, key=lambda c: c['cpc'])
        add('Cost per click',
            f"Overall CPC is ${agg['overall_cpc']:.2f} against a ${BENCHMARK_CPC:.2f} benchmark. "
            f"{priciest['display_name']} costs the most per click (${priciest['cpc']:.2f}); "
            f"{cheapest['display_name']} costs the least (${cheapest['cpc']:.2f}).",
            f"Check bids and audience size on {priciest['display_name']}.")

    if agg['total_spend'] > 0 and len(active) >= 2:
        top = max(active, key=lambda c: c['cost_usd'])
        spend_share = top['cost_usd'] / agg['total_spend'] * 100
        click_share = (top['clicks'] / agg['total_clicks'] * 100) if agg['total_clicks'] else 0
        add('Where the budget goes',
            f"{top['display_name']} takes {spend_share:.0f}% of spend "
            f"(${top['cost_usd']:,.2f}) and brings {click_share:.0f}% of clicks.",
            'That is a fair return on its share of budget.' if click_share >= spend_share
            else 'Its share of clicks is lower than its share of spend. Review it first.')

    eng_leader = max(active, key=lambda c: c['engagement_rate'] or 0)
    if eng_leader['engagement_rate']:
        add('Engagement',
            f"Overall engagement rate is {agg['eng_rate']:.2f}%. "
            f"{eng_leader['display_name']} is highest at {eng_leader['engagement_rate']:.2f}%.",
            'Use its format and message as the model for the next round of creatives.')

    if agg['total_leads'] > 0 and agg['total_spend'] > 0:
        lead_camps = [c for c in active if c['one_click_leads'] and c['cost_per_lead']]
        if lead_camps:
            best_cpl = min(lead_camps, key=lambda c: c['cost_per_lead'])
            add('Leads',
                f"{agg['total_leads']:,} leads in total. {best_cpl['display_name']} has the "
                f"lowest cost per lead at ${best_cpl['cost_per_lead']:.2f}.",
                'Move budget toward the lead campaign with the lowest cost per lead.')
    return out[:5]


def rule_based_summary(campaigns):
    """A short summary from the numbers. Needs no AI."""
    campaigns = _clean(campaigns)
    if not campaigns:
        return 'This report has no campaigns.'
    agg = aggregate(campaigns)
    text = (f"{len(campaigns)} campaign(s) delivered {agg['total_imp']:,} impressions and "
            f"{agg['total_clicks']:,} clicks, an overall CTR of {agg['overall_ctr']:.2f}%.")
    if agg['total_spend'] > 0:
        text += (f" Total spend was ${agg['total_spend']:,.2f}, "
                 f"or ${agg['overall_cpc']:.2f} per click.")
    with_ctr = [c for c in campaigns if c['ctr'] is not None]
    if len(with_ctr) >= 2:
        best = max(with_ctr, key=lambda c: c['ctr'])
        text += f" {best['display_name']} had the best CTR at {best['ctr']:.2f}%."
    return text


def generate_insights(campaigns, allow_rules=False, extra_instructions=''):
    """Insights for a list of campaigns.

    Tries the AI providers. When none answers (or AI is off) it returns an
    empty list, or rule-based insights when ``allow_rules`` is True.

    ``extra_instructions`` is optional text added to the prompt (the
    "Custom AI Prompt" box on the insights page). It only matters when an
    AI model answers.

    Returns a list of dicts:
        [{"title": ..., "insight": ..., "recommendation": ..., "source": "ai" or "rules"}]
    """
    if not _clean(campaigns):
        return []
    fallback = rule_based_insights(campaigns) if allow_rules else []
    if not ai_status()['enabled']:
        return fallback

    summary = _build_campaign_summary(campaigns)
    prompt = f"""You are a senior LinkedIn Ads strategist. Analyze these LinkedIn ad campaign performance metrics and provide exactly 5 strategic insights.

CAMPAIGN DATA:
{summary}

LINKEDIN 2026 BENCHMARKS:
- Average CTR: 0.44-0.65%
- Average CPC: $5.58
- Average CPM: $33.80
- Video engagement rate: 1.6%
- Lead gen form completion: 10%
- Average conversion rate: 6.1%

For each insight, provide:
1. A short title (5-8 words)
2. The insight explanation (2-3 sentences with specific numbers from the data)
3. A concrete actionable recommendation (1-2 sentences)

Format your response as JSON array:
[
  {{"title": "...", "insight": "...", "recommendation": "..."}},
  ...
]

Return ONLY the JSON array, no other text."""

    extra = str(extra_instructions or '').strip()[:1000]
    if extra:
        prompt += '\n\nExtra instructions from the user (follow them, but keep the JSON format): ' + extra

    response = _ask_ai(prompt)
    if not response:
        return fallback

    try:
        text = response.strip()
        start = text.find('[')
        end = text.rfind(']')
        if start >= 0 and end > start:
            parsed = json.loads(text[start:end + 1])
            if isinstance(parsed, list):
                insights = []
                for item in parsed[:5]:
                    if isinstance(item, dict):
                        insights.append({
                            'title': str(item.get('title') or 'Insight'),
                            'insight': str(item.get('insight') or ''),
                            'recommendation': str(item.get('recommendation') or ''),
                            'source': 'ai',
                        })
                if insights:
                    return insights
    except (json.JSONDecodeError, ValueError) as e:
        print(f"  Could not parse AI response as JSON: {e}", file=sys.stderr)

    return fallback


def generate_executive_summary(campaigns):
    """A 3-sentence summary. AI-written when a model is set up, rule-based otherwise."""
    if not _clean(campaigns):
        return rule_based_summary(campaigns)
    if not ai_status()['enabled']:
        return rule_based_summary(campaigns)

    summary = _build_campaign_summary(campaigns)
    prompt = f"""You are a senior LinkedIn Ads strategist. Write a 3-sentence executive summary for this LinkedIn ad campaign report.

CAMPAIGN DATA:
{summary}

Write exactly 3 sentences:
1. Overall performance summary with key numbers
2. The standout finding (best/worst performer, notable trend)
3. The single most important recommendation

Be specific, use actual numbers from the data. Keep it concise and professional. Return only the 3 sentences, nothing else."""

    response = _ask_ai(prompt)
    return response.strip() if response else rule_based_summary(campaigns)


def generate_campaign_recommendation(campaign):
    """One AI-written recommendation for a single campaign. '' when AI is off."""
    if not isinstance(campaign, dict) or not ai_status()['enabled']:
        return ''
    c = normalize_campaign(campaign)
    prompt = f"""As a LinkedIn Ads strategist, give ONE specific recommendation for this campaign in 2 sentences:
Campaign: {c['display_name']}
Impressions: {c['impressions']:,}, Clicks: {c['clicks']:,}, CTR: {to_number(c['ctr']):.2f}%, Spend: ${c['cost_usd']:,.2f}
LinkedIn avg CTR: 0.44-0.65%, avg CPC: $5.58

Return only the recommendation, nothing else."""

    response = _ask_ai(prompt)
    return response.strip() if response else ''
