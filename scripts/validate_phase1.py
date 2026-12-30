"""Disposable PostgreSQL + PostgREST validation. No .env or remote database access."""
import concurrent.futures
import os
from pathlib import Path
import secrets
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from types import SimpleNamespace

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def tls_fixture(data):
    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'localhost')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
            .sign(key, hashes.SHA256()))
    (data/'server.crt').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (data/'server.key').write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (data/'server.key').chmod(0o600)


def run():
    binaries = {name:shutil.which(name) for name in ('initdb','pg_ctl','postgrest')}
    if not all(binaries.values()):
        raise SystemExit('Put initdb, pg_ctl and postgrest on PATH.')
    with tempfile.TemporaryDirectory(prefix='phase1-', dir=ROOT/'.venv') as tmp:
        base = Path(tmp)
        data = base/'cluster'
        password = secrets.token_hex(24)
        (base/'pw').write_text(password)
        pg, rest = port(), port()
        while rest == pg:
            rest = port()
        url = f'postgresql://postgres:{password}@127.0.0.1:{pg}/postgres'
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(
            ('GRAPHIFY_','PG','SUPABASE','PGRST','LLM_','CONTROLLER_','DATABASE_')) and not k.endswith('_API_KEY')}
        env.update(SYNCRIA_FIXTURES=str(base),APP_ENV='test',PYTHON_DOTENV_DISABLED='1', ENABLE_FORECAST='0', ENABLE_WEATHER='0',
                   ENABLE_LEGACY_FLOW='0', REFRESH_DEMO_SCHEDULE='0', DEMO_SCHEDULE_DATE='',
                   CHECKPOINTER='postgres', DB_BACKEND='supabase', DATABASE_URL=url,
                   REQUIRE_CONTROLLER_LOGIN='1', CONTROLLER_EMAIL='ops@example.invalid',
                   PASSENGER_SIGNING_KEY=secrets.token_hex(32), NO_PROXY='127.0.0.1',
                   PGRST_DB_URI=url, PGRST_DB_ANON_ROLE='service_role',
                   PGRST_SERVER_HOST='127.0.0.1', PGRST_SERVER_PORT=str(rest),
                   PGRST_DB_POOL='16', PGRST_LOG_LEVEL='error')
        subprocess.run([binaries['initdb'],'-D',data,'-U','postgres','-E','UTF8','--locale=C',
                        '--no-sync','--auth=scram-sha-256','--pwfile',base/'pw'],
                       env=env, check=True, stdout=subprocess.DEVNULL)
        tls_fixture(data)
        ctl = [binaries['pg_ctl'],'-D',data,'-w']
        subprocess.run(ctl+['-l',base/'pg.log','-o',f'-h 127.0.0.1 -p {pg} -c ssl=on','start'],
                       env=env, check=True)
        try:
            with psycopg.connect(url, sslmode='require') as db:
                db.execute('CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role BYPASSRLS')
                for script in ('schema','seed','phase3','phase4','phase6','phase61','deploy/telephone','deploy/operational'):
                    db.execute((ROOT/(script+'.sql')).read_text(encoding='utf-8'))
                db.execute('GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role; '
                           'GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO service_role')
            with psycopg.connect(url,sslmode='require',autocommit=True) as db:
                for line in (ROOT/'deploy/indexes.sql').read_text().splitlines():
                    if line.startswith('CREATE INDEX'):
                        db.execute(line)
                assert db.execute("SELECT count(*) FROM pg_indexes WHERE schemaname='public' AND left(indexname,4)='syn_'").fetchone()[0]>=17
            with psycopg.connect(url,sslmode='require') as db:
                seed_demo=(ROOT/'scripts/add_demo_data.sql').read_text(encoding='utf-8').removeprefix('\ufeff')
                seed_demo=seed_demo[seed_demo.index('BEGIN;')+len('BEGIN;'):seed_demo.rindex('COMMIT;')]
                db.execute(seed_demo)
                db.execute("UPDATE vehicles SET dep_at=dep_at-interval '1 day',arr_at=arr_at-interval '1 day',available_seats=42 WHERE id='DEMO7-SVC-001'")
                db.execute("UPDATE crew SET duty_start=duty_start-interval '1 day' WHERE id='DEMO7-CREW-001'")
                db.execute(seed_demo)
                assert db.execute("""SELECT available_seats,dep_at>(now() AT TIME ZONE 'UTC')::date,
                    dep_at-duty_start=interval '2 hours' FROM vehicles,crew
                    WHERE vehicles.id='DEMO7-SVC-001' AND crew.id='DEMO7-CREW-001'""").fetchone()==(42,True,True)
                db.rollback()
            server = subprocess.Popen([binaries['postgrest']], cwd=base, env=env)
            try:
                with httpx.Client(trust_env=False) as client:
                    for _ in range(100):
                        if server.poll() is not None:
                            raise RuntimeError('PostgREST startup failed')
                        try:
                            if client.get(f'http://127.0.0.1:{rest}/vehicles?limit=1').is_success:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.1)
                    else:
                        raise RuntimeError('PostgREST did not become ready')
                for stage, expected in [('commit',73),('recover',0),('production',0)]:
                    worker = subprocess.run([sys.executable,__file__,stage],cwd=ROOT,env=env,timeout=180)
                    if worker.returncode != expected:
                        raise RuntimeError(f'{stage} failed, worker exit {worker.returncode}')
            finally:
                server.terminate()
                server.wait(timeout=10)
        finally:
            subprocess.run(ctl+['-m','fast','stop'],env=env,check=True)


