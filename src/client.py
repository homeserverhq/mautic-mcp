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


def _filter_fields(data: Any, common_set: set[str]) -> Any:
    """Filter a record or list of records to the common field set."""
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if k in common_set}
    if isinstance(data, list):
        return [_filter_fields(item, common_set) for item in data]
    return data


def _filter_collection(value: Any, common_set: set[str]) -> Any:
    """Filter a Mautic collection, including ID-keyed dict collections."""
    if isinstance(value, list):
        return [_filter_fields(item, common_set) for item in value]
    if isinstance(value, dict):
        if not value:
            return value
        # A single record has 'id' or one of the common keys at top level.
        if "id" in value or common_set.intersection(value.keys()):
            return _filter_fields(value, common_set)
        # Otherwise Mautic is returning a dict keyed by record ID.
        return {
            key: _filter_fields(item, common_set) if isinstance(item, dict) else item
            for key, item in value.items()
        }
    return value


def _normalize_datetime(value: str) -> str:
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$", value):
        parsed = dt.datetime.fromisoformat(value)
        parsed = parsed.astimezone(dt.timezone.utc)
        return parsed.strftime("%Y-%m-%d %H:%M:%S")
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", value):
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
        self.public_host = parsed_public.netloc or parsed_public.hostname or ""
        parsed_base = urlparse(self.base_url)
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
    ) -> Any:
        if not common_set:
            return data
        if list_mode:
            if isinstance(data, list):
                return _filter_collection(data, common_set)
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
                        out[key] = _filter_collection(out[key], common_set)
                    return out
                return _filter_fields(data, common_set)
            return data
        if isinstance(data, dict) and wrapper_key and wrapper_key in data:
            out = dict(data)
            out[wrapper_key] = _filter_fields(data[wrapper_key], common_set)
            return out
        if isinstance(data, (dict, list)):
            return _filter_collection(data, common_set)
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
        if clean_params:
            kwargs["params"] = clean_params
        data = await self.request(method, path, api_key, **kwargs)
        if filter_response and common_key and common_fields and not include_all_fields:
            data = self._apply_filter(
                data, common_fields.get(common_key), list_mode, wrapper_key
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
