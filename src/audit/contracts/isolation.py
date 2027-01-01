"""Disposable second-user identity / isolation contract (Section 6.8 D7)."""

from __future__ import annotations

from ..expect import find_items, first_entity, require
from ..harness import Scenario, scenario
from ..mcp_client import AuditClient
from . import _helpers as h

ISOLATION_TOOLS = [
    "get_current_user", "create_contact", "get_contact_by_id",
    "delete_contact_by_id", "list_all_contacts",
]


def _role_name(entity: dict) -> str:
    role = entity.get("role")
    if isinstance(role, dict):
        return str(role.get("name") or "")
    if isinstance(role, list) and role and isinstance(role[0], dict):
        return str(role[0].get("name") or "")
    if isinstance(role, str):
        return role
    return ""


@scenario("isolation", "disposable_second_user", tools=ISOLATION_TOOLS)
def disposable_second_user(sc: Scenario) -> None:
    if "tenant" not in sc.run.clients:
        if sc.run.tenant_error:
            return
        sc.skip("second-user identity", "",
                "no disposable second user available (AUDIT_TENANT disabled)")
        return

    primary_me = first_entity(sc.call("primary identity", "get_current_user", {}))
    tenant_me = first_entity(
        sc.call("tenant identity", "get_current_user",
                {"include_all_fields": True}, account="tenant")
    )
    require(bool(primary_me.get("username")) and bool(tenant_me.get("username")),
            "could not read usernames for both identities")
    require(primary_me.get("username") != tenant_me.get("username"),
            "second user token resolved to the primary identity")

    tenant_meta = sc.run.tenant or {}
    role_name = _role_name(tenant_me)
    if role_name:
        require(role_name.lower() != "administrator",
                f"disposable tenant has Administrator role ({role_name})")
    else:
        require(bool(tenant_meta.get("limited")),
                "disposable tenant role could not be verified as limited")
    sc._record(
        "limited-role tenant identity", "get_current_user", "PASS",
        f"role={role_name or tenant_meta.get('role', '')}",
    )

    contact_id = h.create_contact(sc, "isolation-contact")

    listing = sc.call("tenant lists contacts", "list_all_contacts", {}, account="tenant")
    ids = {str(item.get("id")) for item in find_items(listing) if isinstance(item, dict)}
    require(str(contact_id) not in ids,
            "limited tenant can see a contact owned by another user")

    sc.expect_error(
        "tenant cannot read primary contact", "get_contact_by_id",
        {"id": int(contact_id)}, account="tenant",
        contains=("403", "access denied", "denied", "forbidden", "permission"),
    )
    sc.expect_error(
        "tenant cannot create contacts", "create_contact",
        {
            "email": h._email(sc, "isolation-denied"),
            "firstname": "Denied",
            "lastname": sc.fixture("isolation-denied")[:60],
        },
        account="tenant",
        contains=("403", "access denied", "denied", "forbidden", "permission"),
    )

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
