"""공개 원문을 읽고 순간적인 연결 실패를 한 번 더 시도한다."""
import errno
import re
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class SourceReadError(OSError):
    def __init__(self, message, *, temporary=False):
        super().__init__(message)
        self.temporary = temporary


def explain(error):
    if isinstance(error, SourceReadError):
        return error
    if isinstance(error, HTTPError):
        return SourceReadError(f'원문 사이트가 HTTP {error.code} 응답을 보냈습니다.',
                               temporary=error.code in (408, 429, 500, 502, 503, 504))
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, TimeoutError) or re.search(r'timed? out|timeout', str(reason), re.I):
        return SourceReadError('원문 사이트가 정해진 시간 안에 응답하지 않았습니다.', temporary=True)
    if isinstance(reason, OSError) and reason.errno in (
        errno.ECONNRESET, errno.ECONNABORTED, errno.ECONNREFUSED,
        errno.EHOSTUNREACH, errno.ENETUNREACH, errno.EPIPE
    ):
        return SourceReadError('원문 사이트와 연결이 끊겼거나 연결할 수 없었습니다.', temporary=True)
    return SourceReadError('원문 사이트와 안전하게 연결하지 못했습니다.')


def read(url, *, limits=(8, 15), max_bytes=None, user_agent=None):
    opened = Request(url, headers={'User-Agent': user_agent}) if user_agent else url
    for index, seconds in enumerate(limits):
        try:
            with urlopen(opened, timeout=seconds) as response:
                data = response.read() if max_bytes is None else response.read(max_bytes)
                return response.url, data, response.headers.get_content_charset()
        except (OSError, ValueError) as error:
            issue = explain(error)
            if not issue.temporary:
                raise issue from error
            if index == len(limits) - 1:
                raise SourceReadError(f'{issue} 다시 시도했지만 결과는 같았습니다.',
                                      temporary=True) from error
            sleep(.4)
    raise ValueError('요청에 사용할 대기 시간이 필요합니다.')