def worker(stage):
    from fastapi.testclient import TestClient
    from postgrest import SyncPostgrestClient
    from unittest.mock import patch
    from app import store
    if (urlsplit(os.environ['DATABASE_URL']).hostname!='127.0.0.1' or
            os.environ['DATABASE_URL']!=os.environ['PGRST_DB_URI'] or
            os.environ.get('PYTHON_DOTENV_DISABLED')!='1'):
        raise SystemExit('Disposable validation database required')
    if stage=='production':
        os.environ.update(APP_ENV='production',SECURE_COOKIES='1',SUPABASE_URL='https://local.example.invalid',
                          SUPABASE_ANON_KEY='fixture-public',SUPABASE_SERVICE_ROLE_KEY='fixture-server',
                          ALLOWED_ORIGINS='',CONTROLLER_PASSWORD='')
        directory=Path(os.environ['SYNCRIA_FIXTURES'])
        rules=directory/'rules.yaml'
        rules.write_text((ROOT/'operator_rules.example.yaml').read_text().replace('approved_by: null','approved_by: disposable'))
        mapping=directory/'map.json'
        mapping.write_text('{"flight":{"AK-204":"AK-204"}}')
        os.environ.update(SYNCRIA_RULES_FILE=str(rules),SYNCRIA_SERVICE_MAP=str(mapping),
                          SYNCRIA_TICKET_URL='https://tickets.invalid',SYNCRIA_TICKET_TOKEN='fixture')
        from app import integrations
        def mock_issue(method,url,token,**kwargs):
            ref=kwargs['json']['reference']
            return dict(reference=ref,status='confirmed',ticket_id=ref,pnr='fixture')
        integrations.request=mock_issue
        with psycopg.connect(os.environ['DATABASE_URL'],sslmode='require') as db:
            db.execute("UPDATE crew SET duty_start=now(), duty_limit_hours=10 WHERE id IN (SELECT crew_id FROM crew_assignments WHERE vehicle_id='AK-204')")
            db.execute("UPDATE vehicles SET status='scheduled', dep_at=now()+interval '30 minutes',arr_at=now()+interval '90 minutes' WHERE id='AK-204'")
    api = SyncPostgrestClient('http://127.0.0.1:'+os.environ['PGRST_SERVER_PORT'])
    with patch.object(store,'make_store',return_value=store.SupabaseStore(api)):
        from app import main
    # Auth service is tested separately. The HTTP, role and database paths are real.
    from unittest.mock import MagicMock
    traveler = SimpleNamespace(id='test-user',email='user@example.invalid',
                               email_confirmed_at=True,app_metadata={})
    def identity(_,token):
        if token=='traveler': return traveler
        return SimpleNamespace(email='ops@example.invalid' if token=='ops' else 'staff@example.invalid',
                               email_confirmed_at=True,app_metadata={'syncria_role':token})
    main.verified_user = identity
    api.auth = MagicMock()
    api.auth.admin.get_user_by_id.return_value.user = traveler
    api.auth.admin.update_user_by_id.side_effect = lambda _,data:traveler.app_metadata.update(data['app_metadata'])
    client = TestClient(main.app)
    headers = {'Authorization':'Bearer ops'}
    assert client.get('/health').status_code==200
    from app import telephone
    scope=['fixture-incident','fixture-passenger','fixture-booking',1]
    code=telephone.issue_code(main.store,scope,main.signature)
    digest=main.signature('phone:'+code)
    assert telephone.claim(main.store,digest,'fixture-call')==scope
    assert telephone.claim(main.store,digest,'different-call',consume=True) is None
    assert telephone.claim(main.store,digest,'fixture-call',consume=True)==scope
    assert telephone.claim(main.store,digest,'fixture-call',consume=True) is None

    assert client.get('/api/metrics',headers=headers).headers['cache-control']=='no-store'
    if stage=='production':
        secure=TestClient(main.app,base_url='https://testserver')
        assert secure.get('/health').json()=={'status':'ok'}
        assert secure.get('/docs').status_code==404
        assert secure.get('/api/incidents').status_code==401
        with patch('supabase.create_client') as create_client:
            create_client.return_value.auth.sign_in_with_password.return_value=SimpleNamespace(
                user=identity(None,'ops'),session=SimpleNamespace(access_token='ops'))
            login=secure.post('/api/login',json={'email':'ops@example.invalid','password':'fixture'})
        assert login.status_code==200 and 'token' not in login.json()
        cookie=login.headers['set-cookie'].lower()
        assert all(k in cookie for k in ('httponly','secure','samesite=strict'))
        assert secure.get('/api/session').json()['production']
        assert secure.post('/api/watches').status_code==403
        assert secure.post('/api/incidents',json={'event':{'type':'storm','source':'chaos_console'}}).status_code==422
        from datetime import datetime, timezone
        os.environ['SYNCRIA_FLIGHT_FEED_TOKEN']='fixture-telemetry-credential-only'
        feed_auth={'Authorization':'Bearer '+os.environ['SYNCRIA_FLIGHT_FEED_TOKEN']}
        report=dict(event_id='flight-delay-1',service_id='AK-204',status='delayed',delay_minutes=45,
                    observed_at=datetime.now(timezone.utc).isoformat())
        response=secure.post('/api/telemetry/flight',json=report,headers=feed_auth)
        assert response.status_code==202,response.status_code
        url='/api/incidents/'+response.json()['incident_id']
        current=secure.get(url).json()
        assert current['status']=='awaiting_approval'
        assert secure.post(url+'/decision',json=dict(action='approve',option_id='A',plan_version=999)).status_code==409
        with psycopg.connect(os.environ['DATABASE_URL'],sslmode='require') as db:
            db.execute("UPDATE vehicles SET dep_at=dep_at+interval '10 minutes' WHERE id='AK-204'")
        eligible=next(o for o in current['options'] if o['approvable'])
        stale=secure.post(url+'/decision',json=dict(action='approve',option_id=eligible['option_id'],plan_version=1))
        assert stale.status_code==409 and main.load(current['id'])['status']=='expired',stale.status_code
        assert not main.store.execution_result(current['id'],1)
        fresh=secure.post(url+'/review').json()
        assert fresh['status']=='awaiting_approval' and fresh['plan_version']==2
        committed=secure.post(url+'/decision',json=dict(action='approve',option_id='A',plan_version=2))
        assert committed.status_code==200 and committed.json()['status']=='done',committed.status_code
        assert not committed.json()['work_orders']
        assert len(main.store.audit_data(current['id'])['executions'])==1
        print('Production startup, secure session, stale timetable rollback and fresh approval passed',flush=True)
        os.environ['CROWD_DENSITY_ENABLED']='1'
        with psycopg.connect(os.environ['DATABASE_URL'],sslmode='require') as db:
            db.execute("INSERT INTO hubs(id,name,city,type) VALUES ('TA','A','A','airport'),('TB','B','B','airport'),('TC','C','C','airport'),('TD','D','D','station')")
            db.execute("UPDATE vehicles SET from_hub='TA',to_hub='TC',status='scheduled',dep_at=now()+interval '30 minutes',arr_at=now()+interval '90 minutes' WHERE id='AK-203'")
            db.execute('''INSERT INTO vehicles(id,mode,no,from_hub,to_hub,dep_at,arr_at,capacity,available_seats)
                VALUES ('T1','flight','1','TA','TB',now()+interval '2 hours',now()+interval '3 hours',120,120),
                       ('T2','train','2','TB','TD',now()+interval '4 hours',now()+interval '5 hours',120,120),
                       ('T3','bus','3','TD','TC',now()+interval '6 hours',now()+interval '7 hours',120,120),
                       ('T4','train','4','TB','TD',now()+interval '4 hours 15 minutes',now()+interval '5 hours 10 minutes',120,120)''')
            db.execute("INSERT INTO crew_assignments(crew_id,vehicle_id,role) SELECT c.id,v,'driver' FROM (SELECT id FROM crew WHERE duty_start>=now()-interval '10 minutes' LIMIT 1) c CROSS JOIN unnest(ARRAY['T1','T2','T3','T4']) v")
        response=secure.post('/api/incidents',json={'event':{'type':'engine','source':'controller','asset_id':'AK-203'}})
        multi=response.json()['incident_id']
        route='/api/incidents/'+multi
        proposed=secure.get(route).json()
        option=next(o for o in proposed['options'] if o['approvable'] and any(g.get('leg_ids') for g in o['groups']))
        reading=dict(incident_id=multi,zone='center',count=15,percent=150,status='High',timestamp=datetime.now(timezone.utc).isoformat())
        assert secure.post('/api/crowd',json=reading).status_code==200
        response=secure.post(route+'/decision',json=dict(action='approve',option_id=option['option_id'],plan_version=1))
        assert response.status_code==200,response.text[:160]
        changes=response.json()['executed']['changes']
        assert changes and all(c['leg_ids']==['T1','T2','T3'] for c in changes)
        with psycopg.connect(os.environ['DATABASE_URL'],sslmode='require') as db:
            assert db.execute("SELECT available_seats FROM vehicles WHERE id IN ('T1','T2','T3')").fetchall()==[(120-len(changes),)]*3
        assert len(response.json()['executed']['tickets'])==len(changes)*3
        response=secure.post('/api/incidents',json={'event':{'type':'engine','source':'controller','asset_id':'T2'}})
        route='/api/incidents/'+response.json()['incident_id']
        proposed=secure.get(route).json()
        option=next(o for o in proposed['options'] if o['approvable'] and o['groups'])
        response=secure.post(route+'/decision',json=dict(action='approve',option_id=option['option_id'],plan_version=1))
        assert response.status_code==200,response.text[:160]
        updated=response.json()['executed']['changes']
        assert len(updated)==len(changes) and all(c['leg_ids']==['T1','T4','T3'] for c in updated)
        with psycopg.connect(os.environ['DATABASE_URL'],sslmode='require') as db:
            from psycopg.types.json import Jsonb
            ids=[c['booking_id'] for c in updated]
            assert all(c['to_vehicle']=='T4' for c in updated)
            assert db.execute("SELECT DISTINCT vehicle_id,rebooked_to_vehicle_id FROM bookings WHERE id=ANY(%s)",(ids,)).fetchall()==[('T1','T4')]
            state={'created_at':datetime.now(timezone.utc).isoformat(),'plan_version':1,
                   'event':{'type':'engine','duration_h':1},'impact':{'affected_vehicles':['T4']},
                   'options':[{'option_id':'B','cancel_ids':['T4'],'groups':[]}]}
            db.execute("INSERT INTO incidents(id,status,state) VALUES ('QA-UNGROUPED','awaiting_approval',%s)",(Jsonb(state),))
            db.execute("INSERT INTO decisions(incident_id,action,option_id,plan_version) VALUES ('QA-UNGROUPED','approve','B',1)")
            ungrouped=db.execute("SELECT public.syncria_execute_plan('QA-UNGROUPED','B')").fetchone()[0]['changes']
            assert {c['booking_id'] for c in ungrouped}==set(ids)
            assert all(c['from_vehicle']=='T4' and c['to_vehicle'] is None for c in ungrouped)
            db.rollback()
        print('Mixed-mode PostgreSQL itinerary and middle-leg exchange passed',flush=True)

        main.store.pool.close()
        main.graph.checkpointer.conn.close()
        return
    def create(kind):
        r = client.post('/api/incidents',headers=headers,json={'event':{'type':kind}})
        assert r.status_code == 202, r.status_code
        incident = r.json()['incident_id']
        assert main.load(incident)['status']=='awaiting_approval'
        return incident

    def decide(incident,option):
        return client.post(f'/api/incidents/{incident}/decision',headers=headers,
                           json={'action':'approve','option_id':option,'plan_version':1})

    if stage=='commit':
        stale = create('storm')
        proposal=main.load(stale)['options'][1]
        target=proposal['groups'][0]['vehicle_id']
        with psycopg.connect(os.environ['DATABASE_URL']) as db:
            seats=db.execute('SELECT available_seats FROM vehicles WHERE id=%s',(target,)).fetchone()[0]
            db.execute('UPDATE vehicles SET available_seats=0 WHERE id=%s',(target,))
        before=main.store.network_data()
        response=decide(stale,'B')
        assert response.status_code==409 and main.load(stale)['status']=='expired',response.status_code
        assert before==main.store.network_data()
        assert not main.store.audit_data(stale)['executions']
        with psycopg.connect(os.environ['DATABASE_URL']) as db:
            db.execute('UPDATE vehicles SET available_seats=%s WHERE id=%s',(seats,target))
        print('Concurrent inventory change rolled back without a partial execution',flush=True)
        incident = create('storm')
        def crash(state,option,result):
            expected={bid:g['vehicle_id'] for g in option['groups'] for bid in g['booking_ids']}
            assert expected and expected=={c['booking_id']:c['to_vehicle'] for c in result['changes']}
            os._exit(73)  # Simulate process death immediately after RPC commit.
        main.record_execution = crash
        decide(incident,'B')
        raise AssertionError('Execution did not reach commit')

    incident, = list(main.store.pending_ids())
    state = main.load(incident)
    assert state['status']=='executing' and not main.store.get_notifications(incident)
    inventory = main.store.network_data()
    assert any(b['status']=='rebooked' for b in inventory[1])
    order=main.store.execution_result(incident,1)['work_order']
    assert order['team']=='Airfield operations' and order['eta']=='2.25h'
    assert main.store.list_orders()[0]['diagnosis']==order['diagnosis']
    # Simulate a second failure after only the first message batch is stored.
    write = main.store.add_notifications
    def partial(incident, notes):
        write(incident, notes[:10])
        raise RuntimeError('simulated delivery interruption')
    with patch.object(main.store,'add_notifications',partial), patch.object(main.logging,'exception') as failure:
        main.recover_pending()
        failure.assert_called_once()
    assert len(main.store.get_notifications(incident))==10
    main.recover_pending()
    main.recover_pending()
    assert inventory == main.store.network_data()
    state = main.load(incident)
    assert state['status']=='done'
    notes = state['notifications']
    assert len(notes)==len(set(state['impact']['passenger_ids']))>0
    assert len(main.store.audit_data(incident)['executions'])==1
    print('Restart, inventory and replay OK. Initial messages:',len(notes),flush=True)
    note = next(n for n in notes if n['alternatives'])
    scope = {k:note[k] for k in ('passenger_id','booking_id')}
    passenger = {'Authorization':'Bearer traveler'}
    onboard='/api/passenger/onboard'
    os.environ['ENABLE_PASSENGER_ONBOARDING']='1'
    assert client.post(onboard,headers=passenger,json=scope).status_code==403
    api.table('passengers').update({'contact':traveler.email}).eq('id',scope['passenger_id']).execute()
    assert client.post(onboard,headers=passenger,json={**scope,'booking_id':'wrong'}).status_code==403
    assert client.post(onboard,headers=passenger,json=scope).status_code==200
    observer={'Authorization':'Bearer observer'}
    engineer={'Authorization':'Bearer maintenance'}
    assert client.get('/api/metrics').status_code==401
    assert client.get('/api/metrics',headers=passenger).status_code==403
    metrics=client.get('/api/metrics',headers=observer)
    assert metrics.json()['counts']['recovery.completed']==1
    assert client.get('/api/incidents',headers=observer).status_code==403
    assert client.post('/api/incidents',headers=engineer,json={'event':{'type':'storm'}}).status_code==403
    orders=client.get('/api/work_orders',headers=engineer).json()
    order_path='/api/work_orders/'+orders[0]['id']
    assert client.patch(order_path,headers=observer,json={'status':'in_progress'}).status_code==403
    assert client.patch(order_path,headers=engineer,json={'status':'in_progress'}).status_code==200
    print('Contact onboarding, maintenance, observer and monitoring checks OK',flush=True)
    path = f'/api/incidents/{incident}/passengers'
    assert client.get(path,headers=passenger,params=scope).json()['notifications']==[note]
    assert client.get(path,headers=passenger,params={**scope,'booking_id':'other'}).status_code==403
    assert client.get('/api/schedule',headers=passenger).status_code==403
    choice = {**scope,'vehicle_id':note['alternatives'][0],'incident_id':incident}
    assert client.post('/api/rebooking',headers=passenger,json=choice).status_code==200
    assert client.post('/api/rebooking',headers=passenger,json=choice).status_code==409
    print('Booking ownership and duplicate rebooking checks OK',flush=True)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        alarm=dict(event_id='signal-1',asset_id='S-12',alarm='signal_loss',severity='critical')
        assert client.post('/api/asset-health',headers=observer,json=alarm).status_code==403
        submitted=client.post('/api/asset-health',headers=headers,json=alarm)
        assert submitted.status_code==202,submitted.status_code
        incident=submitted.json()['incident_id']
        assert client.post('/api/asset-health',headers=headers,json=alarm).json()['duplicate']
        assert main.load(incident)['status']=='awaiting_approval'
        codes = list(pool.map(lambda option:decide(incident,option).status_code,'ABACBCAB'))
        assert codes.count(200)==1 and codes.count(409)==7, codes
        assert len(main.store.audit_data(incident)['executions'])==1
        assert 'Signal communication loss' in main.store.execution_result(incident,1)['work_order']['diagnosis']
        print('Asset health triage and contested approval:',codes,flush=True)
        def exercise(i):
            start=time.monotonic()
            incident=create('crew_noshow')
            result=decide(incident,'A')
            assert result.status_code==200 and result.json()['status']=='done'
            return time.monotonic()-start
        durations=sorted(pool.map(exercise,range(24)))
        print('24 full workflows, 8 clients. Median/p95/max seconds:',
              [round(x,3) for x in (statistics.median(durations),durations[22],durations[-1])])
    assert not list(main.store.pending_ids())
    with psycopg.connect(os.environ['DATABASE_URL']) as db:
        assert db.execute('SELECT count(*) FROM execution_results').fetchone()[0]==26
        assert db.execute('SELECT count(*) FROM syncria_checkpoints.checkpoints').fetchone()[0]==0
        assert db.execute('SELECT min(available_seats) FROM vehicles').fetchone()[0]>=0
        assert not db.execute("SELECT incident_id FROM notifications WHERE notification_kind='initial' GROUP BY incident_id,passenger_id,plan_version HAVING count(*)>1").fetchall()
    print('26 committed executions, nonnegative seats, no duplicate initial messages or retained checkpoints')
    main.store.pool.close()
    main.graph.checkpointer.conn.close()


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Assertions must be enabled')
    if len(sys.argv)==1:
        run()
    else:
        if not os.environ.get('PGRST_DB_URI','').startswith('postgresql://postgres:') or '@127.0.0.1:' not in os.environ['PGRST_DB_URI']:
            raise SystemExit('Only run via the disposable cluster harness')
        worker(sys.argv[1])
