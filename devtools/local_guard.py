"""로컬 전용 서버들이 같이 쓰는 작은 보안 도우미 (표준 라이브러리만 사용).

DNS 리바인딩 공격 막기:
  악성 사이트가 자기 도메인(evil.example)을 127.0.0.1로 가리키게 바꾸면, 브라우저는
  그 사이트의 자바스크립트가 내 로컬 서버(127.0.0.1:8765)를 부르는 것을 "같은 사이트"로 착각합니다.
  이때 요청의 Host 헤더에는 evil.example:8765 가 들어 있으므로,
  Host 가 127.0.0.1 / localhost / [::1] 이고 포트까지 정확히 맞을 때만 응답하면 막을 수 있습니다.
"""
from __future__ import annotations

ALLOWED_HOST_NAMES = frozenset({"127.0.0.1", "localhost", "[::1]"})


def host_header_ok(host_header: str | None, port: int) -> bool:
    """Host 헤더가 '허용된 이름 + 이 서버의 포트'인지 검사합니다.

    >>> host_header_ok("127.0.0.1:8765", 8765)
    True
    >>> host_header_ok("localhost:9999", 8765)   # 포트가 다름
    False
    >>> host_header_ok("evil.example:8765", 8765)
    False
    """
    host = (host_header or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):  # IPv6 주소는 [::1]:8765 모양
        end = host.find("]")
        if end == -1:
            return False
        name, rest = host[: end + 1], host[end + 1 :]
    else:
        name, sep, port_text = host.partition(":")
        rest = sep + port_text
    if name not in ALLOWED_HOST_NAMES:
        return False
    if rest == "":
        return port == 80  # 포트를 생략하면 브라우저는 80번으로 간주합니다
    port_text = rest[1:]
    if not rest.startswith(":") or not port_text.isdigit() or len(port_text) > 5:
        return False
    return int(port_text) == port


HOST_REJECT_MESSAGE = "허용되지 않은 Host 헤더입니다. 터미널에 표시된 http://127.0.0.1:포트 주소로 접속하세요."
