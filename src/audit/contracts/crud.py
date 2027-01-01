"""CRUD lifecycle contracts for all record resources (Section 6.8 D1)."""

from __future__ import annotations

from typing import Any, Callable

from ..expect import first_entity, find_items, require
from ..harness import Scenario, scenario
from . import _helpers as h

RESOURCE_TOOLS = [
    "list_all_contacts", "get_contact_by_id", "create_contact", "update_contact", "delete_contact_by_id",
    "list_all_companies", "get_company_by_id", "create_company", "update_company", "delete_company_by_id",
    "list_all_segments", "get_segment_by_id", "create_segment", "update_segment", "delete_segment_by_id",
    "list_all_campaigns", "get_campaign_by_id", "create_campaign", "update_campaign", "delete_campaign_by_id",
    "list_all_emails", "get_email_by_id", "create_email", "update_email", "delete_email_by_id",
    "list_all_forms", "get_form_by_id", "create_form", "update_form", "delete_form_by_id",
    "list_all_pages", "get_page_by_id", "create_page", "update_page", "delete_page_by_id",
    "list_all_assets", "get_asset_by_id", "create_asset", "update_asset", "delete_asset_by_id",
    "list_all_tags", "get_tag_by_id", "create_tag", "update_tag", "delete_tag_by_id",
    "list_all_categories", "get_category_by_id", "create_category", "update_category", "delete_category_by_id",
    "list_all_fields", "get_field_by_id", "create_field", "update_field", "delete_field_by_id",
    "list_all_notes", "get_note_by_id", "create_note", "update_note", "delete_note_by_id",
    "list_all_webhooks", "get_webhook_by_id", "create_webhook", "update_webhook", "delete_webhook_by_id",
    "list_all_dynamic_contents", "get_dynamic_content_by_id", "create_dynamic_content",
    "update_dynamic_content", "delete_dynamic_content_by_id",
    "list_all_points", "get_point_by_id", "create_point", "update_point", "delete_point_by_id",
    "list_all_triggers", "get_trigger_by_id", "create_trigger", "update_trigger", "delete_trigger_by_id",
    "list_all_point_groups", "get_point_group_by_id", "create_point_group",
    "update_point_group", "delete_point_group_by_id",
    "list_all_insights", "get_insight_by_id", "create_insight", "update_insight", "delete_insight_by_id",
    "list_all_projects", "get_project_by_id", "create_project", "update_project", "delete_project_by_id",
    "list_all_reports", "get_report_by_id", "create_report", "update_report", "delete_report_by_id",
    "list_all_sms", "get_sms_by_id", "create_sms", "update_sms", "delete_sms_by_id",
    "list_all_stages", "get_stage_by_id", "create_stage", "update_stage", "delete_stage_by_id",
    "list_all_messages", "get_message_by_id", "create_message", "update_message", "delete_message_by_id",
    "list_all_notifications", "get_notification_by_id", "create_notification",
    "update_notification", "delete_notification_by_id",
    "list_all_devices", "get_device_by_id", "create_device", "update_device", "delete_device_by_id",
    "list_all_focus", "get_focus_by_id", "create_focus", "update_focus", "delete_focus_by_id",
    "list_all_contact_categories", "get_contact_category_by_id", "create_contact_category",
    "update_contact_category", "delete_contact_category_by_id",
    "list_all_monitorings", "get_monitoring_by_id", "create_monitoring",
    "update_monitoring", "delete_monitoring_by_id",
]


