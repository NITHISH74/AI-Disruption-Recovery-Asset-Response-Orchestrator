"""Loopback-only Chrome integration smoke test. Uses disposable SQLite and virtual devices."""
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright


def run(audio):
    with tempfile.TemporaryDirectory() as tmp:
        for key in list(os.environ):
            if key.endswith('_API_KEY') or key.startswith(('GRAPHIFY_','SUPABASE_')):
                del os.environ[key]
        os.environ.update(APP_ENV='test',DB_BACKEND='sqlite',PYTHON_DOTENV_DISABLED='1',CHECKPOINTER='sqlite',
                          SYNCRIA_DB=str(Path(tmp)/'fixture.db'),ENABLE_LEGACY_FLOW='0',SECURE_COOKIES='0',
                          CONTROLLER_EMAIL='operator@example.invalid',CONTROLLER_PASSWORD='fixture-password',
                          REQUIRE_CONTROLLER_LOGIN='1',PASSENGER_SIGNING_KEY='local-test-only-'*3,
                          ENABLE_FORECAST='0',ENABLE_WEATHER='0',CROWD_DENSITY_ENABLED='1')
        from app import main
        sock=socket.socket()
        sock.bind(('127.0.0.1',0))
        origin='http://127.0.0.1:'+str(sock.getsockname()[1])
        server=uvicorn.Server(uvicorn.Config(main.app,log_level='error',timeout_graceful_shutdown=1))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started: break
                time.sleep(.05)
            assert server.started
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',args=['--use-fake-device-for-media-stream',
                    '--use-fake-ui-for-media-stream','--use-file-for-fake-audio-capture='+str(audio.resolve())])
                ctx=browser.new_context()
                ctx.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
                page=ctx.new_page()
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.set_default_timeout(12000)
                page.goto(origin)
                page.fill('#login-email',os.environ['CONTROLLER_EMAIL'])
                page.fill('#login-password',os.environ['CONTROLLER_PASSWORD'])
                page.press('#login-password','Enter')
                page.click('#crowd summary')
                page.click('#crowd .start')
                page.wait_for_function("document.querySelector('#crowd output').textContent.includes('estimated')")
                page.click('#crowd .stop')
                assert page.evaluate("document.querySelector('#crowd video').srcObject===null")
                page.click('#asset-alarm summary')
                page.click('#asset-alarm button')
                page.wait_for_selector('#agent-brief strong')
                with page.expect_response('**/api/crowd') as reading:
                    page.click('#crowd .start')
                assert reading.value.status==200
                density=reading.value.json()
                assert main.store.get_crowd_density(density['incident_id'])==density
                page.click('#crowd .stop')
                page.click('.plan[data-option=B]')
                page.click('#approve')
                page.wait_for_selector('#phone-link',state='attached')
                page.click('[data-view=passengers]')
                page.evaluate("navigator.clipboard.writeText=async text=>{window.testLink=text}")
                page.click('#phone-link')
                page.wait_for_function("document.querySelector('#toast').innerText.includes('copied')")
                link=page.evaluate('window.testLink')
                assert link.startswith(origin+'/static/journey.html#')
                kiosk=browser.new_page(viewport={'width':390,'height':844})
                kiosk.on('pageerror',lambda e:errors.append(str(e)))
                kiosk.goto(link)
                kiosk.select_option('#journey select','en')
                assert '#' not in kiosk.url
                kiosk.click('#assistant-mic')
                kiosk.wait_for_timeout(2600)
                kiosk.click('#assistant-mic')
                kiosk.wait_for_function("document.querySelector('#assistant-input').value.length>0")
                kiosk.evaluate("() => {speechSynthesis.speak=msg=>{window.spoken={text:msg.text,lang:msg.lang}}}")
                with kiosk.expect_response('**/voice') as voice:
                    kiosk.press('#assistant-input','Enter')
                assert voice.value.status==200
                kiosk.wait_for_function("window.spoken?.lang==='en-IN'")
                kiosk.select_option('#journey select','hi')
                kiosk.fill('#assistant-input','मेरी उड़ान कहाँ है?')
                kiosk.press('#assistant-input','Enter')
                kiosk.wait_for_function("window.spoken?.lang==='hi-IN'")
                kiosk.select_option('#journey select','en')
                print('Microphone, transcript API, crowd reporting and localized speak calls passed',flush=True)
                kiosk.fill('#assistant-input','Change my flight')
                kiosk.press('#assistant-input','Enter')
                kiosk.wait_for_selector('.rebook',timeout=7000)
                kiosk.fill('#assistant-input','option one')
                kiosk.press('#assistant-input','Enter')
                kiosk.wait_for_selector('.confirm')
                assert not main.store.get_notifications(main.store.incident_page(0,1)[0]['id'])[-1].get('kind')=='confirmation'
                with kiosk.expect_response('**/api/rebooking') as reply:
                    kiosk.click('.confirm')
                assert reply.value.status==200
                kiosk.click('#exit')
                assert not kiosk.locator('#assistant-input').count()
                assert not errors,errors
                browser.close()
                print('Camera, asset approval, private mobile link, confirmation and kiosk reset passed')
        finally:
            server.should_exit=True
            thread.join(5)
            main.graph.checkpointer.conn.close()


if __name__=='__main__':
    run(Path(sys.argv[1]))
