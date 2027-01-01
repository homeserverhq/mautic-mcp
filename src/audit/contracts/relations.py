"""Contact relations and campaign contracts (Section 6.8 D6)."""

from __future__ import annotations

import json
from typing import Any

from ..expect import first_entity, extract_id, find_items, require
from ..harness import Scenario, scenario
from . import _helpers as h

RELATION_TOOLS = [
    "create_contact", "delete_contact_by_id", "create_company", "delete_company_by_id",
    "create_segment", "delete_segment_by_id", "create_campaign", "delete_campaign_by_id",
    "get_campaign_by_id", "list_all_campaign_events", "get_campaign_event_by_id",
    "get_contact_notes", "get_contact_devices", "get_contact_segments",
    "get_contact_companies", "get_contact_campaigns", "get_contact_activity",
    "get_all_contacts_activity", "add_contact_dnc", "remove_contact_dnc",
    "add_contact_utm", "remove_contact_utm", "add_contact_to_company",
    "remove_contact_from_company", "batch_add_contacts_to_company",
    "add_contact_to_segment", "remove_contact_from_segment", "add_contacts_to_segment",
    "add_contact_to_campaign", "remove_contact_from_campaign", "get_campaign_contacts",
    "clone_campaign", "export_campaign", "import_campaign",
    "get_contact_campaign_events", "get_contact_campaign_events_for_campaign",
    "update_contact_campaign_event",
]


def _find_utmtag_id(value: Any) -> str:
    if isinstance(value, dict):
        tags = value.get("utmtags")
        if isinstance(tags, list) and tags and isinstance(tags[-1], dict):
            return str(tags[-1].get("id") or "")
        for inner in value.values():
            found = _find_utmtag_id(inner)
            if found:
                return found
    if isinstance(value, list):
        for inner in value:
            found = _find_utmtag_id(inner)
            if found:
                return found
    return ""


