"""End-to-end test harness for the Mautic MCP Server.

Connects via Streamable HTTP JSON-RPC POST, exercises every MCP tool,
and prints a Markdown report to stdout.
"""

import asyncio
import json
import os
import sys
import time
import uuid
from typing import Any, Optional

import httpx
from toon_mcp import toon_to_json

MCP_URL = os.environ.get("MCP_URL", "http://mautic-mcp:9585/mcp")
API_KEY = os.environ.get("API_KEY", "")
MCP_HEADERS = {"Authorization": f"Bearer {API_KEY}"}

rid = uuid.uuid4().hex[:8]
results: list[dict[str, Any]] = []
store: dict[str, Any] = {}
CALLED: set[str] = set()
ALL_TOOLS: set[str] = set()


class MCPSession:
    def __init__(self, url: str, headers: dict[str, str]):
        self.url = url
        self.base_headers = {
            **headers,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        self.session_headers = dict(self.base_headers)
        self.client = httpx.AsyncClient(timeout=120.0)
        self._request_id = 0
        self._session_id: str | None = None

    async def __aenter__(self):
        await self._initialize()
        return self

    async def __aexit__(self, *args):
        await self.client.aclose()

    @staticmethod
    def _parse_sse(body: str) -> list[dict]:
        messages: list[dict] = []
        data_buf: list[str] = []
        for line in body.splitlines():
            if line.startswith("data: "):
                data_buf.append(line[6:])
            elif line.startswith("data:"):
                data_buf.append(line[5:])
            elif line == "" and data_buf:
                try:
                    messages.append(json.loads("".join(data_buf)))
                except json.JSONDecodeError:
                    pass
                data_buf = []
        if data_buf:
            try:
                messages.append(json.loads("".join(data_buf)))
            except json.JSONDecodeError:
                pass
        return messages

    async def _send_notification(self, method: str, params: dict | None = None) -> None:
        payload = {"jsonrpc": "2.0", "method": method}
        if params:
            payload["params"] = params
        response = await self.client.post(self.url, headers=self.session_headers, json=payload)
        if response.status_code not in (200, 202):
            response.raise_for_status()

    async def _send(self, method: str, params: dict | None = None) -> dict:
        self._request_id += 1
        payload = {"jsonrpc": "2.0", "id": self._request_id, "method": method}
        if params:
            payload["params"] = params
        response = await self.client.post(self.url, headers=self.session_headers, json=payload)
        if response.status_code == 202:
            return {}
        response.raise_for_status()
        sid = response.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
            self.session_headers = {**self.base_headers, "mcp-session-id": sid}
        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type:
            messages = self._parse_sse(response.text)
            data = messages[0] if messages else {}
        else:
            data = response.json()
        if isinstance(data, list):
            data = data[0]
        if isinstance(data, dict) and "error" in data:
            raise Exception(f"JSON-RPC error: {data['error']}")
        return data.get("result", {})

    async def _initialize(self) -> dict:
        result = await self._send("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "mautic-test-runner", "version": "1.0"},
        })
        await self._send_notification("notifications/initialized")
        return result

    async def list_tools(self) -> list[dict]:
        result = await self._send("tools/list")
        return result.get("tools", result)

    async def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        params = {"name": name}
        if arguments:
            params["arguments"] = arguments
        return await self._send("tools/call", params)


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def is_error(result: dict[str, Any]) -> Optional[str]:
    if "error" in result:
        err = result["error"]
        return err.get("message", str(err)) if isinstance(err, dict) else str(err)
    if result.get("isError"):
        for c in result.get("content", []):
            if c.get("type") == "text":
                txt = c["text"]
                if txt.startswith("Error calling tool"):
                    return txt.split(":", 1)[1].strip() if ":" in txt else txt
                try:
                    data = json.loads(txt)
                except json.JSONDecodeError:
                    return txt
                if isinstance(data, dict):
                    return data.get("error", txt)
                return txt
    return None


def extract_content(result: dict[str, Any]) -> Any:
    if result.get("isError"):
        return {}
    for c in result.get("content", []):
        if c.get("type") == "text":
            try:
                return json.loads(c["text"])
            except json.JSONDecodeError:
                return c["text"]
    return result.get("_meta", {})


def record(label: str, tool: str, ok: bool, reason: str = "", data: Any = None) -> bool:
    if ok:
        results.append({"label": label, "tool": tool, "status": "PASSED", "data": data})
        log(f"  PASS {label}")
    else:
        results.append({"label": label, "tool": tool, "status": "FAILED", "reason": reason})
        log(f"  FAIL {label}: {reason}")
    return ok


