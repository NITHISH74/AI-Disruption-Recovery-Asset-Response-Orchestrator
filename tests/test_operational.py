import json
from datetime import datetime, timedelta
from test_phase4_perception import session


def test_middle_segment(session):
    client,store=session
    with store.connect() as db:
        v=json.loads(db.execute("SELECT data FROM domain_vehicles WHERE id='AK-204'").fetchone()[0])
        start=datetime.fromisoformat(v['departure'])
        v.update(origin='X',destination='W')
        db.execute("UPDATE domain_vehicles SET data=? WHERE id='AK-204'",(json.dumps(v),))
        for k,a,b,m,h in [('X1','X','Y','flight',1),('X2','Y','Z','train',3),
                          ('X3','Z','W','bus',6),('X4','Y','Z','train',4),('X5','X','Y','flight',1.25)]:
            row=dict(v,id=k,origin=a,destination=b,mode=m,capacity=100,available_seats=100,
                     departure=(start+timedelta(hours=h)).isoformat(),
                     arrival=(start+timedelta(hours=h+1)).isoformat())
            db.execute('INSERT INTO domain_vehicles VALUES (?,?)',(k,json.dumps(row)))
    urls=[]
    def run(key):
        incident=client.post('/api/incidents',json={'event':{'type':'engine','asset_id':key}}).json()['incident_id']
        url='/api/incidents/'+incident
        urls.append(url)
        state=client.get(url).json()
        choice=next(o for o in state['options'] if o['approvable'] and o['groups'])
        result=client.post(url+'/decision',json={'action':'approve','option_id':choice['option_id'],'plan_version':1})
        assert result.status_code==200,result.text[:300]
        return result.json()['executed']['changes'][0]['leg_ids']
    assert run('AK-204')==['X1','X2','X3']
    assert run('X2')==['X1','X4','X3']
    note=client.get(urls[-1]).json()['notifications'][0]
    assert 'X5' in note['alternatives']
    change=dict(incident_id=urls[-1].split('/')[-1],passenger_id=note['passenger_id'],
                booking_id=note['booking_id'],vehicle_id='X5')
    assert client.post('/api/rebooking',json=change).status_code==200
    assert next(b for b in store.network_data()[1] if b['booking_id']==note['booking_id'])['leg_ids']==['X5','X4','X3']


def test_external_rollback(session,monkeypatch):
    from app import integrations
    client,store=session
    monkeypatch.setenv('SYNCRIA_TICKET_URL','https://tickets.invalid')
    monkeypatch.setenv('SYNCRIA_TICKET_TOKEN','fixture')
    called=[]
    def fake(method,url,token,json,headers):
        called.append((url.split('/')[-1],json['reference']))
        if len(called)==2:
            raise TimeoutError
        return dict(reference=json['reference'],status='confirmed' if url.endswith('issue') else 'voided',
                    pnr='ABC',ticket_id='001')
    monkeypatch.setattr(integrations,'request',fake)
    before=store.network_data()
    incident=client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    response=client.post('/api/incidents/'+incident+'/decision',json=dict(action='approve',option_id='B'))
    assert response.status_code==409
    assert store.get(incident)['status']=='manual_review'
    assert store.network_data()==before
    assert called[2:]==[('void',called[1][1]),('void',called[0][1])]


def test_history_and_alerts(session,monkeypatch):
    from app import delivery, incident_memory
    client,store=session
    saved=[]
    def graph(tool,**args):
        if tool=='remember':
            saved.append({'text':args['text']})
        return 'responded',dict(turns=saved)
    monkeypatch.setattr(incident_memory,'call',graph)
    monkeypatch.setenv('SYNCRIA_CHANNELS','email,push,sms')
    def create():
        return '/api/incidents/'+client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    state=client.post(create()+'/decision',json=dict(action='approve',option_id='B')).json()
    assert state['memory']['write']=='responded'
    later=client.get(create()).json()
    assert later['memory']['source']=='graphify'
    assert later['options'][1]['learning']['applied']>0
    with store.connect() as db:
        passenger=state['notifications'][0]['passenger_id']
        for channel in ['push','sms']:
            db.execute('INSERT INTO alert_contacts VALUES (?,?,?,1)',(passenger,channel,'trusted'))
    sent=[]
    def submit(ref,channel,dest,lang):
        sent.append(channel)
        return ref
    monkeypatch.setattr(delivery,'submit',submit)
    delivery.schedule(store,state)
    delivery.drain(store,lambda p:'trusted',10000)
    assert sent.count('email')==len(state['notifications'])
    assert sent.count('sms')==sent.count('push')==1
    with store.connect() as db:
        ref=db.execute("SELECT ref FROM notification_delivery_status WHERE channel='email'").fetchone()[0]
    monkeypatch.setenv('SYNCRIA_RECEIPT_TOKEN','x'*32)
    assert client.post('/api/alerts/receipt',headers={'Authorization':'Bearer '+'x'*32},
                       json=dict(reference=ref,status='bounced')).json()['updated']


