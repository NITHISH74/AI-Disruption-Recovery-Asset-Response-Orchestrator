"""Local session expiry and Supabase identity verification."""
import base64
import json
import os
import threading
import time
from fastapi import HTTPException


class SessionTokens:
    def __init__(self):
        self.lock = threading.Lock()
        self.expires = {}

    def add(self, token):
        with self.lock:
            now = time.monotonic()
            while self.expires:
                first = next(iter(self.expires))
                if self.expires[first] > now:
                    break
                del self.expires[first]
            if len(self.expires) >= 1024 and token not in self.expires:
                raise HTTPException(503, 'Local session capacity reached. Try again after another session ends.')
            self.expires.pop(token,None)
            self.expires[token] = now + 3600

    def __contains__(self, token):
        with self.lock:
            return self.expires.get(token, 0) > time.monotonic()

    def discard(self, token):
        with self.lock:
            self.expires.pop(token, None)


def is_controller(user):
    email = os.getenv("CONTROLLER_EMAIL", "").strip().casefold()
    return bool(user and user.email_confirmed_at and email and (user.email or "").casefold() == email)


def verified_user(store, token):
    try:
        # Supabase verifies the signature and expiration before we read the
        # session claim. Require a live session even for an unexpired JWT.
        user = store.client.auth.get_user(token).user
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if user and store.active_session(user.id, claims["session_id"]):
            return user
    except Exception:
        pass
    raise HTTPException(401, "Sign in again")


def staff_permitted(user, method, path):
    """Grant only explicit staff routes to identities provisioned by an administrator."""
    if is_controller(user):
        return True
    if not user.email_confirmed_at:
        return False
    role = (user.app_metadata or {}).get('syncria_role')
    if method == 'GET' and path == '/api/session':
        return role in ('maintenance','observer')
    if role == 'maintenance':
        return ((method == 'GET' and path == '/api/work_orders') or
                (method == 'PATCH' and path.startswith('/api/work_orders/') and path.count('/') == 3))
    if role == 'observer':
        return method == 'GET' and path in ('/api/schedule','/api/watches','/api/roi','/api/metrics')
    return False


def passenger_link(store, user, passenger_id):
    """Match a confirmed identity against a unique, trusted passenger contact."""
    if not passenger_id or not user.email_confirmed_at or not user.email:
        raise HTTPException(403,'Verified passenger contact required')
    email = user.email.strip().lower()
    link = (user.app_metadata or {}).get('syncria_passenger_id')
    if link and link != passenger_id:
        raise HTTPException(403,'Passenger already linked')
    # Contacts must be normalized by the trusted reservation system at ingestion.
    rows = store.client.table('passengers').select('id').eq('contact',email).limit(2).execute().data
    if len(rows) != 1 or rows[0]['id'] != passenger_id:
        raise HTTPException(403,'Passenger identity could not be verified')
    return passenger_id
