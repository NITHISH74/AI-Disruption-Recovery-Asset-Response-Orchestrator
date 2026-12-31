import logging, time, hmac, base64, re
import asyncio, copy, json, os, secrets, threading, uuid
from datetime import timedelta
from dotenv import load_dotenv
if os.getenv('APP_ENV') != 'test' and os.getenv('PYTHON_DOTENV_DISABLED') != '1':
    load_dotenv()
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, HTTPException, Header, BackgroundTasks, Response, Request, Query, Cookie
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError
from . import telephone, email_delivery
from urllib.parse import urlencode
from .release import validate_startup, postgres_ready
from .engine import compute_cascade, generate_options
from .store import make_store
from .llm import get_llm
from .weather import get_weather, poll_forecasts
from .intelligence import apply_learning
from .recovery import PlanConflict, Rules, compare, preference
from .passenger_assistant import answer as passenger_answer
from .graph import build_graph
from .access import SessionTokens, verified_user, is_controller, staff_permitted, passenger_link
from . import monitoring
from .notifications import greeting_templates
from .health_events import HealthEvent, disruption
from .telemetry import EquipmentTelemetry, ServiceTelemetry, service_disruption
from .operations import ExecutionAgent, NotificationAgent, triage
from .incident_memory import MemoryAgent
from .itineraries import project_segments
from .operator_rules import configure
from . import integrations, delivery, field
from .finance import savings_estimate, regulatory_exposure
from .agents import detector_agent, impact_agent, planner_agent, TOOL_REGISTRY
from .controller_tools import crew_monitor, handover_template
from langgraph.types import Command
from collections import Counter
from contextlib import asynccontextmanager, contextmanager

ROOT = Path(__file__).resolve().parent.parent
validate_startup(os.environ)
PRODUCTION=os.getenv('APP_ENV')=='production'
lock = threading.RLock()
@asynccontextmanager
async def lifespan(app):
    if PRODUCTION:
        from .operator_rules import load_policy
        load_policy()
        if not all(email_delivery.smtp_setting(k) for k in ('HOST','USER','PASSWORD')):
            raise RuntimeError('Production requires an authenticated SMTP relay')
        if not (os.getenv('SYNCRIA_TICKET_URL','').startswith('https://') and os.getenv('SYNCRIA_TICKET_TOKEN')):
            raise RuntimeError('Production requires a ticket gateway')
    stopped=threading.Event()
    if os.getenv('ENABLE_FORECAST','1')=='1':
        def loop():
            while not stopped.is_set():
                poll_watch_once()
                stopped.wait(900)
        threading.Thread(target=loop,daemon=True,name='forecast-watch').start()
    def maintenance():
        while not stopped.is_set():
            try: recover_pending()
            except Exception: logging.exception('Incident maintenance failed')
            stopped.wait(30)
    def alerts():
        while not stopped.is_set():
            try: delivery.drain(store,trusted_email)
            except Exception: logging.exception('Alert delivery failed')
            stopped.wait(5)
    if delivery.channels():
        threading.Thread(target=alerts,daemon=True,name='notification-delivery').start()
    worker=threading.Thread(target=maintenance,daemon=True)
    worker.start()
    yield
    stopped.set()
    worker.join(timeout=5)
app = FastAPI(title='Syncria AI',lifespan=lifespan,
              openapi_url=None if PRODUCTION else '/openapi.json')
if (ROOT/'.cache'/'perception').is_dir():
    app.mount('/perception',StaticFiles(directory=ROOT/'.cache'/'perception'),name='perception')
app.mount('/static', StaticFiles(directory=ROOT/'static'), name='static')
store = make_store()
if store.name == 'supabase':
    if os.getenv('ENABLE_LEGACY_FLOW')=='1' or os.getenv('REQUIRE_CONTROLLER_LOGIN','1')!='1':
        raise RuntimeError('Shared deployments require controller authentication and graph execution')
    if os.getenv('REFRESH_DEMO_SCHEDULE')=='1': store.refresh_schedule()
TIMEOUT=max(1,int(os.getenv('APPROVAL_TIMEOUT_SECONDS','1800')))
# The shared backend reads current records on demand. Avoid retaining every
# passenger in module globals for the lifetime of each worker.
vehicles, passengers, crew = store.network_data() if store.name=='sqlite' else ([],[],[])

@contextmanager
def incident_guard(incident):
    if store.name=='supabase':
        from psycopg.errors import LockNotAvailable
        try:
            with store.incident_guard(incident):
                yield
        except LockNotAvailable:
            raise HTTPException(409,'Incident busy. Refresh and try again.')
    else:
        with lock:
            yield

def now(): return datetime.now(timezone.utc).isoformat()
def save(state): store.save(state)
def load(id):
    state = store.get(id)
    if state is None: raise HTTPException(404, 'Incident not found')
    return state
def log(state, agent, step, message):
    entry = {'agent': agent, 'step': step, 'message': message, 'at': now()}
    store.log(state['id'], entry)
    state['logs'].append(entry)

def impact_step(state):
    event=state['event']
    log(state, 'impact', 'start', 'Mapping the disruption across the network')
    current_vehicles,current_bookings,current_crew=store.network_data()
    if policy:=event.get('policy'):
        limit=policy['crew_duty_limit_hours']
        current_crew=[dict(c,duty_limit_hours=min(c.get('duty_limit_hours',limit),limit),
                           remaining_hours=min(c.get('remaining_hours',0),limit)) for c in current_crew]
    impact=TOOL_REGISTRY['compute_cascade'](current_vehicles, TOOL_REGISTRY['get_bookings'](current_bookings), TOOL_REGISTRY['get_crew'](current_crew), event)
    if any(b.get('leg_ids') for b in current_bookings):
        projected=list(project_segments(current_bookings,impact['affected_vehicles']))
        impact=TOOL_REGISTRY['compute_cascade'](current_vehicles,projected,current_crew,event)
    ground={'affected_vehicles':impact['affected_vehicles'],'pax_at_risk':impact['pax_count'],
            'missed_connections':TOOL_REGISTRY['get_connections'](impact),
            'crew_risks':[r['vehicle'] for r in impact['crew_risks']],
            'priority_pax':[p['booking_id'] for p in impact['priority_pax']]}
    proposal=impact_agent().run({'ground_truth':ground,'detector_assessment':state.get('agent_detector')},state['id'])
    state['agent_impact']={'source':'validated_llm' if proposal else 'deterministic_fallback','interpretation':proposal.cascade_narrative if proposal else 'deterministic_cascade'}
    if proposal:
        log(state,'impact','agent_validated','LLM impact interpretation validated against deterministic tool results: '+proposal.cascade_narrative)
    else: log(state,'impact','agent_fallback','Impact agent unavailable or invalid; using deterministic cascade.')
    state['impact']={k:v for k,v in impact.items() if k!='_bookings'}
    state['affected_bookings']=impact['_bookings']
    state['original_vehicles']=current_vehicles
    log(state,'impact','complete',f"{len(impact['affected_vehicles'])} services · {impact['pax_count']} bookings · {impact['missed_connections']} connections · {len(impact['crew_risks'])} crew at risk")
    save(state)

def planning_step(state, feedback=''):
    log(state, 'planner', 'start', 'Evaluating recovery strategies and operational constraints')
    impact={**state['impact'],'_bookings':state.get('affected_bookings',[])}
    if not feedback and state.get('decision'): feedback=state['decision'].get('feedback','')
    state['options']=TOOL_REGISTRY['generate_options'](impact,state['event'],state.get('original_vehicles',vehicles),feedback)
    for option in state['options']:
        option['regulatory_exposure']=regulatory_exposure(state.get('affected_bookings',[]),state.get('original_vehicles',vehicles),state['event'],{**option,'_affected_vehicles':state['impact']['affected_vehicles']})
    log(state,'planner','compensation','Illustrative EU-style exposure (not legal advice): '+', '.join(f"{o['option_id']} €{o['regulatory_exposure']['total_eur']:,}" for o in state['options']))
    mix=state['options'][1]
    log(state,'planner','grouping',f"Compared {mix['search_count']} cancellation and route combinations. Plan B uses {len(mix['groups'])} replacement services.")
    state['crowd_density']=store.get_crowd_density(state['id'])
    state['triage']=triage(state['event'],state['impact'],state['crowd_density'])
    history,state['memory']=MemoryAgent().recall(store,state['event']['type'])
    log(state,'memory','recall',f"Memory source={state['memory']['source']} graphify={state['memory']['graphify']} outcomes={len(history)}.")
    try:
        messages=apply_learning(state['options'],history,minimum=1 if state['memory']['source']=='graphify' else 3)
        if not messages: log(state,'planner','learning','Learning: insufficient comparable outcomes; base confidence retained')
        for message in messages: log(state,'planner','learning','Learning: '+message)
    except Exception:
        log(state,'planner','learning','Historical learning unavailable; base confidence retained')
    compare(state['options'])
    evidence=[{'option_id':o['option_id'],'cost_usd':o['cost_usd'],'pax_affected':o['pax_affected'],
               'confidence':o['confidence'],'passenger_hours':o['passenger_hours'],'missed_connections':o['missed_connections'],
               'mode_changes':o['mode_changes'],'objective_score':o['objective_score'],'crew_safe':TOOL_REGISTRY['check_crew_legality'](o),
               'rules_compliant':TOOL_REGISTRY['check_seats'](o)} for o in TOOL_REGISTRY['cost_options'](state['options'])]
    proposal=planner_agent().run({'options':evidence,'impact':{'pax_count':state['impact']['pax_count'],
                                  'missed_connections':state['impact']['missed_connections']},'analyst_assessment':state.get('agent_impact')},state['id'])
    eligible=[o for o in state['options'] if o['approvable'] and o['crew_safe']]
    best=min(eligible,key=preference) if eligible else None
    advisory=proposal and any(o['option_id']==proposal.recommended_option for o in eligible)
    state['agent_recommendation']={
        'ranked_option':best['option_id'] if best else None,
        'option_id':proposal.recommended_option if advisory else (best['option_id'] if best else None),
        'source':'validated_llm' if advisory else 'deterministic_fallback',
        'reason':'validated_advisory' if advisory else ('best_'+state['event'].get('constraints',{}).get('objective','balanced')+'_score') if best else 'manual_review_required',
        'advisory_option':proposal.recommended_option if advisory else None,
        'rationale':proposal.reasoning if advisory else None,
        'trade_offs':proposal.trade_offs if proposal else [],
        'risks':proposal.risks if proposal else [],
        'confidence_adjustment_proposed':proposal.confidence_adjustment if proposal else 0}
    # The LLM adjustment is advisory only; deterministic confidence is unchanged.
    log(state,'planner','agent_validated' if proposal else 'agent_fallback',
        f"Planner recommendation {state['agent_recommendation']['option_id']} ({state['agent_recommendation']['source']}; reason: {state['agent_recommendation']['reason']}); controller approval required.")
    state['plan_version']=state.get('plan_version',0)+1
    state['approval_deadline']=(datetime.now(timezone.utc)+timedelta(seconds=TIMEOUT)).isoformat()
    state['status']='awaiting_approval'
    store.persist_analysis(state)
    label=best['option_id'] if best else 'none, manual review required'
    log(state,'planner','complete',f"3 options compared · recommended {label}")
    if state.get('previous_pax') is not None:
        log(state,'conductor','replan_complete',f"Repair 1h early · impact {state['previous_pax']} → {state['impact']['pax_count']} bookings · 3 options · recommended {label}")
        state['previous_pax']=None
    log(state,'conductor','pause','Paused at the human approval gate. No actions executed.')
    save(state)
    if state['event']['type']=='storm' and os.getenv('ENABLE_WEATHER','1')=='1':
        threading.Thread(target=weather_context,args=(state['id'],),daemon=True).start()