def test_observations(session):
    from app.telephone import selection
    client,store=session
    assert selection({'SpeechResult':'uno dos tres'},'code','es')=='123'
    assert selection({'SpeechResult':'உறுதி'},'confirm','ta')=='1'
    assert selection({'SpeechResult':'पुष्टि'},'confirm','hi')=='1'
    pair=dict(language='en',accent='sample',noise_db=68,reference='change train',transcript='change plane')
    assert client.post('/api/field/voice',json=pair).json()['value']==.5
    assert client.post('/api/field/crowd',json=dict(manual=20,detected=19,capacity=30,zone='A')).json()['value']==1
    with store.connect() as db:
        assert 'change' not in db.execute("SELECT details FROM field_samples WHERE kind='voice'").fetchone()[0]


def test_provider_sync(session,monkeypatch,tmp_path):
    from datetime import timezone
    client,store=session
    path=tmp_path/'map.json'
    path.write_text('{"flight":{"XY":"AK-204"}}')
    monkeypatch.setenv('SYNCRIA_SERVICE_MAP',str(path))
    monkeypatch.setenv('SYNCRIA_FLIGHT_FEED_TOKEN','f'*32)
    now=datetime.now(timezone.utc)
    def report(offset,seats):
        return client.post('/api/telemetry/flight',headers={'Authorization':'Bearer '+'f'*32},
            json=dict(service_id='XY',event_id=str(offset),observed_at=(now+timedelta(seconds=offset)).isoformat(),
                      inventory=dict(departure=(now+timedelta(hours=1)).isoformat(),arrival=(now+timedelta(hours=3)).isoformat(),
                                     capacity=200,available_seats=seats),status='delayed',delay_minutes=30)).json()
    assert 'incident_id' in report(0,8)
    assert 'ignored' in report(-10,99)
    assert next(v for v in store.network_data()[0] if v['id']=='AK-204')['available_seats']==8


def test_policy_changes(session,monkeypatch,tmp_path):
    from pathlib import Path
    client,_=session
    path=tmp_path/'operator_rules.yaml'
    monkeypatch.setenv('SYNCRIA_RULES_FILE',str(path))
    def create(rate,window):
        path.write_text(Path('operator_rules.example.yaml').read_text().replace('approved_by: null','approved_by: fixture')
            .replace('hour: 15','hour: '+str(rate)).replace('minutes: 120','minutes: '+str(window)))
        response=client.post('/api/incidents',json=dict(event=dict(type='engine',asset_id='AK-204')))
        assert response.status_code==202
        return client.get('/api/incidents/'+response.json()['incident_id']).json()['options'][0]
    first=create(10,30)
    second=create(45,360)
    assert first['cost_usd']<second['cost_usd']
    assert first['confidence']>second['confidence']


def test_retry_backoff(monkeypatch):
    from app import integrations
    import httpx
    sleeps=[]
    def send(*args,**kwargs):
        if len(sleeps)<2:
            raise httpx.ConnectTimeout('offline')
        return httpx.Response(200,json=[],request=httpx.Request('GET','https://fixture.invalid'))
    monkeypatch.setattr(integrations.httpx,'request',send)
    monkeypatch.setattr(integrations.time,'sleep',sleeps.append)
    assert integrations.request('GET','https://fixture.invalid','test')==[]
    assert sleeps==[.25,.5]


def test_delivery_retry_optout(session,monkeypatch):
    from app import delivery
    client,store=session
    monkeypatch.setenv('SYNCRIA_CHANNELS','email')
    state=dict(id='fixture',plan_version=1,notifications=[dict(passenger_id='P1',language='ta')])
    delivery.schedule(store,state)
    def fail(*args):
        raise TimeoutError
    monkeypatch.setattr(delivery,'submit',fail)
    delivery.drain(store,lambda p:'test@example.invalid')
    assert client.get('/api/incidents/fixture/delivery').json()[0]['status']=='retry'
    with store.connect() as db:
        db.execute('UPDATE notification_delivery_status SET due=0')
        db.execute("INSERT INTO alert_contacts VALUES ('P1','email','',0)")
    delivery.drain(store,lambda p:'test@example.invalid')
    assert client.get('/api/incidents/fixture/delivery').json()[0]['status']=='opted_out'
