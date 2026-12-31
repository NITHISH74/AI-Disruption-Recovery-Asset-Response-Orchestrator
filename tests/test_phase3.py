import os
os.environ.setdefault('DB_BACKEND','sqlite')
os.environ.setdefault('ENABLE_WEATHER','0')
from fastapi.testclient import TestClient
from app import main
from app.store import SQLiteStore
import pytest

@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setenv('SYNCRIA_DB',str(tmp_path/'phase3.db'))
    monkeypatch.setenv('DB_BACKEND','sqlite')
    monkeypatch.delenv('ENABLE_LEGACY_FLOW',raising=False)
    monkeypatch.delenv('GEMINI_API_KEY',raising=False); monkeypatch.delenv('GROQ_API_KEY',raising=False)
    store=SQLiteStore(); v,b,c=store.network_data()
    monkeypatch.setattr(main,'store',store); monkeypatch.setattr(main,'vehicles',v); monkeypatch.setattr(main,'passengers',b); monkeypatch.setattr(main,'crew',c)
    return TestClient(main.app),store

def test_auth(setup):
    client,_=setup
    assert client.post('/api/login',json={'email':'controller@syncria.ai','password':'bad'}).status_code==401
    response=client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'})
    assert response.status_code==200
    assert client.get('/api/session',headers={'Authorization':'Bearer '+response.json()['token']}).status_code==200

def test_reject_approve_persists_and_notifies(setup):
    client,store=setup
    token=client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']; auth={'Authorization':'Bearer '+token}
    incident=client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    before=client.get('/api/incidents/'+incident).json()
    assert before['status']=='awaiting_approval'
    assert store.get_notifications(incident)==[]
    rejected=client.post('/api/incidents/'+incident+'/decision',headers=auth,json={'action':'reject','feedback':'cancel AK-201'})
    assert rejected.status_code==200, rejected.text
    assert rejected.json()['status']=='awaiting_approval'
    assert rejected.json()['options'][1]['cancel_ids']==['AK-201']
    response=client.post('/api/incidents/'+incident+'/decision',headers=auth,json={'action':'approve','option_id':'B'})
    assert response.status_code==200,response.text
    state=response.json(); assert state['status']=='done'
    vs,bookings,_=store.network_data(); assert next(v for v in vs if v['id']=='AK-201')['status']=='canceled'
    changed=state['executed']['changes']; assert changed and any(c['to_vehicle'] for c in changed)
    assert all(next(b for b in bookings if b['booking_id']==c['booking_id'])['vehicle_id']==c['to_vehicle'] for c in changed if c['to_vehicle'])
    notes=store.get_notifications(incident); assert len(notes)==len(set(before['impact']['passenger_ids']))
    assert all(set(n['elements'])=={'what','why','done','choice','when'} and all(n['elements'].values()) for n in notes)
    assert client.post('/api/incidents/'+incident+'/decision',headers=auth,json={'action':'approve','option_id':'B'}).status_code==409

@pytest.mark.parametrize('legacy_flow', [False, True])
def test_route_gate_and_rejection_limit(setup,monkeypatch,legacy_flow):
    client,_=setup
    if legacy_flow:
        monkeypatch.setenv('ENABLE_LEGACY_FLOW','1')
    monkeypatch.setenv('REQUIRE_CONTROLLER_LOGIN','1')
    assert client.get('/api/schedule').status_code==401
    token=client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']; auth={'Authorization':'Bearer '+token}
    assert client.get('/api/schedule',headers=auth).status_code==200
    incident=client.post('/api/incidents',headers=auth,json={'event':{'type':'storm'}}).json()['incident_id']
    url='/api/incidents/'+incident
    for count in (1, 2):
        response=client.post(url+'/decision',headers=auth,json={'action':'reject','feedback':'cancel AK-202'})
        assert response.status_code==200,response.text
        assert response.json()['reject_count']==count
    locked=response.json()
    response=client.post(url+'/decision',headers=auth,json={'action':'reject'})
    assert response.status_code==409
    assert 'Two rejections reached' in response.json()['detail']
    unchanged=client.get(url,headers=auth).json()
    assert unchanged['status']=='awaiting_approval'
    assert unchanged['plan_version']==locked['plan_version']
    assert unchanged['reject_count']==2
    assert not unchanged['executed'] and not unchanged['notifications']
    eligible=[option for option in locked['options'] if option['approvable'] and option['crew_safe']]
    best=max(eligible,key=lambda option: option['confidence'])
    approved=client.post(url+'/decision',headers=auth,json={'action':'approve','option_id':best['option_id']})
    assert approved.status_code==200,approved.text
    assert approved.json()['status']=='done' and approved.json()['notifications']