def plan(state, feedback=''):
    # Legacy adapter for the original prototype tests.
    impact_step(state); planning_step(state,feedback)

def detect_step(state):
    # Detector runs at incident ingestion so the alert appears immediately.
    event=state['event']; current_vehicles=store.vehicle_data() if store.name=='supabase' else store.network_data()[0]
    evidence={'event_type':event['type'],'severity':event['severity'],'asset':event['asset_id'],
              **TOOL_REGISTRY['get_asset_status'](event,current_vehicles),
              'services_in_window':TOOL_REGISTRY['get_schedule_window'](event,current_vehicles),
              'duration_h':event['duration_h']}
    proposal=detector_agent().run(evidence,state['id'])
    state['agent_detector']={'source':'validated_llm' if proposal else 'deterministic_fallback',
                             'assessment':proposal.reasoning if proposal else 'reported_disruption'}
    log(state,'detector','agent_validated' if proposal else 'agent_fallback',
        'Detector assessment: '+state['agent_detector']['assessment']+' ('+state['agent_detector']['source']+').')
    state['disruption']={'severity':event['severity'],'expected_end':event['expected_end'],'asset_id':event['asset_id']}

def execute_step(state):
    log(state,'executor','start','Applying the approved plan atomically')
    state['crowd_density']=store.get_crowd_density(state['id'])
    option,result=ExecutionAgent().run(state,store)
    record_execution(state,option,result)

def record_execution(state,option,result):
    state['executed']=result
    state['work_orders']=[result['work_order']] if result.get('work_order') else []
    state['status']='executing'
    if result.get('work_order'):
        order=result['work_order']
        log(state,'triage','dispatch',f"Order {order['id']} for {order.get('team','maintenance')}. Estimated window {order['eta']}.")
    state['savings']={**savings_estimate(state['impact']['pax_count'],state['event']['duration_h'],result.get('revised_cost_usd',option['cost_usd'])),'at':now(),'plan_version':state.get('plan_version',1),'option_id':option['option_id']}
    estimate=state['savings']
    if policy:=state['event'].get('policy'):
        estimate['baseline_usd']=round(policy['manual_baseline_per_passenger']*state['impact']['pax_count'])
        estimate['savings_usd']=estimate['baseline_usd']-estimate['plan_cost_usd']
    log(state,'executor','savings',f"Estimated savings: manual baseline ${estimate['baseline_usd']:,} vs plan ${estimate['plan_cost_usd']:,} → ${estimate['savings_usd']:,} (not actual)")
    n=sum(bool(c['to_vehicle']) for c in result['changes']); rail=sum(c['mode']=='train' for c in result['changes'])
    tiers={b['booking_id']:b.get('tier','regular') for b in state.get('affected_bookings',[])}
    seated=Counter(tiers.get(c['booking_id'],'regular') for c in result['changes'] if c.get('to_vehicle'))
    log(state,'executor','priority',f"Priority rebooking: {seated['medic']} medic + {seated['gold']} gold seated; allocations considered in score order")
    log(state,'executor','complete',f"Canceled {len(result['cancelled'])} services · rebooked {n} bookings · {rail} to rail · {len(result['changes'])-n} need seats; inventory rechecked at execution")
    save(state)

def notify_step(state):
    log(state,'communicator','start','Preparing personalized traveler updates')
    counts=NotificationAgent().run(state,store)
    state['notification_summary']=dict(counts)
    delivery.schedule(store,state)
    state.setdefault('memory',{})['write']=MemoryAgent().remember(state)
    log(state,'memory','remember',f"Outcome write graphify={state['memory']['write']}.")
    log(state,'communicator','complete',f"{sum(counts.values())} notifications ready ("+' · '.join(f"{k} {counts[k]}" for k in ('en','hi','ta','es'))+')')
    state['crowd_density']=store.get_crowd_density(state['id'])
    state['status']='done'; save(state)

def expired(state):
    deadline=state.get('approval_deadline')
    end=datetime.fromisoformat(deadline) if deadline else datetime.fromisoformat(state['created_at'])+timedelta(seconds=TIMEOUT)
    return datetime.now(timezone.utc)>=end

def retire_checkpoint(incident):
    # Audit history lives in the store. Only a pending workflow needs replay.
    try:
        graph.checkpointer.delete_thread(incident)
    except Exception:
        logging.warning('Could not retire checkpoint for %s',incident)

def recover_pending():
    for incident in store.pending_ids():
        try:
            with incident_guard(incident):
                state=load(incident)
                if state['status'] in ('active','replanning'):
                    started=datetime.fromisoformat(state.get('planning_started_at') or state['created_at'])
                    if (datetime.now(timezone.utc)-started).total_seconds()>300:
                        # The guard excludes a live planner. Never resume a decision
                        # from an interrupted analysis without a new human review.
                        state.update(status='expired',decision=None)
                        save(state)
                        retire_checkpoint(incident)
                        log(state,'conductor','expired','Analysis interrupted. Fresh review required.')
                elif (state['status']=='awaiting_approval' and state.get('ticketing_version') is not None
                      and state['ticketing_version']==state.get('plan_version')):
                    state['status']='manual_review'
                    log(state,'executor','conflict','Interrupted ticketing. Reconcile external reservations before retrying.')
                    save(state)
                    retire_checkpoint(incident)
                elif state['status']=='awaiting_approval' and expired(state):
                    if store.expire(state):
                        retire_checkpoint(incident)
                        log(state,'conductor','expired','Approval timed out. Fresh review required.')
                elif state['status']=='executing':
                    version=state.get('plan_version',1)
                    result=store.execution_result(incident,version)
                    if result is None: continue
                    if (state.get('savings') or {}).get('plan_version')!=version:
                        option=next(o for o in state['options'] if o['option_id']==state['decision']['option_id'])
                        record_execution(state,option,result)
                    state['executed']=result
                    notify_step(state)
                    monitoring.count('recovery.completed')
                    retire_checkpoint(incident)
        except Exception:
            monitoring.count('recovery.failed')
            logging.exception('Recovery failed for %s',incident)

def enrich_notifications(id,languages,priority_languages=()):
    try:
        templates=greeting_templates(languages,incident_id=id,priority_languages=priority_languages)
        with incident_guard(id):
            state=load(id)
            if state['status']!='done': return
            store.add_greetings(id,templates)
            state['notifications']=store.get_notifications(id)
            log(state,'communicator','text','Batched language greetings prepared')
            save(state)
    except Exception:
        return  # Original complete template notifications remain intact.

graph=build_graph(detect_step,impact_step,planning_step,execute_step,notify_step)

def graph_config(id): return {'configurable':{'thread_id':id}}

def start_graph(state):
    state['incident_id']=state['id']
    graph.invoke(state,config=graph_config(state['id']))


def weather_context(id):
    weather=get_weather()
    if not weather: return
    try:
        with incident_guard(id):
            current=load(id)
            current['event']['corroborated_by_weather']=weather['storm']
            label='thunderstorm observed' if weather['storm'] else 'no thunderstorm observed'
            log(current,'detector','weather',f"Live weather: {label} · wind {weather['wind_kmh']} km/h. Simulation is unchanged.")
            save(current)
    except Exception:
        return

def enrich_text(id):
    # Runs after deterministic plans are visible. Failure can only affect prose.
    try:
        snapshot=load(id); i=snapshot['impact']
        impact_slice={k:i[k] for k in ('pax_count','pax_breakdown','missed_connections','crew_risks','affected_vehicles')}
        summary=get_llm('You are the Syncria impact analyst. Explain the operational impact in no more than 60 words, no preamble.', json.dumps(impact_slice), i['summary_md'], incident_id=id, agent='impact')
        opts=snapshot['options']; option_slice=[{k:o[k] for k in ('option_id','strategy','cost_usd','pax_affected','crew_safe','rules_compliant','confidence')} for o in opts]
        fallback='\n'.join(o['option_id']+': '+o['explanation'] for o in opts)
        explanations=get_llm('You are the Syncria recovery planner. Write exactly three lines, A:, B:, C:, one line each, total at most 60 words; name the cost and operational trade-offs. Do not change the numbers.', json.dumps(option_slice), fallback, incident_id=id, agent='planner')
        lines=explanations.splitlines()
        with incident_guard(id):
            current=load(id)
            if current['status'] != 'awaiting_approval' or current['options'] != opts: return
            current['impact']['summary_md']=summary
            if len(lines)==3 and all(line.strip().startswith(label+':') for line,label in zip(lines,'ABC')):
                for o,line in zip(current['options'],lines): o['explanation']=o['explanation_md']=line.split(':',1)[1].strip()
            store.update_text(current)
            log(current,'planner','text','Optional text explanations updated')
            save(current)
    except Exception:
        # Templates already persisted; never interrupt the controller flow.
        return

