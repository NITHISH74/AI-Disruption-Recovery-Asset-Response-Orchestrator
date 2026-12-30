"""
Syncria AI — E2E audit test script.
Executes core test cases and writes evidence to qa-audit/retest-evidence/.
Reads credentials from .env at runtime (never hardcodes secrets).
"""
import json, os, urllib.request, urllib.error, time, re
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent.parent
EVIDENCE = ROOT / 'qa-audit' / 'retest-evidence'
EVIDENCE.mkdir(parents=True, exist_ok=True)

# ---- Load .env at runtime (secrets never hardcoded) ----
env_path = ROOT / '.env'
if os.getenv('PYTHON_DOTENV_DISABLED') != '1' and env_path.exists():
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip())

EMAIL = os.getenv('CONTROLLER_EMAIL', '')
PASSWORD = os.getenv('CONTROLLER_PASSWORD', '')
BASE = os.getenv('QA_BASE_URL','http://127.0.0.1:8000')

results = []

def safe_name(name):
    return re.sub(r'[^a-zA-Z0-9_.-]', '_', name)

def mask(obj):
    if isinstance(obj, dict):
        return {k: ('***' if k in ('password', 'token', 'access_token', 'refresh_token') else mask(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(i) for i in obj]
    return obj

def save_evidence(name, data):
    path = EVIDENCE / f'{safe_name(name)}.json'
    path.write_text(json.dumps(mask(data), indent=2))
    return str(path)

def api(method, path, data=None, token=None, expect_status=None):
    url = BASE + path
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data).encode()
        headers['Content-Type'] = 'application/json'
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=15)
        raw = r.read().decode()
        status = r.status
        parsed = json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        status = e.code
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {'detail': raw}
    except Exception as e:
        return {'error': str(e), 'status': None, 'body': {}}
    result = {'status': status, 'body': parsed}
    if expect_status is not None:
        result['passed'] = (status == expect_status)
    else:
        result['passed'] = 200 <= status < 300
    return result

def check(case_id, feature, steps_desc, expected, result, evidence_name=None):
    passed = result.get('passed', False)
    status = 'PASS' if passed else 'FAIL'
    evidence = save_evidence(evidence_name or case_id.lower(), result) if evidence_name else ''
    results.append({
        'case_id': case_id, 'feature': feature, 'status': status,
        'steps': steps_desc, 'expected': expected,
        'actual': json.dumps(mask(result.get('body', result)), indent=2)[:2000],
        'evidence': evidence
    })
    print(f'[{status}] {case_id}: {feature}')
    if not passed:
        print(f'      expected: {expected}')
        print(f'      actual status: {result.get("status")}, body: {json.dumps(mask(result.get("body", result)), indent=2)[:500]}')

