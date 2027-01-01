"""Schema/metadata-only contract checks (Section 6.8 A/D9)."""

from __future__ import annotations

import re
from typing import Any

from ..harness import Scenario, scenario

DATETIME_HINT = "ISO 8601 format (2026-06-22T15:00:00-04:00)."
DATE_HINT = "ISO 8601 date format (2026-06-22)."

DATE_PARAMS = {
    "publishUp",
    "publishDown",
    "dateTime",
    "date_triggered",
    "trigger_date",
}

REFERENCE_LIST_TOOLS = {
    "list_point_action_types",
    "list_point_trigger_event_types",
}

AGGREGATE_PREFIX_EXCEPTIONS = {
    # read-only reference/activity/get tools that are not aggregate list tools
    "get_contact_notes", "get_contact_devices", "get_contact_segments",
    "get_contact_companies", "get_contact_campaigns", "get_contact_activity",
    "get_campaign_contacts", "get_contact_campaign_events",
    "get_contact_campaign_events_for_campaign", "get_contact_point_groups",
    "get_contact_point_group", "get_form_submission",
    "get_contact_form_submissions",
}


def _prop(tool: dict[str, Any], name: str) -> dict[str, Any]:
    return ((tool.get("inputSchema") or {}).get("properties") or {}).get(name) or {}


def _is_aggregate_list_name(name: str) -> bool:
    if name in REFERENCE_LIST_TOOLS:
        return True
    if name.startswith("list_"):
        return True
    if name.startswith("get_all_"):
        return True
    if name.startswith(("create_", "update_", "delete_", "remove_", "add_",
                        "send_", "batch_", "adjust_", "replace_", "clone_",
                        "import_", "export_", "generate_")):
        return False
    return False