def run_pipeline(state):
    try:
        with incident_guard(state['id']):
            start_graph(state)
    except Exception:
        # Keep failure visible to the controller without leaking credentials.
        state['status']='failed'
        try:
            log(state,'conductor','error','Analysis failed. Check backend logs and database connectivity.')
            save(state)
        except Exception:
            pass
        import logging
        logging.getLogger(__name__).exception('Incident pipeline failed')

class IncidentRequest(BaseModel): event: dict
class Decision(BaseModel):
    action: str
    option_id: str = ''
    feedback: str = ''
    edits: dict = {}
    plan_version: int | None = None
class Login(BaseModel):
    email: str = ''
    password: str
class Rebooking(BaseModel):
    incident_id: str
    passenger_id: str
    vehicle_id: str
    booking_id: str = ''

tokens=SessionTokens()
@app.post('/api/login')
def login(data: Login, response: Response):
    if store.name == 'sqlite':
        legacy=os.getenv('ENABLE_LEGACY_FLOW')=='1' and not data.email
        expected=os.getenv('CONTROLLER_PASSWORD')
        if not expected or not os.getenv('CONTROLLER_EMAIL'):
            raise HTTPException(503,'Configure controller credentials')
        if (not legacy and data.email.lower()!=os.environ['CONTROLLER_EMAIL'].lower()) or not secrets.compare_digest(data.password.encode(),expected.encode()): raise HTTPException(401,'Invalid credentials')
        token=secrets.token_urlsafe(32); tokens.add(token); response.set_cookie('syncria_session',token,httponly=True,samesite='strict',secure=os.getenv('SECURE_COOKIES')=='1'); return {'token':token,'email':os.environ['CONTROLLER_EMAIL']}
    if not data.email.strip():
        raise HTTPException(401,'Invalid credentials')
    try:
        from supabase import create_client
        client=create_client(os.environ['SUPABASE_URL'],os.environ['SUPABASE_ANON_KEY'])
        result=client.auth.sign_in_with_password({'email':data.email,'password':data.password})
        if not result.user or not staff_permitted(result.user,'GET','/api/session'):
            raise ValueError('Staff access required')
        response.set_cookie('syncria_session',result.session.access_token,httponly=True,samesite='strict',secure=os.getenv('SECURE_COOKIES')=='1')
        if PRODUCTION:
            return {'email':result.user.email,'production':True}
        return {'token':result.session.access_token,'email':result.user.email}
    except Exception: raise HTTPException(401,'Invalid credentials or authentication unavailable')

def authorize(authorization, missing_status=401, method='', path=''):
    if not authorization or not authorization.startswith('Bearer ') or not authorization[7:].strip(): raise HTTPException(missing_status,'Controller login required')
    token=authorization[7:]
    if store.name=='sqlite' or os.getenv('ENABLE_LEGACY_FLOW')=='1':
        if token not in tokens: raise HTTPException(401,'Controller login required')
        return os.environ['CONTROLLER_EMAIL']
    user=verified_user(store,token)
    if not staff_permitted(user,method,path): raise HTTPException(403,'Insufficient permissions')
    return user.email

@app.get('/api/session')
def session(authorization: str = Header(default=''),syncria_session: str = Cookie(default='')):
    return {'email':authorize(authorization or 'Bearer '+syncria_session,method='GET',path='/api/session'),'production':PRODUCTION}
@app.post('/api/logout')
def logout(request: Request,response: Response, authorization: str = Header(default='')):
    authorization=authorization or 'Bearer '+request.cookies.get('syncria_session','')
    response.delete_cookie('syncria_session')
    if authorization.startswith('Bearer ') and authorization[7:]:
        if store.name=='sqlite': tokens.discard(authorization[7:])
        else:
            try: store.client.auth.admin.sign_out(authorization[7:],scope='local')
            except Exception:
                failed=JSONResponse({'detail':'Session revocation failed'},status_code=503)
                failed.delete_cookie('syncria_session')
                return failed
    return {'status':'signed_out'}

@app.middleware('http')
async def protect_dashboard(request: Request, call_next):
    path=request.url.path.rstrip('/')
    start=time.monotonic()
    request_id=uuid.uuid4().hex
    protected=(path.startswith('/api/field/') or path in ('/api/metrics','/api/schedule','/api/replan','/api/watches','/api/roi','/api/crew','/api/handover') or path.startswith('/api/work_orders') or path.startswith('/api/incidents'))
    if path.count('/')==4 and path.endswith(('/passengers','/voice','/alternatives')):
        protected=False  # Endpoints enforce booking scope or a controller session.
    # A same-origin browser uses the HttpOnly cookie. Keep explicit bearer
    # tokens authoritative, including the narrower passenger capabilities.
    status=500
    try:
        if (PRODUCTION or request.headers.get('x-syncria-browser')=='1') and 'authorization' not in request.headers and request.cookies.get('syncria_session'):
            if request.method not in ('GET','HEAD','OPTIONS') and request.headers.get('sec-fetch-site') in ('cross-site','same-site'):
                raise HTTPException(403,'Use the application origin')
            try:
                bearer=('Bearer '+request.cookies['syncria_session']).encode('ascii')
            except UnicodeError:
                raise HTTPException(401,'Invalid session') from None
            request.scope['headers']=[*request.scope['headers'],(b'authorization',bearer)]
        if protected and os.getenv('REQUIRE_CONTROLLER_LOGIN','1')=='1':
            token=request.headers.get('authorization') or ('Bearer '+request.cookies.get('syncria_session',''))
            await asyncio.to_thread(authorize,token,method=request.method,path=path)
        response=await call_next(request)
        status=response.status_code
    except HTTPException as exc:
        status=exc.status_code
        response=JSONResponse({'detail':exc.detail},status_code=status,headers=exc.headers)
    finally:
        route=getattr(request.scope.get('route'),'path','unknown')
        duration=time.monotonic()-start
        monitoring.request(route,request.method,status,duration)
        logging.getLogger('uvicorn.error').info(json.dumps({'request_id':request_id,'route':route,
            'status':status,'duration_ms':round(duration*1000,1)}))
    response.headers['X-Request-ID']=request_id
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Permissions-Policy']='camera=(self), microphone=(self), geolocation=()'
    response.headers['X-Frame-Options']='DENY'
    if path.startswith('/api/') or path=='/health':
        response.headers['Cache-Control']='no-store'
    if PRODUCTION:
        response.headers['Content-Security-Policy']=(
            "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
    return response

# Outermost middleware must handle unauthenticated browser preflights.
app.add_middleware(CORSMiddleware,
    allow_origins=[origin.strip().rstrip('/') for origin in os.getenv('ALLOWED_ORIGINS','').split(',') if origin.strip()],
    allow_credentials=False, allow_methods=['GET','POST','PATCH','OPTIONS'],
    allow_headers=['Authorization','Content-Type'])

@app.get('/')
def index(): return FileResponse(ROOT/'static/index.html')
@app.get('/api/health')
def health(): return {'status':'ok', 'storage':store.name, 'engine':'python'}

@app.get('/api/metrics')
def metrics():
    return monitoring.snapshot()

@app.get('/health')
def detailed_health(response: Response):
    try:
        if store.name=='sqlite':
            with store.connect() as db: db.execute('SELECT 1').fetchone()
        else:
            store.client.table('vehicles').select('id').limit(1).execute()
            with store.pool.connection() as db:
                if not postgres_ready(db):
                    raise RuntimeError('Required database objects missing')
            with graph.checkpointer.conn.connection() as db:
                db.execute('SELECT 1').fetchone()
        db_status='reachable'
    except Exception:
        db_status='unreachable'; response.status_code=503
    if PRODUCTION:
        return {'status':'ok' if db_status=='reachable' else 'degraded'}
    # Configuration only; health checks never make provider calls or incur cost.
    providers={name:bool(os.getenv(key)) for name,key in [('gemini','GEMINI_API_KEY'),('openrouter','OPENROUTER_API_KEY'),('groq','GROQ_API_KEY'),('openai','OPENAI_API_KEY'),('anthropic','ANTHROPIC_API_KEY')]}
    return {'status':'ok' if db_status=='reachable' else 'degraded','db':{'backend':store.name,'status':db_status},'llm':{'status':'configured' if any(providers.values()) else 'template_only','configured_providers':providers,'live_verified':False}}

def record_watch(watch):
    existing={w['id']:w for w in store.list_watches()}
    if existing.get(watch['id'])==watch: return
    store.save_watch(watch)
    store.log(None,{'agent':'detector','step':'watch','message':watch['message'],'at':now()})

def poll_watch_once():
    try:
        for watch in poll_forecasts(): record_watch(watch)
    except Exception: pass  # Advisory failure cannot block the operational flow.

@app.get('/api/watches')
def list_watches(offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=500)):
    try:
        current=datetime.now(timezone.utc)
        return [w for w in store.list_watches() if datetime.fromisoformat(w['expected_at'].replace('Z','+00:00'))>=current][offset:offset+limit]
    except Exception: return []

