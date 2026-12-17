"""
[InfluenceOps] backend/url_safety.py
==============================================================================
SSRF(Server-Side Request Forgery) 방어 유틸리티
- 외부 URL 요청 전 http/https 스킴, 내부 호스트명, 사설/루프백/링크로컬(AWS 메타데이터 포함)
  IP 대역 접근을 원천 차단합니다.
==============================================================================
"""

import ipaddress
import socket
from urllib.parse import urlparse

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
    "db",
    "backend",
    "frontend",
    "prometheus",
    "grafana",
}


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_http_url(raw_url: str) -> str:
    """
    외부 공개 웹 URL인지 검증합니다.
    내부망·루프백·AWS 메타데이터(169.254.169.254) 등 위험 주소이면 ValueError를 발생시킵니다.
    """
    target = (raw_url or "").strip()
    if not target:
        raise ValueError("URL이 비어 있습니다.")

    parsed = urlparse(target)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("http 또는 https URL만 허용됩니다.")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("유효한 호스트명이 없습니다.")

    if host in _BLOCKED_HOSTNAMES or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("내부 네트워크 호스트에는 접근할 수 없습니다.")

    # IP 리터럴 직접 입력 검사 (오프라인 환경에서도 즉시 차단)
    if _is_forbidden_ip(host):
        raise ValueError("사설 IP 또는 메타데이터 주소에는 접근할 수 없습니다.")

    # DNS 해석 결과가 내부/사설 IP를 가리키는 경우 차단 (DNS Rebinding / 내부 도메인 방어)
    try:
        addr_info = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        for item in addr_info:
            resolved_ip = item[4][0]
            if _is_forbidden_ip(resolved_ip):
                raise ValueError("내부 네트워크 IP로 해석되는 URL에는 접근할 수 없습니다.")
    except ValueError:
        raise
    except OSError:
        # 오프라인 테스트/일시적 DNS 오류 시 리터럴 검사 통과분만 허용 (실제 요청 단계에서 안전 실패)
        pass

    return target
