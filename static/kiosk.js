// The bearer capability stays in memory and is scoped to one booking.
;(async()=>{
 const args=new URLSearchParams(location.hash.slice(1))
 history.replaceState(null,'',location.pathname)
 const root=document.querySelector('#journey'),notice=document.querySelector('#notice')
 const token=args.get('access'),id=args.get('incident_id')
 args.delete('access')
 let ended=false,timer
 function exit(){
   ended=true
   clearTimeout(timer)
   Journey.stop()
   root.replaceChildren()
   notice.textContent='Session ended. Request a new link.'
   document.querySelector('#exit').hidden=true
 }
 function activity(){clearTimeout(timer);timer=setTimeout(exit,120000)}
 document.querySelector('#exit').onclick=exit
 window.addEventListener('pagehide',exit)
 window.addEventListener('pointerdown',activity)
 window.addEventListener('keydown',activity)
 activity()
 async function api(path,options={}){
   if(ended)throw Error('Session ended')
   const r=await fetch((window.SYNCRIA_API_URL||'')+path,{...options,credentials:'omit',cache:'no-store',
     headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'}})
   if(!r.ok)throw Error('Booking unavailable. Refresh the offer or request a new link.')
   return r.json()
 }
 async function refresh(){
   if(!token?.startsWith('pax.')||!id)throw Error('Open a valid booking link.')
   const data=await api('/api/incidents/'+encodeURIComponent(id)+'/passengers?'+args)
   if(ended)return
   const note=data.notifications.at(-1)
   if(!note)throw Error('No current booking update.')
   notice.textContent=note.body
   Journey.mount(root,api,id,note,refresh)
 }
 try{await refresh()}catch(e){notice.textContent=e.message}
})()