@app.post('/api/watches')
def simulate_watch():
    if PRODUCTION:
        raise HTTPException(403,'Simulated watches disabled')
    at=datetime.now(timezone.utc)+timedelta(hours=8)
    watch={'id':'simulation-BLR','hub':'BLR','reason':'thunderstorm','wind_kmh':45,'expected_at':at.isoformat(),'hours':8,'source':'simulation','message':'Early Warning: simulated thunderstorm at BLR in ~8h (winds 45 km/h) — pre-position crews recommended'}
    record_watch(watch); return watch

@app.get('/api/roi')
def roi():
    month=datetime.now(timezone.utc).strftime('%Y-%m')
    # One latest executed estimate per incident; re-plans are not added together.
    estimates=[s['savings'] for s in store.all_states() if s.get('savings') and s['savings'].get('at','').startswith(month)]
    return {'month':month,'total_savings_usd':sum(e['savings_usd'] for e in estimates),'incident_count':len(estimates),'basis':'estimated, latest executed plan per incident; not actual realized savings'}

def log_controller_tool(agent,step,message):
    store.log(None,{'agent':agent,'step':step,'message':message,'at':now()})

def configured_demo_start():
    date=os.getenv('DEMO_SCHEDULE_DATE')
    if not PRODUCTION and store.name=='supabase' and date:
        return datetime.strptime(date,'%Y-%m-%d').replace(hour=6,tzinfo=timezone.utc)
    return None

@app.get('/api/crew')
def crew_legality(offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=500)):
    replay_start=configured_demo_start()
    roster=crew_monitor(store.crew_roster(),now=replay_start)
    log_controller_tool('crew','legality',f"Crew duty snapshot: {len(roster)} members, {sum(bool(c.get('alert')) for c in roster)} alerts")
    basis='Simplified duty-end projection'
    if replay_start:
        basis+=f' at demo replay start ({replay_start.isoformat()})'
    return {'crew':roster[offset:offset+limit],'basis':basis}

@app.post('/api/handover')
def handover():
    states=store.all_states(); crew=crew_monitor(store.crew_roster(),now=configured_demo_start())
    orders=[w for w in store.list_orders() if str(w.get('status','')).lower() not in ('done','completed','closed')]
    decisions=[]
    for incident in states[:10]:
        for decision in store.audit_data(incident['id'])['decisions']:
            decisions.append({**decision,'incident_id':incident['id']})
    decisions.sort(key=lambda d:d.get('at') or '',reverse=True)
    template=handover_template(states,orders,crew,decisions[:10])
    # Input contains incident IDs and counts only; no passenger records or secrets.
    # Free-form generation cannot be deterministically fact-validated; use the template.
    text=template
    log_controller_tool('conductor','handover',f"Shift handover generated: {len(states)} incidents reviewed, {len(orders)} open work orders")
    return {'text':text,'basis':'Demo snapshot; verify before operational use'}

@app.get('/api/schedule')
def schedule(offset: int = Query(0,ge=0),limit: int = Query(100,ge=1,le=500)):
    if store.name=='supabase': return store.schedule_page(offset,limit)
    current_vehicles,current_bookings,current_crew=store.network_data()
    return {'vehicles':current_vehicles[offset:offset+limit],'total':len(current_vehicles),
            'passengers':len(current_bookings),'crew':current_crew}
@app.get('/api/incidents/latest')
def latest():
    return latest_incident(['active','awaiting_approval','executing','replanning','expired'])

def latest_incident(statuses):
    if store.name=='supabase':
        incident=store.latest_active(statuses)
        return load(incident) if incident else None
    active=[s for s in store.all_states() if s.get('status') in statuses]
    if not active: return None
    newest=max(active,key=lambda s:s.get('created_at',''))
    return load(newest['id'])
@app.get('/api/incidents')
def list_incidents(offset: int = Query(0,ge=0),limit: int = Query(100,ge=1,le=200)):
    states=store.incident_page(offset,limit)
    return [{'id':s['id'],'status':s['status'],'created_at':s['created_at'],'event_type':s.get('event',{}).get('type','unknown')} for s in states]

@app.get('/api/incidents/{id}')
def get_incident(id: str): return load(id)
@app.post('/api/incidents', status_code=202)
def create(data: IncidentRequest, background_tasks: BackgroundTasks):
    event=data.event.copy()
    if PRODUCTION:
        if event.get('source') not in ('controller','operations') or not event.get('asset_id'):
            raise HTTPException(422,'Provide an operational source and an asset ID')
        if set(event)-{'source','type','duration_h','asset_id','constraints','physical_asset_id'}:
            raise HTTPException(422,'Unsupported operational event fields')
    if {'health','telemetry','service_status'}.intersection(event) or event.get('source') in ('asset_health','service_telemetry'):
        raise HTTPException(400,'Submit alarms through the asset-health endpoint')
    return launch_incident(event,background_tasks,'INC-'+uuid.uuid4().hex[:16].upper())


@app.post('/api/asset-health',status_code=202)
def asset_health(report: HealthEvent, request: Request, background_tasks: BackgroundTasks):
    authorize(request.headers.get('authorization') or 'Bearer '+request.cookies.get('syncria_session',''),
              method='POST',path='/api/asset-health')
    key='INC-'+uuid.uuid5(uuid.NAMESPACE_URL,'syncria:alarm:'+report.event_id).hex[:16].upper()
    with incident_guard(key):
        existing=store.get(key)
        if existing:
            if existing['event'].get('health')!=report.model_dump():
                raise HTTPException(409,'Alarm ID already used for different readings')
            return {'incident_id':key,'duplicate':True}
        if store.name=='supabase' and not store.client.table('assets').select('id').eq('id',report.asset_id).limit(1).execute().data:
            raise HTTPException(422,'Register the maintenance asset before reporting an alarm')
        try:
            network=store.vehicle_data() if store.name=='supabase' else store.network_data()[0]
            if PRODUCTION:
                cutoff=datetime.now(timezone.utc)
                network=[v for v in network if datetime.fromisoformat(v['departure'].replace('Z','+00:00'))>cutoff]
            event=disruption(report,network)
        except ValueError as exc:
            raise HTTPException(422,str(exc))
        return launch_incident(event,background_tasks,key)


def ingest_feed(feed, report, request, background_tasks):
    secret=os.getenv(f'SYNCRIA_{feed.upper()}_FEED_TOKEN','')
    if len(secret)<32:
        raise HTTPException(404,'Feed disabled')
    authorization=request.headers.get('authorization','')
    if not secrets.compare_digest(authorization.encode(),('Bearer '+secret).encode()):
        raise HTTPException(401,'Invalid feed credential')
    key='INC-'+uuid.uuid5(uuid.NAMESPACE_URL,'syncria:telemetry:'+feed+':'+report.event_id).hex[:16].upper()
    try:
        report=integrations.mapped(feed,report)
    except ValueError as exc:
        raise HTTPException(422,str(exc))
    payload={'feed':feed,**report.model_dump(mode='json')}
    payload['observed_at']=report.observed_at.astimezone(timezone.utc).isoformat(timespec='microseconds')
    with incident_guard(key):
        existing=store.get(key)
        if existing:
            if existing['event'].get('telemetry')!=payload:
                raise HTTPException(409,'Event ID already used for a different report')
            return {'incident_id':key,'duplicate':True}
        age=(datetime.now(timezone.utc)-report.observed_at).total_seconds()
        if not -60<=age<=900:
            raise HTTPException(422,'Observation timestamp outside accepted window')
        vehicles=store.vehicle_data() if store.name=='supabase' else store.network_data()[0]
        if PRODUCTION:
            current=datetime.now(timezone.utc)
            vehicles=[v for v in vehicles if datetime.fromisoformat(v['departure'].replace('Z','+00:00'))>current]
        try:
            if feed=='equipment':
                if store.name=='supabase' and not store.client.table('assets').select('id').eq('id',report.asset_id).limit(1).execute().data:
                    raise ValueError('Register the maintenance asset before reporting an alarm')
                alarm=HealthEvent.model_validate(report.model_dump(exclude={'observed_at'}))
                event=disruption(alarm,vehicles)
            else:
                event=service_disruption(report,feed,vehicles)
                if report.inventory:
                    event['window_start']=report.inventory.departure.isoformat()
            if not integrations.advance(store,feed,report,payload['observed_at']):
                return {'ignored':'stale observation'}
        except ValueError as exc:
            raise HTTPException(422,str(exc))
        return launch_incident({**event,'telemetry':payload},background_tasks,key)


@app.post('/api/telemetry/flight',status_code=202)
def flight_feed(report: ServiceTelemetry, request: Request, background_tasks: BackgroundTasks):
    return ingest_feed('flight',report,request,background_tasks)


@app.post('/api/telemetry/train',status_code=202)
def train_feed(report: ServiceTelemetry, request: Request, background_tasks: BackgroundTasks):
    return ingest_feed('train',report,request,background_tasks)


@app.post('/api/telemetry/equipment',status_code=202)
def equipment_feed(report: EquipmentTelemetry, request: Request, background_tasks: BackgroundTasks):
    return ingest_feed('equipment',report,request,background_tasks)


INCIDENT_ASSET_ID = re.compile(r'[A-Za-z0-9_.-]{1,80}')


