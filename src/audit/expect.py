"""Small expectation helpers shared by audit contracts."""

from __future__ import annotations

import re
from typing import Any

from .mcp_client import AuditError, ToolCall, decode_value


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AuditError(message)


def as_dict(call: ToolCall) -> dict[str, Any]:
    if not isinstance(call.data, dict):
        raise AuditError(f"{call.name}: expected object response, got {type(call.data).__name__}")
    return call.data


def items(call: ToolCall, field: str = "items") -> list[Any]:
    return call.items(field)


LIST_KEYS = (
    "items", "results", "member", "contacts", "companies", "lists",
    "campaigns", "emails", "forms", "pages", "assets", "tags", "categories",
    "fields", "notes", "hooks", "dynamicContents", "points", "triggers",
    "pointGroups", "insights", "projects", "reports", "smses", "stages",
    "messages", "notifications", "devices", "focus", "contactcategories",
    "monitorings", "downloads", "ip_addresses", "events", "users", "roles",
    "submissions", "groups", "lists",
)


def find_items(call: ToolCall, fields: tuple[str, ...] = LIST_KEYS) -> list[Any]:
    data = as_dict(call)
    # The list tools wrap backend payload in {"items": "<TOON string>"}.
    if "items" in data and isinstance(data["items"], str):
        decoded_outer = decode_value(data["items"])
        if isinstance(decoded_outer, list):
            return decoded_outer
        if isinstance(decoded_outer, dict):
            data = decoded_outer
    for field in fields:
        if field in data:
            raw = decode_value(data[field])
            if isinstance(raw, list):
                return raw
            if isinstance(raw, dict):
                for inner in ("items", "member", "contacts", "lists", "events"):
                    if isinstance(raw.get(inner), list):
                        return raw[inner]
                # Mautic segment/company/field collections may be keyed by id.
                vals = [v for v in raw.values() if isinstance(v, dict)]
                return vals
    if isinstance(data, list):
        return data
    # Fall back to the first list-of-dicts value in the payload.
    for value in data.values():
        raw = decode_value(value)
        if isinstance(raw, list) and (not raw or isinstance(raw[0], dict)):
            return raw
    # Bare dict-keyed collections (e.g. list_contact_fields): id -> record.
    dict_vals = [decode_value(v) for v in data.values() if isinstance(v, dict)]
    if dict_vals:
        return dict_vals
    # Empty known collection representation.
    if data and all(not isinstance(v, (dict, list)) for v in data.values()):
        return []
    raise AuditError(f"{call.name}: no list field found in {list(data)}")


def first_entity(call: ToolCall, wrapper: str | None = None) -> dict[str, Any]:
    data = as_dict(call)
    if wrapper and isinstance(data.get(wrapper), dict):
        return data[wrapper]
    if isinstance(data.get("id"), (int, str)):
        return data
    for value in data.values():
        if isinstance(value, dict) and value.get("id") is not None:
            return value
    items = find_items(call)
    for item in items:
        if isinstance(item, dict):
            return item
    raise AuditError(f"{call.name}: no entity object found in response")


def first_id(call: ToolCall, field: str = "id") -> str:
    data = as_dict(call)
    value = data.get(field)
    if value:
        return str(value)
    for candidate in find_items(call):
        if isinstance(candidate, dict) and candidate.get(field):
            return str(candidate[field])
    raise AuditError(f"{call.name}: could not find id")


