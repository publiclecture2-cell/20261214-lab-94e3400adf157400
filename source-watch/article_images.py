"""공개 사용 조건을 확인한 기사 자료사진."""
from dataclasses import dataclass
from html import escape
from pathlib import Path
import re
from urllib.parse import quote

ASSETS = Path(__file__).resolve().parent.parent / 'newsroom-public' / 'assets'
LICENSES = {
    'CC BY 4.0': 'licenses/by/4.0/',
    'CC BY 3.0': 'licenses/by/3.0/',
    'CC BY-SA 4.0': 'licenses/by-sa/4.0/',
    'CC0': 'publicdomain/zero/1.0/',
    '퍼블릭 도메인': 'publicdomain/mark/1.0/',
}


@dataclass(frozen=True)
class Cover:
    filename: str
    original: str
    alt: str
    credit: str
    license: str
    topics: str

    def caption(self):
        source = 'https://commons.wikimedia.org/wiki/File:' + quote(self.original.replace(' ', '_'))
        license_url = 'https://creativecommons.org/' + LICENSES[self.license]
        return (f'자료사진 · {escape(self.alt)} · 사진 <a href="{escape(source)}">{escape(self.credit)}</a>'
                f' · <a href="{license_url}">{self.license}</a>')


COVERS = (
    Cover('photo-delivery.jpg', 'Food Delivery Service.jpg', '2017년 미국 뉴욕의 자전거 배달원',
          'Julia Justo', '퍼블릭 도메인', r'배달앱|배달비|중개수수료'),
    Cover('photo-jeonju.jpg', 'Jeonju Bus Route 165.jpg', '2014년 전주시 165번 시내버스',
          'Minseong Kim', 'CC BY-SA 4.0', r'전주.*(?:버스|교통|통학)|모두의카드'),
    Cover('photo-gwangju.jpg', 'Gwangju Bus Route Jinwol79.jpg', '광주 진월79번 시내버스',
          'Minseong Kim', 'CC BY-SA 4.0', r'광주.*(?:버스|환승|G-패스)|G-패스'),
    Cover('photo-studio.jpg', 'Mixing console.jpg', '16채널 음향 믹싱 콘솔',
          'Rodrigo César', '퍼블릭 도메인', r'창작기지|미디어실|창작공간|녹음실'),
    Cover('photo-phone.jpg', 'Black smartphone in hand (Unsplash).jpg', '손에 든 스마트폰',
          'Dennis Cortés', 'CC0', r'보이스피싱|딥보이스|합성 음성|자녀 목소리'),
    Cover('photo-school.jpg', 'School zone sign.jpg', '국내 어린이보호구역 표지판',
          'Sarang', '퍼블릭 도메인', r'통학로|어린이보호구역|학교 주변.*안전'),
    Cover('photo-bts-japan.jpg', 'BTS at the end of Love Yourself concert in Nagoya, 13 January 2019.jpg',
          '2019년 일본 나고야 러브 유어셀프 공연의 BTS', 'I Dare U JK', 'CC BY 3.0',
          r'(?:BTS|방탄소년단).*일본'),
    Cover('photo-bts-seoul.jpg', 'BTS COMEBACK LIVE ARIRANG (55160717382).jpg',
          '2026년 3월 21일 서울 광화문 일대의 BTS 아리랑 컴백 행사',
          '이정우 / 문화체육관광부', 'CC BY-SA 4.0', r'(?:BTS|방탄소년단).*아리랑'),
    Cover('photo-bts-london.jpg', 'BTS in concert at Wembley Stadium, 2 June 2019 01.jpg',
          '2019년 영국 런던 웸블리 스타디움에서 공연하는 BTS',
          'NenehTrainer', 'CC BY 3.0', r'BTS|방탄소년단'),
    Cover('photo-skz.png', 'Stray Kids at Incheon Airport, May 3, 2024.png',
          '2024년 5월 인천공항에서 촬영한 스트레이 키즈', '티비텐', 'CC BY 3.0',
          r'스트레이\s?키즈|Stray Kids|SKZ-REPLAY'),
    Cover('photo-samsung.jpg', 'Samsung Electronics Suwon.JPG', '2015년 수원 삼성전자 본사 건물',
          'Hyolee2', 'CC BY-SA 4.0', r'삼성전자'),
    Cover('photo-bank.jpg', 'BOK main office3.jpg', '2008년 서울 한국은행 본점',
          'Mostly1', '퍼블릭 도메인', r'한국은행'),
    Cover('photo-krx.jpg', '한국거래소 2025.jpg', '2025년 서울 여의도 한국거래소 서울사무소',
          'Narubaru7', 'CC BY 4.0', r'한국거래소|국내.*주식.*투자|자본시장'),
    Cover('photo-blue-house.jpg', 'Blue House, Seoul.jpg', '서울 청와대 본관',
          'Rtflakfizer', 'CC BY-SA 4.0', r'이재명 대통령|청와대'),
    Cover('photo-dukovany.jpg', 'Nuclear.power.plant.Dukovany.jpg', '2005년 체코 두코바니 원전 전경',
          'Petr Adamek', '퍼블릭 도메인', r'두코바니'),
)


def asset(filename):
    if any(cover.filename == filename for cover in COVERS):
        path = ASSETS / filename
        if path.is_file():
            return path
    return None


def get(article):
    title = article['title']
    return next((cover for cover in COVERS
                 if re.search(cover.topics, title, re.IGNORECASE) and asset(cover.filename)), None)


def attach(article):
    cover = get(article)
    if cover:
        article['image'] = cover.filename
    else:
        article.pop('image', None)


def figure(article, prefix='/article-images/'):
    cover = get(article)
    if cover is None:
        return ''
    return (f'<figure class="article-cover"><img src="{escape(prefix + cover.filename)}" '
            f'alt="{escape(cover.alt)}"><figcaption>{cover.caption()}</figcaption></figure>')