def launch_incident(event,background_tasks,key):
    kind = event.get('type')
    if 'asset_id' in event and (not isinstance(event['asset_id'],str) or not INCIDENT_ASSET_ID.fullmatch(event['asset_id'])):
        raise HTTPException(422,'Invalid asset ID')
    if kind not in ('storm','signal','engine','crew_noshow'): raise HTTPException(400, 'Unknown event type')
    physical=event.get('physical_asset_id')
    if physical is not None:
        if kind!='crew_noshow' or not isinstance(physical,str) or not INCIDENT_ASSET_ID.fullmatch(physical):
            raise HTTPException(422,'Invalid physical asset for staffing incident')
        if store.name=='supabase':
            known=store.client.table('assets').select('id').eq('id',physical).limit(1).execute().data
        else:
            known=any(v.get('asset_id')==physical for v in store.network_data()[0])
        if not known:
            raise HTTPException(422,'Unknown maintenance asset')
    defaults = {'storm':('RW-17R',2), 'signal':('S-12',3), 'engine':('AK-204',4), 'crew_noshow':('AK-207',1.5)}
    try:
        event['constraints']=Rules.model_validate(event.get('constraints',{})).model_dump()
    except ValidationError as exc:
        raise HTTPException(422,'Invalid recovery constraint: '+str(exc.errors()[0]['loc'][0] if exc.errors()[0]['loc'] else 'constraints'))
    event.setdefault('asset_id', defaults[kind][0]); event.setdefault('duration_h', defaults[kind][1]); event.setdefault('source','chaos_console')
    try:
        configure(event)
    except (ValueError,OSError):
        raise HTTPException(503,'Valid operator rules required')
    if type(event['duration_h']) not in (int,float) or not 0 < event['duration_h'] <= 24*365: raise HTTPException(400, 'Invalid duration')
    event['severity'] = 'medium' if kind == 'crew_noshow' else 'high'
    # Chaos events replay the seeded 06:00 UTC morning cohort, independent of wall clock.
    simulation_start = configured_demo_start() or datetime.now(timezone.utc).replace(hour=6, minute=0, second=0, microsecond=0)
    if PRODUCTION:
        simulation_start=datetime.now(timezone.utc)
        if kind in ('engine','crew_noshow'):
            matches=store.client.table('vehicles').select('id').eq('id',event['asset_id']).eq(
                'status','scheduled').gte('dep_at',simulation_start.isoformat()).limit(1).execute().data
            if not matches:
                raise HTTPException(422,'No upcoming scheduled service for this incident')
    if event.get('health'):
        event['severity']='high' if event['health']['severity']=='critical' else 'medium'
        if not PRODUCTION:
            simulation_start=datetime.fromisoformat(event['window_start'])
    if event.get('service_status'):
        simulation_start=datetime.fromisoformat(event['window_start'])
    event['window_start'] = simulation_start.isoformat()
    event['expected_end'] = (simulation_start+timedelta(hours=event['duration_h'])).isoformat()
    if PRODUCTION and kind in ('storm','signal'):
        matches=store.client.table('vehicles').select('id').eq('asset_id',event['asset_id']).eq(
            'mode','flight' if kind=='storm' else 'train').eq('status','scheduled').gte(
            'dep_at',event['window_start']).lte('dep_at',event['expected_end']).limit(1).execute().data
        if not matches:
            raise HTTPException(422,'No scheduled service in the reported window')
    state = {'id':key, 'event':event, 'created_at':now(), 'status':'active', 'logs':[], 'notifications':[], 'work_orders':[], 'executed':[]}
    store.create(state)
    log(state, 'detector', 'start', 'Incoming disruption signal received')
    log(state, 'detector', 'complete', f"{event.get('service_status',kind.replace('_',' ')).title()} detected on {event['asset_id']} · {event['severity'].upper()} · estimated recovery {event['expected_end']}")
    save(state)
    if store.name == 'supabase': background_tasks.add_task(run_pipeline, state)
    elif os.getenv('ENABLE_LEGACY_FLOW') == '1': plan(state)
    else: start_graph(state)
    return {'incident_id':state['id']}
def enforce_rejection_limit(state, decision):
    if state.get('reject_count', 0) < 2:
        return
    if decision.action == 'reject':
        raise HTTPException(409, 'Two rejections reached. Approve the highest-confidence option; nothing executes automatically.')
    eligible = [option for option in state['options'] if option.get('approvable', True) and option['crew_safe']]
    if not eligible:
        raise HTTPException(409, 'No safe option. Request fresh review.')
    best = max(eligible, key=lambda option: option['confidence'])['option_id']
    if decision.option_id != best:
        raise HTTPException(409, f'After two rejections, approve recommended option {best}.')

def graph_decision(id, data, authorization):
    controller=authorize(authorization, missing_status=403)
    with incident_guard(id):
        state=load(id)
        if state['status']=='awaiting_approval' and expired(state):
            if store.expire(state): retire_checkpoint(id)
            raise HTTPException(409,'Approval expired. Request fresh review.')
        if state['status'] in ('active', 'replanning'):
            raise HTTPException(409, 'Planning is in progress. Refresh the incident and submit a decision once it is awaiting approval.',
                                headers={'Retry-After': '1'})
        if state['status']!='awaiting_approval': raise HTTPException(409,'Incident is not awaiting approval')
        if (store.name=='supabase' or data.plan_version is not None) and data.plan_version!=state.get('plan_version',1):
            raise HTTPException(409,'Refresh the incident and review the current plan version')
        if data.action not in ('approve','reject'): raise HTTPException(400,'Invalid decision')
        if data.edits: raise HTTPException(400,'Edits not supported; reject with feedback')
        if data.action=='approve' and not any(o['option_id']==data.option_id for o in state['options']): raise HTTPException(400,'Select a valid option')
        if data.action=='approve':
            chosen=next(o for o in state['options'] if o['option_id']==data.option_id)
            if not chosen.get('approvable',True):
                raise HTTPException(409,'Plan blocked. '+' '.join(chosen['blockers']))
        enforce_rejection_limit(state, data)
        config=graph_config(id)
        snapshot=graph.get_state(config)
        if not snapshot.values:
            # Reconstruct the pending interrupt from persisted state.
            restored={**state,'restore':True}
            graph.invoke(restored,config=config)
        decision=data.model_dump(); decision['decided_by']=controller; decision['plan_version']=state.get('plan_version',1)
        store.decision(id,decision,now())
        state['decision']=decision
        if data.action=='reject': state['reject_count']=state.get('reject_count',0)+1
        log(state,'conductor','decision',f"Controller {data.action}d option {data.option_id or 'set'}")
        save(state)
        # Refresh graph's shared state with the audited decision/count before resume.
        graph.update_state(config,{'reject_count':state.get('reject_count',0)})
        try:
            result=graph.invoke(Command(resume=decision),config=config)
            if result.get('status')=='done': retire_checkpoint(id)
        except PlanConflict as exc:
            state['status']='manual_review' if isinstance(exc,integrations.TicketConflict) else 'expired'
            log(state,'executor','conflict',str(exc))
            save(state)
            retire_checkpoint(id)
            raise HTTPException(409,str(exc))
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Decision pipeline failed')
            raise HTTPException(500,'Execution failed; see server logs. No automatic retry was attempted.')
        return load(id)

@app.post('/api/incidents/{id}/review')
def fresh_review(id: str):
    with incident_guard(id):
        state=load(id)
        blocked=state['status']=='awaiting_approval' and state.get('reject_count',0)>=2 and not any(
            option.get('approvable',True) and option['crew_safe'] for option in state['options'])
        if state['status']!='expired' and not blocked:
            raise HTTPException(409,'Only expired or locked plans without a crew-safe option need fresh review')
        configure(state['event'])
        event=state['event']
        event['expected_end']=(datetime.fromisoformat(event['window_start'])+timedelta(hours=event['duration_h'])).isoformat()
        state.update(decision=None,reject_count=0,restore=False)
        if blocked and os.getenv('ENABLE_LEGACY_FLOW') == '1':
            plan(state)
        else:
            start_graph(state)
        return load(id)

@app.post('/api/incidents/{id}/decision')
def decide(id: str, data: Decision, authorization: str = Header(default='')):
    if os.getenv('ENABLE_LEGACY_FLOW') != '1': return graph_decision(id,data,authorization)
    authorize(authorization)
    with lock:
        state = load(id)
        if state['status']=='awaiting_approval' and expired(state):
            if store.expire(state): retire_checkpoint(id)
            raise HTTPException(409,'Approval expired. Request fresh review.')
        if state['status'] != 'awaiting_approval': raise HTTPException(409, 'Incident is not awaiting approval')
        if data.action not in ('approve','reject'): raise HTTPException(400, 'Invalid decision')
        option = next((o for o in state['options'] if o['option_id']==data.option_id), None)
        if data.action == 'approve' and option and not option.get('approvable',True):
            raise HTTPException(409,'Plan blocked. '+' '.join(option['blockers']))
        if data.action == 'approve' and not option: raise HTTPException(400, 'Select a valid option')
        if data.edits: raise HTTPException(400, 'Edits are not supported; reject with feedback to replan')
        enforce_rejection_limit(state, data)
        store.decision(id, data.model_dump(), now())
        if data.action == 'reject':
            state['reject_count'] = state.get('reject_count', 0) + 1
            log(state,'conductor','decision','Controller rejected the plan; returning to planning')
            plan(state, data.feedback); return state
        state['status']='executing'; state['decision']=data.model_dump()
        log(state,'conductor','decision',f'Controller approved option {option["option_id"]}')
        log(state,'executor','start','Applying approved recovery actions')
        state['executed'] = option['actions'][:]
        # Rebooking is offered, not automatically claimed, because seat allocation must be explicit.
        log(state,'executor','complete',f'{len(state["executed"])} service actions recorded')
        log(state,'communicator','start','Preparing personalized traveler updates')
        affected = [p for p in passengers if p['id'] in state['impact']['passenger_ids']]
        state['notifications'] = []
        for p in affected:
            v = next(v for v in vehicles if v['id']==p['vehicle_id'])
            alternatives = [x for x in vehicles if x['origin']==v['origin'] and x['destination']==v['destination'] and x['id'] not in state['impact']['affected_vehicles'] and x['available_seats']>0][:3]
            cause = state['event']['type'].replace('_',' ')
            messages = {'en': f"Hi {p['name']}, your service {v['id']} is affected by {cause}. The controller approved {option['strategy']}; no replacement has been assigned yet. Choose an available alternative below. Estimated recovery: {state['event']['duration_h']} hours.", 'hi': f"नमस्ते {p['name']}, आपकी सेवा {v['id']} {cause} के कारण प्रभावित है। {option['strategy']} स्वीकृत है; अभी कोई नई सेवा आवंटित नहीं है। नीचे विकल्प चुनें। अनुमानित सुधार: {state['event']['duration_h']} घंटे।", 'ta': f"வணக்கம் {p['name']}, உங்கள் சேவை {v['id']} {cause} காரணமாக பாதிக்கப்பட்டுள்ளது. {option['strategy']} அங்கீகரிக்கப்பட்டது; மாற்று இன்னும் ஒதுக்கப்படவில்லை. கீழே தேர்வு செய்யவும். மீட்பு: {state['event']['duration_h']} மணி நேரம்.", 'es': f"Hola {p['name']}, su servicio {v['id']} está afectado por {cause}. Se aprobó {option['strategy']}; aún no tiene reemplazo. Elija una alternativa abajo. Recuperación estimada: {state['event']['duration_h']} horas."}
            state['notifications'].append({'passenger_id':p['id'],'name':p['name'],'language':p['language'],'pnr':p['pnr'],'vehicle_id':v['id'],'body':messages[p['language']], 'alternatives':[x['id'] for x in alternatives]})
        log(state,'communicator','complete',f"{len(affected)} personalized updates prepared")
        log(state,'triage','start','Assessing asset repair requirements')
        state['work_orders'].append({'id':'WO-'+id[-6:], 'asset':state['event']['asset_id'], 'diagnosis':f"Inspect and restore asset following {cause}", 'priority':'High', 'eta':f"{state['event']['duration_h']}h", 'status':'Open'})
        log(state,'triage','complete','Work order created for asset inspection')
        state['crowd_density']=store.get_crowd_density(state['id'])
    state['status']='done'; save(state); return state
