"""Domain action contracts: forms, emails, points, triggers, stage, system."""

from __future__ import annotations

from ..expect import first_entity, require
from ..harness import Scenario, scenario
from . import _helpers as h

ACTION_TOOLS = [
    "create_contact", "delete_contact_by_id", "create_form", "delete_form_by_id",
    "get_form_by_id", "delete_form_fields", "delete_form_actions",
    "get_contact_form_submissions", "get_form_submission", "list_form_submissions",
    "create_email", "delete_email_by_id", "create_segment", "delete_segment_by_id",
    "send_email", "send_email_to_contact", "reply_to_email",
    "create_point_group", "delete_point_group_by_id", "list_point_action_types",
    "adjust_contact_points", "get_contact_point_groups", "get_contact_point_group",
    "adjust_contact_point_group", "create_trigger", "delete_trigger_by_id",
    "list_point_trigger_event_types", "delete_point_trigger_events",
    "create_sms", "delete_sms_by_id", "send_sms_to_contact",
    "create_stage", "delete_stage_by_id", "add_contact_to_stage",
    "remove_contact_from_stage", "get_current_user", "get_webhook_triggers",
    "create_focus", "delete_focus_by_id", "generate_focus_js",
    "create_category", "delete_category_by_id", "create_contact_category",
    "delete_contact_category_by_id", "get_contact_category_by_id",
    "replace_contact_category", "create_monitoring", "delete_monitoring_by_id",
    "get_monitoring_by_id", "replace_monitoring", "list_all_downloads",
    "list_all_ip_addresses", "get_download_by_id", "get_ip_address_by_id",
]