def wait_for_approval(token, incident_id, timeout=30):
    """Poll until incident reaches awaiting_approval or times out."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = api('GET', f'/api/incidents/{incident_id}', token=token)
        if r['status'] == 200:
            state = r['body']
            if state.get('status') == 'awaiting_approval':
                return state
            if state.get('status') in ('failed', 'error'):
                return state
        time.sleep(2)
    # Return last known state
    r = api('GET', f'/api/incidents/{incident_id}', token=token)
    return r['body'] if r['status'] == 200 else {}

login = api('POST', '/api/login', {'email': EMAIL, 'password': PASSWORD}, expect_status=200)
TOKEN = login['body'].get('token') if login['passed'] else None
login['passed'] = bool(TOKEN)
check('AUTH-01','Controller login','POST /api/login','200 and session token',login)
print(f'Token obtained: {bool(TOKEN)}')

# === Health ===
r = api('GET', '/api/health')
check('HLTH-01', 'Health check', 'GET /api/health', '200 ok, db reachable', r, 'HLTH-01_health')

# === Auth ===
r = api('POST', '/api/login', {'email': EMAIL, 'password': 'wrongpassword'}, expect_status=401)
check('AUTH-02', 'Login wrong password', 'POST /api/login wrong password', '401', r, 'AUTH-02_wrong_password')

r = api('POST', '/api/login', {'email': '', 'password': PASSWORD}, expect_status=401)
check('AUTH-03', 'Login missing email', 'POST /api/login empty email', '401', r, 'AUTH-03_missing_email')

r = api('GET', '/api/incidents', expect_status=401)
check('AUTH-04', 'No auth on protected endpoint', 'GET /api/incidents no token', '401', r, 'AUTH-04_no_auth')

if TOKEN:
    r = api('GET', '/api/session', token=TOKEN)
    check('AUTH-05', 'Session verification', 'GET /api/session with token', '200 email matches', r, 'AUTH-05_session')

# === Incidents ===
incident_id = None
if TOKEN:
    r = api('POST', '/api/incidents', {'event': {'type': 'storm', 'source': 'chaos_console',
            'constraints': {'strict_crew': True}}}, token=TOKEN, expect_status=202)
    r['passed'] = r.get('passed', False) and bool(r['body'].get('incident_id'))
    check('INC-01', 'Create storm incident', 'POST /api/incidents storm', '202', r, 'INC-01_create_storm')
    if r['status'] == 202:
        incident_id = r['body'].get('incident_id')
        print(f'Incident ID: {incident_id}')

if TOKEN and incident_id:
    state = wait_for_approval(TOKEN, incident_id, timeout=30)
    print(f'Incident status after wait: {state.get("status")}')
    r = {'body': {'incident_id': incident_id, 'status': state.get('status')},
         'passed': state.get('status') == 'awaiting_approval'}
    check('INC-11', 'Get incident by ID', f'GET /api/incidents/{incident_id}', '200 full state', r, 'INC-11_get_incident')

    impact = state.get('impact', {})
    options = state.get('options', [])
    check('PLN-01', 'Impact analysis', 'Verify impact populated', 'pax_count, affected_vehicles present',
          {'status': 200, 'body': {'impact_keys': list(impact.keys()), 'pax_count': impact.get('pax_count'), 'has_options': len(options) > 0}, 'passed': bool(impact.get('pax_count') is not None)},
          'PLN-01_impact')

    check('PLN-02', 'Planning options', 'Verify 3 options generated', '3 options with cost/confidence',
          {'status': 200, 'body': {'option_count': len(options), 'option_ids': [o.get('option_id') for o in options], 'passed': len(options) == 3}, 'passed': len(options) == 3}, 'PLN-02_options')

# === Invalid incident types ===
if TOKEN:
    r = api('POST', '/api/incidents', {'event': {'type': 'invalid_type', 'source': 'chaos_console'}}, token=TOKEN, expect_status=400)
    check('INC-05', 'Invalid event type', 'POST /api/incidents invalid type', '400', r, 'INC-05_invalid_type')

    r = api('POST', '/api/incidents', {'event': {'type': 'storm', 'duration_h': 0}}, token=TOKEN, expect_status=400)
    check('INC-09', 'Zero duration', 'POST /api/incidents duration_h=0', '400', r, 'INC-09_zero_duration')

# === Protected endpoints without auth ===
for ep in ['/api/schedule', '/api/crew', '/api/roi', '/api/watches']:
    r = api('GET', ep, expect_status=401)
    check(f'AUTH-04-{ep.strip("/")}', f'No auth on {ep}', f'GET {ep} no token', '401', r, f'AUTH-04_{ep.strip("/")}_noauth')

# === Schedule / Crew / ROI / Watches (with auth) ===
if TOKEN:
    r = api('GET', '/api/schedule', token=TOKEN)
    check('SCH-01', 'Schedule listing', 'GET /api/schedule', '200 vehicles/crew', r, 'SCH-01_schedule')

    r = api('GET', '/api/crew', token=TOKEN)
    check('CREW-01', 'Crew legality', 'GET /api/crew', '200 crew roster', r, 'CREW-01_crew')

    r = api('GET', '/api/roi', token=TOKEN)
    check('ROI-01', 'ROI endpoint', 'GET /api/roi', '200 savings estimate', r, 'ROI-01_roi')

    r = api('GET', '/api/watches', token=TOKEN)
    check('WATCH-01', 'List watches', 'GET /api/watches', '200 watch list', r, 'WATCH-01_watches')

    r = api('POST', '/api/watches', token=TOKEN)
    check('WATCH-02', 'Simulate watch', 'POST /api/watches', '200 simulated watch', r, 'WATCH-02_simulate')

    r = api('POST', '/api/handover', token=TOKEN)
    check('HAND-01', 'Handover snapshot', 'POST /api/handover', '200 handover text', r, 'HAND-01_handover')

# === Approval / decision tests ===
if TOKEN and incident_id:
    decision_url = f'/api/incidents/{incident_id}/decision'
    version = state.get('plan_version')
    options = state.get('options', [])
    r = api('POST', decision_url,
            {'action': 'approve', 'option_id': 'OPT-NONEXISTENT', 'plan_version': version}, token=TOKEN, expect_status=400)
    check('PLN-07', 'Invalid option_id', 'POST /api/incidents/decision invalid option', '400', r, 'PLN-07_invalid_option')

    blocked = next((o for o in options if 'Crew duty coverage insufficient' in o.get('blockers', [])), None)
    r = {'passed': False, 'body': {'detail': 'No crew-blocked option in this fixture'}}
    if blocked:
        r = api('POST', decision_url, {'action': 'approve', 'option_id': blocked['option_id'],
                'plan_version': version}, token=TOKEN, expect_status=409)
        r['passed'] &= 'Crew duty coverage insufficient' in str(r['body'].get('detail', ''))
    check('PLN-04', 'Crew duty gate', 'Approve a crew-blocked option', '409 crew duty blocker', r, 'PLN-04_crew_gate')

    if os.getenv('QA_EXECUTE_RECOVERY') == '1':
        eligible = next((o for o in options if o.get('approvable') is True), None)
        r = {'passed': False, 'body': {'detail': 'No eligible option'}}
        if eligible:
            response = api('POST', decision_url, {'action': 'approve', 'option_id': eligible['option_id'],
                           'plan_version': version}, token=TOKEN, expect_status=200)
            outcome = response['body']
            r = {'status': response['status'], 'body': {'option_id': eligible['option_id'],
                 'status': outcome.get('status'), 'execution_recorded': bool(outcome.get('executed')),
                 'notifications': len(outcome.get('notifications', [])),
                 'memory_write': (outcome.get('memory') or {}).get('write')}}
            r['passed'] = response.get('passed', False) and r['body']['status'] == 'done' and bool(
                r['body']['execution_recorded'] and r['body']['notifications'] and r['body']['memory_write'])
        check('PLN-03', 'End-to-end recovery', 'Approve the eligible option', '200 done with executions and notifications',
              r, 'PLN-03_execution')

if TOKEN:
    logout = api('POST', '/api/logout', token=TOKEN, expect_status=200)
    reused = api('GET', '/api/session', token=TOKEN, expect_status=401)
    reused['passed'] = logout.get('passed', False) and reused.get('passed', False)
    check('AUTH-06','Logout revocation','Log out and reuse the prior token','401 after logout',
          reused,'AUTH-06_logout')

# === Write results summary ===
passed = sum(1 for r in results if r['status'] == 'PASS')
failed = sum(1 for r in results if r['status'] == 'FAIL')
total = len(results)
summary = {
    'total': total, 'passed': passed, 'failed': failed,
    'date': datetime.now(timezone.utc).isoformat(),
    'base_url': BASE,
    'execution_enabled': os.getenv('QA_EXECUTE_RECOVERY') == '1',
    'results': results
}
(EVIDENCE / 'test_summary.json').write_text(json.dumps(summary, indent=2))
print(f'\n=== Summary: {passed}/{total} passed, {failed} failed ===')
print(f'Evidence written to: {EVIDENCE}')
raise SystemExit(1 if failed else 0)
