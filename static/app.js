let roiVersion='', passengerChoice='', workOrderRows=[], state=null, schedule=[], selected='B', activeTab='services', token='', signedIn=false, production=false, stream=null;
const API_BASE=window.SYNCRIA_API_URL||'';
const $=s=>document.querySelector(s), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(url,opts={}){const r=await fetch(API_BASE+url,{...opts,headers:{'Content-Type':'application/json',...(!API_BASE?{'X-Syncria-Browser':'1'}:{}),...(token?{Authorization:'Bearer '+token}:{}),...(opts.headers||{})}});if(!r.ok){if(r.status===401&&signedIn)showLogin();let d=await r.json().catch(()=>({}));throw Error(d.detail||'Request failed')}return r.json()}
function toast(text){const el=$('#toast');el.textContent=text;el.classList.add('show');setTimeout(()=>el.classList.remove('show'),3500)}
function clock(){const d=new Date();$('#clock').textContent=d.toLocaleTimeString('en-GB',{timeZone:'UTC'})+' UTC';$('#date').textContent=d.toLocaleDateString('en-GB',{timeZone:'UTC',weekday:'short',day:'numeric',month:'short',year:'numeric'})}clock();setInterval(clock,1000);setInterval(()=>{if(signedIn)loadWatches()},30000);
let schedulePage=0;
const schedulePageSize=10;
function renderSchedule(){
 const ordered=[...schedule].sort((a,b)=>a.departure.localeCompare(b.departure)||a.id.localeCompare(b.id));
 const lastPage=Math.max(0,Math.ceil(ordered.length/schedulePageSize)-1);schedulePage=Math.min(schedulePage,lastPage);
 const start=schedulePage*schedulePageSize;
 $('#schedule-body').innerHTML=ordered.slice(start,start+schedulePageSize).map(v=>`<tr><td><strong>${esc(v.id)}</strong></td><td>${esc(v.origin)} → ${esc(v.destination)}</td><td>${new Date(v.departure).toLocaleTimeString('en-GB',{timeZone:'UTC',hour:'2-digit',minute:'2-digit'})}</td><td>${esc(v.mode)}</td><td class="table-status">● ${esc(v.status||'unknown')}</td></tr>`).join('')||'<tr><td colspan="5">No services available.</td></tr>';
 $('#schedule-total').textContent=ordered.length+' SERVICES';
 $('#schedule-range').textContent=ordered.length?`Showing ${start+1}–${Math.min(start+schedulePageSize,ordered.length)} of ${ordered.length}`:'No services';
 $('#schedule-prev').disabled=schedulePage===0;$('#schedule-next').disabled=schedulePage===lastPage;
}
$('#schedule-prev').onclick=()=>{if(schedulePage>0){schedulePage--;renderSchedule()}};
$('#schedule-next').onclick=()=>{if((schedulePage+1)*schedulePageSize<schedule.length){schedulePage++;renderSchedule()}};
function render(){if(!state)return;let i=state.impact||{}, ids=i.affected_vehicles||[];$('#status-banner').classList.add('alert');$('#status-title').textContent=state.event.type.replaceAll('_',' ').toUpperCase()+' · '+state.event.asset_id;$('#status-sub').textContent=`Incident ${state.id} · Estimated recovery ${state.event.duration_h} hours`;$('#status-end').textContent=state.status==='done'?'RECOVERY ACTIONED':'INCIDENT ACTIVE';$('#metric-services').textContent=ids.length;$('#metric-pax').textContent=i.pax_count||0;$('#metric-crew').textContent=(i.crew_risks||[]).length;$('#metric-services').classList.toggle('warning-count',ids.length>0);$('#metric-pax').classList.toggle('warning-count',(i.pax_count||0)>0);$('#metric-crew').classList.toggle('risk-count',(i.crew_risks||[]).length>0);$('#metric-services-sub').textContent='Incident '+state.id;$('#metric-status').textContent=state.status==='awaiting_approval'?'Needs review':state.status==='manual_review'?'Ticket review required':state.status==='expired'?'Expired':state.status==='done'?'Actioned':'In progress';$('#metric-status-sub').textContent=state.status==='awaiting_approval'?'Controller decision required':'Recovery workflow';$('#impact-tag').textContent=state.id;$('#service-count').textContent=ids.length;$('#repair').disabled=!!state.event.recovered_early;renderImpact();renderLogs();renderPlans();renderPassengers();renderOrders();renderRoi();if(state.savings&&roiVersion!==state.id+':'+state.savings.plan_version){roiVersion=state.id+':'+state.savings.plan_version;loadRoi();refreshSchedule()}}
function renderImpact(){if(!state)return;const i=state.impact, el=$('#impact-content');if(!i){el.className='empty';el.innerHTML='<strong>Analyzing network impact…</strong>';return}$('#impact-summary').textContent=i.summary_md||'';$('#impact-summary').classList.toggle('hidden',!i.summary_md);el.className='impact-list';if(activeTab==='services'){el.innerHTML=`<p style="color:#91a3b5;font-size:11px;line-height:1.5">${i.pax_count} travelers across ${i.affected_vehicles.length} services are affected. ${i.connections} travelers have connections that may need review.</p>`+i.affected_vehicles.map(id=>{let v=schedule.find(x=>x.id===id);return `<div class="row"><strong>${esc(id)}</strong><span>${esc(v?.origin)} → ${esc(v?.destination)}</span><span>${v?.departure?new Date(v.departure).toLocaleTimeString('en-GB',{timeZone:'UTC',hour:'2-digit',minute:'2-digit'}):'—'} UTC</span><span style="color:#ecb677">● Affected</span></div>`}).join('')}else if(activeTab==='travelers'){el.innerHTML=(i.passengers_top||i.priority_pax||[]).slice(0,10).map(p=>`<div class="row"><strong>${esc(p.name)}</strong><span>${esc(p.vehicle_id)}</span><span style="color:#eac47f">${esc(p.tier.toUpperCase())}</span></div>`).join('')||'<p>No priority passengers affected.</p>'}else{el.innerHTML=(i.crew_risks||[]).map(c=>`<div class="row"><strong>${esc(c.name)}</strong><span>${esc(c.vehicle_id)}</span><span style="color:#e8ad78">${esc(c.overage_h)}h over duty limit</span></div>`).join('')||'<p>No crew duty risks identified.</p>'}}
function renderLogs(){const icons={detector:'⚡',impact:'▥',planner:'✳',conductor:'◎',executor:'✓',communicator:'✉',triage:'⚙'};$('#activity-body').innerHTML=state.logs.slice().reverse().map(l=>`<div class="log-row"><div class="log-icon">${icons[l.agent]||'•'}</div><div><strong>${esc(l.agent)}</strong><time>${new Date(l.at).toLocaleTimeString('en-GB',{timeZone:'UTC'})}</time><p>${esc(l.message)}</p></div></div>`).join('')}
$('#fresh-review').onclick=async function(){
  this.disabled=true;
  try{
    state=await api('/api/incidents/'+state.id+'/review',{method:'POST'});
    render();
  }catch(e){toast(e.message)}
  finally{this.disabled=false}
};
function renderBrief(recommended,locked){
 const {triage,memory,agent_recommendation:advice}=state
 const pick=state.options.find(o=>o.option_id===recommended)
 const list=items=>(items||[]).map(v=>esc(v.replaceAll('_',' '))).join(', ')||'none'
 const prior=Object.entries(memory?.prior||{}).map(([code,r])=>`${esc(code)} ${r.seated}/${r.samples} fully seated`).join(' &middot; ')
 const overview=pick?`<strong>Recommended ${esc(pick.option_id)} &middot; ${esc(pick.strategy)}</strong>
 <p>${locked?'Highest eligible confidence after two rejections':esc(state.event?.constraints?.objective||'balanced')+' objective'} &middot; confidence ${pick.confidence}/100 &middot; ${pick.passenger_hours} passenger-hours &middot; ${pick.missed_connections} connections at risk.</p>
 <p>${esc(pick.explanation)}</p>`:'<strong>No crew-safe option meets all rules. Review constraints and crew coverage.</strong>'
 $('#agent-brief').innerHTML=`<section>${overview}
 ${advice?.rationale?`<p>Agent favors ${esc(advice.advisory_option)} to ${esc(advice.rationale.replaceAll('_',' '))}. Trade-offs include ${list(advice.trade_offs)}. Reported risks &middot; ${list(advice.risks)}.</p>`:'<p>Deterministic assessment. No validated model advice available.</p>'}
 ${memory?`<small>${memory.samples} outcomes from ${esc(memory.source||'local')} &middot; Graphify ${esc(memory.graphify)} ${prior}</small>`:''}</section>
 ${triage?`<section><strong>${esc(triage.team)}</strong><p>${esc(triage.diagnosis)}</p>
 ${triage.requires_order?`<p>${esc(triage.priority)} priority &middot; ${triage.estimate_min} min estimated from dispatch, including ${triage.verification_min} min for verification.</p><small>Work order issued on approval where an asset is registered. Maintenance clearance required.</small>`:'<small>Staffing response only</small>'}</section>`:''}`
}
function renderPlans(){$('#fresh-review').classList.toggle('hidden',state.status!=='expired');const section=$('#plans-section');section.classList.toggle('hidden',state.status!=='awaiting_approval');if(state.status!=='awaiting_approval')return;const locked=(state.reject_count||0)>=2;
const safe=state.options.filter(o=>o.approvable!==false&&o.crew_safe).sort((a,b)=>b.confidence-a.confidence);
const advice=state.agent_recommendation;
const recommended=locked?safe[0]?.option_id:(advice?.ranked_option??advice?.option_id??safe[0]?.option_id);
if(locked&&recommended)selected=recommended;
if(locked&&!recommended){
  $('#fresh-review').classList.toggle('hidden',false);
  $('#fresh-review').textContent='No crew-safe option. Start fresh review';
}else $('#fresh-review').textContent='Approval expired. Generate fresh options';
renderBrief(recommended,locked);
$('#approve').disabled=(locked&&!recommended)||!state.options.some(o=>o.option_id===selected&&o.approvable!==false);
$('#reject').disabled=locked;
$('#plans').innerHTML=state.options.map(o=>`<div class="plan ${selected===o.option_id?'selected':''} ${o.option_id===recommended?'recommended':''}" data-option="${esc(o.option_id)}"><div class="plan-top"><span>OPTION ${esc(o.option_id)} ${o.option_id===recommended?' · RECOMMENDED':''}</span><button type="button" class="plan-select" aria-label="Select option ${esc(o.option_id)}" aria-pressed="${selected===o.option_id}" ${locked?'disabled':''}><span aria-hidden="true">${selected===o.option_id?'◉':'○'}</span></button></div><h3>${esc(o.strategy)}</h3><div class="subtitle">${esc(o.subtitle)}</div>${o.option_id===recommended?'<p>'+(locked?'Highest eligible confidence':'Best eligible score')+'</p>':''}${o.option_id===advice?.advisory_option?'<p>Agent preference</p>':''}<div class="plan-cost">$${o.cost_usd.toLocaleString()} <small>estimated cost · ${o.pax_affected} passengers</small></div>${comparisonDetails(o)}${o.regulatory_exposure?`<p>Illustrative regulatory exposure: €${o.regulatory_exposure.total_eur.toLocaleString()} <small>(EU-style estimate; not legal advice)</small></p>`:''}<div class="badges"><span class="badge ${o.crew_safe?'':'warn'}">${o.crew_safe?'✓':'!'} CREW ${o.unknown_crew?.length&&o.crew_safe?'UNKNOWN':o.crew_safe?'SAFE':'AT RISK'}</span><span class="badge ${o.rules_compliant?'':'warn'}">${o.rules_compliant?'✓':'!'} RULES ${o.rules_compliant?'OK':'AT RISK'}</span></div><div class="confidence"><span>Confidence index</span><strong>${o.confidence}/100</strong></div><div class="bar"><span style="width:${o.confidence}%"></span></div><p>${esc(o.explanation)}</p>${o.learning?`<p>Learned from ${o.learning.samples} past ${esc(state.event.type)} outcomes · ${o.learning.applied??o.learning.bonus} points</p>`:''}<details><summary>View ${o.actions.length+(o.groups?.length||0)} actions</summary>${o.actions.map(a=>`<div>• ${esc(a)}</div>`).join('')}${(o.groups||[]).map(g=>`<div>• Group of ${g.size} → ${esc(g.destination)} → ${g.vehicle_id?esc(g.mode)+' '+esc(g.vehicle_id)+' '+esc(g.departure):'no whole-group seats available'} (subject to execution)</div>`).join('')}</details></div>`).join('');document.querySelectorAll('.plan').forEach(p=>p.addEventListener('click',e=>{if(e.target.closest('details')||(state.reject_count||0)>=2)return;selected=p.dataset.option;const restoreFocus=Boolean(e.target.closest('.plan-select'));renderPlans();if(restoreFocus)document.querySelector('.plan.selected .plan-select')?.focus()}))}
function renderPassengers(){
 Journey.stop()
 const notes=state?.notifications||[], el=$('#passenger-content');
 if(!notes.length){el.innerHTML='<div class="empty"><strong>No notifications yet</strong><p>Approve a recovery plan to notify affected travelers.</p></div>';return}
 const firstById=new Map();notes.forEach(n=>{if(!firstById.has(n.passenger_id)||(n.plan_version||1)>(firstById.get(n.passenger_id).plan_version||1))firstById.set(n.passenger_id,n)});
 if(!firstById.has(passengerChoice))passengerChoice=firstById.keys().next().value;
 const note=firstById.get(passengerChoice), personal=notes.filter(n=>n.passenger_id===passengerChoice);
 el.innerHTML=`<div class="phone-frame"><label for="passenger-picker">DEMO PASSENGER</label><select id="passenger-picker">${[...firstById.values()].map(n=>`<option value="${esc(n.passenger_id)}" ${n.passenger_id===passengerChoice?'selected':''}>${esc(n.name||n.passenger_id)} · ${esc(n.pnr||n.passenger_id)} · ${esc(n.language||'en')}</option>`).join('')}</select><div class="phone-title">Your journey</div>${note.priority?`<p>Your priority rank: #${note.priority.rank} of ${note.priority.total} — medic passengers are seated first.</p>`:''}${personal.map(n=>`<div class="passenger-card"><h3>${esc(n.name||note.name)} <small>· ${esc(n.pnr||note.pnr)} · ${esc((n.language||'en').toUpperCase())}</small></h3><p>${esc(n.body)}</p></div>`).join('')}<div id="journey"></div><button class="secondary" id="phone-link">Copy private 15-minute passenger link</button> <button class="secondary" id="phone-code">Get telephone access code</button> <button class="secondary" id="email-notice">Send email notice</button><p id="delivery-result" role="status"></p></div>`;
 $('#passenger-picker').onchange=e=>{passengerChoice=e.target.value;renderPassengers()};
 const id=state.id
 Journey.mount($('#journey'),api,id,note,async()=>{
   const updated=await api('/api/incidents/'+id)
   if(state?.id===id){state=updated;render();toast('Rebooking confirmed')}
 })
 for(const [button, endpoint] of [['#phone-code','telephone-code'],['#email-notice','email-notice']]){
   $(button).onclick=async()=>{
     const control=$(button), output=$('#delivery-result')
     control.disabled=true
     try{
       const result=await api('/api/incidents/'+id+'/'+endpoint,{method:'POST',body:JSON.stringify({
         passenger_id:note.passenger_id,booking_id:note.booking_id})})
       output.textContent=result.code?'Private code '+result.code+' · expires in 10 minutes':'Email accepted by relay'
     }catch(e){output.textContent=e.message}
     finally{control.disabled=false}
   }
 }
 $('#phone-link').onclick=async()=>{
   try{
     const scope={passenger_id:note.passenger_id,booking_id:note.booking_id}
     const access=await api('/api/incidents/'+id+'/passenger-token',{method:'POST',body:JSON.stringify(scope)})
     const url=new URL('/static/journey.html',location.origin)
     url.hash=new URLSearchParams({...scope,incident_id:id,access:access.token})
     await navigator.clipboard.writeText(url.href)
     toast('Private link copied. Share only with this traveler.')
   }catch(e){toast(e.message)}
 }
}
function renderOrders(){
 $('#orders-content').innerHTML=workOrderRows.length?`<div class="table-wrap"><table><thead><tr><th>WORK ORDER</th><th>ASSET</th><th>FAULT</th><th>PRIORITY</th><th>ASSIGNED CREW</th><th>ETA</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody>${workOrderRows.map(w=>{const status=(w.status||'').toLowerCase();const action=['open','scheduled'].includes(status)?'in_progress':status==='in_progress'?'done':'';return `<tr><td>${esc(w.id)}</td><td>${esc(w.asset)}</td><td>${esc(w.diagnosis)}</td><td>${esc(w.priority)}</td><td>${esc(w.assigned_crew||'Unassigned')}</td><td>${esc(w.eta)}</td><td>${esc(w.status)}</td><td>${action?`<button class="secondary order-action" data-order="${esc(w.id)}" data-status="${action}">${action==='done'?'Complete':'Start'}</button>`:'—'}</td></tr>`}).join('')}</tbody></table></div>`:'<div class="empty"><strong>No work orders yet</strong><p>Work orders are created after a plan is approved.</p></div>';
 document.querySelectorAll('.order-action').forEach(button=>button.onclick=async()=>{button.disabled=true;try{await api('/api/work_orders/'+encodeURIComponent(button.dataset.order),{method:'PATCH',body:JSON.stringify({status:button.dataset.status})});await loadOrders();toast('Work order updated')}catch(e){button.disabled=false;toast(e.message)}})
}
async function loadOrders(){try{workOrderRows=await apiPages('/api/work_orders');renderOrders()}catch(e){toast(e.message)}}
function renderRoi(){const el=$('#roi-incident');if(!el)return;const estimate=state?.savings;el.textContent=estimate?`This incident: $${estimate.savings_usd.toLocaleString()} estimated (${estimate.plan_version?`plan version ${estimate.plan_version}`:''})`:'This incident: awaiting approved execution'}
async function loadRoi(){try{const data=await api('/api/roi');$('#roi-month').textContent=`${data.month}: $${data.total_savings_usd.toLocaleString()} estimated across ${data.incident_count} incidents`}catch(e){$('#roi-month').textContent='Monthly estimate unavailable'}}
function auditTimeline(entries){return entries.length?entries.map(e=>`<details><summary>${esc(e.at)} · ${esc(e.agent)} / ${esc(e.step)} ${e.seconds_to_next==null?'':`· next step in ${esc(e.seconds_to_next)}s`}</summary><p>${esc(e.message)}</p></details>`).join(''):'<p>No activity recorded.</p>'}
async function loadAudit(){const el=$('#audit-content');const id=$('#audit-incident').value;if(!id){el.innerHTML='<div class="empty">No incidents available.</div>';return}el.textContent='Loading report…';try{const report=await api('/api/incidents/'+encodeURIComponent(id)+'/audit');const impact=report.impact||{};const financial=report.savings;el.innerHTML=`<h2>Incident ${esc(report.incident_id)} · ${esc(report.status)}</h2><p>Created ${esc(report.created_at)} · ${esc(report.event.type)} · ${esc(report.event.asset_id)}</p><h3>Impact</h3><p>${esc(impact.pax_count??0)} bookings · ${esc(impact.missed_connections??0)} connections · ${(impact.crew_risks||[]).length} crew risks</p><h3>Timeline</h3>${auditTimeline(report.timeline)}<h3>Options considered</h3>${report.plans.map(o=>`<p>Version ${esc(o.plan_version)} · ${esc(o.option_id)} · ${esc(o.strategy)} · $${Number(o.cost_usd||0).toLocaleString()} · confidence ${esc(o.confidence)}% ${o.superseded?'(superseded)':''}</p>`).join('')||'<p>No options recorded.</p>'}<h3>Current options: regulatory exposure</h3><p>Illustrative EU-style estimate, not an assessment of legal entitlement; historical exposures are not reconstructed.</p>${report.current_options.map(o=>`<p>Option ${esc(o.option_id)}: €${Number(o.regulatory_exposure?.total_eur||0).toLocaleString()}</p>`).join('')}<h3>Decisions</h3>${report.decisions.map(d=>`<p>${esc(d.at)} · ${esc(d.action)} · ${esc(d.option_id)} · ${esc(d.decided_by||'controller')} · version ${esc(d.plan_version||1)}</p>`).join('')||'<p>No decision recorded.</p>'}<h3>Execution</h3>${report.executions.map(e=>`<p>Version ${esc(e.plan_version)} · ${(e.cancelled||[]).length} canceled services · ${(e.changes||[]).length} booking changes · ${esc(e.work_order?.id||'no work order')}</p>`).join('')||'<p>No execution recorded.</p>'}<h3>Cost and savings</h3><p>${financial?`Manual baseline $${financial.baseline_usd.toLocaleString()} · plan $${financial.plan_cost_usd.toLocaleString()} · estimated savings $${financial.savings_usd.toLocaleString()}`:'No executed-plan estimate yet.'}</p><h3>Notifications (${report.notifications.length})</h3>${report.notifications.map(n=>`<details><summary>${esc(n.passenger_id)} · ${esc(n.language)} · ${esc(n.kind||'initial')}</summary><p>${esc(n.body)}</p></details>`).join('')||'<p>No notifications recorded.</p>'}`;el.querySelectorAll('details').forEach(d=>d.open=true)}catch(e){el.textContent='Unable to load report: '+e.message}}
async function openAudit(){try{const incidents=[];
  for(let offset=0;;offset+=100){
    const page=await api('/api/incidents?limit=100&offset='+offset);
    incidents.push(...page);
    if(page.length<100)break;
  }
  const select=$('#audit-incident');const selectedId=state?.id||select.value;select.innerHTML=incidents.map(i=>`<option value="${esc(i.id)}">${esc(i.id)} · ${esc(i.event_type)} · ${esc(i.status)}</option>`).join('');if(incidents.some(i=>i.id===selectedId))select.value=selectedId;await loadAudit()}catch(e){$('#audit-content').textContent='Unable to list incidents: '+e.message}}
