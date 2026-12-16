"""공개 출처를 확인하고 이전에 기록한 원문 링크와 비교한다."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import re
import subprocess
from xml.etree import ElementTree as ET

import source_http

BLOG = 'https://seths.blog/'
INSTAGRAM = 'https://www.instagram.com/hm_son7/'
VIDEOS = 'https://www.youtube.com/@MrBeast/videos'
CHANNEL = 'UCX6OQ3DkcsbYNE6H8uQQuVA'


def fetch(url):
    destination, data, _ = source_http.read(url)
    return destination, data


def timestamp(value):
    date = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if date.tzinfo is None:
        raise ValueError('시간대가 없는 게시 시각')
    return date


def entry(title, published, url, body=''):
    timestamp(published)
    if not url.startswith('https://'):
        raise ValueError('원문 링크 확인 실패')
    title = ' '.join(title.split())
    excerpt = ' '.join(body.split())
    result = {'title': title or excerpt[:120] or '내용 확인 필요',
              'published': published, 'url': url}
    if not title:
        result['title_is_summary'] = True
    return result


def blog():
    _, data = fetch(BLOG + 'feed/')
    posts = []
    for item in ET.fromstring(data).findall('./channel/item'):
        date = parsedate_to_datetime(item.findtext('pubDate', ''))
        parser = PageData()
        parser.feed(item.findtext('description', ''))
        posts.append(entry(item.findtext('title', ''), date.isoformat(),
                           item.findtext('link', ''), ' '.join(parser.text)))
    return posts, {}


class PageData(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.documents = []
        self.in_json = False

    def handle_starttag(self, tag, attrs):
        if tag == 'script':
            self.in_json = dict(attrs).get('type') in (
                'application/json', 'application/ld+json')

    def handle_endtag(self, tag):
        if tag == 'script':
            self.in_json = False

    def handle_data(self, data):
        if self.in_json:
            try:
                self.documents.append(json.loads(data))
            except ValueError:
                pass
        else:
            self.text.append(data)


def dictionaries(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from dictionaries(child)
    elif isinstance(value, list):
        for child in value:
            yield from dictionaries(child)


def instagram_embed():
    final_url, data = fetch(INSTAGRAM + 'embed/')
    if '/accounts/login' in final_url:
        raise ValueError('인스타그램 공개 임베드도 로그인 화면으로 이동했습니다.')
    payload = data.decode('utf-8')
    posts = {}
    for match in re.finditer(r'"contextJSON"\s*:\s*', payload):
        try:
            encoded, _ = json.JSONDecoder().raw_decode(payload[match.end():])
            context = json.loads(encoded)['context']
        except (ValueError, TypeError, KeyError):
            continue
        if context.get('username') != 'hm_son7':
            continue
        owner_id = str(context.get('owner_id') or '')
        for media in context.get('graphql_media', []):
            node = media.get('shortcode_media', {})
            code = node.get('shortcode')
            taken = node.get('taken_at_timestamp')
            if (not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', code)
                    or not owner_id or str(node.get('owner', {}).get('id')) != owner_id
                    or not isinstance(taken, (int, float))):
                continue
            edges = node.get('edge_media_to_caption', {}).get('edges', [])
            caption = edges[0].get('node', {}).get('text', '') if edges else ''
            url = f'https://www.instagram.com/p/{code}/'
            posts[url] = entry('', datetime.fromtimestamp(taken, timezone.utc).isoformat(),
                               url, caption)
    if not posts:
        raise ValueError('공개 임베드에서 손흥민 계정의 게시물 목록을 찾지 못했습니다.')
    return list(posts.values()), {}


def instagram():
    final_url, data = fetch(INSTAGRAM)
    if '/accounts/login' in final_url:
        return instagram_embed()
    page = PageData()
    page.feed(data.decode('utf-8'))
    posts = {}
    for node in dictionaries(page.documents):
        code = node.get('code') or node.get('shortcode')
        owner = node.get('owner') or node.get('user') or {}
        taken = node.get('taken_at') or node.get('taken_at_timestamp')
        if not code or owner.get('username') != 'hm_son7' or not isinstance(taken, (int, float)):
            continue
        caption = (node.get('caption') or {}).get('text', '')
        edges = node.get('edge_media_to_caption', {}).get('edges', [])
        if not caption and edges:
            caption = edges[0].get('node', {}).get('text', '')
        url = f'https://www.instagram.com/p/{code}/'
        posts[url] = entry('', datetime.fromtimestamp(taken, timezone.utc).isoformat(),
                           url, caption)
    return (list(posts.values()), {}) if posts else instagram_embed()


def youtube_video_ids(page):
    page = page.decode('utf-8')
    match = re.search(r'(?:var ytInitialData\s*=|window\["ytInitialData"\]\s*=)\s*', page)
    if not match:
        raise ValueError('동영상 탭의 게시물 목록을 확인하지 못함')
    data, _ = json.JSONDecoder().raw_decode(page[match.end():])
    tabs = data['contents']['twoColumnBrowseResultsRenderer']['tabs']
    tab = next((item['tabRenderer'] for item in tabs
                if item.get('tabRenderer', {}).get('selected')), {})
    ids = set()
    for item in dictionaries(tab.get('content', {})):
        if item.get('contentType') == 'LOCKUP_CONTENT_TYPE_VIDEO':
            ids.add(item.get('contentId'))
        if 'videoRenderer' in item:
            ids.add(item['videoRenderer'].get('videoId'))
    if not ids:
        raise ValueError('동영상 탭의 영상 ID를 확인하지 못함')
    return ids


def youtube():
    _, page = fetch(VIDEOS)
    try:
        ids = youtube_video_ids(page)
    except (ValueError, KeyError, TypeError):
        _, page, _ = source_http.read(VIDEOS, user_agent='Mozilla/5.0')
        ids = youtube_video_ids(page)
    _, feed = fetch(f'https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL}')
    posts = []
    ns = {'a': 'http://www.w3.org/2005/Atom',
          'yt': 'http://www.youtube.com/xml/schemas/2015'}
    for item in ET.fromstring(feed).findall('a:entry', ns):
        video_id = item.findtext('yt:videoId', namespaces=ns)
        if video_id in ids:
            posts.append(entry(item.findtext('a:title', '', ns),
                               item.findtext('a:published', '', ns),
                               f'https://www.youtube.com/watch?v={video_id}'))
    return posts, {}


def x_posts():
    run = subprocess.run(['lab-x-watch', 'elonmusk'], capture_output=True,
                         text=True, timeout=30, check=True)
    data = json.loads(run.stdout)
    checked = data.get('checkedAt')
    meta = {'central_checked_at': checked, 'central_status': data.get('status')}
    items = data.get('items')
    if data.get('status') != 'ready' or data.get('stale') or not checked:
        return [], {**meta, 'error': '중앙 수집 서버에서 게시물 확인 실패'}
    if datetime.now(timezone.utc) - timestamp(checked) > timedelta(hours=24):
        return [], {**meta, 'error': '중앙 수집 서버의 확인 시각이 24시간보다 오래됨'}
    if not isinstance(items, list):
        return [], {**meta, 'error': '중앙 수집 서버의 게시물 목록을 읽을 수 없음'}
    posts = []
    for item in items:
        body = item.get('text') or ''
        post = entry(item.get('title') or '', item['published'], item['url'], body)
        posts.append({**post, 'text': body})
    return posts, meta
