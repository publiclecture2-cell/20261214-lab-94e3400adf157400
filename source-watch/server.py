"""실습실 뉴스룸 서버와 정각 수집기."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import argparse
import fcntl
import json
import sqlite3
import subprocess

import admin_routes
import article_images
import culture
import draft_worker
import planning
import publication
import releases
import social

ROOT = Path(__file__).resolve().parent
KST = ZoneInfo('Asia/Seoul')
SOCIAL = '소셜·블로그'
PRESS = '보도자료·공시'
CULTURE = '문화·연예'
SOURCES = {
    'BTS 일본 공식 공지': (CULTURE, culture.BTS, culture.bts),
    '스트레이 키즈 공식 공지': (CULTURE, culture.STRAY_KIDS, culture.stray_kids),
    '세스 고딘 블로그': (SOCIAL, social.BLOG, social.blog),
    '손흥민 인스타그램': (SOCIAL, social.INSTAGRAM, social.instagram),
    '미스터비스트 유튜브': (SOCIAL, social.VIDEOS, social.youtube),
    '일론 머스크 X': (SOCIAL, 'https://x.com/elonmusk', social.x_posts),
    '서울시 보도자료': (PRESS, releases.SEOUL, releases.seoul),
    '청와대 브리핑': (PRESS, releases.PRESIDENT,
                 partial(releases.korea, releases.PRESIDENT, 'presidentView')),
    '백악관 보도자료': (PRESS, releases.WHITE_HOUSE, releases.white_house),
    '삼성전자 보도자료': (PRESS, releases.SAMSUNG, releases.samsung),
    '재정경제부 보도자료': (PRESS, releases.FINANCE,
                   partial(releases.korea, releases.FINANCE, 'pressReleaseView')),
    '삼성전자 공시 (DART)': (PRESS, releases.DART, releases.dart),
}


def next_check(now):
    hour = now.astimezone(KST).replace(minute=0, second=0, microsecond=0)
    candidate = hour + timedelta(hours=1)
    if candidate.hour < 9:
        return candidate.replace(hour=9)
    if candidate.hour > 21:
        return (candidate + timedelta(days=1)).replace(hour=9)
    return candidate


def connect(folder):
    return sqlite3.connect(folder / 'newsroom.sqlite3', timeout=15)


def initialize(folder):
    with closing(connect(folder)) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS sources (
                name TEXT PRIMARY KEY, checked TEXT NOT NULL, success TEXT,
                items TEXT, first_items TEXT, error TEXT, central_checked TEXT
            );
            CREATE TABLE IF NOT EXISTS seen (
                source TEXT NOT NULL, url TEXT NOT NULL, PRIMARY KEY(source, url)
            );
            CREATE TABLE IF NOT EXISTS updates (
                id INTEGER PRIMARY KEY, url TEXT NOT NULL UNIQUE, item TEXT NOT NULL
            );
        """)


def publication_key(post):
    published = datetime.fromisoformat(post['published'].replace('Z', '+00:00'))
    return published if published.tzinfo else published.replace(tzinfo=KST)


def collect(source):
    _, _, fetch = source
    try:
        posts, meta = fetch()
        if meta.get('error'):
            return [], meta
        if not posts and fetch is not social.x_posts:
            raise ValueError('공개 응답에서 게시물 목록을 확인하지 못함')
        if any(not post['title'] or urlsplit(post['url']).scheme != 'https'
               or not urlsplit(post['url']).netloc for post in posts):
            raise ValueError('공개 목록에서 제목 또는 원문 링크를 확인하지 못함')
        return sorted(posts, key=publication_key, reverse=True), meta
    except Exception as error:
        return [], {'error': str(error) or type(error).__name__}


