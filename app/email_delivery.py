"""Outbound email to a trusted reservation contact."""
from contextlib import contextmanager
from email.message import EmailMessage
import os
import re
import smtplib
import ssl

from fastapi import HTTPException


def send_notice(recipient, language, reference=None):
    host, sender = smtp_setting('HOST'), os.getenv('SYNCRIA_EMAIL_FROM') or smtp_setting('USER')
    if not host or not sender or '@' not in sender:
        raise HTTPException(503, 'Email delivery is not configured')
    if not recipient or not re.fullmatch(r'[^\s@,<>]+@[^\s@,<>]+\.[^\s@,<>]+', recipient):
        raise HTTPException(409, 'No trusted email address for this booking')
    subject,body=content(language)
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = sender, recipient, subject
    if reference:
        message['Message-ID']=f"<{reference}@{sender.split('@')[-1]}>"
    message.set_content(body)
    try:
        with relay() as smtp:
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError, KeyError):
        raise HTTPException(502, 'Email submission could not be confirmed')


def content(language):
    return {
        'es': ('Actualización de viaje', 'Hay novedades sobre su reserva. Consulte su aviso de viaje seguro.'),
        'hi': ('यात्रा अपडेट', 'आपकी बुकिंग में नया अपडेट है। कृपया अपना सुरक्षित यात्रा संदेश देखें।'),
        'ta': ('பயணப் புதுப்பிப்பு', 'உங்கள் முன்பதிவில் புதிய தகவல் உள்ளது. பாதுகாப்பான பயண அறிவிப்பைப் பார்க்கவும்.'),
    }.get(language, ('Journey update', 'There is an update to your booking. Please check your secure journey notice.'))


def smtp_setting(key):
    return os.getenv('SYNCRIA_SMTP_'+key) or os.getenv('SMTP_'+('USERNAME' if key=='USER' else key))


@contextmanager
def relay():
    port=int(smtp_setting('PORT') or 465)
    context=ssl.create_default_context()
    args=(smtp_setting('HOST'),port)
    with (smtplib.SMTP_SSL(*args,timeout=8,context=context) if port==465 else
          smtplib.SMTP(*args,timeout=8)) as smtp:
        if port!=465:
            smtp.starttls(context=context)
        if smtp_setting('USER'):
            smtp.login(smtp_setting('USER'),smtp_setting('PASSWORD'))
        yield smtp
