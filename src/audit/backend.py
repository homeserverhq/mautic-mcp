"""Backend truth/snapshot/tenant helper for the Mautic semantic audit.

Direct REST calls are used ONLY for independent truth checks, pre/post
snapshots, disposable tenant setup/teardown, residue scans, and fixture
cleanup where the MCP surface cannot perform them. Never for replacing an
MCP call whose behavior is under test.
"""

from __future__ import annotations

import os
import secrets
from typing import Any
from urllib.parse import urlparse

import httpx

from .mcp_client import AuditError


SNAPSHOT_RESOURCES: dict[str, str] = {
    "contacts": "/api/contacts",
    "companies": "/api/companies",
    "segments": "/api/segments",
    "campaigns": "/api/campaigns",
    "emails": "/api/emails",
    "forms": "/api/forms",
    "pages": "/api/pages",
    "assets": "/api/assets",
    "tags": "/api/tags",
    "categories": "/api/categories",
    "fields": "/api/fields/contact",
    "notes": "/api/notes",
    "webhooks": "/api/hooks",
    "dynamic_contents": "/api/dynamiccontents",
    "points": "/api/points",
    "triggers": "/api/points/triggers",
    "point_groups": "/api/points/groups",
    "insights": "/api/points/insights",
    "projects": "/api/v2/projects",
    "reports": "/api/reports",
    "sms": "/api/smses",
    "stages": "/api/stages",
    "messages": "/api/messages",
    "notifications": "/api/notifications",
    "devices": "/api/devices",
    "focus": "/api/focus",
    "contact_categories": "/api/v2/contactcategories",
    "monitorings": "/api/v2/monitorings",
    "downloads": "/api/v2/downloads",
    "ip_addresses": "/api/v2/ip_addresses",
    "campaign_events": "/api/campaigns/events",
    "users": "/api/users",
    "roles": "/api/roles",
}

SENSITIVE_KEYS = (
    "password", "secret", "token", "authorization", "api_key", "apikey",
    "accesstoken", "refreshtoken",
)


def _extract_items(data: Any) -> list[dict[str, Any]]:
    """Return the primary list of entity dicts from a Mautic API response."""
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if not isinstance(data, dict):
        return []
    # API Platform collection
    for key in ("member", "items", "results"):
        value = data.get(key)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
    # Preferred Mautic wrapper keys, then any list of dicts
    preferred = (
        "contacts", "companies", "lists", "campaigns", "emails", "forms",
        "pages", "assets", "tags", "categories", "fields", "notes", "hooks",
        "dynamicContents", "points", "triggers", "pointGroups", "insights",
        "projects", "reports", "smses", "stages", "messages", "notifications",
        "devices", "focus", "contactcategories", "monitorings", "downloads",
        "ip_addresses", "events", "users", "roles",
    )
    for key in preferred:
        value = data.get(key)
        if isinstance(value, list):
            return [x for x in value if isinstance(x, dict)]
        if isinstance(value, dict):
            vals = [x for x in value.values() if isinstance(x, dict)]
            if vals:
                return vals
    best: list[dict[str, Any]] = []
    for value in data.values():
        if isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
            if len(value) >= len(best):
                best = value
    return best


