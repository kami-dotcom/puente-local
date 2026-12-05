"""Reachability probe: sends no key, audio, or user content."""
import json
import urllib.error
import urllib.request

try:
    request = urllib.request.Request('https://api.groq.com/openai/v1/models', headers={'User-Agent': 'Puente/0.1'})
    with urllib.request.urlopen(request, timeout=15) as response:
        print(json.dumps({'http_status': response.status, 'reachable': True}))
except urllib.error.HTTPError as error:
    print(json.dumps({'http_status': error.code, 'reachable': True, 'authentication_required': error.code == 401}))
except Exception as error:
    print(json.dumps({'reachable': False, 'error': str(error)}))
    raise SystemExit(1)
