"""Read-only production gate. No schema setup, login, data writes or LLM calls."""
import argparse
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.release import configuration_errors,verify_assets,postgres_ready


def database_checks(env):
    import psycopg
    from supabase import create_client
    with psycopg.connect(env['DATABASE_URL'],connect_timeout=8,sslmode='require',
                         options='-c default_transaction_read_only=on -c statement_timeout=10000') as db:
        yield 'Execution functions and checkpoint tables',postgres_ready(db)
        yield 'Confirmed controller identity',db.execute(
            """SELECT count(*)=1 FROM auth.users WHERE lower(email)=lower(%s)
               AND email_confirmed_at IS NOT NULL AND deleted_at IS NULL
               AND (banned_until IS NULL OR banned_until<now())""",(env['CONTROLLER_EMAIL'],)).fetchone()[0]
        yield 'Public table row security',db.execute("""SELECT NOT EXISTS(
            SELECT FROM pg_class WHERE relnamespace='public'::regnamespace
            AND relkind IN ('r','p') AND NOT relrowsecurity)""").fetchone()[0]
        yield 'Restricted execution functions',db.execute("""SELECT NOT EXISTS(
            SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace AND proname LIKE 'syncria_%'
            AND (has_function_privilege('anon',oid,'EXECUTE') OR
                 has_function_privilege('authenticated',oid,'EXECUTE')))""").fetchone()[0]
        yield 'Upcoming scheduled inventory',db.execute("""SELECT EXISTS(
            SELECT FROM vehicles WHERE status='scheduled' AND dep_at>now())""").fetchone()[0]
        yield 'Valid seat counts and timetable',db.execute("""SELECT NOT EXISTS(
            SELECT FROM vehicles WHERE available_seats<0 OR available_seats>capacity
            OR arr_at IS NULL OR arr_at<=dep_at)""").fetchone()[0]
        if env.get('ENABLE_PASSENGER_ONBOARDING')=='1':
            yield 'Trusted passenger contacts populated and unique',db.execute("""SELECT
                count(*)>0 AND count(*)=count(DISTINCT nullif(lower(trim(contact)),''))
                FROM passengers""").fetchone()[0]
        # Check REST and direct SQL against the same snapshot of service IDs.
        ids=[row[0] for row in db.execute('SELECT id FROM vehicles ORDER BY id LIMIT 20')]
    api=create_client(env['SUPABASE_URL'],env['SUPABASE_SERVICE_ROLE_KEY'])
    result=api.table('vehicles').select('id').order('id').limit(20).execute().data
    yield 'REST access and schedule sample agreement',bool(ids) and ids==[row['id'] for row in result]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true',help='Also read the configured Supabase project')
    args=parser.parse_args()
    load_dotenv('.env')
    issues=configuration_errors(os.environ)
    for message in issues:
        print('BLOCK',message)
    if not issues:
        print('PASS Production settings')
    try:
        print('PASS Local model files',verify_assets())
    except (OSError,ValueError,KeyError):
        issues.append('assets')
        print('BLOCK Run python scripts/install_perception.py')
    if args.live:
        try:
            for title,ok in database_checks(os.environ):
                print('PASS' if ok else 'BLOCK',title)
                if not ok:
                    issues.append(title)
        except Exception as exc:
            print('BLOCK Read-only database check failed',type(exc).__name__)
            issues.append('database')
    else:
        print('SKIP Live data and access checks. Use --live for the full gate.')
    return 1 if issues else 0 if args.live else 2


if __name__=='__main__':
    raise SystemExit(main())