$('#audit-incident').onchange=()=>loadAudit();
$('#print-report').onclick=()=>window.print();
function planningRules(){
 const budget=$('#plan-budget').value
 return {objective:$('#plan-objective').value,budget_usd:budget?Number(budget):null,
 min_connection_min:Number($('#plan-buffer').value),allow_cross_mode:$('#plan-transfer').checked,
 strict_crew:$('#plan-crew').checked,protect_connections:$('#plan-protect').checked,alternate_available:$('#plan-alternate').checked}
}
function comparisonDetails(o){
 if(!o.confidence_basis)return ''
 const parts=(obj,unit)=>Object.entries(obj).filter(([,n])=>n).map(([k,n])=>esc(k.replaceAll('_',' '))+' '+unit+n.toLocaleString()).join(' &middot; ')
 return `<p>Rank ${o.rank} &middot; ${o.passenger_hours} passenger-hours &middot; ${o.mode_changes} mode changes &middot; ${o.priority_seated} priority rebookings</p>
 <details><summary>Cost and confidence details</summary><p>${parts(o.cost_breakdown,'$')||'No estimated cost'}</p>
 <p>Base ${o.confidence_basis.base}. Deductions in points &middot; ${parts(o.confidence_basis.penalties,'')||'none'}. Score range 40 to 98.</p>
 <p>Duty risk &middot; ${esc(o.crew_violations.join(', ')||'none identified')}<br>Unknown roster &middot; ${esc(o.unknown_crew.join(', ')||'none')}</p>
 <p>Service delays in minutes &middot; ${parts(o.delay_minutes,'')||'none'}</p></details>`
}
async function projectRecovery(e){
 e.preventDefault()
 const output=$('#what-if-result')
 if(!state){output.textContent='Create an incident first.';return}
 const id=state.id, target=$('#what-if-target').value.trim(), seats=$('#what-if-seats').value
 if(seats&&!target){output.textContent='Enter a service ID for the seat override.';return}
 try{
 const data=await api('/api/incidents/'+encodeURIComponent(id)+'/what-if',{method:'POST',body:JSON.stringify({
 action:$('#what-if-action').value,vehicle_id:$('#what-if-service').value.trim(),delay_hours:Number($('#what-if-hours').value),
 constraints:planningRules(),seats:seats?{[target]:Number(seats)}:{}})})
 if(state?.id!==id)return
 output.innerHTML=`<p>Projection only &middot; ${data.impact.pax_count} affected bookings &middot; ${data.recommended_option?'Recommended '+esc(data.recommended_option):'Manual review required'}</p>`+
 data.options.map(o=>`<p><strong>${esc(o.option_id)} &middot; ${esc(o.strategy)}</strong> $${o.cost_usd.toLocaleString()} (${o.delta.cost_usd>0?'+':''}${o.delta.cost_usd??'n/a'} USD vs saved) &middot; ${o.passenger_hours} passenger-hours &middot; ${o.missed_connections} at risk &middot; ${o.unassigned} unseated &middot; confidence ${o.confidence}/100 ${esc(o.blockers.join('. '))}</p>`).join('')
 }catch(err){output.textContent=err.message}
}
$('#what-if-form').onsubmit=projectRecovery;

