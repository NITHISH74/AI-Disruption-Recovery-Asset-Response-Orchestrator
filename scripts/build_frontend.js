const fs = require('fs');
const path = require('path');
const root = path.resolve(__dirname, '..');
const dist = path.join(root, 'dist');
let url = (process.env.NEXT_PUBLIC_API_URL || '').trim().replace(/\/+$/, '');
if (url) {
  const parsed = new URL(url);
  if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password || parsed.pathname !== '/' || parsed.search || parsed.hash) throw Error('NEXT_PUBLIC_API_URL must be an HTTP(S) origin without credentials, path, query, or fragment');
  url = parsed.origin;
}
fs.rmSync(dist, {recursive:true, force:true});
fs.mkdirSync(path.join(dist, 'static'), {recursive:true});
for (const file of ['app.js','style.css','crowd.js','asr-worker.js','journey.js','journey.html','kiosk.js']) fs.copyFileSync(path.join(root, 'static', file), path.join(dist, 'static', file));
fs.copyFileSync(path.join(root, 'static', 'index.html'), path.join(dist, 'index.html'));
fs.writeFileSync(path.join(dist, 'static', 'config.js'), 'window.SYNCRIA_API_URL = '+JSON.stringify(url)+';\n');
console.log('Frontend built to dist/ ('+(url || 'same origin')+')');

const models=path.join(root,'.cache','perception')
if(fs.existsSync(models)){
  const lock=require('./perception.json')
  for(const [file,digest] of Object.entries(lock)){
    const data=fs.readFileSync(path.join(models,file))
    if(require('node:crypto').createHash('sha256').update(data).digest('hex')!==digest)throw Error('Invalid model asset '+file)
    fs.mkdirSync(path.join(dist,'perception'),{recursive:true})
    fs.writeFileSync(path.join(dist,'perception',file),data)
  }
}else console.warn('Run python scripts/install_perception.py to enable voice and camera inference.')
