"""공식 보도자료 첨부 파일과 DART 공시 본문을 읽는다."""
from html import unescape
from io import BytesIO
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

import source_http

ARTICLE_LIMIT = 2_000_000
ATTACHMENT_LIMIT = 16_000_000
XML_LIMIT = 8_000_000
DART = 'dart.fss.or.kr'
KOREA = {'www.korea.kr', 'm.korea.kr', 'korea.kr'}
PARAGRAPH = '{http://www.hancom.co.kr/hwpml/2011/paragraph}p'
TEXT = '{http://www.hancom.co.kr/hwpml/2011/paragraph}t'
DOWNLOAD = re.compile(r'/common/download\.do\?fileId=\d+&tblKey=GMN')


def dart_viewer(url, html):
    parts = urlsplit(url)
    receipt = parse_qs(parts.query).get('rcpNo', [''])[0]
    if parts.hostname != DART or not re.fullmatch(r'\d{14}', receipt):
        return None
    for match in re.finditer(
        r'''\bviewDoc\(\s*["'](\d{14})["']\s*,\s*["'](\d+)["']\s*,\s*["'](\d+)["']\s*,'''
        r'''\s*["'](\d+)["']\s*,\s*["'](\d+)["']\s*,\s*["'](HTML|dart3\.xsd)["']''', html
    ):
        if match[1] == receipt:
            keys = ('rcpNo', 'dcmNo', 'eleId', 'offset', 'length', 'dtd')
            return f'https://{DART}/report/viewer.do?' + urlencode(dict(zip(keys, match.groups())))
    return None


def paragraph_text(node):
    if node.tag == PARAGRAPH:
        return ''
    if node.tag == TEXT:
        return ''.join(node.itertext())
    return ''.join(paragraph_text(child) for child in node)


def hwpx_text(data):
    with ZipFile(BytesIO(data)) as archive:
        sections = [info for info in archive.infolist()
                    if re.fullmatch(r'Contents/section\d+\.xml', info.filename)]
        if not sections or sum(info.file_size for info in sections) > XML_LIMIT:
            raise ValueError('한글 첨부 파일에서 읽을 수 있는 본문이 없습니다.')
        paragraphs = []
        for info in sorted(sections, key=lambda info: int(re.search(r'\d+', info.filename)[0])):
            document = ET.fromstring(archive.read(info))
            for paragraph in document.iter(PARAGRAPH):
                text = ''.join(paragraph_text(child) for child in paragraph).strip()
                if text:
                    paragraphs.append(text)
    return '\n'.join(paragraphs)


def korea_attachments(url, html):
    parts = urlsplit(url)
    if parts.hostname not in KOREA or parts.path != '/briefing/pressReleaseView.do':
        return [], []
    links = []
    for href, block in re.findall(r'<a\b[^>]*\bhref="([^"]+)"[^>]*>(.*?)</a>', html, re.I | re.S):
        href = unescape(href)
        if (DOWNLOAD.fullmatch(href) and re.search(r'\.hwpx\s*$', block, re.I)
                and href not in links):
            links.append(href)
    documents = []
    failed = []
    for href in links[:2]:
        attachment = urljoin(url, href)
        try:
            destination, content, _ = source_http.read(attachment, max_bytes=ATTACHMENT_LIMIT)
            if urlsplit(destination).hostname not in KOREA:
                raise ValueError('공식 자료 사이트 밖으로 이동했습니다.')
            text = hwpx_text(content)
            if not text:
                raise ValueError('첨부 파일 본문이 비어 있습니다.')
            documents.append((attachment, text))
        except (source_http.SourceReadError, BadZipFile, ET.ParseError, ValueError) as error:
            failed.append(error)
    return documents, failed