async function loadCrew(){const el=$('#crew-content');el.textContent='Loading crew…';try{const data=await apiPages('/api/crew','crew');el.innerHTML=`<p>${esc(data.basis)}</p><div class="table-wrap"><table><thead><tr><th>CREW</th><th>ROLE</th><th>USED</th><th>REMAINING</th><th>ASSIGNMENTS</th><th>ALERT</th></tr></thead><tbody>${data.crew.map(c=>`<tr><td>${esc(c.name)}</td><td>${esc(c.role)}</td><td>${c.used_h==null?'—':esc(c.used_h)+'h'}</td><td>${c.remaining_h==null?'—':esc(c.remaining_h)+'h'}</td><td>${(c.assignments||[]).map(a=>esc(a.vehicle_id)).join(', ')||'—'}</td><td>${esc(c.alert||'—')}${c.projected_violations.length?' · '+c.projected_violations.map(v=>esc(v.vehicle_id)).join(', '):''}</td></tr>`).join('')}</tbody></table></div>`}catch(e){el.textContent='Unable to load crew: '+e.message}}
$('#handover-generate').onclick=async()=>{const output=$('#handover-text');output.textContent='Generating…';try{const data=await api('/api/handover',{method:'POST'});output.textContent=data.text}catch(e){output.textContent='Unable to generate handover: '+e.message}};
$('#handover-copy').onclick=async()=>{try{if(!navigator.clipboard)throw Error('Clipboard unavailable');await navigator.clipboard.writeText($('#handover-text').textContent);toast('Handover copied')}catch(e){toast('Select and copy the handover text manually')}};
function connectStream(id){
 if(stream)stream.close();
 const controller=new AbortController();stream={close:()=>controller.abort()};
 async function listen(){
  while(!controller.signal.aborted){
   try{
    const response=await fetch(API_BASE+'/api/incidents/'+encodeURIComponent(id)+'/stream',{headers:token?{Authorization:'Bearer '+token}:{},signal:controller.signal});
    if(!response.ok||!response.body)throw Error('Stream unavailable');
    const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='';
    while(!controller.signal.aborted){
     const chunk=await reader.read();if(chunk.done)break;buffer+=decoder.decode(chunk.value,{stream:true}).replace(/\r\n/g,'\n');let end;
     while((end=buffer.indexOf('\n\n'))>=0){
      const block=buffer.slice(0,end);buffer=buffer.slice(end+2);let name='message',data=[];
      for(const line of block.split('\n')){if(line.startsWith('event:'))name=line.slice(6).trim();else if(line.startsWith('data:'))data.push(line.slice(5).trimStart())}
      if(!data.length)continue;
      const value=JSON.parse(data.join('\n'));
      if(name==='state_update'){state=value;render()}
      else if(name==='re_planning')toast('Re-planning with the earlier repair time');
      else if(name==='agent_log'&&state){if(!state.logs.some(l=>l.at===value.at&&l.message===value.message))state.logs.push(value);renderLogs()}
     }
    }
   }catch(e){if(controller.signal.aborted)return}
   await new Promise(resolve=>setTimeout(resolve,1000));
  }
 }
 listen();
}
async function loadWatches(){try{const watches=await apiPages('/api/watches');const el=$('#watch-banner');el.classList.toggle('hidden',!watches.length);el.textContent=watches.map(w=>'WATCH · '+w.message).join(' | ')}catch(e){}}
async function refreshSchedule(){try{const data=await scheduleData();schedule=data.vehicles;renderSchedule()}catch(e){toast('Unable to refresh schedule')}}
async function loadInitial(){try{const [data]=await Promise.all([scheduleData(),loadWatches(),loadRoi()]);schedule=data.vehicles;renderSchedule();state=await api('/api/incidents/latest');if(state){render();connectStream(state.id)}else{renderPassengers();renderOrders()}}catch(e){toast('Unable to connect to backend: '+e.message)}}
$('#report-event').onsubmit=async e=>{
 e.preventDefault()
 const form=e.currentTarget, button=form.querySelector('button')
 button.disabled=true
 try{
   const fields=Object.fromEntries(new FormData(form))
   const event={...fields,source:'controller',duration_h:Number(fields.duration_h),constraints:planningRules()}
   const res=await api('/api/incidents',{method:'POST',body:JSON.stringify({event})})
   state=await api('/api/incidents/'+res.incident_id)
   selected=state.agent_recommendation?.ranked_option||'B'
   render()
   connectStream(state.id)
 }catch(err){toast(err.message)}finally{button.disabled=false}
}
const stopCrowd=Crowd.mount($('#crowd'),reading=>{
 if(state?.id)api('/api/crowd',{method:'POST',body:JSON.stringify({...reading,incident_id:state.id})}).catch(()=>{})
},()=>api('/api/field/zones'))
function authenticate(result){
 signedIn=true
 production=result.production===true
 token=result.token||''
 if(production){
   $('#watch-simulate').hidden=true
   $('.event-grid').style.display='none'
   $('.console .panel-header').textContent='Operations console'
   $('#report-event').hidden=false
 }
}
function showLogin(){signedIn=false;Journey.stop();stopCrowd();token='';localStorage.removeItem('syncria-token');$('#app').classList.add('hidden');$('#login-screen').classList.remove('hidden')}
async function ensureLogin(){if(signedIn)return true;showLogin();return false}
$('#login-form').onsubmit=async e=>{e.preventDefault();$('#login-error').textContent='';try{const result=await api('/api/login',{method:'POST',body:JSON.stringify({email:$('#login-email').value,password:$('#login-password').value})});authenticate(result);$('#login-password').value='';$('#login-screen').classList.add('hidden');$('#app').classList.remove('hidden');await loadInitial()}catch(err){$('#login-error').textContent=err.message}};
$('#login').onclick=async()=>{try{await api('/api/logout',{method:'POST'})}catch(e){}if(stream)stream.close();state=null;showLogin()};
document.querySelectorAll('.event').forEach(b=>b.onclick=async()=>{try{const res=await api('/api/incidents',{method:'POST',body:JSON.stringify({event:{type:b.dataset.event,source:'chaos_console',constraints:planningRules()}})});state=await api('/api/incidents/'+res.incident_id);selected=state.agent_recommendation?.ranked_option||'B';$('#what-if-result').textContent='';render();connectStream(res.incident_id);toast('Disruption detected · '+res.incident_id)}catch(e){toast(e.message)}});
$('#approve').onclick=async()=>{if(!await ensureLogin())return;try{state=await api('/api/incidents/'+state.id+'/decision',{method:'POST',body:JSON.stringify({action:'approve',plan_version:state.plan_version,option_id:selected})});render();toast('Plan approved · traveler updates prepared')}catch(e){if(e.message==='Controller login required'){token='';localStorage.removeItem('syncria-token')}toast(e.message)}};
$('#reject').onclick=async()=>{if(!await ensureLogin())return;try{state=await api('/api/incidents/'+state.id+'/decision',{method:'POST',body:JSON.stringify({action:'reject',plan_version:state.plan_version,option_id:selected,feedback:$('#feedback').value})});render();toast('Plan returned for review')}catch(e){toast(e.message)}};
$('#watch-simulate').onclick=async()=>{try{await api('/api/watches',{method:'POST'});await loadWatches();toast('WATCH advisory recorded — no incident created')}catch(e){toast(e.message)}};
$('#repair').onclick=async()=>{try{if(!state){const data=await api('/api/replan',{method:'POST'});if(data.message){toast(data.message);return}state=data}else state=await api('/api/incidents/'+state.id+'/replan',{method:'POST'});render();toast('Earlier repair received · new plans ready for review')}catch(e){toast(e.message)}};
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>{activeTab=b.dataset.tab;document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('active',x===b));renderImpact()});document.querySelectorAll('.nav').forEach(b=>b.onclick=()=>{document.querySelectorAll('.nav').forEach(x=>x.classList.toggle('active',x===b));document.querySelectorAll('.view').forEach(x=>x.classList.toggle('hidden',x.id!==b.dataset.view));$('#crumb').textContent=b.textContent.trim().replace('01','').trim();if(b.dataset.view!=='dashboard')stopCrowd();if(b.dataset.view!=='passengers')Journey.stop();else renderPassengers();if(b.dataset.view==='orders')loadOrders();if(b.dataset.view==='audit')openAudit();if(b.dataset.view==='crew')loadCrew()});
localStorage.removeItem('syncria-token');
(async()=>{try{authenticate(await api('/api/session'));$('#login-screen').classList.add('hidden');$('#app').classList.remove('hidden');await loadInitial()}catch(e){showLogin()}})();