class MauticAdapter:
    def __init__(self, api_key: str, base_url: str | None = None):
        self.api_key = api_key or ""
        self.base_url = (base_url or os.getenv("MAUTIC_BASE_URL") or "").rstrip("/")
        if not self.base_url:
            raise AuditError(
                "MAUTIC_BASE_URL is required for snapshot/residue checks"
            )
        public = (
            os.getenv("MAUTIC_PUBLIC_URL")
            or self.base_url
        ).rstrip("/")
        parsed_public = urlparse(public)
        self.public_host = parsed_public.netloc or parsed_public.hostname or ""
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, application/ld+json",
        }
        if self.public_host:
            headers["Host"] = self.public_host
        self.client = httpx.Client(timeout=120.0, headers=headers)
        self.profile: dict[str, Any] = {}
        self.own_user_id = ""
        self.snapshot_before: dict[str, dict[str, Any]] = {}
        self.tenant: dict[str, Any] | None = None
        self.tenant_api_key = ""
        self.tenant_error = ""
        self.allowed_mutation_ids: set[str] = set()

    # -- low level ---------------------------------------------------------

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self.client.request(method, f"{self.base_url}{path}", **kwargs)
        if response.status_code == 204:
            return {}
        if response.status_code >= 400:
            raise AuditError(
                f"backend {method} {path} failed: "
                f"{response.status_code} {response.text[:400]}"
            )
        if not response.content:
            return {}
        return response.json()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, params=params)

    def _post(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        return self._request("POST", path, json=payload or {})

    def _delete(self, path: str) -> Any:
        return self._request("DELETE", path)

    # -- resource discovery / snapshots -----------------------------------

    def _resource_objects(self, resource: str) -> list[dict[str, Any]]:
        path = SNAPSHOT_RESOURCES.get(resource)
        if not path:
            return []
        params: dict[str, Any] = {}
        if path.startswith("/api/v2/"):
            params["itemsPerPage"] = 1000
        else:
            params["limit"] = 1000
        try:
            data = self._get(path, params)
        except Exception:
            try:
                data = self._get(path)
            except Exception:
                return []
        return _extract_items(data)

    def _resource_ids(self, resource: str) -> set[str]:
        ids: set[str] = set()
        for obj in self._resource_objects(resource):
            for key in ("id", "userId"):
                if obj.get(key) is not None:
                    ids.add(str(obj[key]))
                    break
        return ids

    def snapshot(self) -> dict[str, dict[str, Any]]:
        snap: dict[str, dict[str, Any]] = {}
        for resource in SNAPSHOT_RESOURCES:
            try:
                objects = self._resource_objects(resource)
                ids = {
                    str(obj.get("id"))
                    for obj in objects
                    if obj.get("id") is not None
                }
                snap[resource] = {
                    "ids": ids,
                    "count": len(objects),
                    "objects": objects,
                    "error": None,
                }
            except Exception as exc:
                snap[resource] = {
                    "ids": set(),
                    "count": 0,
                    "objects": [],
                    "error": f"{type(exc).__name__}: {exc}",
                }
        return snap

    # -- preflight / tenant ------------------------------------------------

    def preflight(self, run_id: str, full: bool = True) -> list[str]:
        warnings: list[str] = []
        try:
            self.profile = self._get("/api/users/self") or {}
            self.own_user_id = str(self.profile.get("id") or "")
            if self.own_user_id:
                self.allowed_mutation_ids.add(self.own_user_id)
        except Exception as exc:
            warnings.append(f"profile lookup failed: {exc}")
        if full:
            raw = self.snapshot()
            self.snapshot_before = {
                name: {
                    "ids": obj["ids"],
                    "count": obj["count"],
                    "error": obj["error"],
                }
                for name, obj in raw.items()
            }
            for name, obj in raw.items():
                if obj.get("error"):
                    warnings.append(f"pre-run snapshot {name} unavailable: {obj['error']}")
        self.tenant_error = ""
        tenant_enabled = os.getenv("AUDIT_TENANT", "true").lower() not in ("false", "0", "no")
        if tenant_enabled:
            try:
                self._setup_tenant(run_id)
            except Exception as exc:
                self.tenant = None
                self.tenant_error = f"disposable second user setup failed: {exc}"
                warnings.append(self.tenant_error)
        return warnings

    def _oauth_client(self) -> tuple[str, str]:
        client_id = (
            os.getenv("AUDIT_OAUTH_CLIENT_ID")
            or os.getenv("MAUTIC_OAUTH_CLIENT_ID")
            or ""
        ).strip()
        client_secret = (
            os.getenv("AUDIT_OAUTH_CLIENT_SECRET")
            or os.getenv("MAUTIC_OAUTH_CLIENT_SECRET")
            or ""
        ).strip()
        if not client_id or not client_secret:
            raise AuditError(
                "AUDIT_OAUTH_CLIENT_ID/AUDIT_OAUTH_CLIENT_SECRET not set; "
                "cannot mint disposable second-user token"
            )
        return client_id, client_secret

    def _mint_password_token(self, username: str, password: str) -> str:
        client_id, client_secret = self._oauth_client()
        response = httpx.post(
            f"{self.base_url}/oauth/v2/token",
            headers={"Host": self.public_host, "Content-Type": "application/x-www-form-urlencoded"},
            data={
                "grant_type": "password",
                "client_id": client_id,
                "client_secret": client_secret,
                "username": username,
                "password": password,
            },
            timeout=60.0,
        )
        if response.status_code >= 400:
            raise AuditError(
                f"tenant token mint failed: {response.status_code} {response.text[:300]}"
            )
        token = str((response.json() or {}).get("access_token") or "")
        if not token:
            raise AuditError("tenant token mint returned no access token")
        return token

    def _create_limited_role(self, run_id: str) -> dict[str, Any]:
        role_name = f"mcpaudit-limited-{run_id}"
        response = self._post(
            "/api/roles/new",
            {
                "name": role_name,
                "description": "Disposable limited-permission role for MCP audit",
                "isAdmin": False,
                "isPublished": True,
                "rawPermissions": {
                    "user:profile": ["editname"],
                    "lead:leads": ["viewown"],
                },
            },
        )
        role = response.get("role") if isinstance(response, dict) else {}
        role_id = str((role or {}).get("id") or "")
        if not role_id:
            raise AuditError("disposable limited role creation returned no id")
        return {"id": role_id, "name": role_name, "created": True}

    def _setup_tenant(self, run_id: str) -> None:
        second_user = os.getenv("AUDIT_SECOND_USER", "").strip()
        second_password = os.getenv("AUDIT_SECOND_PASSWORD", "").strip()
        created = False
        user_id = ""
        role_id = ""
        role_name = ""
        role_created = False
        limited = False
        if second_user and second_password:
            username = second_user
            password = second_password
        else:
            username = f"mcpaudit-{run_id}"
            password = secrets.token_urlsafe(18) + "!9"
            email = f"{username}@example.test"
            role = self._create_limited_role(run_id)
            role_id = str(role["id"])
            role_name = str(role["name"])
            role_created = True
            try:
                user = self._post(
                    "/api/users/new",
                    {
                        "username": username,
                        "firstName": "MCPAudit",
                        "lastName": run_id,
                        "email": email,
                        "plainPassword": {
                            "password": password,
                            "confirm": password,
                        },
                        "role": int(role_id),
                        "isPublished": True,
                    },
                )
                user_id = str((user.get("user") or {}).get("id") or "")
                if not user_id:
                    raise AuditError("disposable user creation returned no id")
                created = True
                limited = True
            except Exception:
                self._delete(f"/api/roles/{role_id}/delete")
                raise
        try:
            token = self._mint_password_token(username, password)
        except Exception:
            if created and user_id:
                try:
                    self._delete(f"/api/users/{user_id}/delete")
                except Exception:
                    pass
            if role_created and role_id:
                try:
                    self._delete(f"/api/roles/{role_id}/delete")
                except Exception:
                    pass
            raise
        self.tenant = {
            "user_id": user_id,
            "username": username,
            "created": created,
            "role_id": role_id,
            "role_name": role_name,
            "role_created": role_created,
            "limited": limited,
        }
        self.tenant_api_key = token

    def tenant_token(self) -> str:
        return self.tenant_api_key

    def teardown_tenant(self) -> list[str]:
        errors: list[str] = []
        tenant = self.tenant
        if not tenant:
            return errors
        user_id = str(tenant.get("user_id") or "")
        role_id = str(tenant.get("role_id") or "")
        if tenant.get("created") and user_id:
            try:
                self._delete(f"/api/users/{user_id}/delete")
            except Exception as exc:
                errors.append(f"tenant user teardown failed: {exc}")
            try:
                remaining = self._resource_ids("users")
                if user_id in remaining:
                    errors.append("tenant user still present after teardown")
            except Exception as exc:
                errors.append(f"tenant teardown verification failed: {exc}")
        if tenant.get("role_created") and role_id:
            try:
                self._delete(f"/api/roles/{role_id}/delete")
            except Exception as exc:
                errors.append(f"tenant role teardown failed: {exc}")
            try:
                remaining_roles = self._resource_ids("roles")
                if role_id in remaining_roles:
                    errors.append("tenant role still present after teardown")
            except Exception as exc:
                errors.append(f"tenant role teardown verification failed: {exc}")
        self.tenant = None
        self.tenant_api_key = ""
        return errors

    # -- residue -----------------------------------------------------------

    def residue(self, run_id: str) -> dict[str, Any]:
        prefix = f"MCPAudit-{run_id}-"
        after = self.snapshot()
        before = self.snapshot_before or {}
        counts: dict[str, int] = {}
        examples: dict[str, list[str]] = {}
        errors: dict[str, str] = {}
        side_effects: dict[str, str] = {}
        for resource, obj in after.items():
            if obj.get("error"):
                errors[resource] = obj["error"]
                continue
            matches: list[str] = []
            for item in obj.get("objects", []):
                for key, value in item.items():
                    if any(word in key.lower() for word in SENSITIVE_KEYS):
                        continue
                    if isinstance(value, str) and prefix in value:
                        matches.append(str(item.get("id") or ""))
                        break
            counts[resource] = len(matches)
            if matches:
                examples[resource] = sorted(set(m for m in matches if m))[:5]
            prev = before.get(resource)
            if not prev or prev.get("error"):
                continue
            if obj.get("count") != prev.get("count"):
                side_effects[resource] = (
                    f"count changed before={prev.get('count', 0)} after={obj.get('count', 0)}"
                )
        count_diffs: dict[str, dict[str, int]] = {}
        missing_pre_existing: dict[str, list[str]] = {}
        for resource, obj in after.items():
            prev = before.get(resource)
            if not prev or obj.get("error") or prev.get("error"):
                continue
            if obj.get("count") != prev.get("count"):
                count_diffs[resource] = {
                    "before": prev.get("count", 0),
                    "after": obj.get("count", 0),
                }
            missing = sorted(prev.get("ids", set()) - obj.get("ids", set()))
            if missing:
                missing_pre_existing[resource] = missing[:10]
        return {
            "prefix": prefix,
            "counts": counts,
            "examples": examples,
            "errors": errors,
            "count_diffs": count_diffs,
            "missing_pre_existing": missing_pre_existing,
            "side_effects": side_effects,
        }

    def close(self) -> None:
        self.client.close()