def test_self_service_updates_capacity_and_logs(setup):
    client,store=setup
    token=client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']; auth={'Authorization':'Bearer '+token}
    incident=client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    approved=client.post('/api/incidents/'+incident+'/decision',headers=auth,json={'action':'approve','option_id':'B'}).json()
    note=next(n for n in approved['notifications'] if n['booking_id'] and n['rebooked_to'])
    q={'passenger_id':note['passenger_id'],'booking_id':note['booking_id']}
    alternatives=client.get('/api/incidents/'+incident+'/alternatives',params=q).json()['alternatives']
    assert alternatives
    target=alternatives[0]
    r=client.post('/api/rebooking',json={'incident_id':incident,**q,'vehicle_id':target['id']})
    assert r.status_code==200,r.text
    vs,bs,_=store.network_data()
    assert next(b for b in bs if b['booking_id']==note['booking_id'])['vehicle_id']==target['id']
    assert next(v for v in vs if v['id']==target['id'])['available_seats']==target['available_seats']-1
    assert len([n for n in store.get_notifications(incident) if n['passenger_id']==note['passenger_id']])==2

def test_memory_restart_restores_pending_gate(setup,monkeypatch):
    from app.graph import build_graph
    client,store=setup
    auth={'Authorization':'Bearer '+client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']}
    incident=client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    monkeypatch.setattr(main,'graph',build_graph(main.detect_step,main.impact_step,main.planning_step,main.execute_step,main.notify_step))
    response=client.post('/api/incidents/'+incident+'/decision',headers=auth,json={'action':'approve','option_id':'B'})
    assert response.status_code==200,response.text
    assert response.json()['status']=='done'

def test_execution_rechecks_seats(setup):
    import json
    client,store=setup
    auth={'Authorization':'Bearer '+client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']}
    incident=client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    state=client.get('/api/incidents/'+incident).json()
    plan=next(o for o in state['options'] if o['option_id']=='B')
    allocation=next(a for a in plan['actions'] if a.startswith('Rebook '))
    target=allocation.split()[-1]
    with store.connect() as db:
        v=json.loads(db.execute('SELECT data FROM domain_vehicles WHERE id=?',(target,)).fetchone()['data'])
        v['available_seats']=0; db.execute('UPDATE domain_vehicles SET data=? WHERE id=?',(json.dumps(v),target))
    result=client.post('/api/incidents/'+incident+'/decision',headers=auth,json={'action':'approve','option_id':'B'})
    assert result.status_code==200,result.text
    assert all(c['to_vehicle']!=target for c in result.json()['executed']['changes'])

def test_sse_yields_agent_and_approval_events(setup):
    import asyncio
    client,_=setup
    incident=client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    async def collect():
        response=await main.stream(incident); events=[]
        async for chunk in response.body_iterator:
            events.append(chunk)
            if 'event: awaiting_approval' in chunk: break
        await response.body_iterator.aclose()
        return ''.join(events)
    payload=asyncio.run(collect())
    assert 'event: agent_start' in payload and 'event: agent_log' in payload
    assert 'event: awaiting_approval' in payload and 'event: state_update' in payload

@pytest.mark.parametrize('event,option',[('storm','A'),('signal','C'),('crew_noshow','B')])
def test_other_events_execute_without_invalid_work_orders(setup,event,option):
    client,store=setup
    auth={'Authorization':'Bearer '+client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']}
    incident=client.post('/api/incidents',json={'event':{'type':event}}).json()['incident_id']
    response=client.post('/api/incidents/'+incident+'/decision',headers=auth,json={'action':'approve','option_id':option})
    assert response.status_code==200,response.text
    assert response.json()['status']=='done'
    if event=='crew_noshow': assert response.json()['work_orders']==[]

def test_greeting_generation_is_batched_and_placeholder_safe(monkeypatch):
    from app.notifications import greeting_templates, GREETINGS
    from app import llm
    calls=[]
    def fake(system,data,fallback):
        calls.append(data)
        return 'unsafe <script>' if 'Language: en.' in data else 'Hello {name}.'
    monkeypatch.setattr(llm,'get_llm',fake)
    result=greeting_templates(['en','en','es'])
    assert len(calls)==2 and result['en']==GREETINGS['en'] and result['es']=='Hello {name}.'

def test_postgres_checkpoint_fails_closed(monkeypatch):
    from app.graph import make_checkpointer
    from unittest.mock import Mock
    import psycopg_pool

    monkeypatch.setenv('CHECKPOINTER','postgres')
    monkeypatch.setenv('DATABASE_URL','postgresql://test.invalid/db')
    connection = Mock(side_effect=psycopg_pool.PoolTimeout('offline'))
    monkeypatch.setattr(psycopg_pool.ConnectionPool, 'connection', connection)

    with pytest.raises(psycopg_pool.PoolTimeout):
        make_checkpointer()
    connection.assert_called_once()




def test_recover_after_commit_and_scope_passenger_access(setup,monkeypatch):
    client,store=setup
    monkeypatch.setenv('REQUIRE_CONTROLLER_LOGIN','1')
    monkeypatch.setenv('PASSENGER_SIGNING_KEY','k'*32)
    token=client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']
    auth={'Authorization':'Bearer '+token}
    incident=client.post('/api/incidents',headers=auth,json={'event':{'type':'storm'}}).json()['incident_id']
    path='/api/incidents/'+incident
    def interrupt_after_commit(*args):
        raise RuntimeError('simulated crash')
    with monkeypatch.context() as patch:
        patch.setattr(main,'record_execution',interrupt_after_commit)
        assert client.post(path+'/decision',headers=auth,json={'action':'approve','option_id':'B'}).status_code==500
    assert store.get(incident)['status']=='executing'
    assert not store.get_notifications(incident)
    network=store.network_data()
    monkeypatch.setattr(store,'execute_plan',lambda *_: pytest.fail('repeated execution'))
    main.recover_pending()
    main.recover_pending()
    assert store.get(incident)['status']=='done'
    assert network==store.network_data()
    notes=store.get_notifications(incident)
    assert len(notes)==len({n['passenger_id'] for n in notes})>0
    scope={key:notes[0][key] for key in ('booking_id','passenger_id')}
    issued=client.post(path+'/passenger-token',headers=auth,json=scope).json()
    pax={'Authorization':'Bearer '+issued['token']}
    client.cookies.clear()
    assert client.get(path+'/passengers',params=scope).status_code==401
    assert client.get(path+'/passengers',params=scope,headers=pax).json()['notifications']==notes[:1]
    other={**scope,'booking_id':'another'}
    assert client.get(path+'/passengers',params=other,headers=pax).status_code==403
    assert client.get(path+'/alternatives',params=other,headers=pax).status_code==403
    assert client.post(path+'/voice',json={**other,'text':'help'},headers=pax).status_code==403
    assert client.post('/api/rebooking',json={**other,'incident_id':incident,'vehicle_id':'x'},headers=pax).status_code==403


def test_timeout_requires_fresh_review(setup):
    client,store=setup
    token=client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']
    auth={'Authorization':'Bearer '+token}
    incident=client.post('/api/incidents',headers=auth,json={'event':{'type':'storm'}}).json()['incident_id']
    state=store.get(incident)
    state['approval_deadline']='2000-01-01T00:00:00+00:00'
    store.save(state)
    main.recover_pending()
    assert store.get(incident)['status']=='expired'
    path='/api/incidents/'+incident
    assert client.post(path+'/decision',headers=auth,json={'action':'approve','option_id':'A'}).status_code==409
    assert store.execution_result(incident,1) is None
    fresh=client.post(path+'/review',headers=auth).json()
    assert fresh['status']=='awaiting_approval' and fresh['plan_version']==2
    assert all('trade_offs' in o and o['cost_usd']==sum(o['cost_breakdown'].values()) for o in fresh['options'])


def test_missing_password_fails_closed(setup,monkeypatch):
    client,_=setup
    monkeypatch.delenv('CONTROLLER_PASSWORD')
    assert client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).status_code==503


def test_incident_pagination(setup,monkeypatch):
    client,store=setup
    monkeypatch.setenv('REQUIRE_CONTROLLER_LOGIN','0')
    for i in range(3):
        store.create(dict(id=str(i),status='done',created_at=str(i),event={'type':'storm'}))
    assert [s['id'] for s in client.get('/api/incidents?offset=1&limit=1').json()]==['1']
    assert client.get('/api/incidents?limit=201').status_code==422


def test_stale_plan_cannot_execute(setup):
    client,store=setup
    token=client.post('/api/login',json={'email':'controller@syncria.ai','password':'test-secret'}).json()['token']
    auth={'Authorization':'Bearer '+token}
    incident=client.post('/api/incidents',headers=auth,json={'event':{'type':'storm'}}).json()['incident_id']
    path='/api/incidents/'+incident+'/decision'
    assert client.post(path,headers=auth,json={'action':'reject','plan_version':1}).status_code==200
    assert client.post(path,headers=auth,json={'action':'approve','option_id':'A','plan_version':1}).status_code==409
    assert store.execution_result(incident,2) is None
    assert client.post(path,headers=auth,json={'action':'approve','option_id':'A','plan_version':2}).status_code==200
    assert not main.graph.get_state(main.graph_config(incident)).values


@pytest.mark.parametrize('field, value', [
    ('asset_id', 'RW-17R invalid'),
    ('asset_id', "RW-17R'"),
    ('asset_id', 'RW-17R\n'),
    ('physical_asset_id', 'RW-17R invalid'),
])
def test_invalid_incident_asset_id_is_rejected_before_storage(setup, monkeypatch, field, value):
    client, store = setup
    monkeypatch.setenv('REQUIRE_CONTROLLER_LOGIN', '0')

    def unexpected_create(state):
        pytest.fail('Invalid incident reached storage')

    monkeypatch.setattr(store, 'create', unexpected_create)
    response = client.post('/api/incidents', json={'event': {'type': 'crew_noshow', field: value}})
    assert response.status_code == 422, response.text


def test_decision_reports_pending_planning(setup, monkeypatch):
    client, store = setup
    monkeypatch.setenv('REQUIRE_CONTROLLER_LOGIN', '0')
    login = client.post('/api/login', json={'email': 'controller@syncria.ai', 'password': 'test-secret'})
    auth = {'Authorization': 'Bearer ' + login.json()['token']}
    incident = client.post('/api/incidents', json={'event': {'type': 'storm'}}).json()['incident_id']
    state = store.get(incident)
    state['status'] = 'active'
    store.save(state)

    path = f'/api/incidents/{incident}/decision'
    response = client.post(path, headers=auth, json={'action': 'reject', 'plan_version': 1})
    assert response.status_code == 409
    assert response.headers['Retry-After'] == '1'
    assert 'Planning is in progress' in response.json()['detail']
    assert store.get(incident).get('reject_count', 0) == 0

    state['status'] = 'awaiting_approval'
    store.save(state)
    response = client.post(path, headers=auth, json={'action': 'reject', 'plan_version': 1})
    assert response.status_code == 200, response.text
    assert response.json()['reject_count'] == 1