def export_updates(folder, db):
    # SQLite가 원본이며, 중단 시에도 완전한 JSONL만 보이도록 교체한다.
    with NamedTemporaryFile(dir=folder, mode='w', encoding='utf-8', delete=False) as output:
        temporary = Path(output.name)
        try:
            for item, in db.execute('SELECT item FROM updates ORDER BY id'):
                output.write(item + '\n')
            output.close()
            temporary.replace(folder / 'new-items.jsonl')
        finally:
            temporary.unlink(missing_ok=True)


def record(db, name, group, posts, meta, checked):
    error = meta.get('error')
    central = meta.get('central_checked_at')
    if error:
        db.execute("""
            INSERT INTO sources(name, checked, error, central_checked) VALUES (?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET checked=excluded.checked, error=excluded.error,
                central_checked=COALESCE(excluded.central_checked, sources.central_checked)
        """, (name, checked, error, central))
        return 0

    previous = db.execute('SELECT success FROM sources WHERE name=?', (name,)).fetchone()
    has_baseline = previous and previous[0]
    added = 0
    for post in reversed(posts):
        unseen = db.execute('INSERT OR IGNORE INTO seen VALUES (?, ?)',
                            (name, post['url'])).rowcount
        if has_baseline and unseen:
            update = {**post, 'source': name, 'group': group, 'found_at': checked}
            added += db.execute('INSERT OR IGNORE INTO updates(url, item) VALUES (?, ?)',
                                (post['url'], json.dumps(update, ensure_ascii=False))).rowcount
    items = json.dumps(posts, ensure_ascii=False)
    db.execute("""
        INSERT INTO sources VALUES (?, ?, ?, ?, ?, NULL, ?)
        ON CONFLICT(name) DO UPDATE SET checked=excluded.checked, success=excluded.success,
            items=excluded.items, first_items=COALESCE(sources.first_items, excluded.first_items),
            error=NULL, central_checked=excluded.central_checked
    """, (name, checked, checked, items, items, central))
    return added


MANUAL_CHECK = Lock()


