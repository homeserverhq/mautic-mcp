import datetime as dt
import os
import re
from typing import Any, Optional
from urllib.parse import urlparse

import httpx


class MauticAPIError(Exception):
    """Error returned by the Mautic API."""

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(f"Mautic API error {status_code}: {message}")


def _contact_values(contact: dict[str, Any]) -> dict[str, Any]:
    fields = contact.get("fields")
    if isinstance(fields, dict):
        all_fields = fields.get("all")
        if isinstance(all_fields, dict):
            return all_fields
    return {}


def _contact_brief(contact: Any) -> Any:
    if not isinstance(contact, dict):
        return contact
    values = _contact_values(contact)
    def pick(name: str) -> Any:
        value = values.get(name)
        if value is not None:
            return value
        return contact.get(name)
    return {
        "id": contact.get("id"),
        "firstname": pick("firstname"),
        "lastname": pick("lastname"),
        "email": pick("email"),
    }


def _slim_ref(value: Any, keys: tuple[str, ...]) -> Any:
    if not isinstance(value, dict):
        return value
    return {k: value.get(k) for k in keys if k in value}


def _scalar_dict(value: Any, limit: int = 12) -> Any:
    if not isinstance(value, dict):
        return value
    out: dict[str, Any] = {}
    for k, v in value.items():
        if isinstance(v, (dict, list)):
            continue
        out[k] = v
        if len(out) >= limit:
            break
    return out


def _slim_record(record: Any, common_set: set[str], common_key: Optional[str]) -> Any:
    if not isinstance(record, dict):
        return record
    base = {k: v for k, v in record.items() if k in common_set}
    if common_key == "contact":
        values = _contact_values(record)
        def pick(name: str) -> Any:
            value = values.get(name)
            if value is not None:
                return value
            return record.get(name)
        return {
            "id": record.get("id"),
            "firstname": pick("firstname"),
            "lastname": pick("lastname"),
            "email": pick("email"),
            "company": pick("company"),
            "owner": _slim_ref(record.get("owner"), ("id", "username", "firstName", "lastName")),
            "dateModified": record.get("dateModified"),
        }
    if common_key == "company":
        values = _contact_values(record)
        def pick(name: str) -> Any:
            value = values.get(name)
            if value is not None:
                return value
            return record.get(name)
        return {
            "id": record.get("id"),
            "companyname": pick("companyname"),
            "companyemail": pick("companyemail"),
            "companyphone": pick("companyphone"),
            "companywebsite": pick("companywebsite"),
            "companycity": pick("companycity"),
            "dateModified": record.get("dateModified"),
        }
    if common_key == "note":
        out = dict(base)
        if "lead" in out:
            out["lead"] = _contact_brief(out["lead"])
        return out
    if common_key == "device":
        out = dict(base)
        if "lead" in out:
            out["lead"] = _contact_brief(out["lead"])
        return out
    if common_key == "submission":
        out = dict(base)
        if "lead" in out:
            out["lead"] = _contact_brief(out["lead"])
        if "form" in out:
            out["form"] = _slim_ref(out["form"], ("id", "name"))
        if "page" in out:
            out["page"] = _slim_ref(out["page"], ("id", "title"))
        return out
    if common_key == "campaign_event_log":
        out = dict(base)
        if "event" in out:
            out["event"] = _slim_ref(out["event"], ("id", "name", "type"))
        if "campaign" in out:
            out["campaign"] = _slim_ref(out["campaign"], ("id", "name"))
        if "lead" in out:
            out["lead"] = _contact_brief(out["lead"])
        if isinstance(out.get("log"), dict):
            out["log"] = _slim_ref(out["log"], ("id", "dateTriggered", "isScheduled", "triggerDate", "channel", "channelId"))
        return out
    if common_key == "message":
        out = dict(base)
        if isinstance(out.get("channels"), list):
            out["channels"] = [
                _slim_ref(c, ("channel", "channelId", "isEnabled"))
                for c in out["channels"]
            ]
        if "category" in out:
            out["category"] = _slim_ref(out["category"], ("id", "title"))
        return out
    if common_key == "activity":
        out = dict(base)
        if "event" in out:
            out["event"] = _slim_ref(out["event"], ("id", "name", "type"))
        if "campaign" in out:
            out["campaign"] = _slim_ref(out["campaign"], ("id", "name"))
        if "contact" in out:
            out["contact"] = _contact_brief(out["contact"])
        if "details" in out:
            out["details"] = _scalar_dict(out["details"])
        return out
    if common_key == "user":
        out = dict(base)
        if "role" in out:
            out["role"] = _slim_ref(out["role"], ("id", "name"))
        return out
    if common_key == "point_group_score":
        out = dict(base)
        if "pointGroup" in out:
            out["pointGroup"] = _slim_ref(out["pointGroup"], ("id", "name", "description"))
        return out
    if common_key in ("contact_category", "monitoring"):
        out = dict(base)
        if "category" in out:
            out["category"] = _slim_ref(out["category"], ("id", "title"))
        return out
    if common_key == "campaign_event":
        out = dict(base)
        if "campaign" in out:
            out["campaign"] = _slim_ref(out["campaign"], ("id", "name"))
        return out
    return base