@app.post('/api/replan')
def replan_without_incident(authorization: str = Header(default='')):
    incident=latest_incident(['awaiting_approval'])
    if not incident:
        return {'message':'No active incident to re-plan'}
    return replan(incident['id'],authorization)

@app.post('/api/incidents/{id}/replan')
def replan(id: str, authorization: str = Header(default='')):
    if os.getenv('ENABLE_LEGACY_FLOW') == '1':
        authorize(authorization)
        with incident_guard(id):
            state=load(id)
            if state['status'] not in ('done','awaiting_approval'): raise HTTPException(409,'Cannot replan now')
            if state['event'].get('recovered_early'): raise HTTPException(409,'Early recovery already applied')
            state['event']['recovered_early']=True; state['event']['duration_h']=max(.5,state['event']['duration_h']-1)
            state['reject_count']=0
            log(state,'conductor','replanning','Repair completed early · recalculating impact')
            plan(state); return state
    with incident_guard(id):
        state=load(id)
        if state['status'] not in ('awaiting_approval','done'): raise HTTPException(409,'Cannot replan while analysis or execution is in progress')
        if state['event'].get('recovered_early'): raise HTTPException(409,'Early recovery already applied')
        event=state['event'].copy()
        old_end=datetime.fromisoformat(event['expected_end'].replace('Z','+00:00'))
        start=datetime.fromisoformat(event['window_start'].replace('Z','+00:00'))
        new_end=max(start,old_end-timedelta(hours=1))
        event.update({'expected_end':new_end.isoformat(),'duration_h':max(0,(new_end-start).total_seconds()/3600),'recovered_early':True,'replanning':True})
        state['planning_started_at']=now()
        state['event']=event; state['previous_pax']=state['impact']['pax_count']; state['status']='replanning'; state['decision']=None; state['reject_count']=0
        store.early_event(state)
        log(state,'conductor','re_planning','Repair finished early · re-entering impact analysis on the same incident thread')
        save(state)
        config=graph_config(id)
        try:
            snapshot=graph.get_state(config)
            if snapshot.values:
                graph.update_state(config,{'event':event,'status':'replanning','decision':None,'reject_count':0,'previous_pax':state['previous_pax'],'plan_version':state.get('plan_version',1)},as_node='detect')
                graph.invoke(None,config=config)
            else:
                # Missing checkpoint: rebuild the same incident thread.
                state['incident_id']=id; state['restore']=False
                graph.invoke(state,config=config)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Re-planning failed')
            state=load(id); state['status']='replanning'; save(state)
            raise HTTPException(500,'Re-planning failed; no new plan was executed')
        return load(id)
def timeline_entries(logs):
    entries=[]
    for index,entry in enumerate(logs):
        duration=None
        if index+1<len(logs):
            try:
                start=datetime.fromisoformat(entry['at'].replace('Z','+00:00'))
                end=datetime.fromisoformat(logs[index+1]['at'].replace('Z','+00:00'))
                duration=max(0,round((end-start).total_seconds(),3))
            except (KeyError,ValueError,TypeError): pass
        entries.append({**entry,'seconds_to_next':duration})
    return entries

@app.get('/api/incidents/{id}/audit')
def incident_audit(id: str):
    state=load(id)
    log(state,'conductor','audit','Controller opened incident audit report')
    data=store.audit_data(id)
    # Notifications are read from their own table; they may lag execution.
    return {'incident_id':id,'created_at':state['created_at'],'status':state['status'],
            'event':state['event'],'impact':state.get('impact'),'current_options':state.get('options',[]),
            'savings':state.get('savings'),'timeline':timeline_entries(load(id).get('logs',[])),
            'notifications':store.get_notifications(id),**data}

class BookingScope(BaseModel):
    passenger_id: str
    booking_id: str

def signature(payload):
    key=os.getenv('PASSENGER_SIGNING_KEY','').encode()
    if len(key)<32: raise HTTPException(503,'Passenger signing key unavailable')
    return hmac.digest(key,payload.encode(),'sha256').hex()

@app.post('/api/passenger/onboard')
def onboard(data: BookingScope, authorization: str = Header(default='')):
    # Opt-in. The synthetic seed contains no trusted contact data.
    if store.name!='supabase' or os.getenv('ENABLE_PASSENGER_ONBOARDING')!='1':
        raise HTTPException(404,'Passenger onboarding unavailable')
    if not authorization.startswith('Bearer ') or not authorization[7:]:
        raise HTTPException(401,'Supabase sign-in required')
    user=verified_user(store,authorization[7:])
    if is_controller(user) or (user.app_metadata or {}).get('syncria_role'):
        raise HTTPException(403,'Passenger account required')
    with incident_guard('passenger-link:'+str(user.id)):
        current=store.client.auth.admin.get_user_by_id(user.id).user
        if is_controller(current) or (current.app_metadata or {}).get('syncria_role'):
            raise HTTPException(403,'Passenger account required')
        passenger=passenger_link(store,current,data.passenger_id)
        owned=(store.client.table('bookings').select('id').eq('id',data.booking_id)
               .eq('passenger_id',passenger).limit(1).execute().data)
        if not owned: raise HTTPException(403,'Passenger identity could not be verified')
        store.client.auth.admin.update_user_by_id(user.id,{'app_metadata':{'syncria_passenger_id':passenger}})
        monitoring.count('passenger.linked')
        return {'status':'linked'}

@app.post('/api/incidents/{id}/passenger-token')
def issue_access(id: str, data: BookingScope, request: Request):
    authorize(request.headers.get('authorization') or 'Bearer '+request.cookies.get('syncria_session',''))
    if not any(n.get('passenger_id')==data.passenger_id and n.get('booking_id')==data.booking_id
               for n in store.get_notifications(id)):
        raise HTTPException(404,'Booking not found')
    claims=[id,data.passenger_id,data.booking_id,int(time.time())+900]
    payload=base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    return {'token':'pax.'+payload+'.'+signature(payload),'expires_in':900}

def booking_access(request,incident,passenger,booking):
    auth=request.headers.get('authorization') or 'Bearer '+request.cookies.get('syncria_session','')
    if not auth.startswith('Bearer pax.'):
        if store.name=='supabase' and auth.startswith('Bearer ') and auth[7:]:
            user=verified_user(store,auth[7:])
            if is_controller(user): return
            # Only a trusted administrator can set app_metadata. Never use
            # user_metadata or match a passenger by display name.
            if not passenger or not booking or (user.app_metadata or {}).get('syncria_passenger_id')!=passenger:
                raise HTTPException(403,'Passenger identity mismatch')
            owned=(store.client.table('bookings').select('id').eq('id',booking)
                   .eq('passenger_id',passenger).limit(1).execute().data)
            if not owned: raise HTTPException(403,'Booking access denied')
            return
        authorize(auth)
        return
    payload,_,mac=auth[11:].partition('.')
    if not secrets.compare_digest(signature(payload).encode(),mac.encode()):
        raise HTTPException(401,'Invalid passenger token')
    i,p,b,expiry=json.loads(base64.urlsafe_b64decode(payload))
    if expiry<=time.time() or (incident,passenger,booking)!=(i,p,b):
        raise HTTPException(403,'Booking access denied')

@app.get('/api/incidents/{id}/passengers')
def passenger_view(request: Request,id: str, passenger_id: str = '',booking_id: str = ''):
    booking_access(request,id,passenger_id,booking_id)
    load(id)
    notes=store.get_notifications(id) if os.getenv('ENABLE_LEGACY_FLOW')!='1' else load(id)['notifications']
    return {'notifications':[n for n in notes if (not passenger_id or n['passenger_id']==passenger_id) and (not booking_id or n.get('booking_id')==booking_id)]}
class WhatIfRequest(BaseModel):
    action: str
    vehicle_id: str = ''
    delay_hours: float = Field(default=2,gt=0,le=48,allow_inf_nan=False)
    constraints: Rules | None = None
    seats: dict[str,int] = Field(default_factory=dict)
    unavailable: list[str] = Field(default_factory=list)
    crew_hours: dict[str,float] = Field(default_factory=dict)