def check(folder=ROOT, sources=SOURCES):
    total_added = 0
    failures = 0
    with (folder / '.watch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with ThreadPoolExecutor() as executor:
            results = list(executor.map(collect, sources.values()))
        checked = datetime.now(timezone.utc).isoformat(timespec='seconds')
        with closing(connect(folder)) as db:
            with db:
                for (name, (group, _, _)), (posts, meta) in zip(sources.items(), results):
                    added = record(db, name, group, posts, meta, checked)
                    total_added += added
                    failures += bool(meta.get("error"))
                    status = f'확인 실패 ({meta["error"]})' if meta.get('error') else f'{len(posts)}건 확인 · 새 글 {added}건'
                    print(f'{checked} {name} · {status}', flush=True)
            export_updates(folder, db)
    return {"added": total_added, "failed": failures}


def schedule(stop):
    now = datetime.now(KST)
    if 9 <= now.hour <= 21:
        slot = now.replace(minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        with closing(connect(ROOT)) as db:
            checked = dict(db.execute('SELECT name, checked FROM sources'))
        if any(not checked.get(name) or datetime.fromisoformat(checked[name]) < slot
               for name in SOURCES):
            scheduled_check()
    while not stop.is_set():
        now = datetime.now(KST)
        target = next_check(now)
        if stop.wait(max(0, (target - now).total_seconds())):
            return
        scheduled_check()


def scheduled_check():
    try:
        print('자동 취재 확인 시작', flush=True)
        check()
    except Exception as error:
        print(f'취재 기록 저장 실패 ({error})', flush=True)


def local_time(value):
    if not value:
        return '—'
    if len(value) == 10:
        return value
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return parsed.astimezone(KST).strftime('%Y-%m-%d %H:%M:%S')


def post_markup(item):
    key = draft_worker.item_key(item['url'])
    return (f'<a class="post-title" href="{escape(item["url"])}" target="_blank" rel="noopener noreferrer">'
            f'{escape(item["title"])}</a><span class="post-meta">'
            f'<time>{escape(local_time(item["published"]))}</time>'
            f'<span class="draft-action" data-draft-key="{key}">'
            '<button type="button">기사 작성</button><span role="status"></span></span>'
            + planning.related(item['url']) + '</span>')


def find_item(key):
    with closing(connect(ROOT)) as db:
        for name, raw in db.execute('SELECT name, items FROM sources WHERE items IS NOT NULL'):
            for item in json.loads(raw):
                if draft_worker.item_key(item['url']) == key:
                    return {**item, 'group': SOURCES.get(name, ('',))[0]}
        for (raw,) in db.execute('SELECT item FROM updates ORDER BY id DESC'):
            item = json.loads(raw)
            if draft_worker.item_key(item['url']) == key:
                return item
    raise FileNotFoundError(key)


def culture_spotlight():
    articles = [draft for draft in draft_index() if draft.get('section') == CULTURE]
    if not articles:
        return ''
    entries = ''.join(f'<li><a href="/drafts/{draft["id"]}">{escape(draft["title"])}</a></li>'
                      for draft in articles[:5])
    return f'<div class="updates culture-spotlight"><h3>문화·연예 기사</h3><ul>{entries}</ul></div>'


def page():
    with closing(connect(ROOT)) as db:
        db.row_factory = sqlite3.Row
        rows = {row['name']: row for row in db.execute('SELECT * FROM sources')}
        updates = [json.loads(row[0]) for row in
                   db.execute('SELECT item FROM updates ORDER BY id DESC LIMIT 50')]
        total = db.execute('SELECT COUNT(*) FROM updates').fetchone()[0]
    sections = []
    for group in (SOCIAL, PRESS, CULTURE):
        cards = []
        for name, (category, url, _) in SOURCES.items():
            if category != group:
                continue
            row = rows.get(name)
            items = json.loads(row['items']) if row and row['items'] else []
            status = '확인 대기'
            detail = ''
            if row:
                status = '확인 실패' if row['error'] else '확인 완료'
                detail = f'<p>최근 확인 {local_time(row["checked"])}</p>'
                if row['central_checked']:
                    detail += f'<p>X 중앙 서버 확인 {local_time(row["central_checked"])}</p>'
                if row['error']:
                    error = row['error']
                    if 'handshake operation timed out' in error:
                        error = '자료 사이트와 보안 연결을 시작하는 데 시간이 너무 오래 걸렸습니다.'
                    detail += f'<p class="error">{escape(error)}</p>'
                    if row['success']:
                        detail += f'<p>마지막 성공 {local_time(row["success"])}</p>'
            listing = ''
            if items:
                entries = ''.join(f'<li>{post_markup(item)}</li>' for item in items[1:])
                label = '마지막 성공 목록' if row['error'] else '확인한 목록'
                listing = f'<p class="latest">{post_markup(items[0])}</p>'
                if entries:
                    listing += (f'<details><summary>{label} 나머지 {len(items) - 1}건</summary>'
                                f'<ul>{entries}</ul></details>')
            cards.append(f'<article><header><h3><a href="{escape(url)}">{escape(name)}</a></h3>'
                         f'<span class="status {"error" if status == "확인 실패" else ""}">{status}</span>'
                         f'</header>{detail}{listing}</article>')
        section_id = {SOCIAL: "social", PRESS: "press", CULTURE: "culture"}[group]
        spotlight = culture_spotlight() if group == CULTURE else ''
        sections.append(f'<section id="{section_id}"><h2>{group}</h2>{spotlight}<div class="cards">{"".join(cards)}</div></section>')
    recent = ''.join(f'<li><span>{escape(item["source"])}</span>{post_markup(item)}</li>'
                     for item in updates)
    update_list = f'<ul id="update-list">{recent}</ul>' if recent else '<p>기준 목록을 저장한 뒤 발견한 새 글이 여기 표시됩니다.</p>'
    now = datetime.now(KST)
    last = max((row['checked'] for row in rows.values()), default=None)
    template = (ROOT / 'index.html').read_text(encoding='utf-8')
    return (template.replace('{{NEXT}}', next_check(now).strftime('%Y-%m-%d %H:%M'))
            .replace('{{CHECKED_AT}}', escape(last or '')).replace('{{LAST}}', local_time(last)).replace('{{TOTAL}}', str(total))
            .replace('{{UPDATES}}', update_list).replace('{{SOURCES}}', ''.join(sections)))


def draft_index():
    results = []
    for path in draft_worker.DRAFTS.glob('*.json'):
        draft = json.loads(path.read_text(encoding='utf-8'))
        results.append({'id': path.stem, 'title': draft['title'],
                        'published': draft['published'], 'practice': draft['practice'],
                        'section': draft.get('section'),
                        'created': draft['created']})
    return sorted(results, key=lambda draft: draft['created'], reverse=True)


def draft_page(draft):
    title = escape(draft['title'])
    label = ' · 연습용 초안' if draft['practice'] else ' · 기사 초안'
    cover = article_images.figure(draft)
    body = ''.join(f'<p>{escape(paragraph)}</p>' for paragraph in draft['body'])
    questions = ''.join(f'<li>{escape(question)}</li>' for question in draft['questions'])
    url = escape(draft['url'])
    copy = draft.get('verified_url')
    evidence = (f' · <a href="{escape(copy)}" target="_blank" rel="noopener noreferrer">확인한 공식 사본</a>'
                if copy and planning.safe_url(copy) else '')
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
    <style>body{{max-width:48rem;margin:2rem auto;padding:0 1rem;font:1rem/1.8 system-ui;color:#1b2622}}
    a{{color:#16593f}} h1{{line-height:1.3}} small{{color:#52645b}} .article-cover{{margin:1rem 0}}
    .article-cover img{{width:100%;height:auto;aspect-ratio:3/2;object-fit:cover;display:block}}
    .article-cover figcaption{{font-size:.86rem;color:#52645b}}</style>
    <main><a href="/#drafts">기사 초안 목록</a><h1>{title}</h1>
    <small>{escape(draft['publisher'])} · {escape(draft.get('date_label', draft['published']))}{label}</small>
    {cover}{body}<p><a href="{url}" target="_blank" rel="noopener noreferrer">원문 보기</a>{evidence}</p>
    <h2>더 확인할 취재 질문</h2><ol>{questions}</ol></main></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        path = urlsplit(self.path).path
        if path == '/admin' or path.startswith('/admin/'):
            admin_routes.handle(self, path)
            return
        if path == '/api/cardnews':
            self.send_error(410, 'Use the signed-in editor at /admin')
            return
        if path == '/api/check' and self.headers.get('Content-Type') == 'application/json':
            if not MANUAL_CHECK.acquire(blocking=False):
                self.send_error(409, 'Check already running')
                return
            try:
                result = check()
            except Exception as error:
                print(f'수동 취재 확인 실패 ({error})', flush=True)
                self.send_error(500, 'Check failed')
                return
            finally:
                MANUAL_CHECK.release()
            self.respond(json.dumps(result).encode(), 'application/json; charset=utf-8')
            return
        parent, _, key = path.rpartition('/')
        if (parent not in ('/api/planning', '/api/draft-requests', '/api/publish') or not planning.valid_id(key)
                or self.headers.get('Content-Type') != 'application/json'):
            self.send_error(404)
            return
        try:
            if parent == '/api/planning':
                planning.enqueue(key)
            elif parent == '/api/draft-requests':
                draft_worker.enqueue(find_item(key))
            else:
                row = publication.publish(key)
                self.respond(json.dumps(row, ensure_ascii=False).encode(),
                             'application/json; charset=utf-8')
                return
        except FileNotFoundError:
            self.send_error(404)
            return
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
            print(f'뉴스룸 요청 실패 {parent}/{key}: {error}', flush=True)
            self.send_error(500, 'Request failed')
            return
        self.send_response(202)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_PUT(self):
        path = urlsplit(self.path).path
        if path.startswith('/admin/'):
            admin_routes.handle(self, path)
        else:
            self.send_error(404)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/admin' or path.startswith('/admin/'):
            admin_routes.handle(self, path)
            return
        if path in ('/', '/index.html'):
            payload, content_type = page().encode(), 'text/html; charset=utf-8'
        elif path in ('/cardnews', '/cardnews/'):
            self.send_response(302)
            self.send_header('Location', '/admin')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        elif path in ('/dongne-ilbo', '/dongne-ilbo/'):
            payload = (ROOT.parent / 'dongne-ilbo' / 'index.html').read_bytes()
            content_type = 'text/html; charset=utf-8'
        elif path.startswith('/article-images/'):
            asset = article_images.asset(path.removeprefix('/article-images/'))
            if asset is None:
                self.send_error(404)
                return
            payload, content_type = asset.read_bytes(), ('image/png' if asset.suffix == '.png' else 'image/jpeg')
        elif path == '/api/publish':
            payload = json.dumps(publication.published_feed(), ensure_ascii=False).encode()
            content_type = 'application/json; charset=utf-8'
        elif path == '/api/drafts':
            payload = json.dumps(draft_index(), ensure_ascii=False).encode()
            content_type = 'application/json; charset=utf-8'
        elif path == '/api/draft-requests':
            payload = json.dumps(draft_worker.request_status(), ensure_ascii=False).encode()
            content_type = 'application/json; charset=utf-8'
        elif path == '/api/planning':
            payload = json.dumps(planning.jobs(), ensure_ascii=False).encode()
            content_type = 'application/json; charset=utf-8'
        elif path.startswith('/planning/'):
            key, _, asset = path.removeprefix('/planning/').partition('/')
            if not planning.valid_id(key) or asset not in ('', 'chart.svg'):
                self.send_error(404)
                return
            try:
                folder = planning.ROOT / key
                article = planning.read(folder / 'article.json')
                if asset:
                    payload = (folder / 'chart.svg').read_bytes()
                    content_type = 'image/svg+xml'
                else:
                    payload = planning.article_page(key, article).encode()
                    content_type = 'text/html; charset=utf-8'
            except FileNotFoundError:
                self.send_error(404)
                return
        elif path.startswith('/drafts/'):
            key = path.removeprefix('/drafts/')
            if len(key) != 64 or any(char not in '0123456789abcdef' for char in key):
                self.send_error(404)
                return
            file = draft_worker.DRAFTS / f'{key}.json'
            if not file.is_file():
                self.send_error(404)
                return
            payload = draft_page(json.loads(file.read_text(encoding='utf-8'))).encode()
            content_type = 'text/html; charset=utf-8'
        elif path == '/new-items.jsonl':
            payload = (ROOT / 'new-items.jsonl').read_bytes()
            content_type = 'application/x-ndjson; charset=utf-8'
        else:
            self.send_error(404)
            return
        self.respond(payload, content_type)

    def respond(self, payload, content_type):
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true', help='두 목록을 지금 한 번 확인')
    parser.add_argument('--with-drafts', action='store_true', help='기사 작성 워커도 함께 실행')
    args = parser.parse_args()
    initialize(ROOT)
    if args.once:
        check()
        return
    with ThreadingHTTPServer(('0.0.0.0', 8080), Handler) as server:
        with closing(connect(ROOT)) as db:
            export_updates(ROOT, db)
        stop = Event()
        worker = Thread(target=schedule, args=(stop,), daemon=True)
        worker.start()
        if args.with_drafts:
            Thread(target=planning.worker, args=(stop,), daemon=True).start()
            Thread(target=draft_worker.run, args=(stop,), daemon=True).start()
            Thread(target=publication.automatic, args=(stop,), daemon=True).start()
        print('뉴스룸 실행 중 · http://0.0.0.0:8080', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            worker.join()


if __name__ == '__main__':
    main()