def _slim_collection(value: Any, common_set: set[str], common_key: Optional[str]) -> Any:
    if isinstance(value, list):
        return [_slim_record(item, common_set, common_key) for item in value]
    if isinstance(value, dict):
        if not value:
            return value
        if "id" in value or common_set.intersection(value.keys()):
            return _slim_record(value, common_set, common_key)
        return {
            key: _slim_record(item, common_set, common_key) if isinstance(item, dict) else item
            for key, item in value.items()
        }
    return value


ISO_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
DATEISH_WIRE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}$")


def validate_iso_datetime(value: Any) -> Any:
    """Validate a caller-supplied ISO 8601 datetime (explicit offset required)."""
    if value is None or value == "":
        return value
    if not isinstance(value, str) or not ISO_DATETIME_RE.match(value):
        raise ValueError(
            f"Invalid datetime: {value}. Timezone offset is required. "
            "Must use format: 2026-06-22T15:00:00-04:00"
        )
    return value


def _normalize_datetime(value: str) -> str:
    if ISO_DATETIME_RE.match(value):
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        parsed = parsed.astimezone(dt.timezone.utc)
        return parsed.strftime("%Y-%m-%d %H:%M:%S")
    if DATEISH_WIRE_RE.match(value):
        raise ValueError(
            f"Invalid datetime: {value}. Timezone offset is required. "
            "Must use format: 2026-06-22T15:00:00-04:00"
        )
    return value


def _denormalize_datetime(value: str) -> str:
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", value):
        parsed = dt.datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.strftime("%Y-%m-%dT%H:%M:%S+00:00")
    if ISO_DATETIME_RE.match(value):
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    return value