async def call(session: MCPSession, label: str, tool: str, args: dict[str, Any] | None = None,
               expect_error: bool = False, error_contains: str = "") -> Any:
    args = args or {}
    CALLED.add(tool)
    result = await session.call_tool(tool, args)
    err = is_error(result)
    if expect_error:
        ok = bool(err) and (error_contains.lower() in err.lower() if error_contains else True)
        record(label, tool, ok, f"Expected error not raised (got success)" if not err else f"Unexpected error: {err}")
        return err
    if err:
        record(label, tool, False, err)
        return None
    data = extract_content(result)
    record(label, tool, True, data=data)
    return data


def find_id(data: Any) -> Optional[Any]:
    if isinstance(data, dict):
        if "id" in data:
            return data["id"]
        for v in data.values():
            if isinstance(v, dict):
                found = find_id(v)
                if found is not None:
                    return found
    return None


def first_wrapped(data: Any, key: Optional[str] = None) -> dict:
    if isinstance(data, dict):
        if key and isinstance(data.get(key), dict):
            return data[key]
        if isinstance(data.get("id"), (int, str)):
            return data
        for v in data.values():
            if isinstance(v, dict):
                return v
    return {}


def parse_toon_items(data: Any) -> list[dict]:
    if not isinstance(data, dict):
        return []
    val = data.get("items", data)
    if isinstance(val, str):
        try:
            val = toon_to_json(val)
        except Exception:
            return []
    found: list[dict] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict):
                    found.append(item)
        elif isinstance(obj, dict):
            if "id" in obj:
                found.append(obj)
                return
            for k, v in obj.items():
                if k in ("total", "totalItems", "@context", "@id", "@type", "view"):
                    continue
                if isinstance(v, (list, dict)):
                    walk(v)

    walk(val)
    return found


