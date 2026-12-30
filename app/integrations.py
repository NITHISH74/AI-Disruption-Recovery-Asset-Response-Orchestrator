"""Durable integration records. Never keep a transaction open across network calls."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import time
import httpx

from .recovery import PlanConflict


@contextmanager
def records(store):
    local=store.name=='sqlite'
    with (store.connect() if local else store.pool.connection()) as db:
        def query(sql,*args):
            return db.execute(sql if local else sql.replace('?','%s'),args)
        yield query


def request(method,url,token,**kwargs):
    if not url.startswith('https://') or not token:
        raise ValueError('HTTPS gateway and credentials required')
    headers={'Authorization':'Bearer '+token,**kwargs.pop('headers',{})}
    for attempt in range(3):
        try:
            result=httpx.request(method,url,headers=headers,timeout=8,**kwargs)
            result.raise_for_status()
            return result.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code<500 and exc.response.status_code!=429 or attempt==2:
                raise
        except httpx.TransportError:
            if attempt==2:
                raise
        time.sleep(.25*2**attempt)


class TicketConflict(PlanConflict):
    pass


def ticket(store,state,option,commit,exchange=None):
    base=os.getenv('SYNCRIA_TICKET_URL','').rstrip('/')
    token=os.getenv('SYNCRIA_TICKET_TOKEN')
    if not option.get('groups') or not base and os.getenv('APP_ENV')!='production':
        return commit()
    if not token or not base.startswith('https://'):
        raise TicketConflict('Ticket gateway configuration required')
    incident=state['id']
    version=state['plan_version']
    def local_result():
        if exchange is None:
            return store.execution_result(incident,version)
        for note in store.get_notifications(incident):
            if (note.get('booking_id')==exchange.booking_id and note.get('kind')=='confirmation'
                    and note.get('plan_version',1)==version):
                return dict(status='confirmed')
    previous=local_result()
    if previous:
        if exchange is not None:
            raise PlanConflict('An exchange has already been confirmed')
        return previous
    if exchange is None:
        # The incident guard excludes concurrent maintenance until this call ends.
        # A surviving flag without an execution result needs reconciliation.
        store.save({**state,'ticketing_version':version})
    attempted=[]
    receipts=[]
    def mark(ref,status,receipt=None):
        with records(store) as q:
            q("""INSERT INTO ticket_journal VALUES (?,?,?,?) ON CONFLICT(ref)
                 DO UPDATE SET status=excluded.status,receipt=coalesce(excluded.receipt,ticket_journal.receipt)""",
              ref,incident,status,json.dumps(receipt) if receipt else None)
    try:
        for group in option['groups']:
            for booking in group['booking_ids']:
                for segment in group.get('leg_ids',[group['vehicle_id']]):
                    ref=hashlib.sha256(json.dumps([incident,version,booking,segment,'exchange' if exchange else 'recovery']).encode()).hexdigest()
                    payload=dict(reference=ref,booking_id=booking,service_id=segment,
                                 previous_legs=group.get('previous_legs',[]),segment_index=group.get('segment_index'))
                    mark(ref,'issuing')
                    attempted.append(ref)
                    receipt=request('POST',base+('/exchange' if exchange else '/issue'),token,json=payload,headers={'Idempotency-Key':ref})
                    if receipt.get('status')!='confirmed' or receipt.get('reference')!=ref or not all(
                        isinstance(receipt.get(k),str) and receipt[k].strip() for k in ('pnr','ticket_id')):
                        raise ValueError('Unconfirmed ticket')
                    record=dict(booking_id=booking,service_id=segment,pnr=receipt['pnr'],ticket_id=receipt['ticket_id'])
                    mark(ref,'confirmed',record)
                    receipts.append(record)
        ensure_current(store,state)
        result=commit()
    except Exception as exc:
        # A lost local commit response must never void a committed itinerary.
        try:
            result=local_result()
        except Exception:
            raise TicketConflict('Unknown commit outcome. Reconcile ticket journal manually.') from exc
        if not result:
            for ref in reversed(attempted):
                try:
                    response=request('POST',base+'/void',token,json={'reference':ref},
                                     headers={'Idempotency-Key':'void-'+ref})
                    if response.get('status') not in ('voided','absent'):
                        raise ValueError
                    mark(ref,'voided')
                except Exception:
                    try:
                        mark(ref,'reconcile')
                    except Exception:
                        import logging
                        logging.exception('Ticket journal unavailable for compensation %s',ref)
            raise TicketConflict('Ticketing failed. Review journal and compensation before replanning.') from exc
    return result if exchange else {**result,'tickets':receipts}


def mapped(feed,report):
    path=os.getenv('SYNCRIA_SERVICE_MAP')
    if not path:
        if os.getenv('APP_ENV')=='production':
            raise ValueError('Service mapping required')
        return report
    field='asset_id' if feed=='equipment' else 'service_id'
    lookup=json.loads(Path(path).read_text(encoding='utf8'))
    internal=lookup.get(feed,{}).get(getattr(report,field))
    if not internal:
        raise ValueError('Unmapped provider ID')
    return type(report).model_validate({**report.model_dump(),field:internal})


def advance(store,feed,report,observed):
    key=report.asset_id if feed=='equipment' else report.service_id
    with records(store) as q:
        changed=q("""INSERT INTO feed_cursor VALUES (?,?,?) ON CONFLICT(stream) DO UPDATE
            SET observed=excluded.observed,event_id=excluded.event_id
            WHERE feed_cursor.observed<excluded.observed OR
            (feed_cursor.observed=excluded.observed AND feed_cursor.event_id=excluded.event_id)
            RETURNING stream""",feed+':'+key,observed,report.event_id).fetchone()
        if not changed:
            return False
        snapshot=getattr(report,'inventory',None)
        if snapshot:
            if snapshot.arrival<=snapshot.departure or snapshot.available_seats>snapshot.capacity:
                raise ValueError('Invalid inventory snapshot')
            if store.name=='sqlite':
                v=json.loads(q('SELECT data FROM domain_vehicles WHERE id=?',key).fetchone()[0])
                v.update(snapshot.model_dump(mode='json'))
                q('UPDATE domain_vehicles SET data=? WHERE id=?',json.dumps(v),key)
            else:
                if not q("""UPDATE vehicles SET dep_at=?,arr_at=?,capacity=?,available_seats=?
                    WHERE id=? AND mode=? AND status='scheduled' RETURNING id""",
                    snapshot.departure,snapshot.arrival,snapshot.capacity,snapshot.available_seats,key,feed).fetchone():
                    raise ValueError('Inventory conflict')
        return True


def ensure_current(store,state):
    report=state['event'].get('telemetry')
    if report:
        key=report.get('service_id') or report['asset_id']
        with records(store) as q:
            row=q('SELECT event_id FROM feed_cursor WHERE stream=?',report['feed']+':'+key).fetchone()
        if not row or row[0]!=report['event_id']:
            raise PlanConflict('Superseded observation. Review the newest incident.')
