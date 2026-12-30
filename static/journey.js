// Shared passenger and controller demo controls. Audio stays in the browser.
const Journey=(()=>{
 const locales={en:'en-IN',hi:'hi-IN',ta:'ta-IN',es:'es-ES'}
 const labels={
 en:['Ask about your journey','Ask','Speak','Stop','Show alternatives','Confirm change','No eligible seats','Review the transcript, then ask.','Microphone or speech unavailable. Type instead.','Rebooking confirmed','Transcribing locally…','Read aloud','Choose an option to review it'],
 hi:['यात्रा के बारे में पूछें','पूछें','बोलें','रोकें','विकल्प दिखाएँ','बदलाव की पुष्टि करें','कोई सीट उपलब्ध नहीं','लिखे हुए प्रश्न की जाँच करके पूछें।','आवाज़ उपलब्ध नहीं है। टाइप करें।','नई बुकिंग की पुष्टि हुई','आवाज़ को पाठ में बदल रहे हैं…','सुनें','विवरण देखने के लिए विकल्प चुनें'],
 ta:['பயணம் பற்றிக் கேளுங்கள்','கேளுங்கள்','பேசுங்கள்','நிறுத்து','மாற்று சேவைகள்','மாற்றத்தை உறுதிப்படுத்து','இடங்கள் இல்லை','உரையைச் சரிபார்த்துக் கேளுங்கள்.','குரல் வசதி இல்லை. தட்டச்சு செய்யவும்.','மறுபதிவு உறுதிசெய்யப்பட்டது','குரல் உரையாகிறது…','படிக்கவும்','விவரங்களுக்கு ஒரு சேவையைத் தேர்ந்தெடுக்கவும்'],
 es:['Pregunta sobre tu viaje','Preguntar','Hablar','Detener','Ver alternativas','Confirmar cambio','No hay plazas','Revisa el texto antes de preguntar.','Voz no disponible. Escribe tu pregunta.','Cambio confirmado','Transcribiendo localmente…','Escuchar','Elige una opción para revisarla']}
 let dispose=()=>{}, pause=()=>{}
 const choice=text=>{
   const clean=text.toLowerCase().trim().replace(/[.!?।]+$/u,'')
   return [['1','one','option one','option 1','uno','opción uno','एक','विकल्प एक','ஒன்று','முதல்'],
           ['2','two','option two','option 2','dos','opción dos','दो','विकल्प दो','இரண்டு','இரண்டாவது'],
           ['3','three','option three','option 3','tres','opción tres','तीन','विकल्प तीन','மூன்று','மூன்றாவது']]
           .findIndex(row=>row.includes(clean))
 }
 function mount(root,api,incident,note,done){
   dispose()
   root.innerHTML='<select aria-label="Language"><option value="en">English</option><option value="hi">हिन्दी</option><option value="ta">தமிழ்</option><option value="es">Español</option></select><form id="assistant-form"><label for="assistant-input"></label><input required maxlength="500" autocomplete="off" id="assistant-input"><button class="secondary"></button><button class="secondary" id="assistant-mic" type="button"></button></form><p role="status"></p><button class="secondary read"></button> <button class="secondary change" id="change-journey"></button><div id="alternatives"></div>'
   const el=s=>root.querySelector(s), lang=el('select'), form=el('form'), input=el('input'), mic=el('#assistant-mic'), answer=el('p'), offers=el('#alternatives')
   const scope={passenger_id:note.passenger_id,booking_id:note.booking_id}
   const base='/api/incidents/'+encodeURIComponent(incident)
   let stream,worker,timer,recorder,options=[],active=true,epoch=0,busy=false
   const word=i=>labels[lang.value][i]
   function release(){
     clearTimeout(timer)
     stream?.getTracks().forEach(t=>t.stop())
     worker?.terminate()
     worker=stream=recorder=null
     mic.disabled=false
     mic.textContent=word(2)
   }
   function reset(){
     epoch++
     release()
     window.speechSynthesis?.cancel()
     input.value=answer.textContent=offers.textContent=''
     options=[]
     root.lang=lang.value
     el('label').textContent=word(0)
     el('button').textContent=word(1)
     el('.read').textContent=word(11)
     el('.change').textContent=word(4)
   }
   pause=()=>{if(active){epoch++;release();window.speechSynthesis?.cancel()}}
   dispose=()=>{active=false;reset();pause=()=>{}}
   lang.value=Object.hasOwn(labels,note.language)?note.language:'en'
   lang.onchange=reset
   reset()
   function say(text){
     answer.textContent=text
     if(!window.speechSynthesis)return
     speechSynthesis.cancel()
     const msg=new SpeechSynthesisUtterance(text)
     msg.lang=locales[lang.value]
     speechSynthesis.speak(msg)
   }
   el('.read').onclick=()=>say(answer.textContent||note.body)
   mic.onclick=async()=>{
     if(recorder?.state==='recording'){mic.disabled=true;recorder.stop();return}
     const current=++epoch
     const valid=()=>active&&epoch===current&&root.isConnected
     function fail(){if(valid()){release();answer.textContent=word(8)}}
     try{
       mic.disabled=true
       window.speechSynthesis?.cancel()
       const audio=await navigator.mediaDevices.getUserMedia({audio:true})
       if(!valid()){audio.getTracks().forEach(t=>t.stop());return}
       stream=audio
       const chunks=[]
       recorder=new MediaRecorder(stream)
       recorder.ondataavailable=e=>chunks.push(e.data)
       recorder.onerror=fail
       recorder.onstop=async()=>{
         if(!valid())return
         clearTimeout(timer)
         stream.getTracks().forEach(t=>t.stop())
         mic.disabled=true
         answer.textContent=word(10)
         try{
           const ctx=new OfflineAudioContext(1,1,16000)
           const buffer=await ctx.decodeAudioData(await new Blob(chunks).arrayBuffer())
           if(!valid())return
           const samples=buffer.getChannelData(0).slice(0,240000)
           worker=new Worker('/static/asr-worker.js')
           worker.onerror=fail
           worker.onmessage=({data})=>{
             if(!valid())return
             if(!data.text)return fail()
             input.value=data.text
             answer.textContent=word(7)
             release()
             input.focus()
           }
           timer=setTimeout(fail,60000)
           worker.postMessage({language:lang.value,audio:samples},[samples.buffer])
         }catch{fail()}
       }
       recorder.start()
       mic.disabled=false
       mic.textContent=word(3)
       timer=setTimeout(()=>{if(recorder?.state==='recording')recorder.stop()},12000)
     }catch{fail()}
   }
   function describe(v,i){return (i+1)+'. '+v.id+' · '+v.origin+' → '+v.destination+' · '+new Date(v.departure).toLocaleString(locales[lang.value],{timeZone:'UTC'})+' UTC'}
   function review(i){
     const v=options[i]
     if(!v||busy)return
     say(describe(v,i))
     offers.querySelector('.confirm')?.remove()
     const confirm=document.createElement('button')
     confirm.className='primary confirm'
     confirm.textContent=word(5)+' · '+v.id
     confirm.onclick=async()=>{
       if(busy||!active)return
       busy=confirm.disabled=lang.disabled=true
       try{
         await api('/api/rebooking',{method:'POST',body:JSON.stringify({...scope,incident_id:incident,vehicle_id:v.id})})
         if(!active)return
         options=[]
         offers.replaceChildren()
         say(word(9)+' · '+v.id)
         await done()
       }catch(e){if(active){answer.textContent=e.message;confirm.remove()}}
       finally{busy=lang.disabled=false}
     }
     offers.append(confirm)
   }
   async function alternatives(){
     if(busy)return
     const request=epoch
     offers.replaceChildren()
     options=[]
     try{
       const result=await api(base+'/alternatives?'+new URLSearchParams(scope))
       if(!active||epoch!==request||busy)return
       options=result.alternatives
       options.forEach((v,i)=>{
         const button=document.createElement('button')
         button.className='secondary rebook'
         button.textContent=describe(v,i)
         button.onclick=()=>review(i)
         offers.append(button)
       })
       say(options.length?word(12)+'. '+options.map(describe).join('. '):word(6))
     }catch(e){answer.textContent=e.message}
   }
   el('.change').onclick=alternatives
   form.onsubmit=async e=>{
     e.preventDefault()
     const text=input.value.trim(), request=epoch
     if(!text||busy)return
     const index=choice(text)
     if(options[index])return review(index)
     try{
       const result=await api(base+'/voice',{method:'POST',body:JSON.stringify({...scope,text,language:lang.value})})
       if(!active||request!==epoch)return
       if(result.intent==='change')await alternatives()
       else say(result.answer)
     }catch(err){answer.textContent=err.message}
   }
 }
 document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()})
 window.addEventListener('pagehide',()=>dispose())
 return {mount,choice,stop:()=>dispose()}
})()
