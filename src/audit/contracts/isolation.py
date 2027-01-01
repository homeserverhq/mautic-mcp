"""Disposable second-user identity / isolation contract (Section 6.8 D7)."""

from __future__ import annotations

from ..expect import find_items, first_entity, require
from ..harness import Scenario, scenario
from ..mcp_client import AuditClient
from . import _helpers as h

ISOLATION_TOOLS = [
    "get_current_user", "create_contact", "delete_contact_by_id",
    "list_all_contacts",
]


@scenario("isolation", "disposable_second_user", tools=ISOLATION_TOOLS)
def disposable_second_user(sc: Scenario) -> None:
    if "tenant" not in sc.run.clients:
        sc.skip("second-user identity", "",
                "no disposable second user available (AUDIT_TENANT disabled or setup failed)")
        return

    primary_me = first_entity(sc.call("primary identity", "get_current_user", {}))
    tenant_me = first_entity(
        sc.call("tenant identity", "get_current_user", {}, account="tenant")
    )
    require(bool(primary_me.get("username")) and bool(tenant_me.get("username")),
            "could not read usernames for both identities")
    require(primary_me.get("username") != tenant_me.get("username"),
            "second user token resolved to the primary identity")

    contact_id = h.create_contact(sc, "isolation-contact")
    listing = sc.call("tenant lists contacts", "list_all_contacts", {}, account="tenant")
    ids = {str(item.get("id")) for item in find_items(listing) if isinstance(item, dict)}
    require(str(contact_id) in ids,
            "second user cannot see a contact under Mautic's global Administrator model")

    sc.skip("per-record private ownership isolation", "",
            "Mautic Administrator role grants global record access by design; "
            "shared visibility was verified and no limited-role matrix is provisioned")

    anonymous = AuditClient(url=sc.run.client.url, token="", require_token=False)
    try:
        denied = anonymous.call("get_current_user", {})
        sc._record(
            "unauthenticated request denied", "get_current_user",
            "PASS" if denied.is_error else "FAIL",
            "" if denied.is_error else "unauthenticated get_current_user succeeded",
            denied.elapsed,
        )
    finally:
        anonymous.close()

    sc.call("delete isolation contact", "delete_contact_by_id",
            {"id": int(contact_id)})