async function scheduleData(){
  const data=await api('/api/schedule?limit=500');
  while(data.vehicles.length<data.total){
    const page=await api('/api/schedule?limit=500&offset='+data.vehicles.length);
    if(!page.vehicles.length)break;
    data.vehicles.push(...page.vehicles);
  }
  return data;
}

async function apiPages(url,field){
  const rows=[];
  for(let offset=0;;offset+=100){
    const data=await api(url+'?offset='+offset+'&limit=100');
    const page=field?data[field]:data;
    rows.push(...page);
    if(page.length<100)return field?{...data,[field]:rows}:rows;
  }
}

const healthForm=$('#asset-alarm form')
healthForm.onchange=()=>{
 delete healthForm.dataset.event
 const alarm=healthForm.elements.alarm
 if(document.activeElement===alarm)healthForm.elements.asset_id.value=alarm.value.startsWith('engine')?'AK-204':'S-12'
}
healthForm.onsubmit=async e=>{
 e.preventDefault()
 const button=healthForm.querySelector('button'),output=$('#asset-alarm output')
 button.disabled=true
 try{
   healthForm.dataset.event ||= crypto.randomUUID()
   const body={...Object.fromEntries(new FormData(healthForm)),event_id:healthForm.dataset.event}
   const result=await api('/api/asset-health',{method:'POST',body:JSON.stringify(body)})
   state=await api('/api/incidents/'+result.incident_id)
   selected=state.agent_recommendation?.ranked_option||'B'
   render()
   connectStream(result.incident_id)
   output.textContent='Alarm received. Review '+result.incident_id
   delete healthForm.dataset.event
 }catch(err){output.textContent=err.message}
 finally{button.disabled=false}
}