def _nested_object_props(spec: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(spec, dict):
        return {}
    if spec.get("type") == "object" and isinstance(spec.get("properties"), dict):
        return spec["properties"]
    if spec.get("type") == "array":
        item = spec.get("items") or {}
        if isinstance(item, dict) and item.get("type") == "object":
            return item.get("properties") or {}
    for variant in spec.get("anyOf") or []:
        inner = _nested_object_props(variant)
        if inner:
            return inner
    return {}


def _schema_checks(sc: Scenario) -> None:
    tools = sc.run.client.tools()
    by_name = {str(t.get("name")): t for t in tools}
    names = sorted(by_name)

    def check(label: str, ok: bool, detail: str = "") -> None:
        sc._record(label, "", "PASS" if ok else "FAIL", detail)

    check("tool count is 198", len(tools) == 198, f"found {len(tools)}")
    check("tool names unique", len(names) == len(tools), "duplicate names found")
    check("tool names snake_case",
          all(re.fullmatch(r"[a-z][a-z0-9_]*", n) for n in names),
          f"invalid: {[n for n in names if not re.fullmatch(r'[a-z][a-z0-9_]*', n)]}")
    check("all tools have descriptions",
          all(str(t.get("description") or "").strip() for t in tools),
          f"missing: {[n for n, t in by_name.items() if not str(t.get('description') or '').strip()]}")
    check("all input schemas are objects",
          all((t.get("inputSchema") or {}).get("type") == "object" for t in tools), "")

    missing_param_desc: list[str] = []
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        for prop, spec in props.items():
            if not str(spec.get("description") or "").strip():
                missing_param_desc.append(f"{name}.{prop}")
    check("all parameters have schema descriptions", not missing_param_desc,
          f"missing: {missing_param_desc[:30]}")

    missing_ann: list[str] = []
    for name, tool in by_name.items():
        ann = tool.get("annotations") or {}
        required = ("title", "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
        missing = [k for k in required if k not in ann or ann[k] is None]
        if missing:
            missing_ann.append(f"{name}:{missing}")
        elif not isinstance(ann.get("title"), str) or not ann["title"].strip():
            missing_ann.append(f"{name}:empty-title")
    check("all annotations have five fields", not missing_ann, f"issues: {missing_ann[:30]}")

    conflicts: list[str] = []
    delete_like = (
        lambda n: n.startswith(("delete_", "remove_", "bulk_delete"))
    )
    for name, tool in by_name.items():
        ann = tool.get("annotations") or {}
        if name.startswith("create_") and ann.get("idempotentHint") is True:
            conflicts.append(f"{name}:create-idempotent")
        if delete_like(name) and ann.get("destructiveHint") is not True:
            conflicts.append(f"{name}:destructive")
        if name.startswith(("get_", "list_")) and ann.get("readOnlyHint") is not True:
            conflicts.append(f"{name}:readonly")
        if name.startswith(("create_", "update_", "delete_", "remove_", "add_",
                            "send_", "batch_", "adjust_", "replace_", "clone_",
                            "import_", "generate_")) and ann.get("readOnlyHint") is True:
            conflicts.append(f"{name}:mutation-readonly")
    check("annotation safety hints consistent", not conflicts, f"conflicts: {conflicts[:30]}")

    bad_dates: list[str] = []
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        for prop in props:
            if prop in DATE_PARAMS:
                desc = str(props[prop].get("description") or "")
                if DATETIME_HINT not in desc:
                    bad_dates.append(f"{name}.{prop}")
    check("canonical date/datetime hints on schema", not bad_dates, f"bad: {bad_dates}")
    sc.skip("date-only class params", "", "server exposes no date-only parameters")
    sc.skip("duration class params", "", "server exposes no duration parameters")

    bad_pagination: list[str] = []
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        if "limit" in props and name != "send_email":
            spec = props["limit"]
            if spec.get("type") != "integer" or not isinstance(spec.get("default"), int) or spec.get("default", 0) <= 0:
                bad_pagination.append(f"{name}.limit")
        if "start" in props:
            spec = props["start"]
            if spec.get("type") != "integer" or spec.get("default") != 0:
                bad_pagination.append(f"{name}.start")
    check("pagination fields are typed integers with sensible defaults",
          not bad_pagination, f"bad: {bad_pagination}")

    exact_include_doc = "Default False (common fields only). Set True for all fields."
    gate_phrase = "honored only when ALLOW_ALL_AGGREGATE=true"
    bad_gate: list[str] = []
    over_gate: list[str] = []
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        if _is_aggregate_list_name(name):
            if name in REFERENCE_LIST_TOOLS:
                if "include_all_fields" in props:
                    bad_gate.append(f"{name}:reference-should-not-expose")
                continue
            spec = props.get("include_all_fields") or {}
            if not spec:
                bad_gate.append(f"{name}:missing-param")
                continue
        elif "include_all_fields" not in props:
            continue
        if name.startswith(("create_", "update_", "delete_", "remove_")):
            continue
        spec = props["include_all_fields"]
        if spec.get("type") != "boolean" or spec.get("default") is not False:
            bad_gate.append(f"{name}:param")
        desc = str(spec.get("description") or "")
        if desc != exact_include_doc:
            bad_gate.append(f"{name}:param-doc")
        if gate_phrase in desc:
            over_gate.append(f"{name}:param-doc")
    check("include_all_fields has exact canonical schema description", not bad_gate,
          f"bad: {bad_gate}")
    check("aggregate gate not appended to include_all_fields descriptions", not over_gate,
          f"over-gated: {over_gate}")

    exposed: list[str] = []
    for name, tool in by_name.items():
        if name.startswith(("create_", "update_", "delete_", "remove_")):
            props = (tool.get("inputSchema") or {}).get("properties") or {}
            if "include_all_fields" in props:
                exposed.append(name)
    check("create/update/delete do not expose include_all_fields", not exposed,
          f"exposed: {exposed}")

    update_missing_id: list[str] = []
    for name, tool in by_name.items():
        if not name.startswith(("update_", "replace_")):
            continue
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        if "id" not in props:
            continue
        required = (tool.get("inputSchema") or {}).get("required") or []
        if "id" not in required:
            update_missing_id.append(name)
    check("update tools require target id", not update_missing_id,
          f"missing id: {update_missing_id}")

    nested_issues: list[str] = []
    nested_count = 0
    for name, tool in by_name.items():
        props = (tool.get("inputSchema") or {}).get("properties") or {}
        for prop, spec in props.items():
            nested = _nested_object_props(spec)
            if not nested:
                continue
            nested_count += 1
            for p, p_spec in nested.items():
                if not str(p_spec.get("description") or "").strip():
                    nested_issues.append(f"{name}.{prop}.{p}:no-desc")
    check("nested model fields have descriptions", not nested_issues,
          f"issues: {nested_issues}; models={nested_count}")


@scenario("schema", "metadata_contract", tools=[])
def metadata_contract(sc: Scenario) -> None:
    _schema_checks(sc)
