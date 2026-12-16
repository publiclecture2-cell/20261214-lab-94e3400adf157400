"""공식 아티스트 공지 목록에서 제목, 날짜, 원문을 추출한다."""
from html import unescape
from html.parser import HTMLParser
import json
import re
from urllib.parse import urljoin

from social import fetch

BTS = 'https://bts-official.jp/news/'
STRAY_KIDS = 'https://straykids.jype.com/notice'


class Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        if tag == 'p':
            self.current = []

    def handle_endtag(self, tag):
        if tag == 'p' and self.current is not None:
            self.parts.append(' '.join(''.join(self.current).split()))
            self.current = None

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)


def bts():
    _, raw = fetch(BTS)
    items = []
    for link, fragment in re.findall(r'href="(/news/[a-z0-9]+)"[^>]*>(.*?)</a>', raw.decode(), re.S):
        parser = Paragraphs()
        parser.feed(fragment)
        if len(parser.parts) >= 3 and re.fullmatch(r'\d{4}\.\d{2}\.\d{2}', parser.parts[1]):
            items.append({'title': parser.parts[-1], 'published': parser.parts[1].replace('.', '-'),
                          'url': urljoin(BTS, link)})
    return items, {}


def stray_kids():
    _, raw = fetch(STRAY_KIDS)
    html = raw.decode()
    items = {}
    for value in re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html):
        payload = json.loads(value)
        pattern = (r'"href":"(/notice/[a-z0-9]+)\?NoticeNumber=\d+".*?'
                   r'"className":"tit","children":("(?:[^"\\]|\\.)*").*?'
                   r'"className":"date","children":"(\d{4}-\d{2}-\d{2})"')
        for link, title, date in re.findall(pattern, payload):
            url = urljoin(STRAY_KIDS, link)
            items[url] = {'title': unescape(json.loads(title)), 'published': date, 'url': url}
    return list(items.values()), {}
