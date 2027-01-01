"""Projection and aggregate-gate contracts (Section 3G/3J)."""

from __future__ import annotations

import os

from ..expect import (
    as_dict,
    check_keys_subset,
    check_list_projection,
    find_items,
    first_entity,
    require,
)
from ..harness import Scenario, scenario
from . import _helpers as h

PROJECTION_TOOLS = [
    "create_contact", "get_contact_by_id", "list_all_contacts", "update_contact",
    "delete_contact_by_id", "list_contact_owners", "list_contact_fields",
    "create_segment", "delete_segment_by_id", "list_contact_segments",
    "create_form", "delete_form_by_id", "list_form_submissions",
]


@scenario("projection", "projection_and_aggregate_gate", tools=PROJECTION_TOOLS)
def projection_and_aggregate_gate(sc: Scenario) -> None:
    flag = os.getenv("ALLOW_ALL_AGGREGATE", "false").lower() in ("true", "1", "yes")

    contact_call = sc.call("create projection contact", "create_contact", {
        "email": f"mcpAuditProj{sc.run.run_id}@example.test",
        "firstname": "MCPAudit",
        "lastname": sc.fixture("projection-contact"),
    })
    contact_entity = first_entity(contact_call, "contact")
    contact_id = str(contact_entity.get("id"))
    require(bool(contact_id), "create_contact returned no id")
    sc.own(contact_id)
    sc.cleanup("delete_contact_by_id", {"id": contact_id})
    created_keys = set(contact_entity)

    default_call = sc.call("contact get default", "get_contact_by_id", {"id": contact_id})
    default_entity = first_entity(default_call, "contact")
    full_call = sc.call("contact get full", "get_contact_by_id",
                        {"id": contact_id, "include_all_fields": True})
    full_entity = first_entity(full_call, "contact")
    require(str(default_entity.get("id")) == str(full_entity.get("id")),
            "get_contact_by_id default/full responses are different records")
    require(len(default_entity) < len(full_entity),
            "get_contact_by_id include_all_fields=True returned no additional fields")
    require("fields" in full_entity, "full contact response is missing fields blob")
    require("fields" not in default_entity, "default contact response leaked fields blob")
    require(bool(default_entity.get("email")) and bool(default_entity.get("firstname")),
            "default contact projection is missing promoted contact fields")

    default_keys = set(default_entity)
    if flag:
        require(bool(created_keys - default_keys),
                "create_contact response was not expanded with ALLOW_ALL_AGGREGATE=true")
    else:
        require(created_keys <= default_keys,
                f"ALLOW_ALL_AGGREGATE=false but create_contact response leaked fields "
                f"{sorted(created_keys - default_keys)}")

    list_default = sc.call("list contacts default", "list_all_contacts", {})
    list_full = sc.call("list contacts full", "list_all_contacts",
                        {"include_all_fields": True})
    check_list_projection(
        find_items(list_default),
        find_items(list_full),
        flag,
        "list_all_contacts",
    )

    update_call = sc.call("update projection contact", "update_contact", {
        "id": int(contact_id),
        "firstname": "MCPAuditUpdated",
    })
    updated_entity = first_entity(update_call, "contact")
    updated_keys = set(updated_entity)
    if flag:
        require(bool(updated_keys - default_keys),
                "update_contact response was not expanded with ALLOW_ALL_AGGREGATE=true")
    else:
        require(updated_keys <= default_keys,
                f"ALLOW_ALL_AGGREGATE=false but update_contact response leaked fields "
                f"{sorted(updated_keys - default_keys)}")

    # Gated custom aggregate list tools: include_all_fields must not error and
    # must be honored only when the operator enables the aggregate valve.
    sc.call("list contact owners default", "list_contact_owners", {})
    owners_call = sc.call("list contact owners full", "list_contact_owners",
                          {"include_all_fields": True})
    owners_default = find_items(sc.call("list contact owners again", "list_contact_owners", {}))
    owners_full = find_items(owners_call)
    require(bool(owners_default), "list_contact_owners returned no owners")
    if not flag:
        require(
            [set(i) for i in owners_default] == [set(i) for i in owners_full],
            "ALLOW_ALL_AGGREGATE=false but list_contact_owners include_all_fields=True changed projection",
        )

    sc.call("list contact fields default", "list_contact_fields", {})
    fields_default_call = sc.call("list contact fields default2", "list_contact_fields", {})
    fields_full_call = sc.call("list contact fields full", "list_contact_fields",
                               {"include_all_fields": True})
    check_list_projection(
        find_items(fields_default_call),
        find_items(fields_full_call),
        flag,
        "list_contact_fields",
    )

    segment_id = h.create_segment(sc, "projection-segment")
    seg_default = sc.call("list contact segments default", "list_contact_segments", {})
    seg_full = sc.call("list contact segments full", "list_contact_segments",
                       {"include_all_fields": True})
    require(bool(find_items(seg_default)), "list_contact_segments returned no segments")
    if not flag:
        require(
            [set(i) for i in find_items(seg_default)] == [set(i) for i in find_items(seg_full)],
            "ALLOW_ALL_AGGREGATE=false but list_contact_segments include_all_fields=True changed projection",
        )

    form_id = h.create_form(sc, "projection-form")
    sc.call("list form submissions default", "list_form_submissions",
            {"form_id": int(form_id)})
    sc.call("list form submissions full", "list_form_submissions",
            {"form_id": int(form_id), "include_all_fields": True})
    sc.call("delete projection form", "delete_form_by_id", {"id": int(form_id)})
    sc.call("delete projection segment", "delete_segment_by_id", {"id": int(segment_id)})

    # Explicit delete; cleanup entry is tolerated as benign not-found.
    sc.call("delete projection contact", "delete_contact_by_id",
            {"id": int(contact_id)})
