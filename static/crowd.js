// The camera and detector run only in this tab. Keep only five counts.
const Crowd=(()=>{
 function measure(detections,width,height,zone,capacity,history){
   const people=detections.filter(d=>d.categories.some(c=>c.categoryName==='person')&&d.boundingBox)
   const inside=people.filter(({boundingBox:b})=>{
     const x=(b.originX+b.width/2)/width, y=(b.originY+b.height/2)/height
     return x>=zone.left&&x<=zone.right&&y>=zone.top&&y<=zone.bottom
   })
   history.push(inside.length)
   if(history.length>5)history.shift()
   const sorted=[...history].sort((a,b)=>a-b)
   const count=sorted[Math.floor(sorted.length/2)]
   const percent=Math.round(count*100/capacity)
   const status=history.length<3?'Sampling':count>=capacity?'High · review queue':count>=capacity*.75?'Busy':'Below threshold'
   return {count,percent,status,inside,total:people.length}
 }
 async function load(){
   const {ObjectDetector,FilesetResolver}=await import('/perception/vision.mjs')
   return ObjectDetector.createFromOptions(await FilesetResolver.forVisionTasks('/perception'),{
     baseOptions:{modelAssetPath:'/perception/detector.tflite'},runningMode:'IMAGE',
     categoryAllowlist:['person'],scoreThreshold:0.4
   })
 }
 function mount(root,onReading,loadZones){
   const get=s=>root.querySelector(s)
   const canvas=get('canvas'),ctx=canvas.getContext('2d'),video=get('video'),output=get('output')
   const start=get('.start'),stop=get('.stop'),zone=get('select'),limit=get('input')
   const history=[]
   let zones=[]
   let model,stream,timer,session=0,lastReport=0
   function close(message='Camera off'){
     session++
     clearTimeout(timer)
     stream?.getTracks().forEach(t=>t.stop())
     stream=null
     video.srcObject=null
     model?.close()
     model=null
     canvas.hidden=true
     ctx.clearRect(0,0,canvas.width,canvas.height)
     output.textContent=message
     output.removeAttribute('data-level')
     start.disabled=false
     stop.disabled=true
     history.length=0
     lastReport=0
   }
   function frame(){
     if(!stream)return
     try{
       if(video.readyState>=2){
         const w=canvas.width,h=canvas.height=Math.round(w*video.videoHeight/video.videoWidth)
         ctx.drawImage(video,0,0,w,h)
         const bounds=zones.find(z=>z.name===zone.value)??{left:zone.value==='center'?.25:0,right:zone.value==='center'?.75:1,top:0,bottom:1}
         const result=measure(model.detect(canvas).detections,w,h,bounds,limit.valueAsNumber,history)
         if(result.status!=='Sampling'&&Date.now()-lastReport>=15000){
           lastReport=Date.now()
           onReading?.({zone:zone.value,count:result.count,percent:result.percent,
             status:result.status.startsWith('High')?'High':result.status,timestamp:new Date().toISOString()})
         }
         ctx.strokeStyle='#ffdf62';ctx.lineWidth=3
         ctx.strokeRect(w*bounds.left,h*bounds.top,w*(bounds.right-bounds.left),h*(bounds.bottom-bounds.top))
         ctx.strokeStyle='#42efbf'
         for(const {boundingBox:b} of result.inside)ctx.strokeRect(b.originX,b.originY,b.width,b.height)
         output.textContent=result.status+' · '+result.count+' estimated in zone ('+result.percent+'% of threshold) · '+result.total+' detected in frame'
         output.dataset.level=result.status.split(' ')[0]
       }
       timer=setTimeout(frame,800)
     }catch{close('Detection unavailable. Check local vision assets.')}
   }
   start.onclick=async()=>{
     if(!limit.reportValidity())return
     const id=++session
     start.disabled=true
     stop.disabled=false
     output.textContent='Loading local detector…'
     try{
       if(loadZones){
         zones=await loadZones()
         if(id!==session)return
         if(zones.length){
           zone.replaceChildren(...zones.map(z=>new Option(z.name,z.name)))
           zone.onchange()
           limit.disabled=true
         }
       }
       const detector=await load()
       if(id!==session){detector.close();return}
       model=detector
       output.textContent='Waiting for camera permission…'
       const camera=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},facingMode:{ideal:'environment'}},audio:false})
       if(id!==session){camera.getTracks().forEach(t=>t.stop());return}
       stream=camera
       stream.getVideoTracks()[0].onended=()=>{if(session===id)close('Camera disconnected')}
       video.srcObject=camera
       await video.play()
       if(session!==id)return
       canvas.hidden=false
       frame()
     }catch{if(session===id)close('Camera or local model unavailable. Check permissions and installation.')}
   }
   stop.onclick=()=>close()
   zone.onchange=()=>{
     history.length=0
     const active=zones.find(z=>z.name===zone.value)
     if(active)limit.value=active.capacity
   }
   limit.oninput=()=>{history.length=0;if(!limit.validity.valid)close('Enter a valid threshold')}
   root.ontoggle=()=>{if(!root.open)close()}
   document.addEventListener('visibilitychange',()=>{if(document.hidden)close()})
   window.addEventListener('pagehide',()=>close())
   return close
 }
 return {load,measure,mount}
})()
