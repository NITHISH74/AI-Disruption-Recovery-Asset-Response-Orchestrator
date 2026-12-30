// One bounded recording per worker. Termination releases the model and PCM.
const models={en:'en-ru-uk',hi:'hi-mr-ur',ta:'ta-te-kn-ml',es:'en-es-it-pt'}
async function asset(file){
  const response=await fetch('/perception/'+file)
  if(!response.ok)throw Error('Speech assets unavailable')
  const bytes=new Uint8Array(await response.arrayBuffer())
  if(bytes[0]!==31||bytes[1]!==139)return bytes
  const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))
  return new Uint8Array(await new Response(stream).arrayBuffer())
}
async function transcribe(lang,audio){
  if(!Object.hasOwn(models,lang)||!(audio instanceof Float32Array)||!audio.length||audio.length>240000)throw Error('Invalid audio')
  const [wasm,weights,vad]=await Promise.all([asset('tinyasr.wasm'),asset(models[lang]+'.tzf.gz'),asset('silero_vad.onnx.gz')])
  const {instance}=await WebAssembly.instantiate(wasm,{env:{now:()=>performance.now()/1000}})
  const x=instance.exports
  function copy(bytes){
    const ptr=x.tinyasr_alloc(bytes.length)
    new Uint8Array(x.memory.buffer,ptr,bytes.length).set(bytes)
    return ptr
  }
  function read(ptr){
    const mem=new Uint8Array(x.memory.buffer)
    return new TextDecoder().decode(mem.subarray(ptr,mem.indexOf(0,ptr)))
  }
  const err=copy(new Uint8Array(512)), w=copy(weights), v=copy(vad)
  const model=x.tinyasr_load(w,weights.length,v,vad.length,err,512)
  if(!model)throw Error(read(err))
  x.tinyasr_dealloc(w,weights.length)
  x.tinyasr_dealloc(v,vad.length)
  const code=copy(new TextEncoder().encode(lang+'\0'))
  const file=x.tinyasr_file_new(model,code,1,err,512)
  if(!file)throw Error(read(err))
  let transcript=''
  function drain(){
    let ptr
    while((ptr=x.tinyasr_file_next(file))){
      for(const word of JSON.parse(read(ptr)))transcript+=(word.join?'':' ')+word.text
    }
  }
  for(let i=0;i<audio.length;i+=32000){
    const chunk=audio.subarray(i,i+32000)
    const ptr=copy(new Uint8Array(chunk.buffer,chunk.byteOffset,chunk.byteLength))
    x.tinyasr_file_push(file,ptr,chunk.length)
    x.tinyasr_dealloc(ptr,chunk.byteLength)
    drain()
  }
  x.tinyasr_file_finish(file)
  drain()
  x.tinyasr_file_free(file)
  return transcript.trim().slice(0,500)
}
self.onmessage=async({data})=>{
  try{self.postMessage({text:await transcribe(data.language,data.audio)})}
  catch{self.postMessage({error:true})}
  finally{self.close()}
}
