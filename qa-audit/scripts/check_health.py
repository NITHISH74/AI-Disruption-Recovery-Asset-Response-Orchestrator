import urllib.request
try:
    r = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)
    print(r.read().decode())
except Exception as e:
    print('ERROR:', e)
