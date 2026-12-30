from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from app import incident_memory
from test_phase4_perception import session


@pytest.mark.parametrize('feed, fields',[
    ('flight',dict(service_id='AK-204',status='canceled')),
    ('train',dict(service_id='TR-1201',status='delayed',delay_minutes=90)),
    ('equipment',dict(asset_id='S-12',alarm='signal_loss',severity='critical')),
])
def test_feed_through_approval(session,monkeypatch,feed,fields):
    client,store=session
    token='test-feed-credential'*3
    monkeypatch.setenv(f'SYNCRIA_{feed.upper()}_FEED_TOKEN',token)
    calls=[]
    def graphify(tool,**args):
        calls.append((tool,args))
        return 'responded',{'facts':[]}
    monkeypatch.setattr(incident_memory,'call',graphify)

    path='/api/telemetry/'+feed
    now=datetime.now(timezone.utc)
    body=dict(event_id='one',observed_at=now.isoformat(),**fields)
    assert client.post(path,json=body).status_code==401
    auth={'Authorization':'Bearer '+token}
    assert client.post(path,headers=auth,json={**body,'observed_at':(now-timedelta(days=1)).isoformat()}).status_code==422
    before=store.network_data()
    created=client.post(path,headers=auth,json=body)
    assert created.status_code==202, created.text
    incident=created.json()['incident_id']
    assert client.post(path,headers=auth,json=body).json()=={'incident_id':incident,'duplicate':True}
    conflict=client.post(path,headers=auth,json={**body,'observed_at':(now+timedelta(seconds=1)).isoformat()})
    assert conflict.status_code==409
    assert store.network_data()==before
    details=client.get('/api/incidents/'+incident).json()
    assert details['status']=='awaiting_approval'
    assert details['event']['telemetry']['feed']==feed
    assert details['memory']['source']=='graphify'
    options={o['option_id']:o for o in details['options']}
    if feed=='flight':
        assert options['A']['approvable'] is False
        assert options['B']['cancel_ids']==['AK-204']
    option='B' if feed=='flight' else 'A'
    result=client.post(f'/api/incidents/{incident}/decision',json=dict(
        action='approve',option_id=option,plan_version=details['plan_version']))
    assert result.status_code==200,result.text
    state=result.json()
    assert state['notifications'] and state['status']=='done'
    assert bool(state['work_orders'])==(feed=='equipment')
    writes=[args['text'] for tool,args in calls if tool=='remember']
    assert len(writes)==1 and 'private' not in writes[0]
    if feed=='flight':
        assert state['executed']['changes'] and ' seated ' in writes[0]
    else:
        assert ' no-displacements ' in writes[0]
    assert any('write graphify=responded' in row['message'] for row in store.get(incident)['logs'])


def test_empty_graph_does_not_read_fallback(monkeypatch):
    monkeypatch.setattr(incident_memory,'call',lambda *a,**k:('responded',{'facts':[]}))
    def fallback(_):
        pytest.fail('Graphify returned an authoritative empty result')
    history,metadata=incident_memory.MemoryAgent().recall(SimpleNamespace(outcomes=fallback),'storm')
    assert history==[] and metadata['source']=='graphify'
