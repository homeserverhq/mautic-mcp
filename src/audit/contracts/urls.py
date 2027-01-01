"""Client-facing public URL contract (Section 3L)."""

from __future__ import annotations

import os
import re
from urllib.parse import urlparse

from ..expect import first_entity, require
from ..harness import Scenario, scenario
from . import _helpers as h

URL_TOOLS = ["create_form", "get_form_by_id", "delete_form_by_id"]


@scenario("urls", "public_url_rewriting", tools=URL_TOOLS)
def public_url_rewriting(sc: Scenario) -> None:
    form_id = h.create_form(sc, "urls-form")
    call = sc.call("get form full for url", "get_form_by_id",
                   {"id": int(form_id), "include_all_fields": True})
    entity = first_entity(call, "form")
    html = str(entity.get("cachedHtml") or "")
    require(bool(html), "form cachedHtml is empty; cannot verify emitted URLs")

    public = os.getenv("MAUTIC_PUBLIC_URL", "").strip().rstrip("/")
    base = os.getenv("MAUTIC_BASE_URL", "").strip().rstrip("/")
    expected_origin = public or base
    require(bool(expected_origin),
            "neither MAUTIC_PUBLIC_URL nor MAUTIC_BASE_URL is set in audit env")
    urls = re.findall(r"https?://[^\s\"'<>]+", html)
    require(bool(urls), f"no URL found in form cachedHtml: {html[:300]!r}")
    wrong = [u for u in urls if not u.startswith(expected_origin)]
    require(not wrong,
            f"emitted URL(s) {wrong[:5]} do not start with expected origin {expected_origin!r}")

    if public and base and public != base:
        base_host = urlparse(base).netloc
        public_host = urlparse(public).netloc
        if base_host and base_host != public_host:
            require(base_host not in html,
                    f"internal host {base_host!r} leaked into client-facing URL(s)")
            require(public_host in html,
                    f"public host {public_host!r} missing from emitted URL(s)")

    sc.call("delete urls form", "delete_form_by_id", {"id": int(form_id)})