def extract_id(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("id", "userId", "eventId", "contactId", "companyId", "segmentId"):
            if value.get(key) is not None and str(value.get(key)) != "":
                return str(value[key])
        for key in ("items", "results", "member", "contacts", "companies", "lists",
                    "campaigns", "emails", "forms", "pages", "assets", "tags",
                    "categories", "fields", "notes", "hooks", "dynamicContents",
                    "points", "triggers", "pointGroups", "insights", "projects",
                    "reports", "smses", "stages", "messages", "notifications",
                    "devices", "focus", "contactcategories", "monitorings",
                    "downloads", "ip_addresses", "events", "users", "roles"):
            inner = value.get(key)
            if isinstance(inner, dict):
                found = extract_id(inner)
                if found:
                    return found
            if isinstance(inner, list) and inner:
                found = extract_id(inner[0])
                if found:
                    return found
        for inner in value.values():
            if isinstance(inner, (dict, list)):
                found = extract_id(inner)
                if found:
                    return found
    if isinstance(value, list) and value:
        return extract_id(value[0])
    return ""


def check_keys_subset(default: dict[str, Any], full: dict[str, Any], label: str) -> None:
    missing = sorted(k for k in default if k not in full)
    require(not missing, f"{label}: include_all_fields response is missing default keys {missing}")


def check_list_projection(
    default_items: list[Any],
    full_items: list[Any],
    aggregate_flag: bool,
    label: str,
) -> None:
    require(
        bool(default_items) and bool(full_items),
        f"{label}: expected at least one item in both default and full responses",
    )
    require(
        all(isinstance(item, dict) for item in default_items)
        and all(isinstance(item, dict) for item in full_items),
        f"{label}: expected object items",
    )

    def keyed(entries: list[Any]) -> dict[str, dict[str, Any]]:
        if all(entry.get("id") for entry in entries):
            return {str(entry["id"]): entry for entry in entries}
        return {str(index): entry for index, entry in enumerate(entries)}

    default_map = keyed(default_items)
    full_map = keyed(full_items)
    require(
        set(default_map) == set(full_map),
        f"{label}: default and full responses contain different items "
        f"({len(default_map)} vs {len(full_map)})",
    )

    expanded = False
    for item_id, default_item in default_map.items():
        full_item = full_map[item_id]
        default_keys = set(default_item)
        full_keys = set(full_item)
        missing_keys = default_keys - full_keys
        # Contact full objects keep promoted default fields inside fields.all.
        if missing_keys and "fields" in full_keys and "fields" not in default_keys:
            allowed_promoted = {"firstname", "lastname", "email", "company"}
            require(
                missing_keys <= allowed_promoted,
                f"{label}: full item is missing default keys {sorted(missing_keys)}",
            )
        else:
            require(
                not missing_keys,
                f"{label}: full item is missing default keys {sorted(missing_keys)}",
            )
        if not aggregate_flag:
            require(
                default_keys == full_keys,
                f"{label}: ALLOW_ALL_AGGREGATE=false but include_all_fields=True changed "
                f"item fields (leaked: {sorted(full_keys - default_keys)})",
            )
            for key in default_keys:
                require(
                    default_item.get(key) == full_item.get(key),
                    f"{label}: ALLOW_ALL_AGGREGATE=false but item field {key!r} "
                    "changed when include_all_fields=True",
                )
        elif full_keys - default_keys:
            expanded = True
    if aggregate_flag:
        require(
            expanded,
            f"{label}: ALLOW_ALL_AGGREGATE=true but include_all_fields=True did not "
            "expand any item fields over the default projection",
        )


ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_iso_datetime(value: Any) -> bool:
    return isinstance(value, str) and bool(ISO_DATETIME_RE.match(value))


def is_date_only(value: Any) -> bool:
    return isinstance(value, str) and bool(DATE_ONLY_RE.match(value))


def error_contains(call: ToolCall, needles: tuple[str, ...]) -> bool:
    if not call.is_error:
        return False
    lowered = call.error.lower()
    return any(needle.lower() in lowered for needle in needles)


def png_b64(index: int) -> str:
    """Small valid 1x1 PNG fixtures (three distinct images)."""
    fixtures = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC",
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNg+M8AAAICAQB7CYF4AAAAAElFTkSuQmCC",
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC",
    )
    return fixtures[index % len(fixtures)]


def decoded_items(call: ToolCall) -> tuple[dict[str, Any], list[Any]]:
    """Return (decoded_outer_dict, items) for a list tool response."""
    data = as_dict(call)
    if isinstance(data.get("items"), str):
        decoded = decode_value(data["items"])
        if isinstance(decoded, dict):
            return decoded, find_items(call)
        if isinstance(decoded, list):
            return {"items": decoded}, decoded
    return data, find_items(call)
