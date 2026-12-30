"""Process-local, bounded metrics. Never store request paths, user IDs or payloads."""
from collections import Counter
from threading import Lock

_lock = Lock()
_counts = Counter()
_elapsed = Counter()


def count(event):
    with _lock:
        _counts[event] += 1


def request(route, method, status, seconds):
    # Only registered route templates and a fixed set of verbs may be labels.
    verb = method if method in ('GET','POST','PATCH','OPTIONS','HEAD') else 'OTHER'
    key = f'{verb} {route} {status // 100}xx'
    with _lock:
        _counts[key] += 1
        _elapsed[key] += seconds


def snapshot():
    with _lock:
        return {'scope':'worker', 'counts':dict(_counts),
                'request_seconds_total':dict(_elapsed)}
