"""Manually check controller login without printing or persisting session tokens."""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path


def main():
    env_path = Path(__file__).resolve().parents[2] / '.env'
    if os.getenv('PYTHON_DOTENV_DISABLED') != '1' and env_path.exists():
        from dotenv import dotenv_values
        for key, value in dotenv_values(env_path).items():
            if value is not None:
                os.environ.setdefault(key, value)

    base = os.getenv('QA_BASE_URL', 'http://127.0.0.1:8000')
    try:
        with urllib.request.urlopen(base + '/health', timeout=5) as response:
            print(f'Health HTTP {response.status}')
        data = json.dumps({'email': os.getenv('CONTROLLER_EMAIL', ''),
                           'password': os.getenv('CONTROLLER_PASSWORD', '')}).encode()
        request = urllib.request.Request(base + '/api/login', data=data,
                                         headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request, timeout=10) as response:
            authenticated = bool(json.load(response).get('email'))
            print(f'Login HTTP {response.status}, authenticated={authenticated}')
            return 0 if authenticated else 1
    except urllib.error.HTTPError as error:
        print(f'QA request failed with HTTP {error.code}')
    except OSError:
        print('QA server is unreachable')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
