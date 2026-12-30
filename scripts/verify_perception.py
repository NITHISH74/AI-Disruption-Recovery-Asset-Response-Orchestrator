"""Manual browser integration check with a speech clip and a person image."""
from pathlib import Path
from difflib import SequenceMatcher
import unicodedata
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
import argparse
from playwright.sync_api import sync_playwright


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('speech',type=Path)
    parser.add_argument('people',type=Path)
    opts=parser.parse_args()

    clips={'/clip/en':opts.speech,**{'/clip/'+lang:opts.speech.with_name(lang+'.wav') for lang in ['hi','ta','es']}}
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,directory='dist',**kwargs)

        def log_message(self,*args):
            pass

        def do_GET(self):
            if self.path in clips or self.path=='/people':
                data=clips.get(self.path,opts.people).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type','audio/wav' if self.path in clips else 'image/png')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            return super().do_GET()

    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True,args=['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream'])
        page=browser.new_page(viewport=dict(width=390,height=844))
        origin='http://127.0.0.1:'+str(server.server_port)
        errors=[]
        page.on('pageerror',lambda err:errors.append(str(err)))
        page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
        page.goto(origin+'/static/journey.html')
        page.add_script_tag(url='/static/crowd.js')
        result=page.evaluate("""async()=>{
            const image=await createImageBitmap(await (await fetch('/people')).blob())
            const detector=await Crowd.load()
            const detections=detector.detect(image).detections
            const stats=Crowd.measure(detections,image.width,image.height,{left:0,right:1,top:0,bottom:1},1,[])
            detector.close()
            return stats.total
        }""")
        print('Detected people',result,flush=True)
        assert result>0
        for lang in ['en','hi','ta','es']:
            res=page.evaluate("""async language=>{
                const ctx=new OfflineAudioContext(1,1,16000)
                const buffer=await ctx.decodeAudioData(await (await fetch('/clip/'+language)).arrayBuffer())
                const worker=new Worker('/static/asr-worker.js')
                return new Promise((resolve,reject)=>{
                    worker.onmessage=e=>resolve(e.data)
                    worker.onerror=()=>reject(Error('worker failed'))
                    setTimeout(()=>reject(Error('worker timeout')),30000)
                    worker.postMessage({language,audio:buffer.getChannelData(0)})
                })
            }""",lang)
            ref='Where is my flight?' if lang=='en' else opts.speech.with_name(lang+'.txt').read_text(encoding='utf8')
            def clean(text):
                return ''.join(c for c in unicodedata.normalize('NFC',text.casefold()) if unicodedata.category(c)[0] in 'LMN')
            similarity=SequenceMatcher(None,clean(ref),clean(res.get('text','')),autojunk=False).ratio()
            print(lang,'reference similarity',round(similarity,3),flush=True)
            assert similarity>=0.65
        assert not errors,errors
        browser.close()
    server.shutdown()
    server.server_close()


if __name__=='__main__':
    main()