@app.post('/api/incidents/{id}/what-if')
def what_if(id: str, data: WhatIfRequest):
    # No graph invocation, LLM, audit writes, inventory reservation or state save.
    if data.action not in ('cancel','delay','constraints'):
        raise HTTPException(400,'Choose cancel, delay or constraints')
    state=load(id)
    vs,bs,cs=copy.deepcopy(store.network_data())
    event=copy.deepcopy(state['event'])
    if data.constraints:
        event['constraints']={**event.get('constraints',{}),**data.constraints.model_dump(exclude_unset=True)}
    lookup={v['id']:v for v in vs}
    if (set(data.seats)|set(data.unavailable)|set(data.crew_hours))-lookup.keys():
        raise HTTPException(400,'Unknown service')
    for key,seats in data.seats.items():
        if not 0<=seats<=lookup[key]['capacity']: raise HTTPException(400,'Invalid available seats')
        lookup[key]['available_seats']=seats
    for key in data.unavailable:
        lookup[key]['available_seats']=0
        lookup[key]['status']='canceled'
    for key,hours in data.crew_hours.items():
        if not 0<=hours<=48: raise HTTPException(400,'Invalid crew delay tolerance')
        cs=[c for c in cs if c['vehicle_id']!=key]
        cs.append(dict(name='Scenario crew',vehicle_id=key,remaining_hours=hours))
    if data.action=='delay':
        event['duration_h']=data.delay_hours
        start=datetime.fromisoformat(event['window_start'].replace('Z','+00:00'))
        event['expected_end']=(start+timedelta(hours=data.delay_hours)).isoformat()
    impact=compute_cascade(vs,bs,cs,event)
    if any(b.get('leg_ids') for b in bs):
        impact=compute_cascade(vs,list(project_segments(bs,impact['affected_vehicles'])),cs,event)
    if data.action=='cancel' and data.vehicle_id not in impact['affected_vehicles']:
        raise HTTPException(400,'Choose an affected service')
    options=generate_options(impact,event,vs,data.vehicle_id if data.action=='cancel' else '')
    try:
        history,source=MemoryAgent().recall(store,event['type'])
        apply_learning(options,history,minimum=1 if source['source']=='graphify' else 3)
    except Exception: pass
    compare(options)
    baseline={o['option_id']:o for o in state.get('options',[])}
    for option in options:
        option['regulatory_exposure']=regulatory_exposure(impact['_bookings'],vs,event,{**option,'_affected_vehicles':impact['affected_vehicles']})
        previous=baseline.get(option['option_id'],{})
        option['delta']={k:round(option[k]-previous[k],2) for k in
            ('cost_usd','passenger_hours','missed_connections','unassigned','confidence') if k in previous}
    safe=[o for o in options if o['approvable'] and o['crew_safe']]
    best=min(safe,key=preference)['option_id'] if safe else None
    return {'dry_run':True,'action':data.action,'recommended_option':best,
            'constraints':event.get('constraints',{}),
            'selected_option':{'cancel':'B','delay':'A'}.get(data.action,best or 'A'),
            'impact':{k:v for k,v in impact.items() if k!='_bookings'},'options':options,
            'disclaimer':'Projection only: no database writes, execution, notifications, or reservations.'}

class CrowdReading(BaseModel):
    incident_id: str
    zone: str = Field(min_length=1,max_length=40)
    count: int = Field(ge=0,le=10000)
    percent: int = Field(ge=0,le=1000000)
    status: str = Field(pattern=r'^(Sampling|Below threshold|Busy|High)$')
    timestamp: datetime


@app.post('/api/crowd')
def report_crowd(reading: CrowdReading, request: Request):
    authorize(request.headers.get('authorization') or 'Bearer '+request.cookies.get('syncria_session',''))
    if os.getenv('CROWD_DENSITY_ENABLED','0')!='1':
        raise HTTPException(404,'Crowd reporting disabled')
    if reading.timestamp.tzinfo is None or abs((datetime.now(timezone.utc)-reading.timestamp).total_seconds())>120:
        raise HTTPException(422,'Send a current timestamp with timezone')
    zones={z.name:z for z in field.zones()}
    if zones:
        zone=zones.get(reading.zone)
        if not zone:
            raise HTTPException(422,'Unregistered camera zone')
        reading.percent=round(reading.count*100/zone.capacity)
        reading.status='High' if reading.count>=zone.capacity else 'Busy' if reading.count>=zone.capacity*.75 else 'Below threshold'
    with incident_guard(reading.incident_id):
        load(reading.incident_id)
        previous=store.get_crowd_density(reading.incident_id)
        if previous and datetime.fromisoformat(previous['timestamp'])>reading.timestamp:
            raise HTTPException(409,'Newer crowd reading already available')
        density=reading.model_dump(mode='json')
        store.save_crowd_density(reading.incident_id,density)
    return density


@app.get('/api/crowd/{incident_id}')
def read_crowd(incident_id: str, request: Request):
    authorize(request.headers.get('authorization') or 'Bearer '+request.cookies.get('syncria_session',''))
    load(incident_id)
    return {'density':store.get_crowd_density(incident_id)}


class PassengerQuestion(BaseModel):
    language: str | None = Field(default=None,pattern="^(en|hi|ta|es)$")
    passenger_id: str
    booking_id: str
    text: str

@app.post('/api/incidents/{id}/voice')
def voice_assistant(request: Request, id: str, data: PassengerQuestion):
    booking_access(request,id,data.passenger_id,data.booking_id)
    if not data.text.strip() or len(data.text)>500: raise HTTPException(400,'Question must be 1–500 characters')
    with incident_guard(id):
        state=load(id)
        note=next((n for n in store.get_notifications(id) if n.get('passenger_id')==data.passenger_id and n.get('booking_id')==data.booking_id),None)
        if not note: raise HTTPException(404,'Passenger booking not found')
        vs,bs,_=store.network_data(); booking=next((b for b in bs if b['booking_id']==data.booking_id and b['id']==data.passenger_id),None)
        if not booking: raise HTTPException(404,'Booking not found')
        vehicle=next((v for v in vs if v['id']==booking['vehicle_id']),{})
        lang=data.language or note.get('language','en'); intent,reply=passenger_answer(data.text,lang,booking,vehicle,state['event'])
        if intent=='where' and booking.get('leg_ids'):
            schedule={v['id']:v for v in vs}
            labels={'en':'Itinerary','hi':'यात्रा मार्ग','ta':'பயண வழி','es':'Itinerario'}
            reply=labels.get(lang,labels['en'])+' · '+' → '.join(
                f"{key} ({schedule[key]['departure']})" for key in booking['leg_ids'] if key in schedule)
    # Unstructured general answers are not verifiable; keep the safe template.
    with incident_guard(id):
        state=load(id)
        entry=f'Passenger assistant answered {intent} intent ({lang})'
        if os.getenv('VOICE_LOG_CONTENT')=='1':
            entry+=f' | Question {data.text.strip()} | Answer {reply}'
        log(state,'communicator','passenger_assistant',entry)
        save(state)
    return {'intent':intent,'answer':reply,'language':lang}

@app.get('/api/incidents/{id}/alternatives')
def alternatives(request: Request, id: str, passenger_id: str, booking_id: str):
    booking_access(request,id,passenger_id,booking_id)
    return booking_alternatives(id,passenger_id,booking_id)

def booking_alternatives(id, passenger_id, booking_id):
    state=load(id)
    note=next((n for n in store.get_notifications(id) if n.get('passenger_id')==passenger_id
               and n.get('booking_id')==booking_id and n.get('plan_version',1)==state.get('plan_version',1)
               and n.get('kind','initial')=='initial'),None)
    if not note: raise HTTPException(404,'Passenger booking not found')
    offered=set(note.get('alternatives',[]))
    vs,bs,_=store.network_data(); booking=next((b for b in bs if b['booking_id']==booking_id and b['id']==passenger_id),None)
    if not booking: raise HTTPException(404,'Booking not found')
    current=next((v for v in vs if v['id']==booking['vehicle_id']),None)
    if not current: raise HTTPException(404,'Service not found')
    if booking.get('leg_ids') and booking['leg_ids']!=note.get('leg_ids'):
        return {'alternatives':[]}
    options=[v for v in vs if v['id'] in offered and v['id']!=current['id'] and v['status']=='scheduled' and v['available_seats']>0 and (v['origin'],v['destination'])==(current['origin'],current['destination']) and v['departure']>current['departure']]
    return {'alternatives':sorted(options,key=lambda v:(v.get('arrival') or v['departure'],v['departure'],v['id']))}

def current_passenger_notice(id, scope):
    state = load(id)
    if state['status'] != 'done':
        raise HTTPException(409, 'Recovery is incomplete')
    for note in store.get_notifications(id):
        if (note.get('kind','initial') == 'initial'
                and note.get('plan_version',1) == state.get('plan_version',1)
                and note.get('booking_id') == scope.booking_id
                and note.get('passenger_id') == scope.passenger_id):
            return state, note
    raise HTTPException(404, 'Current booking notice not found')


@app.post('/api/incidents/{id}/telephone-code')
def telephone_code(id: str, scope: BookingScope, request: Request):
    authorize(request.headers.get("authorization") or "Bearer "+request.cookies.get("syncria_session",""))
    if not os.getenv('TWILIO_AUTH_TOKEN') or not os.getenv('TWILIO_VOICE_BASE_URL'):
        raise HTTPException(503, 'Telephone booking is not configured')
    with incident_guard(id):
        state, _ = current_passenger_notice(id, scope)
        code = telephone.issue_code(store, [id,scope.passenger_id,scope.booking_id,state['plan_version']], signature)
        return {'code': code, 'expires_in': 600}


def trusted_email(passenger):
    if store.name == 'supabase':
        rows = store.client.table('passengers').select('contact').eq('id',passenger).limit(1).execute().data
        return rows[0]['contact'] if rows else None
    _, bookings, _ = store.network_data()
    return next((b.get('contact') for b in bookings if b['id']==passenger and b.get('contact')),None)


@app.post('/api/incidents/{id}/email-notice')
def email_notice(id: str, scope: BookingScope, request: Request):
    authorize(request.headers.get("authorization") or "Bearer "+request.cookies.get("syncria_session",""))
    _, note = current_passenger_notice(id, scope)
    email_delivery.send_notice(trusted_email(scope.passenger_id),note['language'])
    log(load(id),'communicator','email','Journey update accepted by email relay')
    return {'status':'submitted'}


