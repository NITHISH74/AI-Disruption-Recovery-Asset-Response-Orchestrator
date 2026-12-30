from fastapi.testclient import TestClient
import pytest
from app import main
from app.store import SQLiteStore


@pytest.fixture
def session(tmp_path,monkeypatch):
    monkeypatch.setenv('SYNCRIA_DB',str(tmp_path/'alarm.db'))
    monkeypatch.setenv('REQUIRE_CONTROLLER_LOGIN','1')
    monkeypatch.setenv('ENABLE_LEGACY_FLOW','0')
    monkeypatch.setenv('PASSENGER_SIGNING_KEY','test-credential-'*3)
    store=SQLiteStore()
    monkeypatch.setattr(main,'store',store)
    client=TestClient(main.app)
    client.headers['Authorization']=('Bearer '+client.post('/api/login',json={
        'email':'controller@syncria.ai','password':'test-secret'}).json()['token'])
    return client,store


def test_alarm_dispatch_and_voice(session):
    client,store=session
    alarm=dict(event_id='sensor-42',alarm='engine_temperature',asset_id='AK-204',severity='critical')
    assert TestClient(main.app).post('/api/asset-health',json=alarm).status_code==401
    response=client.post('/api/asset-health',json=alarm)
    assert response.status_code==202
    incident=response.json()['incident_id']
    url='/api/incidents/'+incident
    assert client.post('/api/asset-health',json=alarm).json()==dict(incident_id=incident,duplicate=True)
    assert client.post('/api/asset-health',json={**alarm,'severity':'warning'}).status_code==409
    state=client.get(url).json()
    assert state['status']=='awaiting_approval' and state['triage']['estimate_min']==345
    assert not store.list_orders()
    pick=next(o for o in state['options'] if o['approvable'])
    response=client.post(url+'/decision',json=dict(action='approve',option_id=pick['option_id'],plan_version=1))
    assert response.status_code==200
    assert 'Temperature alarm' in store.list_orders()[0]['diagnosis']
    note=response.json()['notifications'][0]
    scope={k:note[k] for k in ['booking_id','passenger_id']}
    token=client.post(url+'/passenger-token',json=scope).json()['token']
    pax=TestClient(main.app,headers={'Authorization':'Bearer '+token})
    before=store.network_data()
    for language,text in [('hi','बदल'),('en','rebook'),('es','cambiar'),('ta','மாற்ற')]:
        data=pax.post(url+'/voice',json={**scope,'language':language,'text':text}).json()
        assert data['language']==language and data['intent']=='change'
    assert pax.post(url+'/voice',json={**scope,'language':'xx','text':'test'}).status_code==422
    assert pax.post(url+'/voice',json={**scope,'booking_id':'other','text':'test'}).status_code==403
    assert before==store.network_data()
    assert client.post('/api/asset-health',json=alarm).json()['duplicate']
    assert len(store.list_orders())==1


def test_alarm_validation(session):
    client,_=session
    alarm=dict(event_id='case-1',asset_id='AK-204',alarm='signal_loss',severity='critical')
    for change in [{},{'extra':'invalid'},{'severity':'low'},{'asset_id':'absent'}]:
        assert client.post('/api/asset-health',json={**alarm,**change}).status_code==422
    assert client.post('/api/incidents',json={'event':{'type':'engine','health':alarm}}).status_code==400
    response=client.post('/api/asset-health',json={**alarm,'alarm':'track_circuit','asset_id':'S-12','severity':'warning'})
    state=client.get('/api/incidents/'+response.json()['incident_id']).json()
    assert state['triage']['team']=='Rail signalling' and state['event']['severity']=='medium'
