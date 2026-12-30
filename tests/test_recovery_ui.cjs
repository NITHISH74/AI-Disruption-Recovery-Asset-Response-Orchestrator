const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const source = fs.readFileSync('static/app.js','utf8')
const elements = {}
const $ = selector => elements[selector] ??= {classList:{toggle(){}},value:'',checked:false}
const option = {option_id:'B',rank:1,crew_safe:true,approvable:true,rules_compliant:true,
  cost_usd:100,actions:[],groups:[],blockers:[],cost_breakdown:{ground_transfer:20},confidence:88,
  confidence_basis:{base:98,penalties:{delay:10}},unknown_crew:[],crew_violations:[],delay_minutes:{},
  explanation:'OK',strategy:'Rail <test>',delta:{cost_usd:-10},missed_connections:0,passenger_hours:3,unassigned:0}
const state = {id:'test',status:'awaiting_approval',options:[{...option,option_id:'A',approvable:false,confidence:97},option],
  triage:{team:'Rail',diagnosis:'<test>',requires_order:true,estimate_min:210,verification_min:30,priority:'High'}, agent_recommendation:{ranked_option:'B',advisory_option:'B',rationale:'protect_passengers',trade_offs:['delay']}}
const ctx = {state,$,selected:'A',esc:s=>String(s).replaceAll('<','&lt;'),document:{querySelectorAll:()=>[]},
  api:async(url,req)=>{
    assert.equal(url,'/api/incidents/test/what-if')
    const body=JSON.parse(req.body)
    assert.equal(body.seats.rail,0)
    assert.equal(body.constraints.budget_usd,0)
    return {options:[option],recommended_option:'B',impact:{pax_count:2}}
  }}
vm.createContext(ctx)
vm.runInContext(source.slice(source.indexOf('function renderBrief('),source.indexOf('function renderPassengers(')),ctx)
vm.runInContext(source.slice(source.indexOf('function planningRules('),source.indexOf("$('#what-if-form').onsubmit=")),ctx)
ctx.renderPlans()
assert.equal($('#approve').disabled,true)
assert.match($('#agent-brief').innerHTML,/protect passengers/)
assert.match($('#agent-brief').innerHTML,/210 min/)
assert.doesNotMatch($('#agent-brief').innerHTML,/<test>/)
assert.match($('#plans').innerHTML,/ground transfer \$20/)
assert.doesNotMatch($('#plans').innerHTML,/<test>/)
state.reject_count=2
ctx.renderPlans()
assert.equal(ctx.selected,'B')
assert.equal($('#approve').disabled,false)
state.options=state.options.map(o=>({...o,crew_safe:false,approvable:false}))
ctx.renderPlans()
assert.equal(ctx.selected,'B')
assert.equal($('#approve').disabled,true)
assert.match($('#fresh-review').textContent,/Start fresh review/)
$('#what-if-target').value='rail'
$('#what-if-seats').value='0'
$('#plan-budget').value='0'
ctx.projectRecovery({preventDefault(){}}).then(()=>{
  assert.equal($('#what-if-result').textContent,undefined)
  assert.match($('#what-if-result').innerHTML,/-10 USD vs saved/)
  console.log('Plan details, approval eligibility and simulation passed')
})