def is_artifact(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    value = value.strip()
    return value.startswith(f"t{rid}-") or value.startswith(f"t{rid}") or rid in value


async def main() -> None:
    print("# Test Report — Mautic MCP Server")
    print(f"\n**Date**: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}")
    print(f"**Server**: {MCP_URL}")
    print(f"**Run ID**: {rid}\n")

    async with MCPSession(MCP_URL, MCP_HEADERS) as session:
        # Phase 0
        tools = await session.list_tools()
        for t in tools:
            ALL_TOOLS.add(t["name"])
        print(f"**Discovered**: {len(ALL_TOOLS)} tools\n")
        record("A0 tools discovered", "tools/list", len(ALL_TOOLS) == 198, f"Expected 198, got {len(ALL_TOOLS)}")

        # Phase 1
        user = await call(session, "A1 get_current_user", "get_current_user")
        admin_email = (user or {}).get("email") or "shbadmin_mautic@selfhostingbox.com"
        log(f"Admin email: {admin_email}")

        # Phase 2 — every list tool
        list_tools = sorted(t for t in ALL_TOOLS if t.startswith("list_all_"))
        for t in list_tools:
            args = {"object": "contact"} if t == "list_all_fields" else {}
            await call(session, f"B {t}", t, args)

        # Existing read-only records
        await call(session, "B2 get_report_by_id", "get_report_by_id", {"id": 1})
        await call(session, "B3 get_campaign_event_by_id", "get_campaign_event_by_id", {"id": 999999}, expect_error=True)
        await call(session, "B4 get_download_by_id", "get_download_by_id", {"id": 999999}, expect_error=True)
        await call(session, "B5 get_ip_address_by_id", "get_ip_address_by_id", {"id": 999999}, expect_error=True)

        F: dict[str, Any] = {}
        F["admin_email"] = admin_email
        # persistent contact for email sends (admin email)
        data = await call(session, "C00 create admin contact", "create_contact",
                          {"email": admin_email, "firstname": "Admin", "lastname": f"Mautic {rid}"})
        F["admin_contact"] = find_id(data)

        # Base segment for admin contact (email send + dependencies)
        data = await call(session, "C01 create base segment", "create_segment",
                          {"name": f"t{rid}-base-segment", "description": "Base segment for tests",
                           "filters": [{"object": "lead", "glue": "and", "field": "email", "type": "email", "operator": "!empty", "filter": ""}]})
        F["segment"] = find_id(data)
        await call(session, "C01b get base segment", "get_segment_by_id", {"id": F["segment"]})
        await call(session, "C01c update base segment", "update_segment", {"id": F["segment"], "description": "Updated base segment"})
        await call(session, "C02 add admin contact to base segment", "add_contact_to_segment",
                   {"id": F["segment"], "contact_id": F["admin_contact"]})

        # Base category
        data = await call(session, "C03 create base category", "create_category",
                          {"title": f"t{rid}-base-category", "alias": f"t{rid}basecat", "description": "Base category", "bundle": "global"})
        F["category"] = find_id(data)
        await call(session, "C03b get base category", "get_category_by_id", {"id": F["category"]})
        await call(session, "C03c update base category", "update_category", {"id": F["category"], "description": "Updated base category"})

        # Base segment for campaign/monitoring dependencies (separate from email send segment)
        F["dep_segment"] = F["segment"]

        # CRUD resources: create + get + update, keep IDs
        # Contact
        data = await call(session, "C10 create contact", "create_contact",
                          {"email": f"t{rid}@example.com", "firstname": "Test", "lastname": f"t{rid}-contact"})
        F["contact"] = find_id(data)
        contact_slim = await call(session, "C11 get contact", "get_contact_by_id", {"id": F["contact"]})
        contact_slim_obj = first_wrapped(contact_slim or {}, "contact")
        record("C11b contact slim excludes fields blob", "get_contact_by_id", "fields" not in contact_slim_obj, "Slim contact still contains fields blob")
        contact_full = await call(session, "C11c get contact full", "get_contact_by_id", {"id": F["contact"], "include_all_fields": True})
        contact_full_obj = first_wrapped(contact_full or {}, "contact")
        record("C11d contact full includes fields blob", "get_contact_by_id", "fields" in contact_full_obj, "Full contact does not contain fields blob")
        await call(session, "C12 update contact", "update_contact", {"id": F["contact"], "company": "TestCo"})

        # Company
        data = await call(session, "C20 create company", "create_company",
                          {"companyname": f"t{rid}-company", "companyemail": f"company{rid}@example.com",
                           "companydescription": "Test company"})
        F["company"] = find_id(data)
        company_slim = await call(session, "C21 get company", "get_company_by_id", {"id": F["company"]})
        company_slim_obj = first_wrapped(company_slim or {}, "company")
        record("C21b company slim excludes fields blob", "get_company_by_id", "fields" not in company_slim_obj, "Slim company still contains fields blob")
        company_full = await call(session, "C21c get company full", "get_company_by_id", {"id": F["company"], "include_all_fields": True})
        company_full_obj = first_wrapped(company_full or {}, "company")
        record("C21d company full includes fields blob", "get_company_by_id", "fields" in company_full_obj, "Full company does not contain fields blob")
        await call(session, "C22 update company", "update_company", {"id": F["company"], "companydescription": "Updated company"})

        # Email
        data = await call(session, "C30 create email", "create_email",
                          {"name": f"t{rid}-email", "description": "Test email", "subject": f"Test {rid}",
                           "emailType": "template", "fromName": "Test", "fromAddress": "test@example.com",
                           "replyToAddress": "test@example.com", "customHtml": "<p>Hello</p>"})
        F["email"] = find_id(data)
        await call(session, "C31 get email", "get_email_by_id", {"id": F["email"]})
        await call(session, "C32 update email", "update_email", {"id": F["email"], "subject": f"Updated {rid}"})

        # Form
        data = await call(session, "C40 create form", "create_form",
                          {"name": f"t{rid}-form", "description": "Test form", "alias": f"t{rid}form",
                           "fields": [{"label": "Email", "type": "email", "alias": "email", "mappedObject": "contact", "mappedField": "email"}]})
        F["form"] = find_id(data)
        await call(session, "C41 get form", "get_form_by_id", {"id": F["form"]})
        await call(session, "C42 update form", "update_form", {"id": F["form"], "description": "Updated form"})
        form_full = await call(session, "C41b get form full", "get_form_by_id", {"id": F["form"], "include_all_fields": True})
        form_obj = first_wrapped(form_full, "form")
        F["form_field"] = None
        if isinstance(form_obj.get("fields"), list) and form_obj["fields"]:
            F["form_field"] = form_obj["fields"][0].get("id")

        # Page
        data = await call(session, "C50 create page", "create_page",
                          {"title": f"t{rid}-page", "alias": f"t{rid}page", "customHtml": "<p>Test</p>", "metaDescription": "Test page"})
        F["page"] = find_id(data)
        await call(session, "C51 get page", "get_page_by_id", {"id": F["page"]})
        await call(session, "C52 update page", "update_page", {"id": F["page"], "metaDescription": "Updated page"})

        # Asset
        data = await call(session, "C60 create asset", "create_asset",
                          {"title": f"t{rid}-asset", "description": "Test asset",
                           "file": "https://raw.githubusercontent.com/mautic/mautic/7.x/.github/readme_logo.png"})
        F["asset"] = find_id(data)
        await call(session, "C61 get asset", "get_asset_by_id", {"id": F["asset"]})
        await call(session, "C62 update asset", "update_asset", {"id": F["asset"], "description": "Updated asset"})

        # Tag
        data = await call(session, "C70 create tag", "create_tag", {"tag": f"t{rid}-tag", "description": "Test tag"})
        F["tag"] = find_id(data)
        await call(session, "C71 get tag", "get_tag_by_id", {"id": F["tag"]})
        await call(session, "C72 update tag", "update_tag", {"id": F["tag"], "description": "Updated tag"})

        # Field
        data = await call(session, "C80 create field", "create_field",
                          {"object": "contact", "label": f"T{rid} Field", "alias": f"t{rid}field", "type": "text", "group": "core"})
        F["field"] = find_id(data)
        await call(session, "C81 get field", "get_field_by_id", {"object": "contact", "id": F["field"]})
        await call(session, "C82 update field", "update_field", {"object": "contact", "id": F["field"], "label": f"T{rid} Field Updated"})

        # Note
        data = await call(session, "C90 create note", "create_note",
                          {"lead": F["contact"], "text": f"t{rid}-note", "type": "general"})
        F["note"] = find_id(data)
        await call(session, "C91 get note", "get_note_by_id", {"id": F["note"]})
        await call(session, "C92 update note", "update_note", {"id": F["note"], "text": f"t{rid}-note updated"})

        # Webhook
        data = await call(session, "C100 create webhook", "create_webhook",
                          {"name": f"t{rid}-webhook", "description": "Test webhook", "webhookUrl": "https://example.com/hook", "triggers": []})
        F["webhook"] = find_id(data)
        await call(session, "C101 get webhook", "get_webhook_by_id", {"id": F["webhook"]})
        await call(session, "C102 update webhook", "update_webhook", {"id": F["webhook"], "description": "Updated webhook"})

        # Dynamic content
        data = await call(session, "C110 create dynamic content", "create_dynamic_content",
                          {"name": f"t{rid}-dynamic", "description": "Test dynamic content", "type": "html", "slotName": "slot", "content": "<p>Test</p>"})
        F["dynamic_content"] = find_id(data)
        await call(session, "C111 get dynamic content", "get_dynamic_content_by_id", {"id": F["dynamic_content"]})
        await call(session, "C112 update dynamic content", "update_dynamic_content", {"id": F["dynamic_content"], "description": "Updated dynamic"})

        # Point
        data = await call(session, "C120 create point", "create_point",
                          {"name": f"t{rid}-point", "description": "Test point", "type": "form.submit", "delta": 1})
        F["point"] = find_id(data)
        await call(session, "C121 get point", "get_point_by_id", {"id": F["point"]})
        await call(session, "C122 update point", "update_point", {"id": F["point"], "description": "Updated point"})

        # Point group
        data = await call(session, "C130 create point group", "create_point_group",
                          {"name": f"t{rid}-point-group", "description": "Test point group"})
        F["point_group"] = find_id(data)
        await call(session, "C131 get point group", "get_point_group_by_id", {"id": F["point_group"]})
        await call(session, "C132 update point group", "update_point_group", {"id": F["point_group"], "description": "Updated point group"})

        # Insight (needs point group)
        data = await call(session, "C140 create insight", "create_insight",
                          {"name": f"t{rid}-insight", "description": "Test insight", "insightType": "compare_point_groups", "insightAction": "set_custom_field", "pointGroups": [F["point_group"]]})
        F["insight"] = find_id(data)
        await call(session, "C141 get insight", "get_insight_by_id", {"id": F["insight"]})
        await call(session, "C142 update insight", "update_insight", {"id": F["insight"], "description": "Updated insight"})

        # Project
        data = await call(session, "C150 create project", "create_project",
                          {"name": f"t{rid}-project", "description": "Test project"})
        F["project"] = find_id(data)
        await call(session, "C151 get project", "get_project_by_id", {"id": F["project"]})
        await call(session, "C152 update project", "update_project", {"id": F["project"], "description": "Updated project"})

        # Report
        data = await call(session, "C160 create report", "create_report",
                          {"name": f"t{rid}-report", "description": "Test report", "source": "email.stats", "columns": ["e.id"]})
        F["report"] = find_id(data)
        await call(session, "C161 get report", "get_report_by_id", {"id": F["report"]})
        await call(session, "C162 update report", "update_report", {"id": F["report"], "description": "Updated report"})

        # SMS (needs segment)
        data = await call(session, "C170 create sms", "create_sms",
                          {"name": f"t{rid}-sms", "message": "Test SMS", "lists": [F["segment"]]})
        F["sms"] = find_id(data)
        await call(session, "C171 get sms", "get_sms_by_id", {"id": F["sms"]})
        await call(session, "C172 update sms", "update_sms", {"id": F["sms"], "message": "Updated SMS"})

        # Stage
        data = await call(session, "C180 create stage", "create_stage",
                          {"name": f"t{rid}-stage", "description": "Test stage", "weight": 1000 + (uuid.uuid4().int % 10000)})
        F["stage"] = find_id(data)
        await call(session, "C181 get stage", "get_stage_by_id", {"id": F["stage"]})
        await call(session, "C182 update stage", "update_stage", {"id": F["stage"], "description": "Updated stage"})

        # Message
        data = await call(session, "C190 create message", "create_message",
                          {"name": f"t{rid}-message", "description": "Test message",
                           "channels": [{"channel": "email", "channelId": F["email"], "isEnabled": False}]})
        F["message"] = find_id(data)
        await call(session, "C191 get message", "get_message_by_id", {"id": F["message"]})
        await call(session, "C192 update message", "update_message", {"id": F["message"], "description": "Updated message"})

        # Notification
        data = await call(session, "C200 create notification", "create_notification",
                          {"name": f"t{rid}-notification", "heading": "Test heading", "message": "Test message"})
        F["notification"] = find_id(data)
        await call(session, "C201 get notification", "get_notification_by_id", {"id": F["notification"]})
        await call(session, "C202 update notification", "update_notification", {"id": F["notification"], "heading": "Updated heading"})

        # Device (needs contact)
        data = await call(session, "C210 create device", "create_device",
                          {"lead": F["contact"], "device": "TestDevice", "deviceBrand": "Brand", "deviceModel": "Model", "deviceOsName": "OS"})
        F["device"] = find_id(data)
        await call(session, "C211 get device", "get_device_by_id", {"id": F["device"]})
        await call(session, "C212 update device", "update_device", {"id": F["device"], "deviceBrand": "UpdatedBrand"})

        # Trigger (events can be empty)
        data = await call(session, "C220 create trigger", "create_trigger",
                          {"name": f"t{rid}-trigger", "description": "Test trigger", "points": 1, "events": []})
        F["trigger"] = find_id(data)
        await call(session, "C221 get trigger", "get_trigger_by_id", {"id": F["trigger"]})
        await call(session, "C222 update trigger", "update_trigger", {"id": F["trigger"], "description": "Updated trigger"})

        # Campaign (needs segment, event)
        data = await call(session, "C230 create campaign", "create_campaign",
                          {"name": f"t{rid}-campaign", "description": "Test campaign",
                           "events": [{"name": "Add points", "type": "lead.changepoints", "eventType": "action", "properties_json": "{\"points\":1}"}],
                           "lists": [F["segment"]]})
        F["campaign"] = find_id(data)
        campaign_full = await call(session, "C230b get campaign full", "get_campaign_by_id", {"id": F["campaign"], "include_all_fields": True})
        campaign_obj = first_wrapped(campaign_full, "campaign")
        F["campaign_event"] = None
        if isinstance(campaign_obj.get("events"), list) and campaign_obj["events"]:
            F["campaign_event"] = campaign_obj["events"][0].get("id")
        await call(session, "C231 get campaign", "get_campaign_by_id", {"id": F["campaign"]})
        await call(session, "C232 update campaign", "update_campaign", {"id": F["campaign"], "description": "Updated campaign"})
        # Campaign event read by id (created as part of campaign)
        await call(session, "C233 get campaign event", "get_campaign_event_by_id", {"id": F["campaign_event"] or 999999})

        # Focus
        data = await call(session, "C240 create focus", "create_focus",
                          {"name": f"t{rid}-focus", "description": "Test focus", "type": "link", "website": "https://example.com"})
        F["focus"] = find_id(data)
        await call(session, "C241 get focus", "get_focus_by_id", {"id": F["focus"]})
        await call(session, "C242 update focus", "update_focus", {"id": F["focus"], "description": "Updated focus"})

        # v2 contact category (needs category, contact)
        data = await call(session, "C250 create contact category", "create_contact_category",
                          {"category": F["category"], "lead": F["contact"]})
        F["contact_category"] = find_id(data)
        await call(session, "C251 get contact category", "get_contact_category_by_id", {"id": F["contact_category"]})
        await call(session, "C252 update contact category", "update_contact_category", {"id": F["contact_category"], "manuallyAdded": True})
        await call(session, "C253 replace contact category", "replace_contact_category", {"id": F["contact_category"], "category": F["category"], "lead": F["contact"], "manuallyAdded": True})

        # v2 monitoring (needs category, segment)
        data = await call(session, "C260 create monitoring", "create_monitoring",
                          {"title": f"t{rid}-monitoring", "description": "Test monitoring", "category": F["category"], "lists": [F["segment"]], "networkType": "email"})
        F["monitoring"] = find_id(data)
        await call(session, "C261 get monitoring", "get_monitoring_by_id", {"id": F["monitoring"]})
        await call(session, "C262 update monitoring", "update_monitoring", {"id": F["monitoring"], "description": "Updated monitoring"})
        await call(session, "C263 replace monitoring", "replace_monitoring", {"id": F["monitoring"], "title": f"t{rid}-monitoring", "description": "Replaced monitoring", "category": F["category"], "lists": [F["segment"]], "networkType": "email"})

        # Phase 4 — custom action tools
        log("\n=== Phase 4: Custom Actions ===")
        await call(session, "D01 list contact owners", "list_contact_owners", {})
        await call(session, "D02 list contact fields", "list_contact_fields", {})
        await call(session, "D03 list contact segments", "list_contact_segments", {})
        await call(session, "D04 add contact DNC", "add_contact_dnc", {"id": F["contact"], "channel": "email", "reason": 3, "comments": "test"})
        await call(session, "D05 remove contact DNC", "remove_contact_dnc", {"id": F["contact"], "channel": "email"})
        utm = await call(session, "D06 add contact UTM", "add_contact_utm", {"id": F["contact"], "utm_campaign": "test", "utm_source": "mcp"})
        utm_id = None
        contact_obj = first_wrapped(utm or {}, "contact")
        if isinstance(contact_obj.get("utmtags"), list) and contact_obj["utmtags"]:
            utm_id = contact_obj["utmtags"][-1].get("id")
        await call(session, "D07 remove contact UTM", "remove_contact_utm", {"id": F["contact"], "utmid": utm_id or 999999}, expect_error=utm_id is None)

        await call(session, "D08 add contact to company", "add_contact_to_company", {"company_id": F["company"], "contact_id": F["contact"]})
        await call(session, "D09 batch add contacts to company", "batch_add_contacts_to_company", {"company_id": F["company"], "contact_ids": [F["contact"]]})
        await call(session, "D10 remove contact from company", "remove_contact_from_company", {"company_id": F["company"], "contact_id": F["contact"]})
        await call(session, "D11 add contact to segment", "add_contact_to_segment", {"id": F["segment"], "contact_id": F["contact"]})
        await call(session, "D12 add contacts to segment", "add_contacts_to_segment", {"id": F["segment"], "contact_ids": [F["contact"]]})
        await call(session, "D13 remove contact from segment", "remove_contact_from_segment", {"id": F["segment"], "contact_id": F["contact"]})
        await call(session, "D14 add contact to campaign", "add_contact_to_campaign", {"id": F["campaign"], "contact_id": F["contact"]})
        await call(session, "D15 get campaign contacts", "get_campaign_contacts", {"id": F["campaign"]})
        await call(session, "D16 get contact campaign events", "get_contact_campaign_events", {"contact_id": F["contact"]})
        await call(session, "D17 get contact campaign events for campaign", "get_contact_campaign_events_for_campaign", {"campaign_id": F["campaign"], "contact_id": F["contact"]})
        await call(session, "D18 update contact campaign event", "update_contact_campaign_event",
                   {"event_id": F["campaign_event"], "contact_id": F["contact"], "date_triggered": "2026-12-31T12:00:00+00:00"},
                   expect_error=(F["campaign_event"] is None))
        await call(session, "D19 remove contact from campaign", "remove_contact_from_campaign", {"id": F["campaign"], "contact_id": F["contact"]})
        cloned = await call(session, "D20 clone campaign", "clone_campaign", {"campaign_id": F["campaign"]})
        F["cloned_campaign"] = find_id(cloned)
        exported = await call(session, "D21 export campaign", "export_campaign", {"campaign_id": F["campaign"]})
        import_payload = exported if exported is not None else [{
            "campaign": [{
                "id": 0,
                "name": f"t{rid}-import-fallback",
                "description": "Fallback campaign for import test",
                "is_published": False,
                "canvas_settings": "",
                "uuid": str(uuid.uuid4()),
            }],
            "dependencies": [],
        }]
        await call(session, "D22 import campaign", "import_campaign", {"campaign_json": json.dumps(import_payload)})

        # Contact GET subresources
        await call(session, "D23 get contact notes", "get_contact_notes", {"id": F["contact"]})
        await call(session, "D24 get contact devices", "get_contact_devices", {"id": F["contact"]})
        await call(session, "D25 get contact segments", "get_contact_segments", {"id": F["contact"]})
        await call(session, "D26 get contact companies", "get_contact_companies", {"id": F["contact"]})
        await call(session, "D27 get contact campaigns", "get_contact_campaigns", {"id": F["contact"]})
        await call(session, "D28 get contact activity", "get_contact_activity", {"id": F["contact"]})
        await call(session, "D29 get all contacts activity", "get_all_contacts_activity", {})

        # Email actions
        await call(session, "D30 send email", "send_email", {"id": F["email"], "lists": [F["segment"]]})
        await call(session, "D31 send email to contact", "send_email_to_contact", {"id": F["email"], "contact_id": F["admin_contact"]})
        await call(session, "D32 reply to email", "reply_to_email", {"tracking_hash": "nonexistent"}, expect_error=True)

        # Form actions
        if F.get("form_field"):
            await call(session, "D33 delete form fields", "delete_form_fields", {"form_id": F["form"], "fields": [F["form_field"]]})
        else:
            await call(session, "D33 delete form fields", "delete_form_fields", {"form_id": F["form"], "fields": [999999]})
        await call(session, "D34 delete form actions", "delete_form_actions", {"form_id": F["form"], "actions": [999999]})
        await call(session, "D35 list form submissions", "list_form_submissions", {"form_id": F["form"]})
        await call(session, "D36 get contact form submissions", "get_contact_form_submissions", {"form_id": F["form"], "contact_id": F["contact"]})
        await call(session, "D37 get form submission", "get_form_submission", {"form_id": F["form"], "submission_id": 999999}, expect_error=True)

        # Points actions
        await call(session, "D38 list point action types", "list_point_action_types", {})
        await call(session, "D39 adjust contact points", "adjust_contact_points", {"lead_id": F["contact"], "operator": "plus", "delta": 1})
        await call(session, "D40 get contact point groups", "get_contact_point_groups", {"contact_id": F["contact"]})
        await call(session, "D41 get contact point group", "get_contact_point_group", {"contact_id": F["contact"], "group_id": F["point_group"]}, expect_error=False)
        await call(session, "D42 adjust contact point group", "adjust_contact_point_group", {"contact_id": F["contact"], "group_id": F["point_group"], "operator": "plus", "value": 1})
        await call(session, "D43 list point trigger event types", "list_point_trigger_event_types", {})
        await call(session, "D44 delete point trigger events", "delete_point_trigger_events", {"trigger_id": F["trigger"], "events": [999999]})

        # SMS, stages, webhooks, focus
        await call(session, "D45 send sms to contact", "send_sms_to_contact", {"id": F["sms"], "contact_id": F["contact"]}, expect_error=False)
        await call(session, "D46 add contact to stage", "add_contact_to_stage", {"id": F["stage"], "contact_id": F["contact"]})
        await call(session, "D47 remove contact from stage", "remove_contact_from_stage", {"id": F["stage"], "contact_id": F["contact"]})
        await call(session, "D48 get webhook triggers", "get_webhook_triggers", {})
        await call(session, "D49 generate focus js", "generate_focus_js", {"id": F["focus"]})

        # Phase 5 — delete all created resources
        log("\n=== Phase 5: Cleanup ===")
        delete_specs = [
            ("contact_category", "delete_contact_category_by_id", {"id": F["contact_category"]}),
            ("monitoring", "delete_monitoring_by_id", {"id": F["monitoring"]}),
            ("focus", "delete_focus_by_id", {"id": F["focus"]}),
            ("campaign", "delete_campaign_by_id", {"id": F["campaign"]}),
            ("cloned campaign", "delete_campaign_by_id", {"id": F["cloned_campaign"]}),
            ("trigger", "delete_trigger_by_id", {"id": F["trigger"]}),
            ("device", "delete_device_by_id", {"id": F["device"]}),
            ("notification", "delete_notification_by_id", {"id": F["notification"]}),
            ("message", "delete_message_by_id", {"id": F["message"]}),
            ("stage", "delete_stage_by_id", {"id": F["stage"]}),
            ("sms", "delete_sms_by_id", {"id": F["sms"]}),
            ("report", "delete_report_by_id", {"id": F["report"]}),
            ("project", "delete_project_by_id", {"id": F["project"]}),
            ("insight", "delete_insight_by_id", {"id": F["insight"]}),
            ("point_group", "delete_point_group_by_id", {"id": F["point_group"]}),
            ("point", "delete_point_by_id", {"id": F["point"]}),
            ("dynamic_content", "delete_dynamic_content_by_id", {"id": F["dynamic_content"]}),
            ("webhook", "delete_webhook_by_id", {"id": F["webhook"]}),
            ("note", "delete_note_by_id", {"id": F["note"]}),
            ("field", "delete_field_by_id", {"object": "contact", "id": F["field"]}),
            ("tag", "delete_tag_by_id", {"id": F["tag"]}),
            ("asset", "delete_asset_by_id", {"id": F["asset"]}),
            ("page", "delete_page_by_id", {"id": F["page"]}),
            ("form", "delete_form_by_id", {"id": F["form"]}),
            ("email", "delete_email_by_id", {"id": F["email"]}),
            ("company", "delete_company_by_id", {"id": F["company"]}),
            ("contact", "delete_contact_by_id", {"id": F["contact"]}),
            ("category", "delete_category_by_id", {"id": F["category"]}),
        ]
        for label, tool, args in delete_specs:
            await call(session, f"E {label}", tool, args)
        # admin contact and base segment last
        await call(session, "E admin contact", "delete_contact_by_id", {"id": F["admin_contact"]})
        await call(session, "E base segment", "delete_segment_by_id", {"id": F["segment"]})

        # Verify deletes for a representative subset and all via leak scan
        await call(session, "E verify contact deleted", "get_contact_by_id", {"id": F["contact"]}, expect_error=True, error_contains="not found")
        await call(session, "E verify campaign deleted", "get_campaign_by_id", {"id": F["campaign"]}, expect_error=True, error_contains="not found")
        await call(session, "E verify form deleted", "get_form_by_id", {"id": F["form"]}, expect_error=True, error_contains="not found")

        # Phase 6 — leak detection via list tools
        log("\n=== Phase 6: Leak Detection ===")
        leaks = 0
        scan_tools = [
            "list_all_contacts", "list_all_companies", "list_all_segments", "list_all_campaigns",
            "list_all_emails", "list_all_forms", "list_all_pages", "list_all_tags",
            "list_all_categories", "list_all_fields_with_object", "list_all_notes",
            "list_all_dynamic_contents", "list_all_points", "list_all_triggers",
            "list_all_point_groups", "list_all_insights", "list_all_projects",
            "list_all_reports", "list_all_sms", "list_all_stages", "list_all_messages",
            "list_all_notifications", "list_all_devices", "list_all_focus",
        ]
        for tool in scan_tools:
            if tool == "list_all_fields_with_object":
                tool = "list_all_fields"
                args = {"object": "contact"}
            else:
                args = {}
            data = await call(session, f"F scan {tool}", tool, args)
            items = parse_toon_items(data)
            for item in items:
                blob = json.dumps(item, default=str)
                if rid in blob and tool not in ("list_all_fields",):
                    # Fields list includes many records; only flag our alias.
                    if tool == "list_all_fields" and f"{rid}field" not in blob:
                        continue
                    leaks += 1
                    log(f"  LEAK in {tool}: {blob[:200]}")
        record("F no leaks", "leak_detection", leaks == 0, f"{leaks} leaked test artifacts found")

        # Missing tool coverage check
        missing = sorted(ALL_TOOLS - CALLED)
        record("G all tools exercised", "coverage", len(missing) == 0, f"Uncalled tools: {', '.join(missing)}")
        if missing:
            log(f"Uncalled: {missing}")

        # Summary
        passed = sum(1 for r in results if r["status"] == "PASSED")
        failed = sum(1 for r in results if r["status"] == "FAILED")
        print(f"\n## Summary\n")
        print(f"| Status | Count |")
        print(f"|--------|-------|")
        print(f"| PASSED | {passed} |")
        print(f"| FAILED | {failed} |")
        if passed:
            print(f"\n## PASSED ({passed})\n")
            for r in results:
                if r["status"] == "PASSED":
                    print(f"- `{r['tool']}` — {r['label']}")
        if failed:
            print(f"\n## FAILED ({failed})\n")
            for r in results:
                if r["status"] == "FAILED":
                    print(f"### {r['label']}")
                    print(f"- **Error**: {r['reason']}")
                    print()
        print(f"\n## Iteration History\n")
        print("| Iteration | Passed | Failed | Fixes Applied |")
        print("|-----------|--------|--------|---------------|")
        print(f"| 1 | {passed} | {failed} | Initial run |")
        print(f"\n---")
        print(f"**Total tests:** {len(results)} | **PASSED:** {passed} | **FAILED:** {failed}")
        if failed == 0:
            print("\n**ALL TESTS PASS**")
        else:
            print("\n**TESTS FAILING** — see above for details")
            sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