@app.post('/api/telephone/{step}')
async def telephone_webhook(step: str, request: Request):
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>8192:
            raise HTTPException(413,'Call payload too large')
    url=request.url.path+('?' + request.url.query if request.url.query else '')
    data=telephone.verify(url, bytes(body), request.headers.get('X-Twilio-Signature',''))
    return await asyncio.to_thread(handle_call,step,request.query_params.get('selection',''),data,request.query_params.get('lang','en'))


def handle_call(step, token, data, lang='en'):
    if lang not in telephone.LANGUAGES:
        raise HTTPException(400,'Unsupported language')
    sid=data['CallSid']
    digits=telephone.selection(data,step,lang)
    if step=='code' and digits in ('1','2','3','4'):
        lang=list(telephone.LANGUAGES)[int(digits)-1]
        return telephone.reply(telephone.PROMPTS[lang][0],'/api/telephone/code',12,lang)
    prompts=telephone.PROMPTS[lang]
    failed=prompts[4]
    def reply(text,action=None):
        return telephone.reply(text,action,lang=lang)
    if step=='start':
        text=prompts[0]
        if lang=='en':
            text+=' Or select a language followed by pound. English 1, Hindi 2, Tamil 3, Spanish 4.'
        return telephone.reply(text,'/api/telephone/code',12,lang)
    if step=='code':
        if len(digits)!=12 or not digits.isascii() or not digits.isdecimal():
            return reply(failed)
        digest=signature('phone:'+digits)
        scope=telephone.claim(store,digest,sid)
        if scope:
            id,passenger,booking,version=scope
            try:
                state,_=current_passenger_notice(id,BookingScope(passenger_id=passenger,booking_id=booking))
                if state['plan_version']!=version:
                    return reply(failed)
                offers=booking_alternatives(id,passenger,booking)['alternatives'][:3]
            except HTTPException:
                return reply(failed)
            if offers:
                choices=[v['id'] for v in offers]
                selection=telephone.signed_selection(signature,'choose:'+sid,digest,choices)
                prompt=' '.join(prompts[1].format(i=i,id=v['id'],time=v['departure'])
                                for i,v in enumerate(offers,1))
                return reply(prompt,'/api/telephone/choose?'+urlencode({'selection':selection}))
    if step in ('choose','confirm'):
        selection=telephone.read_selection(signature,token,step+':'+sid)
        if selection:
            digest,choices=selection
            if step=='choose' and digits in ('1','2','3') and int(digits)<=len(choices):
                target=choices[int(digits)-1]
                confirmation=telephone.signed_selection(signature,'confirm:'+sid,digest,[target])
                return reply(prompts[2].format(id=target),
                    '/api/telephone/confirm?'+urlencode({'selection':confirmation}))
            if step=='confirm' and digits=='1' and len(choices)==1:
                scope=telephone.claim(store,digest,sid,consume=True)
                if scope:
                    id,passenger,booking,version=scope
                    with incident_guard(id):
                        state=load(id)
                        if state['status']=='done' and state['plan_version']==version:
                            try:
                                NotificationAgent().rebook(state,store,Rebooking(
                                    incident_id=id,passenger_id=passenger,booking_id=booking,vehicle_id=choices[0]))
                            except Exception:
                                return reply(failed)
                            state['notifications']=store.get_notifications(id)
                            log(state,'communicator','rebook','Passenger confirmed a telephone rebooking')
                            save(state)
                            return reply(prompts[3])
    return reply(failed)


@app.get('/api/work_orders')
def work_orders(offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=500)):
    return store.list_orders(offset,limit)

class WorkOrderUpdate(BaseModel): status: str
@app.patch('/api/work_orders/{order_id}')
def update_work_order(order_id: str, data: WorkOrderUpdate, authorization: str = Header(default='')):
    authorize(authorization,method='PATCH',path='/api/work_orders/'+order_id)
    if data.status not in ('in_progress','done'): raise HTTPException(400,'Status must be in_progress or done')
    incident=store.order_incident(order_id)
    if not incident: raise HTTPException(404,'Work order not found')
    with incident_guard(incident):
        try: item=store.update_order(order_id,data.status)
        except ValueError as exc: raise HTTPException(409,str(exc))
        if item is None: raise HTTPException(404,'Work order not found')
        state=load(item['incident_id'])
        log(state,'triage','work_order',f"Work order {order_id}: repair {'started' if data.status=='in_progress' else 'completed'}")
        state['work_orders']=[item if w['id']==order_id else w for w in state.get('work_orders',[])]
        save(state)
        return item
@app.post('/api/rebooking')
def rebook(request: Request, data: Rebooking):
    booking_access(request,data.incident_id,data.passenger_id,data.booking_id)
    if os.getenv('ENABLE_LEGACY_FLOW') != '1':
        with incident_guard(data.incident_id):
            state=load(data.incident_id)
            if state['status']!='done': raise HTTPException(409,'Recovery not complete')
            if not data.booking_id: raise HTTPException(400,'booking_id required')
            try: result=NotificationAgent().rebook(state,store,data)
            except Exception: raise HTTPException(409,'Alternative unavailable or booking not found')
            state['notifications']=store.get_notifications(data.incident_id)
            log(state,'communicator','rebook',f"Passenger confirmed alternative {data.vehicle_id}")
            save(state)
            return result
    with lock:
        state=load(data.incident_id)
        note=next((n for n in state['notifications'] if n['passenger_id']==data.passenger_id),None)
        if not note or data.vehicle_id not in note['alternatives']: raise HTTPException(400,'Alternative unavailable')
        if note.get('rebooked_to'): raise HTTPException(409,'Already rebooked')
        # Track capacity across persisted incident records under the same process lock.
        used=sum(n.get('rebooked_to')==data.vehicle_id for item in store.all_states() for n in item['notifications'])
        target=next(v for v in vehicles if v['id']==data.vehicle_id)
        if used >= target['available_seats']: raise HTTPException(409,'No seats remaining')
        note['rebooked_to']=data.vehicle_id; save(state); return {'status':'confirmed','vehicle_id':data.vehicle_id}
@app.get('/api/incidents/{id}/stream')
async def stream(id: str, authorization: str = Header(default=''), syncria_session: str = Cookie(default='')):
    await asyncio.to_thread(load,id)
    async def events():
        last=''; seen=0; last_status=''; last_decision=''; last_options=''
        def event(name,payload): return f'event: {name}\ndata: {json.dumps(payload)}\n\n'
        recheck=time.monotonic()+30
        while True:
            if time.monotonic()>=recheck and os.getenv('REQUIRE_CONTROLLER_LOGIN','1')=='1':
                try:
                    await asyncio.to_thread(authorize,authorization or 'Bearer '+syncria_session)
                except HTTPException:
                    return
                recheck=time.monotonic()+30
            state=await asyncio.to_thread(load,id); logs=state.get('logs',[])
            for entry in logs[seen:]:
                if entry['step']=='start': yield event('agent_start',entry)
                if entry['step']=='re_planning': yield event('re_planning',{'reason':entry['message']})
                yield event('agent_log',entry)
                if entry['agent']=='executor': yield event('executing',entry)
            seen=len(logs)
            decision=json.dumps(state.get('decision'),sort_keys=True)
            if state.get('decision') and decision!=last_decision: yield event('decision_applied',state['decision'])
            last_decision=decision
            payload=json.dumps(state)
            if payload!=last:
                yield f'event: state_update\ndata: {payload}\n\n'; last=payload
            options=json.dumps(state.get('options',[]),sort_keys=True)
            if state['status']=='awaiting_approval' and (state['status']!=last_status or options!=last_options):
                yield event('awaiting_approval',{'options':state.get('options',[])})
                last_options=options
            if state['status']!=last_status:
                if state['status']=='done':
                    yield event('notified',{'count':len(state.get('notifications',[])),'total':len(state.get('notifications',[]))})
                    yield event('completed',{'summary':'Recovery actions and notifications completed'})
                last_status=state['status']
            yield ': heartbeat\n\n'
            await asyncio.sleep(1)
    return StreamingResponse(events(), media_type='text/event-stream', headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})


@app.post('/api/alerts/receipt')
def alert_receipt(data: delivery.Receipt,authorization: str=Header(default='')):
    secret=os.getenv('SYNCRIA_RECEIPT_TOKEN','')
    if len(secret)<32 or not secrets.compare_digest(authorization.encode(),('Bearer '+secret).encode()):
        raise HTTPException(403,'Invalid receipt token')
    return delivery.receipt(store,data)


@app.post('/api/alerts/twilio/{ref}')
async def sms_receipt(ref: str,request: Request):
    data=telephone.verify(request.url.path,await request.body(),request.headers.get('X-Twilio-Signature',''),'MessageSid')
    status={'delivered':'delivered','undelivered':'failed','failed':'failed'}.get(data.get('MessageStatus'))
    if status and len(ref)==64 and all(c in '0123456789abcdef' for c in ref):
        return await asyncio.to_thread(delivery.receipt,store,delivery.Receipt(reference=ref,status=status))
    return {'updated':False}


@app.post('/api/field/voice')
def field_voice(pair: field.VoicePair):
    try:
        return field.record(store,pair)
    except ValueError:
        raise HTTPException(422,'Reference words required')


@app.post('/api/field/crowd')
def field_crowd(pair: field.CrowdPair):
    return field.record(store,pair)


@app.get('/api/field/zones')
def camera_zones():
    return field.zones()


@app.get('/api/incidents/{id}/delivery')
def delivery_summary(id: str):
    with integrations.records(store) as q:
        rows=q("""SELECT channel,status,count(*),sum(attempts) FROM notification_delivery_status
                  WHERE incident=? GROUP BY channel,status ORDER BY channel,status""",id).fetchall()
    return [dict(channel=c,status=s,passengers=n,attempts=a) for c,s,n,a in rows]
