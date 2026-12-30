"""One durable submission per passenger, channel and approved version."""
import hashlib
import os
import time
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from . import email_delivery
from .integrations import records


def channels():
    enabled=set(filter(None,os.getenv('SYNCRIA_CHANNELS','').split(',')))
    if os.getenv('APP_ENV')=='production':
        enabled.add('email')
    if enabled-{'email','sms','push'}:
        raise ValueError('Unknown channel')
    return enabled


def schedule(store,state):
    if not channels():
        return
    with records(store) as q:
        for note in state['notifications']:
            if note.get('plan_version',1)!=state['plan_version'] or note.get('kind','initial')!='initial':
                continue
            for channel in channels():
                passenger=note['passenger_id']
                ref=hashlib.sha256(f"{state['id']}:{state['plan_version']}:{passenger}:{channel}".encode()).hexdigest()
                q("""INSERT INTO notification_delivery_status(ref,incident,passenger,lang,channel,status,updated)
                     VALUES (?,?,?,?,?,'pending',?) ON CONFLICT(ref) DO NOTHING""",
                  ref,state['id'],passenger,note['language'],channel,int(time.time()))


def submit(ref,channel,destination,lang):
    if channel=='email':
        email_delivery.send_notice(destination,lang,ref)
        return ref
    subject,body=email_delivery.content(lang)
    if channel=='sms':
        account=os.environ['TWILIO_ACCOUNT_SID']
        result=httpx.post(f'https://api.twilio.com/2010-04-01/Accounts/{account}/Messages.json',
            auth=(account,os.environ['TWILIO_AUTH_TOKEN']),timeout=8,
            data={'From':os.environ['TWILIO_FROM'],'To':destination,'Body':body,
                  'StatusCallback':os.environ['TWILIO_VOICE_BASE_URL'].rstrip('/')+'/api/alerts/twilio/'+ref})
        result.raise_for_status()
        return result.json()['sid']
    url=os.environ['SYNCRIA_PUSH_URL']
    if not url.startswith('https://'):
        raise ValueError('HTTPS required')
    result=httpx.post(url,headers={'Authorization':'Bearer '+os.environ['SYNCRIA_PUSH_TOKEN'],
                      'Idempotency-Key':ref},json=dict(reference=ref,target=destination,title=subject,body=body),timeout=8)
    result.raise_for_status()
    return result.json()['id']


def drain(store,lookup,limit=25):
    if not channels():
        return
    now=int(time.time())
    with records(store) as q:
        q("""UPDATE notification_delivery_status SET status='unknown' WHERE status='sending' AND updated<?""",now-300)
        rows=q("""SELECT ref,passenger,channel,lang,attempts FROM notification_delivery_status
                  WHERE status IN ('pending','retry') AND due<=? ORDER BY due,ref LIMIT ?""",now,limit).fetchall()
    for ref,passenger,channel,lang,attempt in rows:
        if channel not in channels():
            continue
        with records(store) as q:
            if not q("""UPDATE notification_delivery_status SET status='sending',attempts=attempts+1,updated=?
                    WHERE ref=? AND status IN ('pending','retry') AND attempts=? RETURNING ref""",int(time.time()),ref,attempt).fetchone():
                continue
            contact=q('SELECT destination,opted_in FROM alert_contacts WHERE passenger=? AND channel=?',passenger,channel).fetchone()
        provider=None
        try:
            if contact and not contact[1]:
                status='opted_out'
            else:
                dest=contact[0] if contact else lookup(passenger) if channel=='email' else None
                if dest:
                    provider=submit(ref,channel,dest,lang)
                    status='submitted'
                else:
                    status='missing_contact'
        except Exception:
            status='retry' if attempt<3 else 'failed'
        with records(store) as q:
            q("""UPDATE notification_delivery_status SET status=?,provider_id=?,due=?,updated=?
                  WHERE ref=? AND status='sending'""",status,provider,now+60*2**attempt,int(time.time()),ref)


class Receipt(BaseModel):
    reference: str = Field(pattern='^[0-9a-f]{64}$')
    status: Literal['delivered','bounced','failed','opted_out']


def receipt(store,data):
    with records(store) as q:
        row=q("""UPDATE notification_delivery_status SET status=?,updated=? WHERE ref=?
                 AND status IN ('sending','submitted','unknown') RETURNING passenger,channel""",
              data.status,int(time.time()),data.reference).fetchone()
        if data.status=='opted_out':
            q("""INSERT INTO alert_contacts(passenger,channel,destination,opted_in)
                SELECT passenger,channel,'',0 FROM notification_delivery_status WHERE ref=?
                ON CONFLICT(passenger,channel) DO UPDATE SET opted_in=0""",data.reference)
    return {'updated':bool(row)}
