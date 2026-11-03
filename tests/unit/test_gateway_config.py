"""Guards for edge configuration that silently breaks the browser app.

A Content-Security-Policy that omits an explicit ``script-src`` falls back to
``default-src``, which forbids inline scripts. The Next.js App Router delivers its
React Server Component payload in inline ``<script>`` tags, so that fallback makes
every route render as a blank page while the server still returns HTTP 200 and
every asset still resolves. That failure is invisible to HTTP-level tests, hence
this check.
"""

import re
from pathlib import Path

import pytest

NGINX_CONF = Path(__file__).resolve().parents[2] / "gateway" / "nginx" / "nginx.conf"


@pytest.fixture(scope="module")
def csp() -> str:
    text = NGINX_CONF.read_text()
    match = re.search(r'add_header\s+Content-Security-Policy\s+"([^"]+)"', text)
    assert match is not None, "nginx.conf must send a Content-Security-Policy header"
    return match.group(1)


def _directive(csp: str, name: str) -> str | None:
    for part in csp.split(";"):
        tokens = part.split()
        if tokens and tokens[0] == name:
            return " ".join(tokens[1:])
    return None


def test_csp_sets_script_src_explicitly(csp):
    """Relying on default-src for scripts is what blanked the UI."""
    assert _directive(csp, "script-src") is not None, (
        "Content-Security-Policy needs an explicit script-src; default-src 'self' blocks "
        "the inline RSC bootstrap and the whole app renders blank"
    )


def test_csp_allows_the_nextjs_inline_bootstrap(csp):
    script_src = _directive(csp, "script-src") or ""
    assert "'self'" in script_src
    assert "'unsafe-inline'" in script_src, (
        "Next.js hydrates from inline scripts; without 'unsafe-inline' (or a nonce) "
        "nothing renders"
    )


def test_csp_allows_the_market_websocket(csp):
    connect_src = _directive(csp, "connect-src") or ""
    assert "ws:" in connect_src, "the ticker feed connects over ws:// through the same origin"


def test_api_rate_limit_is_keyed_on_the_caller_not_only_the_address():
    """A per-address API bucket punishes everyone behind one NAT and hides one client
    inside a crowd. The zone has to key on the mapped caller variable, with the address
    as the anonymous fallback."""
    text = NGINX_CONF.read_text()

    assert re.search(r"map\s+\$http_authorization\s+\$api_caller", text), (
        "the edge must map Authorization (falling back to the client address) to $api_caller"
    )
    assert re.search(r"limit_req_zone\s+\$api_caller\s+zone=api_requests", text), (
        "api_requests must be keyed on $api_caller, not on $binary_remote_addr"
    )
    # Brute force is still an attack from an address, so sign-in keeps the address key.
    assert re.search(r"limit_req_zone\s+\$binary_remote_addr\s+zone=auth_requests", text)
