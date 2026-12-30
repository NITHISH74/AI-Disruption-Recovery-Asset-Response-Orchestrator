import json
import pytest
from datetime import datetime, timedelta, timezone

from test_phase4_perception import session


@pytest.mark.parametrize('stale',[False,True])
def test_multileg_recovery_and_crowd_dispatch(session, monkeypatch, stale):
    client, store = session
    monkeypatch.setenv('CROWD_DENSITY_ENABLED','1')
    only = 'AK-204'
    with store.connect() as db:
        source = json.loads(db.execute('SELECT data FROM domain_vehicles WHERE id=?',(only,)).fetchone()[0])
        start = datetime.fromisoformat(source['departure'])
        source.update(origin='TEST-A',destination='TEST-C')
        db.execute('UPDATE domain_vehicles SET data=? WHERE id=?',(json.dumps(source),only))
        for key,origin,destination,mode,departure,arrival in [
            ('TEST-1','TEST-A','TEST-B','flight',1,2),
            ('TEST-2','TEST-B','TEST-C','train',3,4),
        ]:
            service=dict(source,id=key,origin=origin,destination=destination,mode=mode,
                         departure=(start+timedelta(hours=departure)).isoformat(),
                         arrival=(start+timedelta(hours=arrival)).isoformat(),
                         capacity=60,available_seats=60)
            db.execute('INSERT INTO domain_vehicles VALUES (?,?)',(key,json.dumps(service)))
    incident=client.post('/api/incidents',json={'event':{'type':'engine','asset_id':only}}).json()['incident_id']
    url='/api/incidents/'+incident
    pending=client.get(url).json()
    option=next(o for o in pending['options'] if o['approvable'] and any(g.get('leg_ids') for g in o['groups']))
    reading=dict(incident_id=incident,zone='center',count=30,percent=150,status='High',
                 timestamp=datetime.now(timezone.utc).isoformat())
    assert client.post('/api/crowd',json=reading).status_code==200
    assert client.get('/api/crowd/'+incident).json()['density']['count']==30
    if stale:
        with store.connect() as db:
            vehicle=json.loads(db.execute("SELECT data FROM domain_vehicles WHERE id='TEST-2'").fetchone()[0])
            vehicle['available_seats']=0
            db.execute("UPDATE domain_vehicles SET data=? WHERE id='TEST-2'",(json.dumps(vehicle),))
    result=client.post(url+'/decision',json={'action':'approve','option_id':option['option_id'],'plan_version':1})
    if stale:
        assert result.status_code==409,result.text
        assert next(v for v in store.network_data()[0] if v['id']=='TEST-1')['available_seats']==60
        assert not store.get_notifications(incident)
        return
    assert result.status_code==200,result.text
    done=result.json()
    changes=done['executed']['changes']
    assert changes and all(c['leg_ids']==['TEST-1','TEST-2'] for c in changes)
    assert all(v['available_seats']==60-len(changes) for v in store.network_data()[0] if v['id'] in ['TEST-1','TEST-2'])
    assert done['notifications'][0]['leg_ids']==['TEST-1','TEST-2']
    assert 'High crowd' in done['work_orders'][0]['diagnosis']
    note=done['notifications'][0]
    scope={key:note[key] for key in ('booking_id','passenger_id')}
    assert client.get(url+'/alternatives',params=scope).json()=={'alternatives':[]}
    monkeypatch.setenv('VOICE_LOG_CONTENT','1')
    reply=client.post(url+'/voice',json={**scope,'language':'hi','text':'मेरी उड़ान कहाँ है?'})
    assert reply.status_code==200 and reply.json()['language']=='hi'
    assert 'TEST-1' in reply.json()['answer'] and 'TEST-2' in reply.json()['answer']
    assert any('मेरी उड़ान' in row['message'] and 'TEST-2' in row['message'] for row in store.get(incident)['logs'])


def test_staffing_order_requires_reported_physical_asset(session):
    client,store=session
    event=dict(type='crew_noshow', asset_id='AK-207', physical_asset_id='RW-17R')
    response=client.post('/api/incidents',json={'event':event})
    assert response.status_code==202
    url='/api/incidents/'+response.json()['incident_id']
    assert client.get(url).json()['triage']['requires_order']
    done=client.post(url+'/decision',json={'action':'approve','option_id':'A','plan_version':1})
    assert done.status_code==200,done.text
    assert done.json()['work_orders'][0]['asset']=='RW-17R'
    assert client.post('/api/incidents',json={'event':{**event,'physical_asset_id':'unknown'}}).status_code==422