@scenario("actions", "domain_actions", tools=ACTION_TOOLS)
def domain_actions(sc: Scenario) -> None:
    contact_id = h.create_contact(sc, "act-contact")
    contact2_id = h.create_contact(sc, "act-contact2")
    company_id = h.create_company(sc, "act-company")
    segment_id = h.create_segment(sc, "act-segment")
    email_id = h.create_email(sc, "act-email")
    category_id = h.create_category(sc, "act-category")
    sc.own(contact_id, contact2_id, company_id, segment_id, email_id, category_id)

    # Form actions and submissions
    form_id = h.create_form(sc, "act-form")
    field_id = h.form_field_id(sc, form_id)
    sc.call("delete form fields", "delete_form_fields",
            {"form_id": int(form_id), "fields": [int(field_id)]})
    sc.call("delete form fields repeat", "delete_form_fields",
            {"form_id": int(form_id), "fields": [int(field_id)]})
    sc.call("delete form actions", "delete_form_actions",
            {"form_id": int(form_id), "actions": [999999]})
    sc.call("get contact form submissions", "get_contact_form_submissions",
            {"form_id": int(form_id), "contact_id": int(contact_id)})
    sc.call("list form submissions", "list_form_submissions",
            {"form_id": int(form_id)})
    sc.expect_error("get missing form submission", "get_form_submission",
                    {"form_id": int(form_id), "submission_id": 999999},
                    contains=("404", "not found", "does not exist"))

    # Email actions (delivery itself is an external capability; explicit SKIP)
    sc.call("send email", "send_email",
            {"id": int(email_id), "lists": [int(segment_id)]})
    sc.call("send email to contact", "send_email_to_contact",
            {"id": int(email_id), "contact_id": int(contact_id)})
    sc.expect_error("reply to missing tracking hash", "reply_to_email",
                    {"tracking_hash": "nonexistent-audit-hash"},
                    contains=("404", "not found", "400", "bad request", "error"))
    sc.skip("external email delivery", "",
            "send_email/send_email_to_contact were called; SMTP/queue delivery is not asserted (external capability)")

    # Points and point groups (no published trigger with events exists yet;
    # Mautic's trigger runner fires on point changes)
    point_group_id = h.create_point_group(sc, "act-point-group")
    sc.own(point_group_id)
    sc.call("list point action types", "list_point_action_types", {})
    sc.call("list point trigger event types", "list_point_trigger_event_types", {})
    sc.skip("reference endpoint projection", "",
            "list_point_action_types/list_point_trigger_event_types are fixed reference lookup endpoints (Section 3G exemption)")
    sc.call("adjust contact points", "adjust_contact_points", {
        "lead_id": int(contact_id), "operator": "plus", "delta": 1,
    })
    sc.call("get contact point groups", "get_contact_point_groups",
            {"contact_id": int(contact_id)})
    sc.call("get contact point group", "get_contact_point_group",
            {"contact_id": int(contact_id), "group_id": int(point_group_id)})
    sc.call("adjust contact point group", "adjust_contact_point_group", {
        "contact_id": int(contact_id), "group_id": int(point_group_id),
        "operator": "plus", "value": 1,
    })
    trigger_id = h.create_trigger(sc, "act-trigger")
    sc.own(trigger_id)
    sc.call("delete point trigger events", "delete_point_trigger_events",
            {"trigger_id": int(trigger_id), "events": [999999]})

    # SMS and stage membership
    sms_id = h.create_sms(sc, segment_id, "act-sms")
    stage_id = h.create_stage(sc, "act-stage")
    sc.own(sms_id, stage_id)
    sc.call("send sms to contact", "send_sms_to_contact",
            {"id": int(sms_id), "contact_id": int(contact_id)})
    sc.skip("external SMS delivery", "",
            "send_sms_to_contact was called; SMS gateway delivery is not asserted (external capability)")
    sc.call("add contact to stage", "add_contact_to_stage",
            {"id": int(stage_id), "contact_id": int(contact_id)})
    sc.call("remove contact from stage", "remove_contact_from_stage",
            {"id": int(stage_id), "contact_id": int(contact_id)})
    sc.call("remove contact from stage repeat", "remove_contact_from_stage",
            {"id": int(stage_id), "contact_id": int(contact_id)})

    # System / webhook / focus helpers
    sc.call("get current user", "get_current_user", {})
    sc.call("get current user full", "get_current_user", {"include_all_fields": True})
    sc.call("get webhook triggers", "get_webhook_triggers", {})
    focus_id = h.create_focus(sc, "act-focus")
    sc.call("generate focus js", "generate_focus_js", {"id": int(focus_id)})

    # Replace (PUT) endpoints for v2 contact category and monitoring
    cc_id = h.create_contact_category(sc, category_id, contact_id, "act-contact-category")
    sc.call("replace contact category", "replace_contact_category", {
        "id": int(cc_id), "category": int(category_id), "lead": int(contact_id),
        "manuallyAdded": True,
    })
    cc_after = first_entity(
        sc.call("get contact category after replace", "get_contact_category_by_id",
                {"id": int(cc_id)}),
        "contactcategory",
    )
    require(bool(cc_after.get("manuallyAdded")),
            "replace_contact_category did not persist manuallyAdded")

    monitor_id = h.create_monitoring(sc, category_id, segment_id, "act-monitoring")
    sc.call("replace monitoring", "replace_monitoring", {
        "id": int(monitor_id),
        "title": sc.fixture("act-monitoring-replaced"),
        "description": "MCPAudit monitoring replaced",
        "category": int(category_id),
        "lists": [int(segment_id)],
        "networkType": "email",
    })
    mon_after = first_entity(
        sc.call("get monitoring after replace", "get_monitoring_by_id",
                {"id": int(monitor_id)}),
        "monitoring",
    )
    require(mon_after.get("description") == "MCPAudit monitoring replaced",
            "replace_monitoring did not persist description")

    # API v2 read-only collections (projection-gated lists + missing get errors)
    sc.call("list downloads default", "list_all_downloads", {})
    sc.call("list downloads full", "list_all_downloads", {"include_all_fields": True})
    sc.call("list ip addresses default", "list_all_ip_addresses", {})
    sc.call("list ip addresses full", "list_all_ip_addresses", {"include_all_fields": True})
    sc.expect_error("missing download get", "get_download_by_id", {"id": 999999},
                    contains=("404", "not found", "not found"))
    sc.expect_error("missing ip address get", "get_ip_address_by_id", {"id": 999999},
                    contains=("404", "not found", "not found"))