def _crud_cycle(
    sc: Scenario,
    key: str,
    create_fn: Callable[[], str],
    get_tool: str,
    list_tool: str,
    update_tool: str,
    delete_tool: str,
    update_args: Callable[[str], dict[str, Any]],
    check_field: str,
    expected_value: Any,
    extra_id_args: dict[str, Any] | None = None,
    list_args: dict[str, Any] | None = None,
    get_wrapper: str | None = None,
) -> None:
    extra_id_args = extra_id_args or {}
    list_args = list_args or {}
    resource_id = create_fn()
    sc.own(resource_id)

    get_call = sc.call(f"{key} get after create", get_tool,
                       {"id": int(resource_id) if resource_id.isdigit() else resource_id,
                        **extra_id_args})
    entity = first_entity(get_call, get_wrapper)
    require(str(entity.get("id")) == str(resource_id),
            f"{key}: get-by-id returned wrong id {entity.get('id')!r}")

    list_call = sc.call(f"{key} list includes created", list_tool, dict(list_args))
    ids = {str(item.get("id")) for item in find_items(list_call) if isinstance(item, dict)}
    require(str(resource_id) in ids,
            f"{key}: created id {resource_id} absent from {list_tool}")

    up_args = update_args(resource_id)
    sc.call(f"{key} update", update_tool, up_args)
    refreshed = first_entity(
        sc.call(f"{key} get reflects update", get_tool,
                {"id": int(resource_id) if resource_id.isdigit() else resource_id,
                 **extra_id_args}),
        get_wrapper,
    )
    require(refreshed.get(check_field) == expected_value,
            f"{key}: update not reflected in GET ({check_field}={refreshed.get(check_field)!r}, "
            f"expected {expected_value!r})")

    sc.call(f"{key} delete", delete_tool,
            {"id": int(resource_id) if resource_id.isdigit() else resource_id,
             **extra_id_args})
    sc.expect_error(f"{key} get after delete", get_tool,
                    {"id": int(resource_id) if resource_id.isdigit() else resource_id,
                     **extra_id_args},
                    contains=("404", "not found", "does not exist", "400"))
    after_list = sc.call(f"{key} list excludes deleted", list_tool, dict(list_args))
    after_ids = {str(item.get("id")) for item in find_items(after_list) if isinstance(item, dict)}
    require(str(resource_id) not in after_ids,
            f"{key}: deleted id {resource_id} still present in {list_tool}")


