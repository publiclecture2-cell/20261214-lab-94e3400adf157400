"""편집자가 고른 기사와 최신 기사 목록을 공개 홈페이지에 올린다."""
from datetime import datetime
from time import monotonic
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import json
import re
import subprocess

import article_images
import draft_worker

PUBLIC = article_images.ASSETS.parent
FEED = PUBLIC / 'latest.json'
LOCK = Lock()
SITE = 'kingkong'
LIMIT = 6
ARCHIVE_TEMPLATE = Path(__file__).with_name('archive.html')
START = '<!-- latest-cards:start -->'
END = '<!-- latest-cards:end -->'


def feed():
    return json.loads(FEED.read_text(encoding='utf-8'))


def published_feed():
    with LOCK:
        return feed()


def cards(entries):
    blocks = []
    for row in [item for item in entries if not item.get('archive_only')][:LIMIT]:
        image = (f'<img class="latest-image" src="{escape(row["image"])}" width="1200" height="800" '
                 'alt="" loading="lazy">') if row.get('image') else ''
        blocks.append(
            f'<article class="latest-card">{image}<div class="latest-copy">'
            f'<p>{escape(row["section"])}</p><h3><a href="{escape(row["path"])}">'
            f'{escape(row["title"])}</a></h3><p>{escape(row["summary"])}</p></div></article>')
    return '\n'.join(blocks)


def archive_page(entries):
    rows = []
    for item in entries:
        path = escape(item['path'])
        image = (f'<img src="{escape(item["image"])}" width="1200" height="800" alt="" loading="lazy">'
                 if item.get('image') else '')
        when = item.get('published_at')
        date = (f' · <time datetime="{escape(when)}">{escape(when[:10])}</time>' if when else '')
        rows.append(
            '<li class="archive-entry"><div>'
            f'<p class="category">{escape(item["section"])}{date}</p>'
            f'<h2><a href="{path}">{escape(item["title"])}</a></h2>'
            f'<p class="summary">{escape(item["summary"])}</p></div>{image}</li>')
    template = ARCHIVE_TEMPLATE.read_text(encoding='utf-8')
    return template.replace('{{COUNT}}', str(len(entries))).replace('{{ENTRIES}}', '\n'.join(rows))


def article_page(draft, section, when):
    title = escape(draft['title'])
    cover = article_images.figure(draft, '../assets/')
    body = ''.join(f'<p>{escape(p)}</p>' for p in draft['body'])
    links = []
    for url in (draft.get('verified_url'), draft['url']):
        if url and urlsplit(url).scheme == 'https' and urlsplit(url).hostname and url not in links:
            links.append(url)
    if not links:
        raise ValueError('공개 기사에는 열 수 있는 HTTPS 출처가 필요합니다.')
    refs = ''.join(f'<li><a href="{escape(url)}">{escape(urlsplit(url).hostname)}</a></li>' for url in links)
    return f'''<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · 동네일보</title>
<link rel="manifest" href="/manifest.json"><link rel="apple-touch-icon" sizes="180x180" href="/icons/dongne-ilbo-180.png">
<meta name="apple-mobile-web-app-title" content="동네일보">
<meta name="theme-color" content="#281139">
<style>body{{margin:0;background:#f8f4eb;color:#271732;font:1.05rem/1.8 system-ui,sans-serif}}
header{{background:#281139;color:#f8f4eb;padding:.8rem max(1rem,calc((100% - 46rem)/2))}}
main{{max-width:46rem;margin:auto;padding:clamp(1rem,4vw,2.5rem)}}
h1{{font:900 clamp(1.75rem,5vw,3rem)/1.3 serif;word-break:keep-all;overflow-wrap:anywhere}}
a{{color:inherit;text-underline-offset:.2em}} small,figcaption{{color:#65536a}} figure{{margin:1.2rem 0}}
img{{display:block;width:100%;height:auto;border-radius:.35rem}} article p:first-of-type{{font-weight:700}}</style>
<link rel="stylesheet" href="/assets/typography.css">
</head>
<body><header><a href="../#latest">동네일보 · 새 기사</a></header><main><article>
<h1>{title}</h1><small>{escape(section)} · <time datetime="{when.date()}">{when.date()}</time> 공개</small>
<p><small>자료 제공 {escape(draft['publisher'])} · {escape(draft.get('date_label', draft['published']))}</small></p>
{cover}{body}<footer><h2>출처</h2><ul>{refs}</ul></footer></article></main></body></html>'''


