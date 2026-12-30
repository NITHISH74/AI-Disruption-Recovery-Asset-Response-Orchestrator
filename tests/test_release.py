import json
import hashlib
import pytest
from datetime import datetime,timedelta,timezone
from fastapi.testclient import TestClient
from app import main
from app.store import SQLiteStore
from app.release import configuration_errors,verify_assets,validate_startup


def settings():
    return dict(APP_ENV='production',DB_BACKEND='supabase',CHECKPOINTER='postgres',
                DATABASE_URL='postgresql://db.internal:5432/postgres',SECURE_COOKIES='1',
                REQUIRE_CONTROLLER_LOGIN='1',SUPABASE_ANON_KEY='client',SUPABASE_SERVICE_ROLE_KEY='server',
                SUPABASE_URL='https://project.example',CONTROLLER_EMAIL='test@example.invalid',
                PASSENGER_SIGNING_KEY='0123456789abcdef'*3)


@pytest.mark.parametrize('key,value',[
    ('DB_BACKEND','sqlite'),('CHECKPOINTER','sqlite'),('SECURE_COOKIES','0'),
    ('REQUIRE_CONTROLLER_LOGIN','0'),('PASSENGER_SIGNING_KEY','a'*40),
    ('REFRESH_DEMO_SCHEDULE','1'),('DEMO_SCHEDULE_DATE','2026-01-01'),
    ('ALLOWED_ORIGINS','*'),('ALLOWED_ORIGINS','http://localhost:8000'),
    ('CONTROLLER_PASSWORD','fixture'),('ENABLE_LEGACY_FLOW','1'),
    ('DATABASE_URL','postgresql://db.internal:6543/postgres')])
def test_production_refuses_unsafe_settings(key,value):
    env=settings()
    assert not configuration_errors(env)
    env[key]=value
    with pytest.raises(RuntimeError):
        validate_startup(env)


def test_model_verification(tmp_path):
    assets=tmp_path/'.cache'/'perception'
    assets.mkdir(parents=True)
    (tmp_path/'scripts').mkdir()
    (tmp_path/'scripts'/'perception.json').write_text(json.dumps({'asset':hashlib.sha256(b'ok').hexdigest()}))
    (assets/'asset').write_bytes(b'ok')
    assert verify_assets(tmp_path)==1
    (assets/'asset').write_bytes(b'changed')
    with pytest.raises(ValueError):
        verify_assets(tmp_path)


def test_private_responses_and_cookie_scope(monkeypatch):
    monkeypatch.setattr(main,'PRODUCTION',True)
    monkeypatch.setenv('REQUIRE_CONTROLLER_LOGIN','1')
    client=TestClient(main.app)
    response=client.post('/api/login',json=dict(email='controller@syncria.ai',password='test-secret'))
    assert response.headers['cache-control']=='no-store'
    assert client.get('/api/session').status_code==200
    assert client.get('/api/session',headers={'Authorization':'Bearer invalid'}).status_code==401
    assert client.post('/api/incidents',headers={'sec-fetch-site':'cross-site'},json={}).status_code==403
    assert client.get('/health').json()=={'status':'ok'}
    assert client.post('/api/logout').status_code==200
    assert client.get('/api/session').status_code==401


def test_interrupted_analysis_requires_review(monkeypatch,tmp_path):
    monkeypatch.setenv('SYNCRIA_DB',str(tmp_path/'recover.db'))
    store=SQLiteStore()
    monkeypatch.setattr(main,'store',store)
    for status in ('active','replanning'):
        store.create(dict(id=status,status=status,event={'type':'signal'},
                          created_at=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()))
    main.recover_pending()
    for status in ('active','replanning'):
        assert store.get(status)['status']=='expired'
        assert not store.get_notifications(status)
