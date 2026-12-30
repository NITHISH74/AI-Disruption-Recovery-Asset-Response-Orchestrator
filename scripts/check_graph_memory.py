"""Explicit live MCP smoke test. All incident and booking changes stay in temporary SQLite."""
import os
from pathlib import Path
import sys
import tempfile
import time
import uuid
from dotenv import dotenv_values
from fastapi.testclient import TestClient

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
settings = dotenv_values(root/'.env')
for key in ('GRAPHIFY_MCP_URL','GRAPHIFY_MCP_TOKEN','GRAPHIFY_REPOSITORY'):
    os.environ[key] = settings[key]
for key in list(os.environ):
    if key.endswith('_API_KEY') or key.startswith('SYNCRIA_'):
        del os.environ[key]
os.environ.update(PYTHON_DOTENV_DISABLED='1',APP_ENV='test',DB_BACKEND='sqlite',
    CHECKPOINTER='sqlite',SYNCRIA_DB=tempfile.mkdtemp()+'/smoke.db',ENABLE_WEATHER='0',
    ENABLE_FORECAST='0',CONTROLLER_EMAIL='test@example.invalid',CONTROLLER_PASSWORD=uuid.uuid4().hex,
    REQUIRE_CONTROLLER_LOGIN='1',ENABLE_LEGACY_FLOW='0')
from app import incident_memory, main

probe=sys.argv[1] if len(sys.argv)>1 else uuid.uuid4().hex[:12]
if len(probe)!=12 or not all(c in '0123456789abcdef' for c in probe):
    raise ValueError('Expected a verification ID')
incident_memory.PREFIX='Syncria verification '+probe+' '
print('Verification ID',probe,flush=True)
client=TestClient(main.app)
client.headers['Authorization']='Bearer '+client.post('/api/login',json={
    'email':os.environ['CONTROLLER_EMAIL'],'password':os.environ['CONTROLLER_PASSWORD']}).json()['token']

def create():
    result=client.post('/api/incidents',json={'event':{'type':'storm'}})
    result.raise_for_status()
    return '/api/incidents/'+result.json()['incident_id']

if len(sys.argv)==1:
    first=create()
    decision=client.post(first+'/decision',json={'action':'approve','option_id':'B'})
    decision.raise_for_status()
    state=decision.json()
    print(state['status'],'write graphify='+state['memory']['write'],flush=True)
    assert state['status']=='done' and state['memory']['write']=='responded'
for delay in (1,4,10):
    time.sleep(delay)
    state=client.get(create()).json()
    learned=next(o for o in state['options'] if o['option_id']=='B').get('learning',{})
    print('recall graphify='+state['memory']['graphify'],learned,flush=True)
    if state['memory']['source']=='graphify' and learned.get('applied'):
        break
else:
    raise RuntimeError('No Graphify confidence change')