def _denormalize_response(data: Any) -> Any:
    if isinstance(data, dict):
        return {k: _denormalize_response(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_denormalize_response(item) for item in data]
    if isinstance(data, str):
        return _denormalize_datetime(data)
    return data


class MauticClient:
    """Authenticated client for the Mautic REST API."""

    def __init__(self, base_url: Optional[str] = None):
        self.base_url = (base_url or os.getenv("MAUTIC_BASE_URL", "")).rstrip("/")
        if not self.base_url:
            raise ValueError(
                "Mautic URL required. Set MAUTIC_BASE_URL env var or pass base_url."
            )
        self.public_url = os.getenv("MAUTIC_PUBLIC_URL", "").rstrip("/") or self.base_url
        parsed_public = urlparse(self.public_url)
        if parsed_public.scheme not in ("http", "https") or not parsed_public.netloc:
            raise ValueError(
                f"Invalid MAUTIC_PUBLIC_URL: {self.public_url!r}. "
                "Expected an http:// or https:// origin."
            )
        self.public_host = parsed_public.netloc or parsed_public.hostname or ""
        parsed_base = urlparse(self.base_url)
        if parsed_base.scheme not in ("http", "https") or not parsed_base.netloc:
            raise ValueError(
                f"Invalid MAUTIC_BASE_URL: {self.base_url!r}. "
                "Expected an http:// or https:// origin."
            )
        self.base_host = parsed_base.netloc or parsed_base.hostname or ""

    def _get_headers(self, api_key: Optional[str] = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        # Mautic's trusted-host check rejects the Docker service name.
        if self.public_host:
            headers["Host"] = self.public_host
        return headers

    def _normalize_payload(self, payload: Any) -> Any:
        if isinstance(payload, dict):
            return {
                k: _normalize_payload_value(v)
                for k, v in payload.items()
                if v is not None
            }
        if isinstance(payload, list):
            return [self._normalize_payload(item) for item in payload]
        return payload

    def _rewrite_urls(self, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: self._rewrite_urls(v) for k, v in data.items()}
        if isinstance(data, list):
            return [self._rewrite_urls(item) for item in data]
        if isinstance(data, str):
            if self.public_url and self.base_url and self.base_url in data:
                return data.replace(self.base_url, self.public_url)
            if self.public_url and self.public_host and self.base_host and self.base_host in data:
                return data.replace(self.base_host, self.public_host)
        return data

    @staticmethod
    def _clean_params(params: Optional[dict[str, Any]]) -> dict[str, Any]:
        if not params:
            return {}
        return {k: v for k, v in params.items() if v is not None and v != ""}

    @staticmethod
    def _apply_filter(
        data: Any,
        common_set: Optional[set[str]],
        list_mode: bool,
        wrapper_key: Optional[str],
        common_key: Optional[str] = None,
    ) -> Any:
        if not common_set:
            return data
        if list_mode:
            if isinstance(data, list):
                return _slim_collection(data, common_set, common_key)
            if isinstance(data, dict):
                if "total" in data or (wrapper_key and wrapper_key in data):
                    out = dict(data)
                    key = wrapper_key
                    if not key or key not in out:
                        candidates = [
                            k
                            for k, v in out.items()
                            if k != "total" and isinstance(v, (list, dict))
                        ]
                        key = candidates[0] if candidates else None
                    if key and key in out:
                        out[key] = _slim_collection(out[key], common_set, common_key)
                    return out
                if "id" in data:
                    return _slim_record(data, common_set, common_key)
                # Bare dict-keyed collections (e.g. /api/contacts/list/fields).
                return _slim_collection(data, common_set, common_key)
            return data
        if isinstance(data, dict) and wrapper_key and wrapper_key in data:
            out = dict(data)
            out[wrapper_key] = _slim_record(data[wrapper_key], common_set, common_key)
            return out
        if isinstance(data, (dict, list)):
            return _slim_collection(data, common_set, common_key)
        return data

    async def request(
        self,
        method: str,
        path: str,
        api_key: Optional[str] = None,
        **kwargs: Any,
    ) -> Any:
        url = f"{self.base_url}{path}"
        headers = self._get_headers(api_key)
        if method == "PATCH" and "/api/v2/" in path:
            headers["Content-Type"] = "application/merge-patch+json"
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            response = await client.request(method, url, headers=headers, **kwargs)
            if response.status_code == 204:
                return {}
            if response.is_error:
                message = response.text or response.reason_phrase or "Unknown Mautic API error"
                try:
                    body = response.json()
                    if isinstance(body, dict):
                        if isinstance(body.get("errors"), list) and body["errors"]:
                            first = body["errors"][0]
                            if isinstance(first, dict):
                                message = first.get("message") or message
                            else:
                                message = str(first)
                        elif isinstance(body.get("error"), str):
                            message = body["error"]
                        elif isinstance(body.get("error"), dict):
                            message = body["error"].get("message") or message
                except Exception:
                    pass
                raise MauticAPIError(response.status_code, message)
            if "json" in response.headers.get("content-type", ""):
                return response.json()
            if not response.text:
                return {}
            return {"text": response.text}

    async def get(self, path: str, api_key: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("GET", path, api_key, **kwargs)

    async def post(self, path: str, api_key: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("POST", path, api_key, **kwargs)

    async def put(self, path: str, api_key: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("PUT", path, api_key, **kwargs)

    async def patch(self, path: str, api_key: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("PATCH", path, api_key, **kwargs)

    async def delete(self, path: str, api_key: Optional[str] = None, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, api_key, **kwargs)

    async def call_tool(
        self,
        method: str,
        path: str,
        api_key: Optional[str] = None,
        *,
        payload: Optional[Any] = None,
        params: Optional[dict[str, Any]] = None,
        common_key: Optional[str] = None,
        wrapper_key: Optional[str] = None,
        list_mode: bool = False,
        include_all_fields: bool = False,
        filter_response: bool = True,
        common_fields: Optional[dict[str, set[str]]] = None,
    ) -> Any:
        kwargs: dict[str, Any] = {}
        if payload is not None:
            kwargs["json"] = self._normalize_payload(payload)
        clean_params = self._clean_params(params)
        if "limit" in clean_params:
            limit_value = clean_params["limit"]
            if isinstance(limit_value, bool) or not isinstance(limit_value, int) or limit_value <= 0:
                raise ValueError("limit must be a positive integer")
        if "start" in clean_params:
            start_value = clean_params["start"]
            if isinstance(start_value, bool) or not isinstance(start_value, int) or start_value < 0:
                raise ValueError("start must be a non-negative integer")
        if clean_params:
            kwargs["params"] = clean_params
        data = await self.request(method, path, api_key, **kwargs)
        if filter_response and common_key and common_fields and not include_all_fields:
            data = self._apply_filter(
                data, common_fields.get(common_key), list_mode, wrapper_key, common_key
            )
        return self._rewrite_urls(_denormalize_response(data))


def _normalize_payload_value(value: Any) -> Any:
    if isinstance(value, str):
        return _normalize_datetime(value)
    if isinstance(value, dict):
        return {
            k: _normalize_payload_value(v)
            for k, v in value.items()
            if v is not None
        }
    if isinstance(value, list):
        return [_normalize_payload_value(item) for item in value]
    return value
