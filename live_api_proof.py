"""Read-only LIVE API evidence for the IMEN491W AI Commerce Agent demonstration.

Place next to dashboard.py and agent.py in the existing Coupang_ChatGPT_AI_Agent
folder. Uses ONLY credentials in the local .env. NEVER displays keys or customer
data. Executes a real POSTECH LLM request and a real Coupang read-only GET.
No test doubles, fixtures, demo data, or mocked HTTP calls are used.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def timestamp() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def line(s=''):
    print(s, flush=True)


def record(name, state, details, out):
    row = {'api': name, 'timestamp_utc': timestamp(), 'state': state, 'details': details}
    out.append(row)
    line(f'[{state}] {name} | {row["timestamp_utc"]}')
    for key, value in details.items():
        line(f'  {key}: {value}')
    line()


def safe_exception(exc):
    """Never print exception bodies that might contain credentials or user data."""
    s = str(exc)
    if 'HTTP 403' in s: return 'HTTP 403: access or authorized-IP restriction; not a successful connection'
    if 'HTTP 401' in s: return 'HTTP 401: authentication failed; not a successful connection'
    if 'HTTP 429' in s: return 'HTTP 429: rate/usage limit; not a successful connection'
    if 'POSTECH_API_KEY' in s or 'OPENAI_API_KEY' in s: return 'AI credentials are not configured in the local .env'
    if 'COUPANG_ACCESS_KEY' in s or 'COUPANG_SECRET_KEY' in s: return 'Coupang API credentials are not configured in the local .env'
    if 'No module named' in s: return 'Required Python dependency not installed'
    return f'{type(exc).__name__}: request failed; inspect local app diagnostics privately'


def main():
    try:
        from dotenv import load_dotenv
    except ImportError:
        line('ERROR: python-dotenv missing. Run: python -m pip install -r requirements.txt')
        return 2
    load_dotenv(HERE / '.env', override=False)
    out = []
    line('='*70)
    line('IMEN491W  |  REAL API CONNECTIVITY EVIDENCE (NO SIMULATION)')
    line('ALL TESTS ARE READ-ONLY, EXCEPT A MINIMAL POSTECH CHAT COMPLETION.')
    line('Secrets and customer/order details are not printed.')
    line('Time UTC: ' + timestamp())
    line('='*70 + '\n')

    try:
        from app import llm, db
        if hasattr(db,'init'): db.init()
        if not hasattr(llm, 'check_connection'):
            record('POSTECH GenAI', 'NOT VERIFIED', {'reason':'This agent version has no live check_connection(). Apply the POSTECH patch.'}, out)
        else:
            if llm.provider() != 'POSTECH':
                record('POSTECH GenAI', 'NOT VERIFIED', {'reason':'POSTECH_API_KEY not configured; cannot claim POSTECH connection.'}, out)
            else:
                resp = llm.check_connection()  # REAL HTTPS request to official POSTECH gateway
                if str(resp.get('provider')) != 'POSTECH':
                    raise RuntimeError('Unexpected AI provider')
                record('POSTECH GenAI', 'VERIFIED LIVE', {
                    'method': 'POST', 'endpoint': 'POSTECH /chat/completions',
                    'provider': resp.get('provider'), 'model': resp.get('model'),
                    'response_reply': resp.get('reply', '')[:100],
                    'evidence': 'Live HTTPS chat response returned by agent (not a template)'}, out)
    except Exception as exc:
        record('POSTECH GenAI', 'NOT VERIFIED', {'reason':safe_exception(exc)}, out)

    try:
        from app.coupang import Client
        response = Client().list_products(limit=3)  # REAL HTTPS GET; NO order/price writes
        if not isinstance(response,dict):
            raise RuntimeError('Unexpected response type')
        code = str(response.get('code','')).strip()
        # Fail closed: HTTP 2xx alone is not evidence that the seller API accepted
        # the request. Require Coupang's application-level success code AND data.
        data = response.get('data')
        if code.upper() not in ('SUCCESS', '200', 'OK') or data is None:
            record('Coupang Wing', 'NOT VERIFIED', {
                'method': 'GET', 'reason': 'No verified success code and data in application response',
                'response_code': code[:40] or 'missing', 'data_present': data is not None}, out)
        else:
            detail={'method':'GET', 'endpoint':'Coupang seller-products', 'http_status':'2xx (request did not raise)', 'application_code':code, 'data_present':True, 'customer_data':'never shown'}
            record('Coupang Wing', 'VERIFIED LIVE', detail, out)
    except Exception as exc:
        record('Coupang Wing', 'NOT VERIFIED', {'reason':safe_exception(exc)}, out)

    # Ownerclan can only be tested against a real item key. Avoid exposing key/data.
    if os.getenv('DEMO_OWNERCLAN_ITEM_KEY','').strip():
        try:
            from app.ownerclan import Client
            client = Client(production=False) # Sandbox read-only lookup
            client.get_item(os.getenv('DEMO_OWNERCLAN_ITEM_KEY').strip())
            record('Ownerclan Sandbox', 'VERIFIED LIVE', {'method':'POST GraphQL read-only', 'endpoint':'Ownerclan Sandbox item query', 'scope':'Sandbox, not production order'}, out)
        except Exception as exc:
            record('Ownerclan Sandbox', 'NOT VERIFIED', {'reason':safe_exception(exc)}, out)
    else:
        record('Ownerclan Sandbox', 'NOT TESTED', {'reason':'DEMO_OWNERCLAN_ITEM_KEY not provided; no live claim'}, out)

    evidence = {'title':'IMEN491W real API connectivity results', 'recorded_utc':timestamp(), 'simulation':False, 'tests':out,
                'notice':'This file is generated from real calls. Only VERIFIED LIVE rows demonstrate an API response.'}
    path = HERE / 'live_api_evidence.json'
    path.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    line('Evidence written: live_api_evidence.json (safe statuses only)')
    line('Record this terminal alongside the ACTUAL Streamlit dashboard.')
    line('Do not describe NOT VERIFIED or Sandbox entries as production API success.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
