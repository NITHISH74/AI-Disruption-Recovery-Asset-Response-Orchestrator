"""Install pinned local inference assets outside git. Run from the project root."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import httpx

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / '.cache' / 'perception'
LOCK = ROOT / 'scripts' / 'perception.json'
TINY = 'https://raw.githubusercontent.com/dkaraush/tinyasr/c2e03f26442ab2e4b9e14c3919a85eede2f86d84/'
MP = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.21/'
FILES = {
    'tinyasr.wasm': TINY+'web/tinyasr.wasm',
    'tinyasr-license.txt': TINY+'LICENSE',
    'detector.tflite': 'https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite',
    'vision.mjs': MP+'vision_bundle.mjs',
    'mediapipe-license.txt':'https://raw.githubusercontent.com/google-ai-edge/mediapipe/v0.10.21/LICENSE',
}
for name in ('en-ru-uk.tzf','en-es-it-pt.tzf','hi-mr-ur.tzf','ta-te-kn-ml.tzf','silero_vad.onnx'):
    FILES[name+'.gz']=TINY+'models/'+name+'.gz'
for stem in ('vision_wasm_internal','vision_wasm_nosimd_internal'):
    for ext in ('js','wasm'):
        name=stem+'.'+ext
        FILES[name]=MP+'wasm/'+name


def install(name):
    path=DEST/name
    if path.exists() and sha256(path.read_bytes()).hexdigest()==hashes.get(name):
        return
    response=httpx.get(FILES[name],timeout=90,follow_redirects=True)
    response.raise_for_status()
    data=response.content
    digest=sha256(data).hexdigest()
    if hashes[name]!=digest:
        raise ValueError('Checksum mismatch for '+name)
    path.write_bytes(data)
    print(name,len(data),flush=True)


if __name__=='__main__':
    DEST.mkdir(parents=True,exist_ok=True)
    hashes=json.loads(LOCK.read_text())
    if hashes.keys()!=FILES.keys():
        raise ValueError('Unexpected perception asset list')
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(install,FILES))
