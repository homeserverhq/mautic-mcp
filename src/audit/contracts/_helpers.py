"""Shared fixture helpers for Mautic audit contracts (not a contract module)."""

from __future__ import annotations

import re
from typing import Any

from ..expect import extract_id, first_entity, first_id
from ..harness import Scenario


def _rid_token(sc: Scenario, suffix: str) -> str:
    raw = re.sub(r"[^a-z0-9]+", "", sc.fixture(suffix).lower())
    return raw[:60]


def _email(sc: Scenario, suffix: str) -> str:
    token = re.sub(r"[^a-z0-9]+", "", sc.fixture(suffix).lower())[:45]
    return f"{token}@example.test"


def create_contact(sc: Scenario, suffix: str = "contact", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "email": _email(sc, suffix),
        "firstname": "MCPAudit",
        "lastname": sc.fixture(suffix)[:60],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_contact", args)
    entity = first_entity(call, "contact")
    contact_id = str(entity.get("id") or extract_id(call.data))
    if not contact_id:
        raise AssertionError(f"create_contact: no id in {call.data}")
    sc.own(contact_id)
    sc.cleanup("delete_contact_by_id", {"id": contact_id})
    return contact_id


def create_company(sc: Scenario, suffix: str = "company", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "companyname": sc.fixture(suffix),
        "companyemail": _email(sc, suffix),
        "companydescription": "MCPAudit company",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_company", args)
    entity = first_entity(call, "company")
    company_id = str(entity.get("id") or extract_id(call.data))
    sc.own(company_id)
    sc.cleanup("delete_company_by_id", {"id": company_id})
    return company_id


def create_segment(sc: Scenario, suffix: str = "segment", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit segment",
        "filters": [{
            "object": "lead",
            "glue": "and",
            "field": "email",
            "type": "email",
            "operator": "!empty",
            "filter": "",
        }],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_segment", args)
    entity = first_entity(call, "list")
    segment_id = str(entity.get("id") or extract_id(call.data))
    sc.own(segment_id)
    sc.cleanup("delete_segment_by_id", {"id": segment_id})
    return segment_id


def create_category(sc: Scenario, suffix: str = "category", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "title": sc.fixture(suffix),
        "alias": _rid_token(sc, suffix),
        "description": "MCPAudit category",
        "bundle": "global",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_category", args)
    entity = first_entity(call, "category")
    category_id = str(entity.get("id") or extract_id(call.data))
    sc.own(category_id)
    sc.cleanup("delete_category_by_id", {"id": category_id})
    return category_id


def create_email(sc: Scenario, suffix: str = "email", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit email",
        "subject": f"MCPAudit {suffix}",
        "emailType": "template",
        "fromName": "MCPAudit",
        "fromAddress": "audit@example.test",
        "replyToAddress": "audit@example.test",
        "customHtml": "<p>MCPAudit</p>",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_email", args)
    entity = first_entity(call, "email")
    email_id = str(entity.get("id") or extract_id(call.data))
    sc.own(email_id)
    sc.cleanup("delete_email_by_id", {"id": email_id})
    return email_id


def create_form(sc: Scenario, suffix: str = "form", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit form",
        "alias": _rid_token(sc, suffix),
        "fields": [{
            "label": "Email",
            "type": "email",
            "alias": "email",
            "mappedObject": "contact",
            "mappedField": "email",
        }],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_form", args)
    entity = first_entity(call, "form")
    form_id = str(entity.get("id") or extract_id(call.data))
    sc.own(form_id)
    sc.cleanup("delete_form_by_id", {"id": form_id})
    return form_id


def form_field_id(sc: Scenario, form_id: str) -> str:
    call = sc.call("get form full for fields", "get_form_by_id",
                   {"id": form_id, "include_all_fields": True})
    entity = first_entity(call, "form")
    fields = entity.get("fields") or []
    if fields and isinstance(fields[0], dict) and fields[0].get("id") is not None:
        field_id = str(fields[0]["id"])
        sc.own(field_id)
        return field_id
    raise AssertionError("form has no field id")


def create_campaign(sc: Scenario, segment_id: str, suffix: str = "campaign",
                    **overrides: Any) -> tuple[str, str]:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit campaign",
        "events": [{
            "name": "Add points",
            "type": "lead.changepoints",
            "eventType": "action",
            "channel": "email",
            "properties_json": '{"points":1}',
            "order": 1,
        }],
        "lists": [int(segment_id)],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_campaign", args)
    entity = first_entity(call, "campaign")
    campaign_id = str(entity.get("id") or extract_id(call.data))
    sc.own(campaign_id)
    sc.cleanup("delete_campaign_by_id", {"id": campaign_id})
    return campaign_id, ""


def campaign_event_id(sc: Scenario, campaign_id: str) -> str:
    call = sc.call("get campaign full for events", "get_campaign_by_id",
                   {"id": campaign_id, "include_all_fields": True})
    entity = first_entity(call, "campaign")
    events = entity.get("events") or []
    for event in events:
        if isinstance(event, dict) and event.get("id") is not None:
            event_id = str(event["id"])
            sc.own(event_id)
            return event_id
    raise AssertionError("campaign has no event id")


def create_stage(sc: Scenario, suffix: str = "stage", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit stage",
        "weight": 9000 + int(sc.run.run_id[:4], 16) % 900,
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_stage", args)
    entity = first_entity(call, "stage")
    stage_id = str(entity.get("id") or extract_id(call.data))
    sc.own(stage_id)
    sc.cleanup("delete_stage_by_id", {"id": stage_id})
    return stage_id


def create_point_group(sc: Scenario, suffix: str = "point-group", **overrides: Any) -> str:
    args = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit point group",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_point_group", args)
    entity = first_entity(call, "pointGroup")
    group_id = str(entity.get("id") or extract_id(call.data))
    sc.own(group_id)
    sc.cleanup("delete_point_group_by_id", {"id": group_id})
    return group_id


def create_insight(sc: Scenario, point_group_id: str,
                   suffix: str = "insight", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit insight",
        "insightType": "compare_point_groups",
        "insightAction": "set_custom_field",
        "pointGroups": [int(point_group_id)],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_insight", args)
    entity = first_entity(call, "insight")
    insight_id = str(entity.get("id") or extract_id(call.data))
    sc.own(insight_id)
    sc.cleanup("delete_insight_by_id", {"id": insight_id})
    return insight_id


def create_sms(sc: Scenario, segment_id: str, suffix: str = "sms",
               **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "message": "MCPAudit SMS",
        "lists": [int(segment_id)],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_sms", args)
    entity = first_entity(call, "sms")
    sms_id = str(entity.get("id") or extract_id(call.data))
    sc.own(sms_id)
    sc.cleanup("delete_sms_by_id", {"id": sms_id})
    return sms_id


def create_note(sc: Scenario, contact_id: str, suffix: str = "note",
                **overrides: Any) -> str:
    args: dict[str, Any] = {
        "lead": int(contact_id),
        "text": f"MCPAudit {suffix}",
        "type": "general",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_note", args)
    entity = first_entity(call, "note")
    note_id = str(entity.get("id") or extract_id(call.data))
    sc.own(note_id)
    sc.cleanup("delete_note_by_id", {"id": note_id})
    return note_id


def create_device(sc: Scenario, contact_id: str, suffix: str = "device",
                  **overrides: Any) -> str:
    args: dict[str, Any] = {
        "lead": int(contact_id),
        "device": "MCPAuditDevice",
        "deviceBrand": "MCPAudit",
        "deviceModel": "Model",
        "deviceOsName": "OS",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_device", args)
    entity = first_entity(call, "device")
    device_id = str(entity.get("id") or extract_id(call.data))
    sc.own(device_id)
    sc.cleanup("delete_device_by_id", {"id": device_id})
    return device_id


def create_message(sc: Scenario, email_id: str, suffix: str = "message",
                   **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit message",
        "channels": [{
            "channel": "email",
            "channelId": int(email_id),
            "isEnabled": False,
        }],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_message", args)
    entity = first_entity(call, "message")
    message_id = str(entity.get("id") or extract_id(call.data))
    sc.own(message_id)
    sc.cleanup("delete_message_by_id", {"id": message_id})
    return message_id


def create_report(sc: Scenario, suffix: str = "report", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit report",
        "source": "email.stats",
        "columns": ["e.id"],
        "filters": [{
            "column": "e.id",
            "condition": "eq",
            "value": "1",
            "glue": "and",
        }],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_report", args)
    entity = first_entity(call, "report")
    report_id = str(entity.get("id") or extract_id(call.data))
    sc.own(report_id)
    sc.cleanup("delete_report_by_id", {"id": report_id})
    return report_id


def create_focus(sc: Scenario, suffix: str = "focus", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit focus",
        "type": "link",
        "website": "https://example.com",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_focus", args)
    entity = first_entity(call, "focus")
    focus_id = str(entity.get("id") or extract_id(call.data))
    sc.own(focus_id)
    sc.cleanup("delete_focus_by_id", {"id": focus_id})
    return focus_id


def create_project(sc: Scenario, suffix: str = "project", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit project",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_project", args)
    entity = first_entity(call, "project")
    project_id = str(entity.get("id") or extract_id(call.data))
    sc.own(project_id)
    sc.cleanup("delete_project_by_id", {"id": project_id})
    return project_id


def create_dynamic_content(sc: Scenario, suffix: str = "dynamic-content",
                           **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit dynamic content",
        "type": "html",
        "slotName": "slot",
        "content": "<p>MCPAudit</p>",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_dynamic_content", args)
    entity = first_entity(call, "dynamicContent")
    dcid = str(entity.get("id") or extract_id(call.data))
    sc.own(dcid)
    sc.cleanup("delete_dynamic_content_by_id", {"id": dcid})
    return dcid


def create_point(sc: Scenario, suffix: str = "point", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit point",
        "type": "form.submit",
        "delta": 1,
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_point", args)
    entity = first_entity(call, "point")
    point_id = str(entity.get("id") or extract_id(call.data))
    sc.own(point_id)
    sc.cleanup("delete_point_by_id", {"id": point_id})
    return point_id


def create_webhook(sc: Scenario, suffix: str = "webhook", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit webhook",
        "webhookUrl": "https://example.com/audit-hook",
        "triggers": [],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_webhook", args)
    entity = first_entity(call, "hook")
    webhook_id = str(entity.get("id") or extract_id(call.data))
    sc.own(webhook_id)
    sc.cleanup("delete_webhook_by_id", {"id": webhook_id})
    return webhook_id


def create_page(sc: Scenario, suffix: str = "page", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "title": sc.fixture(suffix),
        "alias": _rid_token(sc, suffix),
        "customHtml": "<p>MCPAudit page</p>",
        "metaDescription": "MCPAudit page",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_page", args)
    entity = first_entity(call, "page")
    page_id = str(entity.get("id") or extract_id(call.data))
    sc.own(page_id)
    sc.cleanup("delete_page_by_id", {"id": page_id})
    return page_id


def create_asset(sc: Scenario, suffix: str = "asset", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "title": sc.fixture(suffix),
        "description": "MCPAudit asset",
        "file": "https://raw.githubusercontent.com/mautic/mautic/7.x/.github/readme_logo.png",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_asset", args)
    entity = first_entity(call, "asset")
    asset_id = str(entity.get("id") or extract_id(call.data))
    sc.own(asset_id)
    sc.cleanup("delete_asset_by_id", {"id": asset_id})
    return asset_id


def create_tag(sc: Scenario, suffix: str = "tag", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "tag": sc.fixture(suffix),
        "description": "MCPAudit tag",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_tag", args)
    entity = first_entity(call, "tag")
    tag_id = str(entity.get("id") or extract_id(call.data))
    sc.own(tag_id)
    sc.cleanup("delete_tag_by_id", {"id": tag_id})
    return tag_id


def create_field(sc: Scenario, suffix: str = "field", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "object": "contact",
        "label": sc.fixture(suffix),
        "alias": _rid_token(sc, suffix),
        "type": "text",
        "group": "core",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_field", args)
    entity = first_entity(call, "field")
    field_id = str(entity.get("id") or extract_id(call.data))
    sc.own(field_id)
    sc.cleanup("delete_field_by_id", {"object": "contact", "id": field_id})
    return field_id


def create_trigger(sc: Scenario, suffix: str = "trigger", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "description": "MCPAudit trigger",
        "points": 1,
        "events": [{
            "name": "Send email",
            "type": "email.send",
            "eventType": "action",
            "channel": "email",
            "properties_json": "{}",
            "order": 1,
        }],
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_trigger", args)
    entity = first_entity(call, "trigger")
    trigger_id = str(entity.get("id") or extract_id(call.data))
    sc.own(trigger_id)
    sc.cleanup("delete_trigger_by_id", {"id": trigger_id})
    return trigger_id


def create_notification(sc: Scenario, suffix: str = "notification",
                        **overrides: Any) -> str:
    args: dict[str, Any] = {
        "name": sc.fixture(suffix),
        "heading": "MCPAudit heading",
        "message": "MCPAudit message",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_notification", args)
    entity = first_entity(call, "notification")
    notification_id = str(entity.get("id") or extract_id(call.data))
    sc.own(notification_id)
    sc.cleanup("delete_notification_by_id", {"id": notification_id})
    return notification_id


def create_contact_category(sc: Scenario, category_id: str, contact_id: str,
                            suffix: str = "contact-category",
                            **overrides: Any) -> str:
    args: dict[str, Any] = {
        "category": int(category_id),
        "lead": int(contact_id),
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_contact_category", args)
    entity = first_entity(call, "contactcategory")
    cc_id = str(entity.get("id") or extract_id(call.data))
    sc.own(cc_id)
    sc.cleanup("delete_contact_category_by_id", {"id": cc_id})
    return cc_id


def create_monitoring(sc: Scenario, category_id: str, segment_id: str,
                      suffix: str = "monitoring", **overrides: Any) -> str:
    args: dict[str, Any] = {
        "title": sc.fixture(suffix),
        "description": "MCPAudit monitoring",
        "category": int(category_id),
        "lists": [int(segment_id)],
        "networkType": "email",
    }
    args.update(overrides)
    call = sc.call(f"create {suffix}", "create_monitoring", args)
    entity = first_entity(call, "monitoring")
    monitoring_id = str(entity.get("id") or extract_id(call.data))
    sc.own(monitoring_id)
    sc.cleanup("delete_monitoring_by_id", {"id": monitoring_id})
    return monitoring_id