@scenario("crud", "record_resource_lifecycles", tools=RESOURCE_TOOLS)
def record_resource_lifecycles(sc: Scenario) -> None:
    _crud_cycle(
        sc, "contact", lambda: h.create_contact(sc, "crud-contact"),
        "get_contact_by_id", "list_all_contacts", "update_contact", "delete_contact_by_id",
        lambda rid: {"id": int(rid), "firstname": "MCPAuditUpdated"},
        "firstname", "MCPAuditUpdated", get_wrapper="contact",
    )
    _crud_cycle(
        sc, "company", lambda: h.create_company(sc, "crud-company"),
        "get_company_by_id", "list_all_companies", "update_company", "delete_company_by_id",
        lambda rid: {"id": int(rid), "companyphone": "555-0199"},
        "companyphone", "555-0199", get_wrapper="company",
    )
    _crud_cycle(
        sc, "segment", lambda: h.create_segment(sc, "crud-segment"),
        "get_segment_by_id", "list_all_segments", "update_segment", "delete_segment_by_id",
        lambda rid: {
            "id": int(rid),
            "description": "MCPAudit segment updated",
            "filters": [{
                "object": "lead", "glue": "and", "field": "email",
                "type": "email", "operator": "!empty", "filter": "",
            }],
        },
        "description", "MCPAudit segment updated", get_wrapper="list",
    )
    def campaign_create() -> str:
        seg = h.create_segment(sc, "crud-campaign-segment")
        cid, _ = h.create_campaign(sc, seg, "crud-campaign")
        return cid
    _crud_cycle(
        sc, "campaign", campaign_create,
        "get_campaign_by_id", "list_all_campaigns", "update_campaign", "delete_campaign_by_id",
        lambda rid: {
            "id": int(rid),
            "description": "MCPAudit campaign updated",
            "events": [{
                "name": "Add points", "type": "lead.changepoints", "eventType": "action",
                "channel": "email", "properties_json": '{"points":1}', "order": 1,
            }],
        },
        "description", "MCPAudit campaign updated", get_wrapper="campaign",
    )
    _crud_cycle(
        sc, "email", lambda: h.create_email(sc, "crud-email"),
        "get_email_by_id", "list_all_emails", "update_email", "delete_email_by_id",
        lambda rid: {"id": int(rid), "subject": "MCPAudit email updated"},
        "subject", "MCPAudit email updated", get_wrapper="email",
    )
    _crud_cycle(
        sc, "form", lambda: h.create_form(sc, "crud-form"),
        "get_form_by_id", "list_all_forms", "update_form", "delete_form_by_id",
        lambda rid: {
            "id": int(rid),
            "name": sc.fixture("crud-form-updated"),
            "fields": [{
                "label": "Email", "type": "email", "alias": "email",
                "mappedObject": "contact", "mappedField": "email",
            }],
        },
        "name", sc.fixture("crud-form-updated"), get_wrapper="form",
    )
    _crud_cycle(
        sc, "page", lambda: h.create_page(sc, "crud-page"),
        "get_page_by_id", "list_all_pages", "update_page", "delete_page_by_id",
        lambda rid: {"id": int(rid), "title": sc.fixture("crud-page-updated")},
        "title", sc.fixture("crud-page-updated"), get_wrapper="page",
    )
    _crud_cycle(
        sc, "asset", lambda: h.create_asset(sc, "crud-asset"),
        "get_asset_by_id", "list_all_assets", "update_asset", "delete_asset_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit asset updated"},
        "description", "MCPAudit asset updated", get_wrapper="asset",
    )
    _crud_cycle(
        sc, "tag", lambda: h.create_tag(sc, "crud-tag"),
        "get_tag_by_id", "list_all_tags", "update_tag", "delete_tag_by_id",
        lambda rid: {"id": int(rid), "tag": sc.fixture("crud-tag-updated")},
        "tag", sc.fixture("crud-tag-updated"), get_wrapper="tag",
    )
    _crud_cycle(
        sc, "category", lambda: h.create_category(sc, "crud-category"),
        "get_category_by_id", "list_all_categories", "update_category", "delete_category_by_id",
        lambda rid: {"id": int(rid), "title": sc.fixture("crud-category-updated")},
        "title", sc.fixture("crud-category-updated"), get_wrapper="category",
    )
    _crud_cycle(
        sc, "field", lambda: h.create_field(sc, "crud-field"),
        "get_field_by_id", "list_all_fields", "update_field", "delete_field_by_id",
        lambda rid: {"object": "contact", "id": int(rid), "label": sc.fixture("crud-field-updated")},
        "label", sc.fixture("crud-field-updated"),
        extra_id_args={"object": "contact"}, list_args={"object": "contact"},
        get_wrapper="field",
    )
    _crud_cycle(
        sc, "note", lambda: h.create_note(sc, h.create_contact(sc, "crud-note-contact"), "crud-note"),
        "get_note_by_id", "list_all_notes", "update_note", "delete_note_by_id",
        lambda rid: {"id": int(rid), "text": "MCPAudit note updated"},
        "text", "MCPAudit note updated", get_wrapper="note",
    )
    _crud_cycle(
        sc, "webhook", lambda: h.create_webhook(sc, "crud-webhook"),
        "get_webhook_by_id", "list_all_webhooks", "update_webhook", "delete_webhook_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit webhook updated"},
        "description", "MCPAudit webhook updated", get_wrapper="hook",
    )
    _crud_cycle(
        sc, "dynamic_content", lambda: h.create_dynamic_content(sc, "crud-dynamic"),
        "get_dynamic_content_by_id", "list_all_dynamic_contents",
        "update_dynamic_content", "delete_dynamic_content_by_id",
        lambda rid: {"id": int(rid), "name": sc.fixture("crud-dynamic-updated")},
        "name", sc.fixture("crud-dynamic-updated"), get_wrapper="dynamicContent",
    )
    _crud_cycle(
        sc, "point", lambda: h.create_point(sc, "crud-point"),
        "get_point_by_id", "list_all_points", "update_point", "delete_point_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit point updated"},
        "description", "MCPAudit point updated", get_wrapper="point",
    )
    _crud_cycle(
        sc, "trigger", lambda: h.create_trigger(sc, "crud-trigger"),
        "get_trigger_by_id", "list_all_triggers", "update_trigger", "delete_trigger_by_id",
        lambda rid: {
            "id": int(rid),
            "description": "MCPAudit trigger updated",
            "events": [{
                "name": "Send email", "type": "email.send", "eventType": "action",
                "channel": "email", "properties_json": "{}", "order": 1,
            }],
        },
        "description", "MCPAudit trigger updated", get_wrapper="trigger",
    )
    _crud_cycle(
        sc, "point_group", lambda: h.create_point_group(sc, "crud-point-group"),
        "get_point_group_by_id", "list_all_point_groups", "update_point_group",
        "delete_point_group_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit point group updated"},
        "description", "MCPAudit point group updated", get_wrapper="pointGroup",
    )
    _crud_cycle(
        sc, "insight",
        lambda: h.create_insight(sc, h.create_point_group(sc, "crud-insight-pg"), "crud-insight"),
        "get_insight_by_id", "list_all_insights", "update_insight", "delete_insight_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit insight updated"},
        "description", "MCPAudit insight updated", get_wrapper="insight",
    )
    _crud_cycle(
        sc, "project", lambda: h.create_project(sc, "crud-project"),
        "get_project_by_id", "list_all_projects", "update_project", "delete_project_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit project updated"},
        "description", "MCPAudit project updated", get_wrapper="project",
    )
    _crud_cycle(
        sc, "report", lambda: h.create_report(sc, "crud-report"),
        "get_report_by_id", "list_all_reports", "update_report", "delete_report_by_id",
        lambda rid: {
            "id": int(rid),
            "description": "MCPAudit report updated",
            "source": "email.stats",
            "columns": ["e.id"],
            "filters": [{
                "column": "e.id", "condition": "eq", "value": "1", "glue": "and",
            }],
        },
        "description", "MCPAudit report updated", get_wrapper="report",
    )
    def sms_create() -> str:
        return h.create_sms(sc, h.create_segment(sc, "crud-sms-segment"), "crud-sms")
    _crud_cycle(
        sc, "sms", sms_create,
        "get_sms_by_id", "list_all_sms", "update_sms", "delete_sms_by_id",
        lambda rid: {"id": int(rid), "message": "MCPAudit SMS updated"},
        "message", "MCPAudit SMS updated", get_wrapper="sms",
    )
    _crud_cycle(
        sc, "stage", lambda: h.create_stage(sc, "crud-stage"),
        "get_stage_by_id", "list_all_stages", "update_stage", "delete_stage_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit stage updated"},
        "description", "MCPAudit stage updated", get_wrapper="stage",
    )
    message_dep = {"email_id": None}
    def message_create() -> str:
        email_id = h.create_email(sc, "crud-message-email")
        message_dep["email_id"] = email_id
        return h.create_message(sc, email_id, "crud-message")
    _crud_cycle(
        sc, "message", message_create,
        "get_message_by_id", "list_all_messages", "update_message", "delete_message_by_id",
        lambda rid: {
            "id": int(rid),
            "description": "MCPAudit message updated",
            "channels": [{
                "channel": "email", "channelId": int(message_dep["email_id"]),
                "isEnabled": False,
            }],
        },
        "description", "MCPAudit message updated", get_wrapper="message",
    )
    _crud_cycle(
        sc, "notification", lambda: h.create_notification(sc, "crud-notification"),
        "get_notification_by_id", "list_all_notifications", "update_notification",
        "delete_notification_by_id",
        lambda rid: {"id": int(rid), "heading": "MCPAudit heading updated"},
        "heading", "MCPAudit heading updated", get_wrapper="notification",
    )
    _crud_cycle(
        sc, "device", lambda: h.create_device(sc, h.create_contact(sc, "crud-device-contact"), "crud-device"),
        "get_device_by_id", "list_all_devices", "update_device", "delete_device_by_id",
        lambda rid: {"id": int(rid), "deviceBrand": "MCPAuditBrandUpdated"},
        "deviceBrand", "MCPAuditBrandUpdated", get_wrapper="device",
    )
    _crud_cycle(
        sc, "focus", lambda: h.create_focus(sc, "crud-focus"),
        "get_focus_by_id", "list_all_focus", "update_focus", "delete_focus_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit focus updated"},
        "description", "MCPAudit focus updated", get_wrapper="focus",
    )
    def contact_category_create() -> str:
        return h.create_contact_category(
            sc, h.create_category(sc, "crud-cc-category"),
            h.create_contact(sc, "crud-cc-contact"), "crud-contact-category",
        )
    _crud_cycle(
        sc, "contact_category", contact_category_create,
        "get_contact_category_by_id", "list_all_contact_categories",
        "update_contact_category", "delete_contact_category_by_id",
        lambda rid: {"id": int(rid), "manuallyAdded": True},
        "manuallyAdded", True, get_wrapper="contactcategory",
    )
    def monitoring_create() -> str:
        return h.create_monitoring(
            sc, h.create_category(sc, "crud-mon-category"),
            h.create_segment(sc, "crud-mon-segment"), "crud-monitoring",
        )
    _crud_cycle(
        sc, "monitoring", monitoring_create,
        "get_monitoring_by_id", "list_all_monitorings", "update_monitoring",
        "delete_monitoring_by_id",
        lambda rid: {"id": int(rid), "description": "MCPAudit monitoring updated"},
        "description", "MCPAudit monitoring updated", get_wrapper="monitoring",
    )
