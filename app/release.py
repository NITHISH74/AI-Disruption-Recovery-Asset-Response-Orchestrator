"""Production startup checks. Never include environment values in diagnostics."""
from pathlib import Path
import json
import hashlib
from urllib.parse import urlsplit
from psycopg.conninfo import conninfo_to_dict

ROOT=Path(__file__).resolve().parents[1]


def configuration_errors(env):
    issues=[]
    for key,required in [('APP_ENV','production'),('DB_BACKEND','supabase'),
                         ('CHECKPOINTER','postgres'),('SECURE_COOKIES','1'),
                         ('REQUIRE_CONTROLLER_LOGIN','1')]:
        if env.get(key)!=required:
            issues.append(f'Set {key}={required}')
    for name in ('ENABLE_LEGACY_FLOW','REFRESH_DEMO_SCHEDULE'):
        if env.get(name,'0')!='0':
            issues.append('Disable '+name)
    for name in ('DEMO_SCHEDULE_DATE','CONTROLLER_PASSWORD'):
        if env.get(name):
            issues.append('Remove '+name+' from the production environment')
    for key in ('SUPABASE_ANON_KEY','SUPABASE_SERVICE_ROLE_KEY','CONTROLLER_EMAIL'):
        if not env.get(key,'').strip():
            issues.append('Missing '+key)
    if env.get('SUPABASE_ANON_KEY') and env.get('SUPABASE_ANON_KEY')==env.get('SUPABASE_SERVICE_ROLE_KEY'):
        issues.append('Separate client and service credentials')
    signing=env.get('PASSENGER_SIGNING_KEY','')
    if len(signing.encode())<32 or len(set(signing))<10:
        issues.append('Set PASSENGER_SIGNING_KEY to a random secret of at least 32 bytes')
    try:
        cfg=conninfo_to_dict(env.get('DATABASE_URL',''))
        if not cfg.get('host') or '6543' in cfg.get('port','5432').split(','):
            issues.append('Use a direct or session-mode DATABASE_URL instead of the transaction pooler')
    except Exception:
        issues.append('Invalid DATABASE_URL')
    for endpoint in [env.get('SUPABASE_URL',''),*(u.strip() for u in env.get('ALLOWED_ORIGINS','').split(',') if u.strip())]:
        try:
            url=urlsplit(endpoint)
            if (url.scheme!='https' or not url.hostname or url.username or url.password or
                    '*' in endpoint or url.path not in ('','/') or url.query or url.fragment):
                raise ValueError
            _=url.port
        except ValueError:
            issues.append('Use explicit HTTPS origins for SUPABASE_URL and ALLOWED_ORIGINS')
    try:
        if not 1<=int(env.get('APPROVAL_TIMEOUT_SECONDS','1800'))<=86400:
            raise ValueError
    except ValueError:
        issues.append('Invalid APPROVAL_TIMEOUT_SECONDS')
    return issues


def verify_assets(root=ROOT):
    lock=json.loads((root/'scripts/perception.json').read_text())
    for name,digest in lock.items():
        with (root/'.cache/perception'/name).open('rb') as handle:
            if hashlib.file_digest(handle,'sha256').hexdigest()!=digest:
                raise ValueError('Model checksum mismatch for '+name)
    return len(lock)


def validate_startup(env):
    mode=env.get('APP_ENV','development')
    if mode not in ('development','test','production'):
        raise RuntimeError('Invalid APP_ENV')
    if mode=='production':
        issues=configuration_errors(env)
        if issues:
            raise RuntimeError('Production configuration rejected. '+' | '.join(issues))
        verify_assets()


def postgres_ready(connection):
    row=connection.execute("""SELECT
        to_regclass('syncria_checkpoints.checkpoints') IS NOT NULL,
        to_regclass('public.execution_results') IS NOT NULL,
        to_regprocedure('public.syncria_execute_plan(text,text)') IS NOT NULL,
        to_regprocedure('public.syncria_rebook(text,text,text,text)') IS NOT NULL,
        to_regclass('public.incident_outcomes') IS NOT NULL""").fetchone()
    return bool(row and all(row))
