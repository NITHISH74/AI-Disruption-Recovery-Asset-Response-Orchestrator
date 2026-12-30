"""Twilio speech and DTMF callbacks and expiring, single-call booking credentials."""
import base64
from contextlib import contextmanager
from hashlib import sha1
import hmac
import json
import os
import secrets
import time
from urllib.parse import parse_qsl
from xml.etree.ElementTree import Element, SubElement, tostring

from fastapi import HTTPException, Response


@contextmanager
def connection(store):
    if store.name == 'sqlite':
        with store.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS telephone_codes (
                digest TEXT PRIMARY KEY, scope TEXT NOT NULL, expires INTEGER NOT NULL,
                call_sid TEXT, consumed INTEGER NOT NULL DEFAULT 0)""")
            yield db, '?'
    else:
        with store.pool.connection() as db:
            yield db, '%s'


def issue_code(store, scope, sign):
    code = f'{secrets.randbelow(10**12):012d}'
    with connection(store) as (db, marker):
        db.execute(f'DELETE FROM telephone_codes WHERE expires < {marker}', (int(time.time()),))
        db.execute(f'INSERT INTO telephone_codes(digest,scope,expires) VALUES ({marker},{marker},{marker})',
                   (sign('phone:'+code), json.dumps(scope), int(time.time())+600))
    return code


def claim(store, digest, call_sid, consume=False):
    with connection(store) as (db, p):
        action = 'consumed=1' if consume else 'call_sid='+p
        params = () if consume else (call_sid,)
        owner = f'call_sid={p}' if consume else f'(call_sid IS NULL OR call_sid={p})'
        row = db.execute(f"""UPDATE telephone_codes SET {action}
            WHERE digest={p} AND expires>={p} AND consumed=0 AND {owner}
            RETURNING scope""", (*params, digest, int(time.time()), call_sid)).fetchone()
        return json.loads(row[0]) if row else None


def signed_selection(sign, call_sid, digest, choices):
    data = base64.urlsafe_b64encode(json.dumps([call_sid,digest,choices,int(time.time())+180]).encode()).decode()
    return data+'.'+sign('selection:'+data)


def read_selection(sign, token, call_sid):
    try:
        data, mac = token.split('.', 1)
        if not hmac.compare_digest(sign('selection:'+data), mac):
            return None
        owner, digest, choices, expiry = json.loads(base64.urlsafe_b64decode(data))
        if owner == call_sid and expiry >= time.time():
            return digest, choices
    except (ValueError, TypeError):
        pass
    return None


def verify(url, body, signature, identifier='CallSid'):
    secret = os.getenv('TWILIO_AUTH_TOKEN')
    base = os.getenv('TWILIO_VOICE_BASE_URL','').rstrip('/')
    if not secret or not base.startswith('https://'):
        raise HTTPException(404, 'Telephone booking unavailable')
    try:
        pairs = parse_qsl(body.decode(), keep_blank_values=True, max_num_fields=40)
        params = dict(pairs)
        if len(params) != len(pairs):
            raise ValueError
    except (ValueError, UnicodeError):
        raise HTTPException(400, 'Invalid call form')
    message = base+url+''.join(key+params[key] for key in sorted(params))
    digest = base64.b64encode(hmac.digest(secret.encode(),message.encode(),sha1)).decode()
    if not hmac.compare_digest(digest,signature):
        raise HTTPException(403, 'Invalid telephone webhook signature')
    if not params.get(identifier):
        raise HTTPException(400, 'Call identifier required')
    return params


LANGUAGES={'en':'en-US','hi':'hi-IN','ta':'ta-IN','es':'es-ES'}
PROMPTS={
    'en':('Say or enter your twelve digit booking access code.', 'Say or press {i} for {id}, departing {time}.',
          'Say confirm or press 1 to confirm the change to {id}.','Your change is confirmed.',
          'This booking option is unavailable. Please contact your operator.', 'No input received. Please call again.'),
    'hi':('अपना बारह अंकों का बुकिंग कोड बोलें या दर्ज करें।','{id} के लिए {i} बोलें या दबाएँ। प्रस्थान {time}।',
          '{id} की पुष्टि के लिए पुष्टि बोलें या 1 दबाएँ।','आपका परिवर्तन पक्का हो गया है।',
          'यह विकल्प उपलब्ध नहीं है। कृपया ऑपरेटर से संपर्क करें।','कृपया फिर से कॉल करें।'),
    'ta':('பன்னிரண்டு இலக்க முன்பதிவு குறியீட்டைச் சொல்லவும் அல்லது உள்ளிடவும்.',
          '{id} சேவைக்கு {i} சொல்லவும் அல்லது அழுத்தவும். புறப்பாடு {time}.',
          '{id} மாற்றத்தை உறுதிப்படுத்த உறுதி என்று சொல்லவும் அல்லது 1 அழுத்தவும்.',
          'மாற்றம் உறுதி செய்யப்பட்டது.','இந்தத் தேர்வு கிடைக்கவில்லை. நிர்வாகியைத் தொடர்பு கொள்ளவும்.','மீண்டும் அழைக்கவும்.'),
    'es':('Diga o marque su código de reserva de doce dígitos.','Diga o marque {i} para {id}, salida {time}.',
          'Diga confirmar o marque 1 para confirmar el cambio a {id}.','Su cambio está confirmado.',
          'Esta opción no está disponible. Contacte con su operador.','No se recibió respuesta. Vuelva a llamar.')
}


def selection(data,step,lang):
    if data.get('Digits'):
        return data['Digits']
    import unicodedata
    speech=data.get('SpeechResult','').casefold().strip(' .!?।')
    if step=='confirm' and speech==dict(en='confirm',hi='पुष्टि',ta='உறுதி',es='confirmar')[lang]:
        return '1'
    words=dict(en='zero one two three four five six seven eight nine',
               hi='शून्य एक दो तीन चार पाँच छह सात आठ नौ',
               ta='பூஜ்ஜியம் ஒன்று இரண்டு மூன்று நான்கு ஐந்து ஆறு ஏழு எட்டு ஒன்பது',
               es='cero uno dos tres cuatro cinco seis siete ocho nueve')[lang].split()
    digits=''
    for word in speech.replace('-',' ').split():
        if word in words:
            digits+=str(words.index(word))
        elif word.isdecimal():
            digits+=''.join(str(unicodedata.decimal(c)) for c in word)
        else:
            return ''
    return digits


def reply(text, action=None, digits=1, lang='en'):
    root=Element('Response')
    locale=LANGUAGES[lang]
    voice=os.getenv('TWILIO_VOICE_'+lang.upper(),'Google.'+locale+'-Standard-A')
    def say(node,message):
        SubElement(node,'Say',language=locale,voice=voice).text=message
    if action:
        if lang!='en':
            action+=('&' if '?' in action else '?')+'lang='+lang
        gather=SubElement(root,'Gather',action=action,method='POST',numDigits=str(digits),
                          input='dtmf speech',language=locale,speechTimeout='auto',timeout='10')
        say(gather,text)
        say(root,PROMPTS[lang][5])
    else:
        say(root,text)
    SubElement(root,'Hangup')
    return Response(tostring(root,encoding='utf-8'),media_type='application/xml')
