"""Datetime class contracts (Section 3I / 6.8 D4)."""

from __future__ import annotations

from ..expect import first_entity, is_iso_datetime, require
from ..harness import Scenario, scenario
from . import _helpers as h

DATE_TOOLS = [
    "create_contact", "delete_contact_by_id", "create_note", "delete_note_by_id",
    "update_note", "get_note_by_id",
]


@scenario("dates", "datetime_validation_and_roundtrip", tools=DATE_TOOLS)
def datetime_validation_and_roundtrip(sc: Scenario) -> None:
    contact_id = h.create_contact(sc, "dates-contact")
    note_id = h.create_note(sc, contact_id, "dates-note")

    sc.call("accept offset datetime", "update_note", {
        "id": int(note_id),
        "dateTime": "2026-12-31T12:00:00-04:00",
    })
    got = first_entity(sc.call("read normalized offset datetime", "get_note_by_id",
                               {"id": int(note_id)}), "note")
    require(is_iso_datetime(got.get("dateTime")),
            f"note dateTime is not ISO 8601 with offset: {got.get('dateTime')!r}")
    require(str(got.get("dateTime")).startswith("2026-12-31T16:00:00"),
            f"offset datetime did not normalize to UTC: {got.get('dateTime')!r}")

    sc.call("accept Z datetime", "update_note", {
        "id": int(note_id),
        "dateTime": "2026-12-31T12:00:00Z",
    })
    got = first_entity(sc.call("read normalized Z datetime", "get_note_by_id",
                               {"id": int(note_id)}), "note")
    require(str(got.get("dateTime")).startswith("2026-12-31T12:00:00"),
            f"Z datetime did not normalize to UTC: {got.get('dateTime')!r}")
    require(is_iso_datetime(got.get("dateTime")),
            f"Z datetime response is not ISO 8601: {got.get('dateTime')!r}")

    for label, value in (
        ("naive datetime", "2026-12-31T12:00:00"),
        ("space separated datetime", "2026-12-31 12:00:00"),
        ("epoch datetime", "1893456000"),
    ):
        call = sc.expect_error(label + " rejected", "update_note", {
            "id": int(note_id),
            "dateTime": value,
        }, contains=("invalid datetime", "timezone offset", "must use format", "validation error", "input should"))
        require(call.is_error, f"{label} was accepted")

    sc.call("delete dates note", "delete_note_by_id", {"id": int(note_id)})
    sc.call("delete dates contact", "delete_contact_by_id", {"id": int(contact_id)})
