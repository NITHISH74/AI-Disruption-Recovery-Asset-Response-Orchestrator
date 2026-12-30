import pytest
from base64 import b64encode
import hmac
from urllib.parse import urlencode
from xml.etree import ElementTree
from fastapi.testclient import TestClient
from app import main
from test_phase4_perception import session


@pytest.mark.parametrize('lang,one,yes,success,failed',[
    ('en','1','1','confirmed','unavailable'),
    ('hi','एक','पुष्टि','पक्का','उपलब्ध'),
    ('ta','ஒன்று','உறுதி','உறுதி','கிடைக்கவில்லை'),
    ('es','uno','confirmar','confirmado','disponible'),
])
def test_call_offer_confirmation_and_email(session, monkeypatch,lang,one,yes,success,failed):
    client, store = session
    for key, value in {'TWILIO_AUTH_TOKEN':'fixture', 'TWILIO_VOICE_BASE_URL':'https://voice.example',
                       'SYNCRIA_SMTP_HOST':'smtp.example', 'SYNCRIA_EMAIL_FROM':'sender@example.invalid'}.items():
        monkeypatch.setenv(key,value)
    id = client.post('/api/incidents',json={'event':{'type':'storm'}}).json()['incident_id']
    url = '/api/incidents/'+id
    result = client.post(url+'/decision',json={'action':'approve','option_id':'B'}).json()
    note = next(n for n in result['notifications'] if n['alternatives'])
    scope = {key:note[key] for key in ('booking_id','passenger_id')}
    code = client.post(url+'/telephone-code',json=scope).json()['code']
    caller = TestClient(main.app)

    def call(path, digits='', sid='call1', correct=True):
        form = {'CallSid':sid,('Digits' if lang=='en' else 'SpeechResult'):digits}
        message = 'https://voice.example'+path+''.join(k+form[k] for k in sorted(form))
        sig = b64encode(hmac.digest(b'fixture',message.encode(),'sha1')).decode()
        return caller.post(path,content=urlencode(form),headers={'X-Twilio-Signature':sig if correct else 'bad'})

    def action(response):
        return ElementTree.fromstring(response.text).find('Gather').attrib['action']

    assert call('/api/telephone/start',correct=False).status_code==403
    enter = action(call('/api/telephone/start?lang='+lang))
    offer = action(call(enter,code))
    assert failed in call(enter,code,sid='call2').text
    before = store.network_data()
    assert failed in call(offer.replace('/choose?', '/confirm?'),'1').text
    confirm = action(call(offer,one))
    assert before==store.network_data()
    assert success in call(confirm,yes).text
    assert failed in call(confirm,yes).text
    assert len([n for n in store.get_notifications(id) if n['kind']=='confirmation'])==1

    assert client.post(url+'/email-notice',json=scope).status_code==409
    monkeypatch.setattr(main,'trusted_email',lambda _: 'traveler@example.invalid')
    accepted = []
    class Relay:
        def __init__(self,host,port,**kwargs):
            assert (host,port)==('smtp.example',465)
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def send_message(self,message): accepted.append(message)
    monkeypatch.setattr(main.email_delivery.smtplib,'SMTP_SSL',Relay)
    assert client.post(url+'/email-notice',json=scope).json()=={'status':'submitted'}
    assert len(accepted)==1 and accepted[0]['To']=='traveler@example.invalid'
    assert scope['booking_id'] not in accepted[0].get_content()
    assert caller.post(url+'/email-notice',json=scope).status_code==401