def replace(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def publish(key):
    with LOCK:
        entries = feed()
        existing = next((row for row in entries if row['id'] == key), None)
        if existing:
            return existing
        draft = json.loads((draft_worker.DRAFTS / f'{key}.json').read_text(encoding='utf-8'))
        if draft.get('practice') or draft.get('decision') != 'draft' or not draft.get('body'):
            raise ValueError('연습용 또는 본문이 없는 원고는 공개할 수 없습니다.')
        when = datetime.now(ZoneInfo('Asia/Seoul'))
        cover = article_images.get(draft)
        section = draft.get('section') or '동네일보'
        path = f'articles/news-{key[:20]}.html'
        row = {'id': key, 'path': path, 'title': draft['title'],
               'section': section, 'published_at': when.isoformat(timespec='seconds'),
               'summary': re.split(r'(?<=[다요])\.\s', draft['body'][0], maxsplit=1)[0].rstrip('.') + '.',
               'image': f'assets/{cover.filename}' if cover else None}
        entries.insert(0, row)
        index = PUBLIC / 'index.html'
        home = index.read_text(encoding='utf-8')
        prefix, start, rest = home.partition(START)
        _, end, suffix = rest.partition(END)
        if not start or not end:
            raise ValueError('첫 화면에서 새 기사 영역을 찾을 수 없습니다.')
        target = PUBLIC / path
        if target.exists():
            raise ValueError('같은 이름의 기사 파일이 이미 있습니다.')
        updates = {
            target: article_page(draft, section, when).encode(),
            FEED: (json.dumps(entries, ensure_ascii=False, indent=2) + '\n').encode(),
            PUBLIC / 'archive.html': archive_page(entries).encode(),
            index: (prefix + START + '\n' + cards(entries) + '\n' + END + suffix).encode(),
        }
        before = {file: file.read_bytes() if file.exists() else None for file in updates}
        try:
            for file, data in updates.items():
                replace(file, data)
            deploy = PUBLIC.parent / 'cloud-newsroom' / 'deploy.sh'
            command = ['bash', str(deploy)] if deploy.is_file() else ['lab-publish', SITE, str(PUBLIC)]
            run = subprocess.run(command, cwd=PUBLIC, text=True, capture_output=True, timeout=180)
            if run.returncode:
                print(f'홈페이지 배포 실패: {run.stderr.strip()}', flush=True)
                raise RuntimeError('공개 주소에 올리지 못했습니다.')
        except (OSError, RuntimeError, subprocess.SubprocessError):
            for file, data in before.items():
                if data is None:
                    file.unlink(missing_ok=True)
                else:
                    replace(file, data)
            raise
        return row


def automatic(stop):
    """Publish completed, opted-in drafts. A saved draft survives failures and restarts."""
    retry_at = {}
    while not stop.is_set():
        try:
            live = {item['id'] for item in published_feed()}
            pending = []
            for file in draft_worker.DRAFTS.glob('*.json'):
                if file.stem in live or monotonic() < retry_at.get(file.stem, 0):
                    continue
                try:
                    draft = json.loads(file.read_text(encoding='utf-8'))
                    if (draft.get('auto_publish') is True and not draft.get('practice')
                            and draft.get('decision') == 'draft'):
                        pending.append((draft['created'], file.stem))
                except (OSError, KeyError, ValueError) as error:
                    print(f'자동 공개 원고 읽기 실패 {file.stem}: {error}', flush=True)
                    retry_at[file.stem] = monotonic() + 60
            for _, key in sorted(pending):
                if stop.is_set():
                    return
                try:
                    row = publish(key)
                    retry_at.pop(key, None)
                    print(f'자동 공개 완료 {row["path"]}', flush=True)
                except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    retry_at[key] = monotonic() + 60
                    print(f'자동 공개 재시도 대기 {key}: {error}', flush=True)
        except (OSError, KeyError, ValueError) as error:
            print(f'공개 목록 읽기 실패: {error}', flush=True)
        stop.wait(5)
