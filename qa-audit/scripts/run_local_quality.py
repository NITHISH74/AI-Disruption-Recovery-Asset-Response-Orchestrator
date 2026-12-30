"""Local HTTP, timing, and keyboard checks using an isolated SQLite database."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from dotenv import dotenv_values
import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]


def run_checks(base, identity):
    failures = []

    def verify(name, condition):
        if not condition:
            failures.append(name)

    with httpx.Client(base_url=base, trust_env=False) as client:
        anonymous = client.get('/api/schedule')
        verify('Anonymous schedule denied', anonymous.status_code == 401)
        verify('Security headers on denial', all(anonymous.headers.get(k) == v for k, v in {
            'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
            'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store'}.items()))
        verify('Request ID on denial', bool(anonymous.headers.get('X-Request-ID')))
        login = client.post('/api/login', json=identity)
        login.raise_for_status()
        cookie = login.headers['set-cookie'].lower()
        verify('Cookie flags', 'httponly' in cookie and 'samesite=strict' in cookie)
        auth = {'Authorization': 'Bearer ' + login.json()['token']}
        cross_origin = client.post('/api/handover', headers={
            'x-syncria-browser': '1', 'sec-fetch-site': 'cross-site'})
        verify('Cross-origin cookie mutation denied', cross_origin.status_code == 403)
        verify('Cross-origin denial not cached', cross_origin.headers.get('Cache-Control') == 'no-store')
        verify('Untrusted CORS origin denied', 'access-control-allow-origin' not in client.options(
            '/api/incidents', headers={'Origin': 'https://qa.example.invalid',
                                       'Access-Control-Request-Method': 'POST'}).headers)
        timing = {}

        def record(name, method, path, count, expected, budget_ms, payload=None, workers=1):
            def sample(_):
                start = time.perf_counter()
                response = client.request(method, path, headers=auth, json=payload)
                return (time.perf_counter() - start) * 1000, response.status_code

            with ThreadPoolExecutor(max_workers=workers) as pool:
                samples = list(pool.map(sample, range(count)))
            durations = sorted(ms for ms, _ in samples)
            p95 = round(durations[(95 * count + 99) // 100 - 1], 1)
            errors = sum(status != expected for _, status in samples)
            timing[name] = {'requests': count, 'workers': workers, 'p95_ms': p95, 'errors': errors}
            verify(name, not errors and p95 <= budget_ms)

        record('schedule', 'GET', '/api/schedule', 40, 200, 500, workers=4)
        record('crew', 'GET', '/api/crew', 40, 200, 500, workers=4)
        record('storm planning', 'POST', '/api/incidents', 12, 202, 1000,
               {'event': {'type': 'storm', 'constraints': {'strict_crew': True}}})
        verify('Logout succeeds', client.post('/api/logout', headers=auth).status_code == 200)
        verify('Old session rejected', client.get('/api/session', headers=auth).status_code == 401)

    viewports = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='msedge', headless=True)
        browser_version = browser.version
        for width, height in [(375, 812), (768, 1024), (1440, 900)]:
            page = browser.new_page(viewport={'width': width, 'height': height})
            page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base + '/') else route.abort())
            page.add_init_script("""window.qaPaint={lcp:0,cls:0};new PerformanceObserver(list=>{
              for(const entry of list.getEntries()) window.qaPaint.lcp=entry.startTime;
            }).observe({type:'largest-contentful-paint',buffered:true});
            new PerformanceObserver(list=>{for(const entry of list.getEntries())
              if(!entry.hadRecentInput)window.qaPaint.cls+=entry.value;
            }).observe({type:'layout-shift',buffered:true});""")
            page.goto(base, wait_until='networkidle')
            paint = page.evaluate('window.qaPaint')
            verify(f'{width}px login layout', page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            page.get_by_label('Email', exact=True).fill(identity['email'])
            page.get_by_label('Password', exact=True).fill(identity['password'])
            page.get_by_role('button', name='Sign in').press('Enter')
            card = page.get_by_role('button', name='Select option B', exact=True)
            card.wait_for()
            verify(f'{width}px dashboard layout', page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
            card.focus()
            verify(f'{width}px focus outline', card.evaluate("el => getComputedStyle(el).outlineStyle !== 'none'"))
            card.press('Enter')
            verify(f'{width}px keyboard choice', card.get_attribute('aria-pressed') == 'true')
            verify(f'{width}px retained focus', card.evaluate('el => document.activeElement === el'))
            page.get_by_role('button', name='Crew duty monitor').press('Enter')
            verify(f'{width}px crew navigation', page.locator('#crew').is_visible())
            verify(f'{width}px login paint', 0 < paint['lcp'] <= 2500 and paint['cls'] <= .1)
            viewports.append({'width': width, 'height': height, 'login_lcp_ms': paint['lcp'],
                              'login_cls': round(paint['cls'], 4)})
            page.close()
        browser.close()
    return {'browser': browser_version, 'timing': timing, 'viewports': viewports, 'failures': failures}


def main():
    config = dotenv_values(ROOT / '.env')
    identity = {'email': config.get('CONTROLLER_EMAIL'), 'password': config.get('CONTROLLER_PASSWORD')}
    if not all(identity.values()):
        raise SystemExit('Configure local controller credentials in .env.')
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    folder = Path(tempfile.mkdtemp(dir=ROOT / '.cache', prefix='local-quality-'))
    env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'TEMP', 'TMP', 'USERPROFILE') if key in os.environ}
    env.update(PYTHON_DOTENV_DISABLED='1', APP_ENV='test', DB_BACKEND='sqlite',
               SYNCRIA_DB=str(folder / 'qa.db'), CHECKPOINTER='sqlite', REQUIRE_CONTROLLER_LOGIN='1',
               ENABLE_FORECAST='0', ENABLE_WEATHER='0', CONTROLLER_EMAIL=identity['email'],
               CONTROLLER_PASSWORD=identity['password'])
    base = f'http://127.0.0.1:{port}'
    with (folder / 'server.log').open('w', encoding='utf-8') as log:
        server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--port', str(port)],
                                  cwd=ROOT, env=env, stdout=log, stderr=log)
        try:
            for _ in range(100):
                try:
                    if httpx.get(base + '/api/health', timeout=1, trust_env=False).is_success:
                        break
                except httpx.TransportError:
                    pass
                if server.poll() is not None:
                    raise RuntimeError('Local QA server exited')
                time.sleep(.1)
            else:
                raise RuntimeError('Local QA server did not start')
            report = run_checks(base, identity)
        finally:
            server.terminate()
            server.wait(timeout=10)
    output = ROOT / 'qa-audit' / 'retest-evidence' / 'local-quality.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return bool(report['failures'])


if __name__ == '__main__':
    raise SystemExit(main())
