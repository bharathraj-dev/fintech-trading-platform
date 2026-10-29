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
