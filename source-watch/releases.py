"""공식 보도자료 목록과 DART RSS를 읽는다."""
from datetime import date
from email.utils import parsedate_to_datetime
from html import unescape
import re
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

from social import PageData, fetch

SEOUL = 'https://www.seoul.go.kr/news/news_report.do'
PRESIDENT = 'https://www.korea.kr/briefing/presidentList.do'
WHITE_HOUSE = 'https://www.whitehouse.gov/releases/'
SAMSUNG = 'https://api.samsungmobilepress.com/press-releases/'
FINANCE = ('https://www.korea.kr/briefing/pressReleaseList.do'
           '?repCode=A00041&repCodeType=%EC%A0%95%EB%B6%80%EB%B6%80%EC%B2%98')
DART = 'https://dart.fss.or.kr/api/companyRSS.xml?crpCd=00126380'
DATE = r'\d{4}[.-]\d{2}[.-]\d{2}'


def clean(markup):
    parser = PageData()
    parser.feed(markup)
    return ' '.join(' '.join(parser.text).split())


def item(title, published, url):
    date.fromisoformat(published[:10])
    return {'title': clean(title), 'published': published, 'url': url}


def seoul():
    _, data = fetch(SEOUL)
    html = data.decode()
    board = re.search(r'\bbbsNo\s*=\s*"(\d+)"', html)
    if not board:
        raise ValueError('보도자료 게시판 번호를 확인할 수 없음')
    rows = re.findall(r'<tr\b[^>]*>(.*?)</tr>', html, re.S)
    posts = []
    for row in rows:
        link = re.search(r"fnTbbsView\('(\d+)'\)[^>]*>(.*?)</a>", row, re.S)
        day = re.search(r'<td[^>]*>\s*(' + DATE + r')\s*</td>', row)
        if link and day:
            url = f'{SEOUL}?bbsNo={board[1]}&nttNo={link[1]}'
            posts.append(item(link[2], day[1], url))
    return posts, {}


def korea(url, view):
    _, data = fetch(url)
    html = data.decode()
    pattern = rf'<a\s+href="(/briefing/{view}\.do\?newsId=\d+)[^"]*"[^>]*>(.*?)</a>'
    posts = {}
    for link, body in re.findall(pattern, html, re.S):
        title = re.search(r'<strong[^>]*>(.*?)</strong>', body, re.S)
        day = re.search(r'<span>\s*(' + DATE + r')\s*</span>', body)
        if title and day:
            posts[link] = item(title[1], day[1].replace('.', '-'), urljoin(url, link))
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', html, re.S):
        link = re.search(pattern, row, re.S)
        day = re.search(r'<span class="date">\s*(' + DATE + r')\s*</span>', row)
        if link and day:
            posts[link[1]] = item(link[2], day[1].replace('.', '-'), urljoin(url, link[1]))
    return list(posts.values()), {}


def white_house():
    _, data = fetch(WHITE_HOUSE)
    posts = []
    for row in re.findall(r'<li\b[^>]*\bcategory-releases\b[^>]*>(.*?)</li>', data.decode(), re.S):
        link = re.search(r'<h2\b[^>]*>\s*<a href="([^"]+)"[^>]*>(.*?)</a>', row, re.S)
        day = re.search(r'<time datetime="([^"]+)"', row)
        if link and day:
            posts.append(item(link[2], day[1], unescape(link[1])))
    return posts, {}


def samsung():
    _, data = fetch(SAMSUNG)
    pattern = r'<a href="(/press-releases/[^"]+)"[^>]*class="contents"[^>]*>\s*<p class="date">([^<]+)</p>\s*<p class="title">(.*?)</p>'
    posts = []
    months = ('January February March April May June July August September October '
              'November December').split()
    for link, published, title in re.findall(pattern, data.decode(), re.S):
        month, day, year = published.replace(',', '').split()
        iso = date(int(year), months.index(month) + 1, int(day)).isoformat()
        posts.append(item(title, iso, urljoin(SAMSUNG, link)))
    return posts, {}


def dart():
    _, data = fetch(DART)
    posts = []
    for row in ET.fromstring(data).findall('./channel/item'):
        published = parsedate_to_datetime(row.findtext('pubDate', '')).isoformat()
        posts.append(item(row.findtext('title', ''), published, row.findtext('link', '')))
    return posts, {}
