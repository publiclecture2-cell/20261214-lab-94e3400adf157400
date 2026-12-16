"""Local preview storage and authentication for the card editor."""
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from urllib.parse import urlsplit
import hashlib
import hmac
import json
import re
import time
import uuid

from publication import replace

ROOT = Path(__file__).resolve().parent
UI = ROOT / 'cardnews' / 'admin'
DATA = ROOT.parent / '.newsroom-admin'
PASSWORD = ROOT.parent / '.newsroom-admin-password'
KEY = re.compile(r'(?:seed-[1-4]|[0-9a-f-]{36}\.(?:png|jpg|webp))')
CARD = re.compile(r'(?:[1-4]|[0-9a-f-]{36})')
TYPES = {'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp'}
ASSETS = {'seed.json': 'application/json', 'style.css': 'text/css', 'editor.js': 'text/javascript'}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def signature(value, key):
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


def signed_in(handler, key):
    try:
        cookie = SimpleCookie(handler.headers.get('Cookie', ''))
        deadline, mac = cookie['dongne_admin'].value.split('.')
        return int(deadline) > time.time() and hmac.compare_digest(signature(deadline, key), mac)
    except (KeyError, ValueError, CookieError):
        return False


def respond(handler, data=b'', mime='text/plain', code=200, cookie=None):
    handler.send_response(code)
    handler.send_header('Content-Type', mime)
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Content-Length', str(len(data)))
    if cookie is not None:
        secure = '; Secure' if handler.headers.get('X-Forwarded-Proto') == 'https' else ''
        handler.send_header('Set-Cookie', f'dongne_admin={cookie}; Path=/admin; HttpOnly; SameSite=Strict{secure}')
    handler.end_headers()
    if data:
        handler.wfile.write(data)


def body(handler, maximum):
    length = int(handler.headers.get('Content-Length', '0'))
    if not 0 < length <= maximum:
        raise ValueError('invalid upload length')
    return handler.rfile.read(length)


def validate(project):
    if not isinstance(project.get('title'), str) or len(project['title']) > 300:
        raise ValueError('title')
    url = project['url']
    if not isinstance(url, str) or len(url) > 1000 or (url and urlsplit(url).scheme not in ('https', 'http')):
        raise ValueError('url')
    cards = project['cards']
    if len(cards) != 4 or len({card['id'] for card in cards}) != 4:
        raise ValueError('card count')
    is_color = lambda value: re.fullmatch(r'#[0-9a-fA-F]{6}', value)
    for card in cards:
        if (not CARD.fullmatch(card['id']) or not is_color(card['color'])
                or (card['background'] and not KEY.fullmatch(card['background'])) or len(card['layers']) > 24):
            raise ValueError('card')
        for layer in card['layers']:
            x, y, w = (layer[name] for name in ('x', 'y', 'w'))
            if not 80 <= w <= 1080 or not 0 <= x <= 1080-w or not 0 <= y < 1350:
                raise ValueError('placement')
            if layer['type'] == 'image':
                if not KEY.fullmatch(layer['key']) or not 60 <= layer['h'] <= 1350-y:
                    raise ValueError('image')
            elif (layer['type'] != 'text' or not isinstance(layer['text'], str) or len(layer['text']) > 1500
                  or not 18 <= layer['size'] <= 180 or not is_color(layer['color'])
                  or layer['font'] not in ('sans', 'serif', 'mono')
                  or layer['align'] not in ('left', 'center', 'right')
                  or layer['weight'] not in (400, 500, 700, 900)):
                raise ValueError('text')


def is_image(data, extension):
    return (
        (extension == 'png' and data.startswith(b'\x89PNG\r\n\x1a\n'))
        or (extension == 'jpg' and data.startswith(b'\xff\xd8\xff'))
        or (extension == 'webp' and data.startswith(b'RIFF') and data[8:12] == b'WEBP')
    )


def handle(handler, path):
    route = path.removeprefix('/admin').strip('/')
    method = handler.command
    try:
        key = digest(PASSWORD.read_text().strip())
        authenticated = signed_in(handler, key)
        if route == 'login' and method == 'POST':
            if handler.headers.get('Content-Type') != 'application/json':
                raise ValueError('content type')
            password = json.loads(body(handler, 4096))['password']
            if not hmac.compare_digest(digest(password), key):
                respond(handler, code=401)
                return
            deadline = str(int(time.time()) + 8 * 3600)
            respond(handler, cookie=f'{deadline}.{signature(deadline, key)}; Max-Age=28800')
            return
        if not route and method == 'GET':
            page = 'index.html' if authenticated else 'login.html'
            respond(handler, (UI / page).read_bytes(), 'text/html; charset=utf-8')
            return
        if not authenticated:
            respond(handler, code=401)
            return
        if route == 'logout' and method == 'POST':
            respond(handler, cookie='; Max-Age=0')
            return
        if route in ASSETS and method == 'GET':
            respond(handler, (UI / route).read_bytes(), ASSETS[route]+'; charset=utf-8')
            return
        DATA.mkdir(mode=0o700, exist_ok=True)
        if route == 'project':
            project = DATA / 'project.json'
            if method == 'GET':
                respond(handler, (project if project.exists() else UI/'seed.json').read_bytes(), 'application/json')
                return
            if method == 'PUT':
                if handler.headers.get('Content-Type') != 'application/json':
                    raise ValueError('content type')
                payload = body(handler, 500_000)
                validate(json.loads(payload))
                replace(project, payload)
                respond(handler)
                return
        action, _, name = route.partition('/')
        if action == 'media' and method == 'GET' and KEY.fullmatch(name):
            if name.startswith('seed-'):
                file = ROOT/'cardnews'/'backgrounds'/f'card-{name[-1]}.png'
            else:
                file = DATA/name
            extension = file.suffix[1:]
            respond(handler, file.read_bytes(), next(mime for mime, ext in TYPES.items() if ext == extension))
            return
        if action == 'export' and CARD.fullmatch(name):
            file = DATA / f'export-{name}.png'
            if method == 'GET':
                respond(handler, file.read_bytes(), 'image/png')
                return
            if method == 'PUT':
                payload = body(handler, 8_000_000)
                if not is_image(payload, 'png'):
                    raise ValueError('png')
                replace(file, payload)
                respond(handler)
                return
        if route == 'upload' and method == 'POST':
            extension = TYPES.get(handler.headers.get('Content-Type'))
            payload = body(handler, 8_000_000)
            if not is_image(payload, extension):
                raise ValueError('image')
            name = f'{uuid.uuid4()}.{extension}'
            replace(DATA/name, payload)
            respond(handler, json.dumps({'key': name}).encode(), 'application/json')
            return
        respond(handler, code=404)
    except (ValueError, TypeError, AttributeError, KeyError):
        respond(handler, code=400)
    except FileNotFoundError:
        respond(handler, code=404)