@scenario("relations", "contact_relations_and_campaigns", tools=RELATION_TOOLS)
def contact_relations_and_campaigns(sc: Scenario) -> None:
    contact_id = h.create_contact(sc, "rel-contact")
    contact2_id = h.create_contact(sc, "rel-contact2")
    company_id = h.create_company(sc, "rel-company")
    segment_id = h.create_segment(sc, "rel-segment")
    campaign_id, _ = h.create_campaign(sc, segment_id, "rel-campaign")
    event_id = h.campaign_event_id(sc, campaign_id)
    sc.own(company_id, segment_id, campaign_id, event_id)

    # Read-only contact subresources
    sc.call("contact notes", "get_contact_notes", {"id": int(contact_id)})
    sc.call("contact devices", "get_contact_devices", {"id": int(contact_id)})
    sc.call("contact segments", "get_contact_segments", {"id": int(contact_id)})
    sc.call("contact companies", "get_contact_companies", {"id": int(contact_id)})
    sc.call("contact campaigns", "get_contact_campaigns", {"id": int(contact_id)})
    sc.call("contact activity", "get_contact_activity", {"id": int(contact_id)})
    sc.call("all contacts activity", "get_all_contacts_activity", {})

    # DNC add/remove (repeat remove is a successful no-op)
    sc.call("add contact dnc", "add_contact_dnc", {
        "id": int(contact_id), "channel": "email", "reason": 3, "comments": "audit",
    })
    sc.call("remove contact dnc", "remove_contact_dnc",
            {"id": int(contact_id), "channel": "email"})
    sc.call("remove contact dnc repeat", "remove_contact_dnc",
            {"id": int(contact_id), "channel": "email"})

    # UTM add/remove (repeat remove returns 400 -> annotation is False)
    utm_call = sc.call("add contact utm", "add_contact_utm", {
        "id": int(contact_id), "utm_campaign": "audit",
        "utm_source": "mautic-mcp", "utm_medium": "api",
    })
    utmid = _find_utmtag_id(utm_call.data)
    require(bool(utmid), f"add_contact_utm response had no utmtags id: {utm_call.data}")
    sc.own(utmid)
    sc.call("remove contact utm", "remove_contact_utm",
            {"id": int(contact_id), "utmid": int(utmid)})
    sc.expect_error("remove contact utm repeat", "remove_contact_utm",
                    {"id": int(contact_id), "utmid": int(utmid)},
                    contains=("400", "bad request", "not found"))

    # Company relations
    sc.call("add contact to company", "add_contact_to_company",
            {"company_id": int(company_id), "contact_id": int(contact_id)})
    sc.call("batch add contacts to company", "batch_add_contacts_to_company",
            {"company_id": int(company_id), "contact_ids": [int(contact2_id)]})
    sc.call("remove contact from company", "remove_contact_from_company",
            {"company_id": int(company_id), "contact_id": int(contact_id)})
    sc.call("remove contact from company repeat", "remove_contact_from_company",
            {"company_id": int(company_id), "contact_id": int(contact_id)})

    # Segment relations
    sc.call("add contact to segment", "add_contact_to_segment",
            {"id": int(segment_id), "contact_id": int(contact_id)})
    sc.call("add contacts to segment", "add_contacts_to_segment",
            {"id": int(segment_id), "contact_ids": [int(contact2_id)]})
    sc.call("remove contact from segment", "remove_contact_from_segment",
            {"id": int(segment_id), "contact_id": int(contact_id)})
    sc.call("remove contact from segment repeat", "remove_contact_from_segment",
            {"id": int(segment_id), "contact_id": int(contact_id)})

    # Campaign relations and events
    sc.call("add contact to campaign", "add_contact_to_campaign",
            {"id": int(campaign_id), "contact_id": int(contact_id)})
    sc.call("get campaign contacts", "get_campaign_contacts", {"id": int(campaign_id)})
    sc.call("get contact campaign events", "get_contact_campaign_events",
            {"contact_id": int(contact_id)})
    sc.call("get contact campaign events for campaign",
            "get_contact_campaign_events_for_campaign",
            {"campaign_id": int(campaign_id), "contact_id": int(contact_id)})
    sc.call("update contact campaign event", "update_contact_campaign_event", {
        "event_id": int(event_id), "contact_id": int(contact_id),
        "date_triggered": "2026-12-31T12:00:00+00:00",
    })
    sc.call("remove contact from campaign", "remove_contact_from_campaign",
            {"id": int(campaign_id), "contact_id": int(contact_id)})
    sc.call("remove contact from campaign repeat", "remove_contact_from_campaign",
            {"id": int(campaign_id), "contact_id": int(contact_id)})

    events_call = sc.call("list all campaign events", "list_all_campaign_events", {})
    events_items = find_items(events_call)
    require(bool(events_items), "list_all_campaign_events returned no events")
    event_get = sc.call("get campaign event", "get_campaign_event_by_id",
                        {"id": int(event_id)})
    event_entity = first_entity(event_get, "event")
    require(str(event_entity.get("id")) == str(event_id),
            "get_campaign_event_by_id returned wrong event")

    # Clone, export, and import campaign round-trip
    clone_call = sc.call("clone campaign", "clone_campaign",
                         {"campaign_id": int(campaign_id)})
    clone_id = extract_id(clone_call.data)
    require(bool(clone_id), "clone_campaign returned no id")
    sc.own(clone_id)
    sc.cleanup("delete_campaign_by_id", {"id": clone_id})
    sc.call("delete cloned campaign", "delete_campaign_by_id", {"id": clone_id})

    export_call = sc.call("export campaign", "export_campaign",
                          {"campaign_id": int(campaign_id)})
    exported = export_call.data
    require(bool(exported), "export_campaign returned empty payload")
    import_call = sc.call("import campaign", "import_campaign",
                          {"campaign_json": json.dumps(exported)})
    imported_id = extract_id(import_call.data)
    if imported_id:
        sc.own(imported_id)
        sc.cleanup("delete_campaign_by_id", {"id": imported_id})
        sc.call("delete imported campaign", "delete_campaign_by_id", {"id": imported_id})
