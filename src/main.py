import json
import os
import sys
from contextvars import ContextVar
from typing import Any, Annotated, Optional

from fastmcp import FastMCP, Context
from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, Field
from toon_mcp import json_to_toon

from .client import MauticClient, validate_iso_datetime

_current_user_token: ContextVar[Optional[str]] = ContextVar(
    "current_user_token", default=None
)


class AuthMiddleware:
    """ASGI middleware to extract Authorization header and set context variable."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            auth_header = headers.get(b"authorization", b"").decode()
            if auth_header.startswith("Bearer "):
                _current_user_token.set(auth_header[7:])
        await self.app(scope, receive, send)


mcp = FastMCP("mautic-mcp-server")
_client: Optional[MauticClient] = None
ALLOW_ALL_AGGREGATE = os.getenv("ALLOW_ALL_AGGREGATE", "false").lower() in ("true", "1", "yes")
IS_STATEFUL = os.getenv("IS_STATEFUL", "false").lower() in ("true", "1", "yes")


def get_client() -> MauticClient:
    global _client
    if _client is None:
        _client = MauticClient()
    return _client


def get_user_token() -> Optional[str]:
    return _current_user_token.get()


# =============================================================================
# Pydantic models for structured list inputs
# =============================================================================

class SegmentFilterInput(BaseModel):
    object: str = Field(default="lead", description="Object the filter applies to.")
    glue: str = Field(default="and", description="Glue for combining filters.")
    field: str = Field(description="Field alias to filter on.")
    type: str = Field(default="text", description="Filter type.")
    operator: str = Field(default="=", description="Comparison operator.")
    filter: str = Field(default="", description="Filter value.")


class FormFieldInput(BaseModel):
    label: str = Field(description="Field label.")
    type: str = Field(description="Field type.")
    alias: str = Field(default="", description="Field alias.")
    mappedObject: str = Field(default="contact", description="Mapped object.")
    mappedField: str = Field(default="", description="Mapped field alias.")


class CampaignEventInput(BaseModel):
    name: str = Field(description="Event name.")
    type: str = Field(default="email", description="Event type, such as email.send or lead.changepoints.")
    eventType: str = Field(default="action", description="Event category.")
    channel: str = Field(default="email", description="Channel.")
    properties_json: str = Field(default="{}", description="JSON object of event properties.")
    order: int = Field(default=1, description="Event order.")


class MessageChannelInput(BaseModel):
    channel: str = Field(description="Channel name.")
    channelId: int = Field(description="Channel-specific entity ID.")
    isEnabled: bool = Field(default=True, description="Whether enabled.")
    channelName: str = Field(default="", description="Channel display name.")


class ReportFilterInput(BaseModel):
    column: str = Field(description="Column name.")
    condition: str = Field(default="eq", description="Filter condition.")
    value: str = Field(default="", description="Filter value.")
    glue: str = Field(default="and", description="Filter glue.")


COMMON_FIELDS: dict[str, set[str]] = {
    "contact": {'id', 'fields', 'points', 'tags', 'owner', 'dateAdded', 'dateModified'},
    "company": {'id', 'fields', 'score', 'isPublished', 'dateAdded', 'dateModified'},
    "segment": {'id', 'name', 'alias', 'description', 'category', 'isGlobal', 'dateModified'},
    "campaign": {'id', 'name', 'description', 'category', 'isPublished', 'dateModified'},
    "email": {'id', 'name', 'subject', 'emailType', 'category', 'isPublished', 'dateModified'},
    "form": {'id', 'name', 'alias', 'category', 'isPublished', 'template', 'dateModified'},
    "page": {'id', 'title', 'alias', 'category', 'isPublished', 'language', 'dateModified'},
    "asset": {'id', 'title', 'alias', 'category', 'description', 'extension', 'dateModified'},
    "tag": {'id', 'tag', 'description', 'dateModified'},
    "category": {'id', 'title', 'alias', 'bundle', 'color', 'isPublished', 'dateModified'},
    "field": {'id', 'label', 'alias', 'type', 'group', 'isRequired', 'dateModified'},
    "note": {'id', 'text', 'type', 'dateTime', 'lead'},
    "webhook": {'id', 'name', 'description', 'webhookUrl', 'category', 'isPublished', 'dateModified'},
    "dynamic_content": {'id', 'name', 'category', 'type', 'isPublished', 'slotName', 'dateModified'},
    "point": {'id', 'name', 'category', 'type', 'description', 'delta', 'dateModified'},
    "trigger": {'id', 'name', 'category', 'description', 'points', 'isPublished', 'dateModified'},
    "point_group": {'id', 'name', 'description'},
    "insight": {'id', 'name', 'category', 'description', 'insightType', 'dateModified'},
    "project": {'id', 'name', 'description', 'dateModified'},
    "report": {'id', 'name', 'description', 'source', 'isScheduled', 'system'},
    "sms": {'id', 'name', 'message', 'category', 'isPublished', 'dateModified'},
    "stage": {'id', 'name', 'category', 'weight', 'description', 'isPublished', 'dateModified'},
    "message": {'id', 'name', 'description', 'channels', 'category', 'isPublished', 'dateModified'},
    "notification": {'id', 'name', 'heading', 'message', 'category', 'isPublished', 'dateModified'},
    "device": {'id', 'lead', 'device', 'deviceBrand', 'deviceModel', 'deviceOsName'},
    "focus": {'id', 'name', 'description', 'type', 'website', 'isPublished', 'dateModified'},
    "contact_category": {'id', 'category', 'lead', 'manuallyRemoved', 'manuallyAdded'},
    "monitoring": {'id', 'title', 'description', 'category', 'networkType'},
    "campaign_event": {'id', 'name', 'eventType', 'campaign', 'isPublished', 'dateModified'},
    "user": {"id", "username", "firstName", "lastName", "email", "role"},
    "submission": {"id", "form", "lead", "dateSubmitted", "results", "page", "ipAddress"},
    "activity": {"id", "event", "timestamp", "details", "contact_id", "campaign_id"},
    "campaign_contact": {"id", "lead_id", "campaign_id", "manually_removed", "date_added"},
    "campaign_event_log": {"id", "event", "campaign", "lead", "dateTriggered", "dateFired", "log"},
    "point_group_score": {"groupScore", "pointGroup", "id", "name", "description"},
}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Contacts', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_contacts(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all contacts records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/contacts"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='contact', wrapper_key='contacts', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single contact by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/contacts/{id}", get_user_token(), common_key='contact', wrapper_key='contact', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Contact', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_contact(
    email: str,
    firstname: str,
    lastname: str,
    company: str = '',
    position: str = '',
    phone: str = '',
    mobile: str = '',
    address1: str = '',
    address2: str = '',
    city: str = '',
    state: str = '',
    zipcode: str = '',
    country: str = '',
    timezone: str = '',
    owner: int = 0,
    points: int = 0,
    tags: list[int] = [],
    stage: int = 0,
    isPublished: bool = True,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new contact.

    Args:
        email: Email address of the contact.
        firstname: First name of the contact.
        lastname: Last name of the contact.
        company: Company name. Defaults to "".
        position: Job position. Defaults to "".
        phone: Phone number. Defaults to "".
        mobile: Mobile number. Defaults to "".
        address1: Address line 1. Defaults to "".
        address2: Address line 2. Defaults to "".
        city: City. Defaults to "".
        state: State or province. Defaults to "".
        zipcode: Postal code. Defaults to "".
        country: Country. Defaults to "".
        timezone: Timezone. Defaults to "".
        owner: Owner user ID. Defaults to 0.
        points: Initial points. Defaults to 0.
        tags: Tag IDs. Defaults to [].
        stage: Stage ID. Defaults to 0.
        isPublished: Whether the contact is published. Defaults to True.
    """
    payload: dict[str, Any] = {}
    payload['email'] = email
    payload['firstname'] = firstname
    payload['lastname'] = lastname
    if company:
        payload['company'] = company
    if position:
        payload['position'] = position
    if phone:
        payload['phone'] = phone
    if mobile:
        payload['mobile'] = mobile
    if address1:
        payload['address1'] = address1
    if address2:
        payload['address2'] = address2
    if city:
        payload['city'] = city
    if state:
        payload['state'] = state
    if zipcode:
        payload['zipcode'] = zipcode
    if country:
        payload['country'] = country
    if timezone:
        payload['timezone'] = timezone
    if owner:
        payload['owner'] = owner
    if points:
        payload['points'] = points
    if tags:
        payload['tags'] = tags
    if stage:
        payload['stage'] = stage
    if isPublished:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("POST", "/api/contacts/new", get_user_token(), payload=payload, common_key='contact', wrapper_key='contact', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Contact', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_contact(
    id: int,
    email: str = None,
    firstname: str = None,
    lastname: str = None,
    company: str = None,
    position: str = None,
    phone: str = None,
    mobile: str = None,
    address1: str = None,
    address2: str = None,
    city: str = None,
    state: str = None,
    zipcode: str = None,
    country: str = None,
    timezone: str = None,
    owner: int = None,
    points: int = None,
    tags: list[int] = None,
    stage: int = None,
    isPublished: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing contact.

    Args:
        email: Optional. Email address of the contact. Leave unset to keep unchanged.
        firstname: Optional. First name of the contact. Leave unset to keep unchanged.
        lastname: Optional. Last name of the contact. Leave unset to keep unchanged.
        company: Optional. Company name. Leave unset to keep unchanged.
        position: Optional. Job position. Leave unset to keep unchanged.
        phone: Optional. Phone number. Leave unset to keep unchanged.
        mobile: Optional. Mobile number. Leave unset to keep unchanged.
        address1: Optional. Address line 1. Leave unset to keep unchanged.
        address2: Optional. Address line 2. Leave unset to keep unchanged.
        city: Optional. City. Leave unset to keep unchanged.
        state: Optional. State or province. Leave unset to keep unchanged.
        zipcode: Optional. Postal code. Leave unset to keep unchanged.
        country: Optional. Country. Leave unset to keep unchanged.
        timezone: Optional. Timezone. Leave unset to keep unchanged.
        owner: Optional. Owner user ID. Leave unset to keep unchanged.
        points: Optional. Initial points. Leave unset to keep unchanged.
        tags: Optional. Tag IDs. Leave unset to keep unchanged.
        stage: Optional. Stage ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether the contact is published. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if email is not None:
        payload['email'] = email
    if firstname is not None:
        payload['firstname'] = firstname
    if lastname is not None:
        payload['lastname'] = lastname
    if company is not None:
        payload['company'] = company
    if position is not None:
        payload['position'] = position
    if phone is not None:
        payload['phone'] = phone
    if mobile is not None:
        payload['mobile'] = mobile
    if address1 is not None:
        payload['address1'] = address1
    if address2 is not None:
        payload['address2'] = address2
    if city is not None:
        payload['city'] = city
    if state is not None:
        payload['state'] = state
    if zipcode is not None:
        payload['zipcode'] = zipcode
    if country is not None:
        payload['country'] = country
    if timezone is not None:
        payload['timezone'] = timezone
    if owner is not None:
        payload['owner'] = owner
    if points is not None:
        payload['points'] = points
    if tags is not None:
        payload['tags'] = tags
    if stage is not None:
        payload['stage'] = stage
    if isPublished is not None:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("PATCH", f"/api/contacts/{id}/edit", get_user_token(), payload=payload, common_key='contact', wrapper_key='contact', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Contact By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_contact_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a contact by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/contacts/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Companies', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_companies(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all companies records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/companies"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='company', wrapper_key='companies', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Company By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_company_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single company by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/companies/{id}", get_user_token(), common_key='company', wrapper_key='company', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Company', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_company(
    companyname: str,
    companyemail: str,
    companydescription: str,
    companyphone: str = '',
    companywebsite: str = '',
    companyaddress1: str = '',
    companyaddress2: str = '',
    companycity: str = '',
    companystate: str = '',
    companyzipcode: str = '',
    companycountry: str = '',
    companyindustry: str = '',
    score: int = 0,
    isPublished: bool = True,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new company.

    Args:
        companyname: Company name.
        companyemail: Company email.
        companydescription: Company description.
        companyphone: Company phone. Defaults to "".
        companywebsite: Company website. Defaults to "".
        companyaddress1: Address line 1. Defaults to "".
        companyaddress2: Address line 2. Defaults to "".
        companycity: City. Defaults to "".
        companystate: State. Defaults to "".
        companyzipcode: Postal code. Defaults to "".
        companycountry: Country. Defaults to "".
        companyindustry: Industry. Defaults to "".
        score: Company score. Defaults to 0.
        isPublished: Whether the company is published. Defaults to True.
    """
    payload: dict[str, Any] = {}
    payload['companyname'] = companyname
    payload['companyemail'] = companyemail
    payload['companydescription'] = companydescription
    if companyphone:
        payload['companyphone'] = companyphone
    if companywebsite:
        payload['companywebsite'] = companywebsite
    if companyaddress1:
        payload['companyaddress1'] = companyaddress1
    if companyaddress2:
        payload['companyaddress2'] = companyaddress2
    if companycity:
        payload['companycity'] = companycity
    if companystate:
        payload['companystate'] = companystate
    if companyzipcode:
        payload['companyzipcode'] = companyzipcode
    if companycountry:
        payload['companycountry'] = companycountry
    if companyindustry:
        payload['companyindustry'] = companyindustry
    if score:
        payload['score'] = score
    if isPublished:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("POST", "/api/companies/new", get_user_token(), payload=payload, common_key='company', wrapper_key='company', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Company', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_company(
    id: int,
    companyname: str = None,
    companyemail: str = None,
    companydescription: str = None,
    companyphone: str = None,
    companywebsite: str = None,
    companyaddress1: str = None,
    companyaddress2: str = None,
    companycity: str = None,
    companystate: str = None,
    companyzipcode: str = None,
    companycountry: str = None,
    companyindustry: str = None,
    score: int = None,
    isPublished: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing company.

    Args:
        companyname: Optional. Company name. Leave unset to keep unchanged.
        companyemail: Optional. Company email. Leave unset to keep unchanged.
        companydescription: Optional. Company description. Leave unset to keep unchanged.
        companyphone: Optional. Company phone. Leave unset to keep unchanged.
        companywebsite: Optional. Company website. Leave unset to keep unchanged.
        companyaddress1: Optional. Address line 1. Leave unset to keep unchanged.
        companyaddress2: Optional. Address line 2. Leave unset to keep unchanged.
        companycity: Optional. City. Leave unset to keep unchanged.
        companystate: Optional. State. Leave unset to keep unchanged.
        companyzipcode: Optional. Postal code. Leave unset to keep unchanged.
        companycountry: Optional. Country. Leave unset to keep unchanged.
        companyindustry: Optional. Industry. Leave unset to keep unchanged.
        score: Optional. Company score. Leave unset to keep unchanged.
        isPublished: Optional. Whether the company is published. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if companyname is not None:
        payload['companyname'] = companyname
    if companyemail is not None:
        payload['companyemail'] = companyemail
    if companydescription is not None:
        payload['companydescription'] = companydescription
    if companyphone is not None:
        payload['companyphone'] = companyphone
    if companywebsite is not None:
        payload['companywebsite'] = companywebsite
    if companyaddress1 is not None:
        payload['companyaddress1'] = companyaddress1
    if companyaddress2 is not None:
        payload['companyaddress2'] = companyaddress2
    if companycity is not None:
        payload['companycity'] = companycity
    if companystate is not None:
        payload['companystate'] = companystate
    if companyzipcode is not None:
        payload['companyzipcode'] = companyzipcode
    if companycountry is not None:
        payload['companycountry'] = companycountry
    if companyindustry is not None:
        payload['companyindustry'] = companyindustry
    if score is not None:
        payload['score'] = score
    if isPublished is not None:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("PATCH", f"/api/companies/{id}/edit", get_user_token(), payload=payload, common_key='company', wrapper_key='company', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Company By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_company_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a company by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/companies/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Segments', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_segments(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all segments records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/segments"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='segment', wrapper_key='lists', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Segment By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_segment_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single segment by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/segments/{id}", get_user_token(), common_key='segment', wrapper_key='list', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Segment', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_segment(
    name: str,
    description: str,
    filters: list[SegmentFilterInput],
    alias: str = '',
    publicName: str = '',
    isPublished: bool = True,
    isGlobal: bool = False,
    isPreferenceCenter: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new segment.

    Args:
        name: Segment name.
        description: Segment description.
        filters: List of segment filters. Each item is an object with:
            Example — [{"object": "lead", "glue": "and", "field": "email", "type": "email", "operator": "!empty", "filter": ""}]
            - object (str): Object the filter applies to.
            - glue (str): Glue for combining filters.
            - field (str): Field alias to filter on.
            - type (str): Filter type.
            - operator (str): Comparison operator.
            - filter (str): Filter value.
        alias: URL alias. Defaults to "".
        publicName: Public name. Defaults to "".
        isPublished: Whether the segment is published. Defaults to True.
        isGlobal: Whether the segment is global. Defaults to False.
        isPreferenceCenter: Whether the segment is a preference center segment. Defaults to False.
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['filters'] = [item.model_dump(exclude_none=True) for item in filters]
    if alias:
        payload['alias'] = alias
    if publicName:
        payload['publicName'] = publicName
    if isPublished:
        payload['isPublished'] = isPublished
    if isGlobal:
        payload['isGlobal'] = isGlobal
    if isPreferenceCenter:
        payload['isPreferenceCenter'] = isPreferenceCenter
    return await get_client().call_tool("POST", "/api/segments/new", get_user_token(), payload=payload, common_key='segment', wrapper_key='list', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Segment', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_segment(
    id: int,
    name: str = None,
    description: str = None,
    filters: list[SegmentFilterInput] = None,
    alias: str = None,
    publicName: str = None,
    isPublished: bool = None,
    isGlobal: bool = None,
    isPreferenceCenter: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing segment.

    Args:
        name: Optional. Segment name. Leave unset to keep unchanged.
        description: Optional. Segment description. Leave unset to keep unchanged.
        filters: Optional. List of segment filters. Leave unset to keep unchanged. Each item is an object with:
            Example — [{"object": "lead", "glue": "and", "field": "email", "type": "email", "operator": "!empty", "filter": ""}]
            - object (str): Object the filter applies to.
            - glue (str): Glue for combining filters.
            - field (str): Field alias to filter on.
            - type (str): Filter type.
            - operator (str): Comparison operator.
            - filter (str): Filter value.
        alias: Optional. URL alias. Leave unset to keep unchanged.
        publicName: Optional. Public name. Leave unset to keep unchanged.
        isPublished: Optional. Whether the segment is published. Leave unset to keep unchanged.
        isGlobal: Optional. Whether the segment is global. Leave unset to keep unchanged.
        isPreferenceCenter: Optional. Whether the segment is a preference center segment. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if filters is not None:
        payload['filters'] = [item.model_dump(exclude_none=True) for item in filters]
    if alias is not None:
        payload['alias'] = alias
    if publicName is not None:
        payload['publicName'] = publicName
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if isGlobal is not None:
        payload['isGlobal'] = isGlobal
    if isPreferenceCenter is not None:
        payload['isPreferenceCenter'] = isPreferenceCenter
    return await get_client().call_tool("PATCH", f"/api/segments/{id}/edit", get_user_token(), payload=payload, common_key='segment', wrapper_key='list', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Segment By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_segment_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a segment by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/segments/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Campaigns', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_campaigns(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all campaigns records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/campaigns"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='campaign', wrapper_key='campaigns', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Campaign By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_campaign_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single campaign by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/campaigns/{id}", get_user_token(), common_key='campaign', wrapper_key='campaign', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Campaign', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_campaign(
    name: str,
    description: str,
    events: list[CampaignEventInput] = [],
    lists: list[int] = [],
    allowRestart: bool = False,
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new campaign.

    Args:
        name: Campaign name.
        description: Campaign description.
        events: List of campaign events. Defaults to []. Each item is an object with:
            Example — [{"name": "Add points", "type": "lead.changepoints", "eventType": "action", "channel": "email", "properties_json": "{\"points\":1}", "order": 1}]
            - name (str): Event name.
            - type (str): Event type, such as email.send or lead.changepoints.
            - eventType (str): Event category.
            - channel (str): Channel.
            - properties_json (str): JSON object of event properties.
            - order (int): Event order.
        lists: Segment IDs to attach to the campaign. Defaults to [].
        allowRestart: Whether contacts can restart the campaign. Defaults to False.
        isPublished: Whether the campaign is published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    if events:
        payload['events'] = [{"name": item.name, "type": item.type, "eventType": item.eventType, "order": item.order, "properties": json.loads(item.properties_json or "{}"), "triggerInterval": 0, "triggerIntervalUnit": "d", "triggerMode": None, "children": [], "parent": None, "decisionPath": None} for item in events]
    if lists:
        payload['lists'] = [{"id": item} for item in lists]
    if allowRestart:
        payload['allowRestart'] = allowRestart
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/campaigns/new", get_user_token(), payload=payload, common_key='campaign', wrapper_key='campaign', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Campaign', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_campaign(
    id: int,
    name: str = None,
    description: str = None,
    events: list[CampaignEventInput] = None,
    lists: list[int] = None,
    allowRestart: bool = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing campaign.

    Args:
        name: Optional. Campaign name. Leave unset to keep unchanged.
        description: Optional. Campaign description. Leave unset to keep unchanged.
        events: Optional. List of campaign events. Leave unset to keep unchanged. Each item is an object with:
            Example — [{"name": "Add points", "type": "lead.changepoints", "eventType": "action", "channel": "email", "properties_json": "{\"points\":1}", "order": 1}]
            - name (str): Event name.
            - type (str): Event type, such as email.send or lead.changepoints.
            - eventType (str): Event category.
            - channel (str): Channel.
            - properties_json (str): JSON object of event properties.
            - order (int): Event order.
        lists: Optional. Segment IDs to attach to the campaign. Leave unset to keep unchanged.
        allowRestart: Optional. Whether contacts can restart the campaign. Leave unset to keep unchanged.
        isPublished: Optional. Whether the campaign is published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if events is not None:
        payload['events'] = [{"name": item.name, "type": item.type, "eventType": item.eventType, "order": item.order, "properties": json.loads(item.properties_json or "{}"), "triggerInterval": 0, "triggerIntervalUnit": "d", "triggerMode": None, "children": [], "parent": None, "decisionPath": None} for item in events]
    if lists is not None:
        payload['lists'] = [{"id": item} for item in lists]
    if allowRestart is not None:
        payload['allowRestart'] = allowRestart
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/campaigns/{id}/edit", get_user_token(), payload=payload, common_key='campaign', wrapper_key='campaign', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Campaign By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_campaign_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a campaign by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/campaigns/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Emails', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_emails(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all emails records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/emails"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='email', wrapper_key='emails', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Email By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_email_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single email by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/emails/{id}", get_user_token(), common_key='email', wrapper_key='email', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Email', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_email(
    name: str,
    description: str,
    subject: str,
    emailType: str,
    fromName: str,
    fromAddress: str,
    replyToAddress: str,
    customHtml: str,
    plainText: str = '',
    bccAddress: str = '',
    language: str = '',
    category: int = 0,
    lists: list[int] = [],
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    preheaderText: str = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new email.

    Args:
        name: Email name.
        description: Email description.
        subject: Email subject.
        emailType: Email type, such as template or list.
        fromName: Sender name.
        fromAddress: Sender email address.
        replyToAddress: Reply-to email address.
        customHtml: HTML content of the email.
        plainText: Plain-text content. Defaults to "".
        bccAddress: BCC address. Defaults to "".
        language: Language code. Defaults to "".
        category: Category ID. Defaults to 0.
        lists: Segment IDs. Defaults to [].
        isPublished: Whether the email is published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        preheaderText: Preheader text. Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['subject'] = subject
    payload['emailType'] = emailType
    payload['fromName'] = fromName
    payload['fromAddress'] = fromAddress
    payload['replyToAddress'] = replyToAddress
    payload['customHtml'] = customHtml
    if plainText:
        payload['plainText'] = plainText
    if bccAddress:
        payload['bccAddress'] = bccAddress
    if language:
        payload['language'] = language
    if category:
        payload['category'] = category
    if lists:
        payload['lists'] = lists
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    if preheaderText:
        payload['preheaderText'] = preheaderText
    return await get_client().call_tool("POST", "/api/emails/new", get_user_token(), payload=payload, common_key='email', wrapper_key='email', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Email', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_email(
    id: int,
    name: str = None,
    description: str = None,
    subject: str = None,
    emailType: str = None,
    fromName: str = None,
    fromAddress: str = None,
    replyToAddress: str = None,
    customHtml: str = None,
    plainText: str = None,
    bccAddress: str = None,
    language: str = None,
    category: int = None,
    lists: list[int] = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    preheaderText: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing email.

    Args:
        name: Optional. Email name. Leave unset to keep unchanged.
        description: Optional. Email description. Leave unset to keep unchanged.
        subject: Optional. Email subject. Leave unset to keep unchanged.
        emailType: Optional. Email type, such as template or list. Leave unset to keep unchanged.
        fromName: Optional. Sender name. Leave unset to keep unchanged.
        fromAddress: Optional. Sender email address. Leave unset to keep unchanged.
        replyToAddress: Optional. Reply-to email address. Leave unset to keep unchanged.
        customHtml: Optional. HTML content of the email. Leave unset to keep unchanged.
        plainText: Optional. Plain-text content. Leave unset to keep unchanged.
        bccAddress: Optional. BCC address. Leave unset to keep unchanged.
        language: Optional. Language code. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        lists: Optional. Segment IDs. Leave unset to keep unchanged.
        isPublished: Optional. Whether the email is published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        preheaderText: Optional. Preheader text. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if subject is not None:
        payload['subject'] = subject
    if emailType is not None:
        payload['emailType'] = emailType
    if fromName is not None:
        payload['fromName'] = fromName
    if fromAddress is not None:
        payload['fromAddress'] = fromAddress
    if replyToAddress is not None:
        payload['replyToAddress'] = replyToAddress
    if customHtml is not None:
        payload['customHtml'] = customHtml
    if plainText is not None:
        payload['plainText'] = plainText
    if bccAddress is not None:
        payload['bccAddress'] = bccAddress
    if language is not None:
        payload['language'] = language
    if category is not None:
        payload['category'] = category
    if lists is not None:
        payload['lists'] = lists
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    if preheaderText is not None:
        payload['preheaderText'] = preheaderText
    return await get_client().call_tool("PATCH", f"/api/emails/{id}/edit", get_user_token(), payload=payload, common_key='email', wrapper_key='email', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Email By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_email_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a email by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/emails/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Forms', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_forms(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all forms records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/forms"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='form', wrapper_key='forms', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Form By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_form_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single form by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/forms/{id}", get_user_token(), common_key='form', wrapper_key='form', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Form', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_form(
    name: str,
    description: str,
    alias: str,
    fields: list[FormFieldInput],
    template: str = '',
    postAction: str = 'message',
    postActionProperty: str = 'Form submitted. Thank you!',
    isPublished: bool = True,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new form.

    Args:
        name: Form name.
        description: Form description.
        alias: Form alias.
        fields: List of form fields. Each item is an object with:
            Example — [{"label": "Email", "type": "email", "alias": "email", "mappedObject": "contact", "mappedField": "email"}]
            - label (str): Field label.
            - type (str): Field type.
            - alias (str): Field alias.
            - mappedObject (str): Mapped object.
            - mappedField (str): Mapped field alias.
        template: Form template. Defaults to "".
        postAction: Action after submission. Defaults to "message".
        postActionProperty: Post-action property. Defaults to "Form submitted. Thank you!".
        isPublished: Whether the form is published. Defaults to True.
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['alias'] = alias
    payload['fields'] = [item.model_dump(exclude_none=True) for item in fields]
    if template:
        payload['template'] = template
    if postAction:
        payload['postAction'] = postAction
    if postActionProperty:
        payload['postActionProperty'] = postActionProperty
    if isPublished:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("POST", "/api/forms/new", get_user_token(), payload=payload, common_key='form', wrapper_key='form', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Form', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_form(
    id: int,
    name: str = None,
    description: str = None,
    alias: str = None,
    fields: list[FormFieldInput] = None,
    template: str = None,
    postAction: str = None,
    postActionProperty: str = None,
    isPublished: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing form.

    Args:
        name: Optional. Form name. Leave unset to keep unchanged.
        description: Optional. Form description. Leave unset to keep unchanged.
        alias: Optional. Form alias. Leave unset to keep unchanged.
        fields: Optional. List of form fields. Leave unset to keep unchanged. Each item is an object with:
            Example — [{"label": "Email", "type": "email", "alias": "email", "mappedObject": "contact", "mappedField": "email"}]
            - label (str): Field label.
            - type (str): Field type.
            - alias (str): Field alias.
            - mappedObject (str): Mapped object.
            - mappedField (str): Mapped field alias.
        template: Optional. Form template. Leave unset to keep unchanged.
        postAction: Optional. Action after submission. Leave unset to keep unchanged.
        postActionProperty: Optional. Post-action property. Leave unset to keep unchanged.
        isPublished: Optional. Whether the form is published. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if alias is not None:
        payload['alias'] = alias
    if fields is not None:
        payload['fields'] = [item.model_dump(exclude_none=True) for item in fields]
    if template is not None:
        payload['template'] = template
    if postAction is not None:
        payload['postAction'] = postAction
    if postActionProperty is not None:
        payload['postActionProperty'] = postActionProperty
    if isPublished is not None:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("PATCH", f"/api/forms/{id}/edit", get_user_token(), payload=payload, common_key='form', wrapper_key='form', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Form By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_form_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a form by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/forms/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Pages', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_pages(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all pages records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/pages"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='page', wrapper_key='pages', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Page By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_page_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single page by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/pages/{id}", get_user_token(), common_key='page', wrapper_key='page', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Page', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_page(
    title: str,
    alias: str,
    customHtml: str,
    metaDescription: str,
    language: str = '',
    category: int = 0,
    isPublished: bool = True,
    template: str = '',
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    noIndex: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new page.

    Args:
        title: Page title.
        alias: Page alias.
        customHtml: HTML content of the page.
        metaDescription: Meta description.
        language: Language code. Defaults to "".
        category: Category ID. Defaults to 0.
        isPublished: Whether the page is published. Defaults to True.
        template: Page template. Defaults to "".
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        noIndex: Whether to add noindex. Defaults to False.
    """
    payload: dict[str, Any] = {}
    payload['title'] = title
    payload['alias'] = alias
    payload['customHtml'] = customHtml
    payload['metaDescription'] = metaDescription
    if language:
        payload['language'] = language
    if category:
        payload['category'] = category
    if isPublished:
        payload['isPublished'] = isPublished
    if template:
        payload['template'] = template
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    if noIndex:
        payload['noIndex'] = noIndex
    return await get_client().call_tool("POST", "/api/pages/new", get_user_token(), payload=payload, common_key='page', wrapper_key='page', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Page', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_page(
    id: int,
    title: str = None,
    alias: str = None,
    customHtml: str = None,
    metaDescription: str = None,
    language: str = None,
    category: int = None,
    isPublished: bool = None,
    template: str = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    noIndex: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing page.

    Args:
        title: Optional. Page title. Leave unset to keep unchanged.
        alias: Optional. Page alias. Leave unset to keep unchanged.
        customHtml: Optional. HTML content of the page. Leave unset to keep unchanged.
        metaDescription: Optional. Meta description. Leave unset to keep unchanged.
        language: Optional. Language code. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether the page is published. Leave unset to keep unchanged.
        template: Optional. Page template. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        noIndex: Optional. Whether to add noindex. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if title is not None:
        payload['title'] = title
    if alias is not None:
        payload['alias'] = alias
    if customHtml is not None:
        payload['customHtml'] = customHtml
    if metaDescription is not None:
        payload['metaDescription'] = metaDescription
    if language is not None:
        payload['language'] = language
    if category is not None:
        payload['category'] = category
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if template is not None:
        payload['template'] = template
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    if noIndex is not None:
        payload['noIndex'] = noIndex
    return await get_client().call_tool("PATCH", f"/api/pages/{id}/edit", get_user_token(), payload=payload, common_key='page', wrapper_key='page', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Page By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_page_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a page by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/pages/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Assets', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_assets(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all assets records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/assets"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='asset', wrapper_key='assets', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Asset By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_asset_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single asset by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/assets/{id}", get_user_token(), common_key='asset', wrapper_key='asset', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Asset', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)
)
async def create_asset(
    title: str,
    description: str,
    file: str,
    alias: str = '',
    category: int = 0,
    language: str = '',
    storageLocation: str = 'remote',
    disallow: bool = False,
    trackDownloads: bool = True,
    isPublished: bool = True,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new asset.

    Fetches remote file metadata from the supplied file URL via outbound HTTP
    requests made by the backend (external fetch outside the Mautic API).

    Args:
        title: Asset title.
        description: Asset description.
        file: Remote file URL or existing upload filename.
        alias: Asset alias. Defaults to "".
        category: Category ID. Defaults to 0.
        language: Language code. Defaults to "".
        storageLocation: Storage location (remote or local). Defaults to "remote".
        disallow: Whether to disallow downloads. Defaults to False.
        trackDownloads: Whether to track downloads. Defaults to True.
        isPublished: Whether the asset is published. Defaults to True.
    """
    payload: dict[str, Any] = {}
    payload['title'] = title
    payload['description'] = description
    payload['file'] = file
    if alias:
        payload['alias'] = alias
    if category:
        payload['category'] = category
    if language:
        payload['language'] = language
    if storageLocation:
        payload['storageLocation'] = storageLocation
    if disallow:
        payload['disallow'] = disallow
    if trackDownloads:
        payload['trackDownloads'] = trackDownloads
    if isPublished:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("POST", "/api/assets/new", get_user_token(), payload=payload, common_key='asset', wrapper_key='asset', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Asset', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)
)
async def update_asset(
    id: int,
    title: str = None,
    description: str = None,
    file: str = None,
    alias: str = None,
    category: int = None,
    language: str = None,
    storageLocation: str = None,
    disallow: bool = None,
    trackDownloads: bool = None,
    isPublished: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing asset.

    Fetches remote file metadata from the supplied file URL via outbound HTTP
    requests made by the backend (external fetch outside the Mautic API).

    Args:
        title: Optional. Asset title. Leave unset to keep unchanged.
        description: Optional. Asset description. Leave unset to keep unchanged.
        file: Optional. Remote file URL or existing upload filename. Leave unset to keep unchanged.
        alias: Optional. Asset alias. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        language: Optional. Language code. Leave unset to keep unchanged.
        storageLocation: Optional. Storage location (remote or local). Leave unset to keep unchanged.
        disallow: Optional. Whether to disallow downloads. Leave unset to keep unchanged.
        trackDownloads: Optional. Whether to track downloads. Leave unset to keep unchanged.
        isPublished: Optional. Whether the asset is published. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if title is not None:
        payload['title'] = title
    if description is not None:
        payload['description'] = description
    if file is not None:
        payload['file'] = file
    if alias is not None:
        payload['alias'] = alias
    if category is not None:
        payload['category'] = category
    if language is not None:
        payload['language'] = language
    if storageLocation is not None:
        payload['storageLocation'] = storageLocation
    if disallow is not None:
        payload['disallow'] = disallow
    if trackDownloads is not None:
        payload['trackDownloads'] = trackDownloads
    if isPublished is not None:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("PATCH", f"/api/assets/{id}/edit", get_user_token(), payload=payload, common_key='asset', wrapper_key='asset', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Asset By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_asset_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a asset by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/assets/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Tags', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_tags(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all tags records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/tags"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='tag', wrapper_key='tags', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Tag By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_tag_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single tag by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/tags/{id}", get_user_token(), common_key='tag', wrapper_key='tag', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Tag', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_tag(
    tag: str,
    description: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new tag.

    Args:
        tag: Tag name.
        description: Tag description.
    """
    payload: dict[str, Any] = {}
    payload['tag'] = tag
    payload['description'] = description
    return await get_client().call_tool("POST", "/api/tags/new", get_user_token(), payload=payload, common_key='tag', wrapper_key='tag', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Tag', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_tag(
    id: int,
    tag: str = None,
    description: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing tag.

    Args:
        tag: Optional. Tag name. Leave unset to keep unchanged.
        description: Optional. Tag description. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if tag is not None:
        payload['tag'] = tag
    if description is not None:
        payload['description'] = description
    return await get_client().call_tool("PATCH", f"/api/tags/{id}/edit", get_user_token(), payload=payload, common_key='tag', wrapper_key='tag', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Tag By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_tag_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a tag by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/tags/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Categories', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_categories(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all categories records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/categories"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='category', wrapper_key='categories', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Category By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_category_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single category by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/categories/{id}", get_user_token(), common_key='category', wrapper_key='category', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Category', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_category(
    title: str,
    alias: str,
    description: str,
    bundle: str,
    color: str = '#000000',
    isPublished: bool = True,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new category.

    Args:
        title: Category title.
        alias: Category alias.
        description: Category description.
        bundle: Category bundle, such as global, contact, email, page, or asset.
        color: Hex color. Defaults to "#000000".
        isPublished: Whether the category is published. Defaults to True.
    """
    payload: dict[str, Any] = {}
    payload['title'] = title
    payload['alias'] = alias
    payload['description'] = description
    payload['bundle'] = bundle
    if color:
        payload['color'] = color
    if isPublished:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("POST", "/api/categories/new", get_user_token(), payload=payload, common_key='category', wrapper_key='category', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Category', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_category(
    id: int,
    title: str = None,
    alias: str = None,
    description: str = None,
    bundle: str = None,
    color: str = None,
    isPublished: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing category.

    Args:
        title: Optional. Category title. Leave unset to keep unchanged.
        alias: Optional. Category alias. Leave unset to keep unchanged.
        description: Optional. Category description. Leave unset to keep unchanged.
        bundle: Optional. Category bundle, such as global, contact, email, page, or asset. Leave unset to keep unchanged.
        color: Optional. Hex color. Leave unset to keep unchanged.
        isPublished: Optional. Whether the category is published. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if title is not None:
        payload['title'] = title
    if alias is not None:
        payload['alias'] = alias
    if description is not None:
        payload['description'] = description
    if bundle is not None:
        payload['bundle'] = bundle
    if color is not None:
        payload['color'] = color
    if isPublished is not None:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("PATCH", f"/api/categories/{id}/edit", get_user_token(), payload=payload, common_key='category', wrapper_key='category', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Category By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_category_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a category by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/categories/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Fields', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_fields(
    object: str,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all fields records.

    Args:
        object: Object type, such as contact or company.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = f"/api/fields/{object}"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        params={},
        common_key='field', wrapper_key='fields', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Field By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_field_by_id(
    object: str,
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single field by ID.

    Args:
        object: Object type, such as contact or company.
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/fields/{object}/{id}", get_user_token(), common_key='field', wrapper_key='field', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Field', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_field(
    object: str,
    label: str,
    alias: str,
    type: str,
    group: str,
    order: int = 0,
    isPublished: bool = True,
    isRequired: bool = False,
    isVisible: bool = True,
    isListable: bool = True,
    isShortVisible: bool = False,
    isPubliclyUpdatable: bool = False,
    isUniqueIdentifier: bool = False,
    defaultValue: str = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new field.

    Args:
        label: Field label.
        alias: Field alias.
        type: Field type, such as text, email, select, or multiselect.
        group: Field group, such as core or custom.
        order: Display order. Defaults to 0.
        isPublished: Whether the field is published. Defaults to True.
        isRequired: Whether the field is required. Defaults to False.
        isVisible: Whether the field is visible. Defaults to True.
        isListable: Whether the field is listable. Defaults to True.
        isShortVisible: Whether visible in short view. Defaults to False.
        isPubliclyUpdatable: Whether publicly updatable. Defaults to False.
        isUniqueIdentifier: Whether a unique identifier. Defaults to False.
        defaultValue: Default value. Defaults to "".
        object: Object type, such as contact or company.
    """
    payload: dict[str, Any] = {}
    payload['label'] = label
    payload['alias'] = alias
    payload['type'] = type
    payload['group'] = group
    if order:
        payload['order'] = order
    if isPublished:
        payload['isPublished'] = isPublished
    if isRequired:
        payload['isRequired'] = isRequired
    if isVisible:
        payload['isVisible'] = isVisible
    if isListable:
        payload['isListable'] = isListable
    if isShortVisible:
        payload['isShortVisible'] = isShortVisible
    if isPubliclyUpdatable:
        payload['isPubliclyUpdatable'] = isPubliclyUpdatable
    if isUniqueIdentifier:
        payload['isUniqueIdentifier'] = isUniqueIdentifier
    if defaultValue:
        payload['defaultValue'] = defaultValue
    return await get_client().call_tool("POST", f"/api/fields/{object}/new", get_user_token(), payload=payload, common_key='field', wrapper_key='field', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Field', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_field(
    object: str,
    id: int,
    label: str = None,
    alias: str = None,
    type: str = None,
    group: str = None,
    order: int = None,
    isPublished: bool = None,
    isRequired: bool = None,
    isVisible: bool = None,
    isListable: bool = None,
    isShortVisible: bool = None,
    isPubliclyUpdatable: bool = None,
    isUniqueIdentifier: bool = None,
    defaultValue: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing field.

    Args:
        label: Optional. Field label. Leave unset to keep unchanged.
        alias: Optional. Field alias. Leave unset to keep unchanged.
        type: Optional. Field type, such as text, email, select, or multiselect. Leave unset to keep unchanged.
        group: Optional. Field group, such as core or custom. Leave unset to keep unchanged.
        order: Optional. Display order. Leave unset to keep unchanged.
        isPublished: Optional. Whether the field is published. Leave unset to keep unchanged.
        isRequired: Optional. Whether the field is required. Leave unset to keep unchanged.
        isVisible: Optional. Whether the field is visible. Leave unset to keep unchanged.
        isListable: Optional. Whether the field is listable. Leave unset to keep unchanged.
        isShortVisible: Optional. Whether visible in short view. Leave unset to keep unchanged.
        isPubliclyUpdatable: Optional. Whether publicly updatable. Leave unset to keep unchanged.
        isUniqueIdentifier: Optional. Whether a unique identifier. Leave unset to keep unchanged.
        defaultValue: Optional. Default value. Leave unset to keep unchanged.
        id: The unique ID of the record.
        object: Object type, such as contact or company.
    """
    payload: dict[str, Any] = {}
    if label is not None:
        payload['label'] = label
    if alias is not None:
        payload['alias'] = alias
    if type is not None:
        payload['type'] = type
    if group is not None:
        payload['group'] = group
    if order is not None:
        payload['order'] = order
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if isRequired is not None:
        payload['isRequired'] = isRequired
    if isVisible is not None:
        payload['isVisible'] = isVisible
    if isListable is not None:
        payload['isListable'] = isListable
    if isShortVisible is not None:
        payload['isShortVisible'] = isShortVisible
    if isPubliclyUpdatable is not None:
        payload['isPubliclyUpdatable'] = isPubliclyUpdatable
    if isUniqueIdentifier is not None:
        payload['isUniqueIdentifier'] = isUniqueIdentifier
    if defaultValue is not None:
        payload['defaultValue'] = defaultValue
    return await get_client().call_tool("PATCH", f"/api/fields/{object}/{id}/edit", get_user_token(), payload=payload, common_key='field', wrapper_key='field', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Field By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_field_by_id(
    object: str,
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a field by ID.

    Args:
        object: Object type, such as contact or company.
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/fields/{object}/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Notes', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_notes(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all notes records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/notes"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='note', wrapper_key='notes', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Note By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_note_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single note by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/notes/{id}", get_user_token(), common_key='note', wrapper_key='note', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Note', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_note(
    lead: int,
    text: str,
    type: str,
    dateTime: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new note.

    Args:
        lead: Contact ID the note belongs to.
        text: Note text.
        type: Note type, such as general or call.
        dateTime: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['lead'] = lead
    payload['text'] = text
    payload['type'] = type
    if dateTime:
        payload['dateTime'] = dateTime
    return await get_client().call_tool("POST", "/api/notes/new", get_user_token(), payload=payload, common_key='note', wrapper_key='note', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Note', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_note(
    id: int,
    lead: int = None,
    text: str = None,
    type: str = None,
    dateTime: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing note.

    Args:
        lead: Optional. Contact ID the note belongs to. Leave unset to keep unchanged.
        text: Optional. Note text. Leave unset to keep unchanged.
        type: Optional. Note type, such as general or call. Leave unset to keep unchanged.
        dateTime: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if lead is not None:
        payload['lead'] = lead
    if text is not None:
        payload['text'] = text
    if type is not None:
        payload['type'] = type
    if dateTime is not None:
        payload['dateTime'] = dateTime
    return await get_client().call_tool("PATCH", f"/api/notes/{id}/edit", get_user_token(), payload=payload, common_key='note', wrapper_key='note', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Note By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_note_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a note by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/notes/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Webhooks', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_webhooks(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all webhooks records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/hooks"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='webhook', wrapper_key='hooks', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Webhook By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_webhook_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single webhook by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/hooks/{id}", get_user_token(), common_key='webhook', wrapper_key='hook', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Webhook', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_webhook(
    name: str,
    description: str,
    webhookUrl: str,
    triggers: list[str],
    secret: str = '',
    eventsOrderbyDir: str = 'ASC',
    category: int = 0,
    isPublished: bool = True,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new webhook.

    Args:
        name: Webhook name.
        description: Webhook description.
        webhookUrl: Webhook URL.
        triggers: List of webhook trigger event names.
        secret: Webhook secret. Defaults to "".
        eventsOrderbyDir: Event order direction. Defaults to "ASC".
        category: Category ID. Defaults to 0.
        isPublished: Whether the webhook is published. Defaults to True.
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['webhookUrl'] = webhookUrl
    payload['triggers'] = triggers
    if secret:
        payload['secret'] = secret
    if eventsOrderbyDir:
        payload['eventsOrderbyDir'] = eventsOrderbyDir
    if category:
        payload['category'] = category
    if isPublished:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("POST", "/api/hooks/new", get_user_token(), payload=payload, common_key='webhook', wrapper_key='hook', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Webhook', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_webhook(
    id: int,
    name: str = None,
    description: str = None,
    webhookUrl: str = None,
    triggers: list[str] = None,
    secret: str = None,
    eventsOrderbyDir: str = None,
    category: int = None,
    isPublished: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing webhook.

    Args:
        name: Optional. Webhook name. Leave unset to keep unchanged.
        description: Optional. Webhook description. Leave unset to keep unchanged.
        webhookUrl: Optional. Webhook URL. Leave unset to keep unchanged.
        triggers: Optional. List of webhook trigger event names. Leave unset to keep unchanged.
        secret: Optional. Webhook secret. Leave unset to keep unchanged.
        eventsOrderbyDir: Optional. Event order direction. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether the webhook is published. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if webhookUrl is not None:
        payload['webhookUrl'] = webhookUrl
    if triggers is not None:
        payload['triggers'] = triggers
    if secret is not None:
        payload['secret'] = secret
    if eventsOrderbyDir is not None:
        payload['eventsOrderbyDir'] = eventsOrderbyDir
    if category is not None:
        payload['category'] = category
    if isPublished is not None:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("PATCH", f"/api/hooks/{id}/edit", get_user_token(), payload=payload, common_key='webhook', wrapper_key='hook', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Webhook By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_webhook_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a webhook by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/hooks/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Dynamic Contents', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_dynamic_contents(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all dynamic_contents records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/dynamiccontents"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='dynamic_content', wrapper_key='dynamicContents', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Dynamic Content By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_dynamic_content_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single dynamic content by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/dynamiccontents/{id}", get_user_token(), common_key='dynamic_content', wrapper_key='dynamicContent', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Dynamic Content', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_dynamic_content(
    name: str,
    description: str,
    type: str,
    slotName: str,
    content: str,
    category: int = 0,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    isPublished: bool = True,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new dynamic content.

    Args:
        name: Dynamic content name.
        description: Dynamic content description.
        type: Dynamic content type.
        slotName: Slot name.
        content: Dynamic content body.
        category: Category ID. Defaults to 0.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        isPublished: Whether published. Defaults to True.
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['type'] = type
    payload['slotName'] = slotName
    payload['content'] = content
    if category:
        payload['category'] = category
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    if isPublished:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("POST", "/api/dynamiccontents/new", get_user_token(), payload=payload, common_key='dynamic_content', wrapper_key='dynamicContent', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Dynamic Content', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_dynamic_content(
    id: int,
    name: str = None,
    description: str = None,
    type: str = None,
    slotName: str = None,
    content: str = None,
    category: int = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    isPublished: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing dynamic content.

    Args:
        name: Optional. Dynamic content name. Leave unset to keep unchanged.
        description: Optional. Dynamic content description. Leave unset to keep unchanged.
        type: Optional. Dynamic content type. Leave unset to keep unchanged.
        slotName: Optional. Slot name. Leave unset to keep unchanged.
        content: Optional. Dynamic content body. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if type is not None:
        payload['type'] = type
    if slotName is not None:
        payload['slotName'] = slotName
    if content is not None:
        payload['content'] = content
    if category is not None:
        payload['category'] = category
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    if isPublished is not None:
        payload['isPublished'] = isPublished
    return await get_client().call_tool("PATCH", f"/api/dynamiccontents/{id}/edit", get_user_token(), payload=payload, common_key='dynamic_content', wrapper_key='dynamicContent', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Dynamic Content By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_dynamic_content_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a dynamic content by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/dynamiccontents/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Points', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_points(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all points records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/points"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='point', wrapper_key='points', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Point By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_point_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single point by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/points/{id}", get_user_token(), common_key='point', wrapper_key='point', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Point', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_point(
    name: str,
    description: str,
    type: str,
    delta: int,
    category: int = 0,
    repeatable: bool = False,
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new point.

    Args:
        name: Point action name.
        description: Point action description.
        type: Point action type.
        delta: Point delta.
        category: Category ID. Defaults to 0.
        repeatable: Whether repeatable. Defaults to False.
        isPublished: Whether published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['type'] = type
    payload['delta'] = delta
    if category:
        payload['category'] = category
    if repeatable:
        payload['repeatable'] = repeatable
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/points/new", get_user_token(), payload=payload, common_key='point', wrapper_key='point', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Point', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_point(
    id: int,
    name: str = None,
    description: str = None,
    type: str = None,
    delta: int = None,
    category: int = None,
    repeatable: bool = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing point.

    Args:
        name: Optional. Point action name. Leave unset to keep unchanged.
        description: Optional. Point action description. Leave unset to keep unchanged.
        type: Optional. Point action type. Leave unset to keep unchanged.
        delta: Optional. Point delta. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        repeatable: Optional. Whether repeatable. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if type is not None:
        payload['type'] = type
    if delta is not None:
        payload['delta'] = delta
    if category is not None:
        payload['category'] = category
    if repeatable is not None:
        payload['repeatable'] = repeatable
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/points/{id}/edit", get_user_token(), payload=payload, common_key='point', wrapper_key='point', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Point By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_point_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a point by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/points/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Triggers', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_triggers(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all triggers records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/points/triggers"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='trigger', wrapper_key='triggers', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Trigger By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_trigger_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single trigger by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/points/triggers/{id}", get_user_token(), common_key='trigger', wrapper_key='trigger', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Trigger', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_trigger(
    name: str,
    description: str,
    points: int,
    events: list[CampaignEventInput],
    color: str = '',
    triggerExistingLeads: bool = False,
    category: int = 0,
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new trigger.

    Args:
        name: Trigger name.
        description: Trigger description.
        points: Points awarded.
        events: Trigger events list. Each item is an object with:
            Example — [{"name": "Add points", "type": "lead.changepoints", "eventType": "action", "channel": "email", "properties_json": "{\"points\":1}", "order": 1}]
            - name (str): Event name.
            - type (str): Event type, such as email.send or lead.changepoints.
            - eventType (str): Event category.
            - channel (str): Channel.
            - properties_json (str): JSON object of event properties.
            - order (int): Event order.
        color: Trigger color. Defaults to "".
        triggerExistingLeads: Whether to trigger existing leads. Defaults to False.
        category: Category ID. Defaults to 0.
        isPublished: Whether published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['points'] = points
    payload['events'] = [item.model_dump(exclude_none=True) for item in events]
    if color:
        payload['color'] = color
    if triggerExistingLeads:
        payload['triggerExistingLeads'] = triggerExistingLeads
    if category:
        payload['category'] = category
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/points/triggers/new", get_user_token(), payload=payload, common_key='trigger', wrapper_key='trigger', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Trigger', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_trigger(
    id: int,
    name: str = None,
    description: str = None,
    points: int = None,
    events: list[CampaignEventInput] = None,
    color: str = None,
    triggerExistingLeads: bool = None,
    category: int = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing trigger.

    Args:
        name: Optional. Trigger name. Leave unset to keep unchanged.
        description: Optional. Trigger description. Leave unset to keep unchanged.
        points: Optional. Points awarded. Leave unset to keep unchanged.
        events: Optional. Trigger events list. Leave unset to keep unchanged. Each item is an object with:
            Example — [{"name": "Add points", "type": "lead.changepoints", "eventType": "action", "channel": "email", "properties_json": "{\"points\":1}", "order": 1}]
            - name (str): Event name.
            - type (str): Event type, such as email.send or lead.changepoints.
            - eventType (str): Event category.
            - channel (str): Channel.
            - properties_json (str): JSON object of event properties.
            - order (int): Event order.
        color: Optional. Trigger color. Leave unset to keep unchanged.
        triggerExistingLeads: Optional. Whether to trigger existing leads. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if points is not None:
        payload['points'] = points
    if events is not None:
        payload['events'] = [item.model_dump(exclude_none=True) for item in events]
    if color is not None:
        payload['color'] = color
    if triggerExistingLeads is not None:
        payload['triggerExistingLeads'] = triggerExistingLeads
    if category is not None:
        payload['category'] = category
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/points/triggers/{id}/edit", get_user_token(), payload=payload, common_key='trigger', wrapper_key='trigger', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Trigger By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_trigger_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a trigger by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/points/triggers/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Point Groups', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_point_groups(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all point_groups records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/points/groups"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='point_group', wrapper_key='pointGroups', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Point Group By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_point_group_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single point group by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/points/groups/{id}", get_user_token(), common_key='point_group', wrapper_key='pointGroup', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Point Group', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_point_group(
    name: str,
    description: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new point group.

    Args:
        name: Point group name.
        description: Point group description.
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    return await get_client().call_tool("POST", "/api/points/groups/new", get_user_token(), payload=payload, common_key='point_group', wrapper_key='pointGroup', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Point Group', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_point_group(
    id: int,
    name: str = None,
    description: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing point group.

    Args:
        name: Optional. Point group name. Leave unset to keep unchanged.
        description: Optional. Point group description. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    return await get_client().call_tool("PATCH", f"/api/points/groups/{id}/edit", get_user_token(), payload=payload, common_key='point_group', wrapper_key='pointGroup', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Point Group By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_point_group_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a point group by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/points/groups/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Insights', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_insights(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all insights records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/points/insights"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='insight', wrapper_key='insights', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Insight By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_insight_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single insight by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/points/insights/{id}", get_user_token(), common_key='insight', wrapper_key='insight', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Insight', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_insight(
    name: str,
    description: str,
    insightType: str,
    insightAction: str,
    customField: str = '',
    pointGroups: list[int] = [],
    category: int = 0,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new insight.

    Args:
        name: Insight name.
        description: Insight description.
        insightType: Insight type.
        insightAction: Insight action.
        customField: Custom field. Defaults to "".
        pointGroups: Point group IDs. Defaults to [].
        category: Category ID. Defaults to 0.
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['insightType'] = insightType
    payload['insightAction'] = insightAction
    if customField:
        payload['customField'] = customField
    if pointGroups:
        payload['pointGroups'] = pointGroups
    if category:
        payload['category'] = category
    return await get_client().call_tool("POST", "/api/points/insights/new", get_user_token(), payload=payload, common_key='insight', wrapper_key='insight', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Insight', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_insight(
    id: int,
    name: str = None,
    description: str = None,
    insightType: str = None,
    insightAction: str = None,
    customField: str = None,
    pointGroups: list[int] = None,
    category: int = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing insight.

    Args:
        name: Optional. Insight name. Leave unset to keep unchanged.
        description: Optional. Insight description. Leave unset to keep unchanged.
        insightType: Optional. Insight type. Leave unset to keep unchanged.
        insightAction: Optional. Insight action. Leave unset to keep unchanged.
        customField: Optional. Custom field. Leave unset to keep unchanged.
        pointGroups: Optional. Point group IDs. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if insightType is not None:
        payload['insightType'] = insightType
    if insightAction is not None:
        payload['insightAction'] = insightAction
    if customField is not None:
        payload['customField'] = customField
    if pointGroups is not None:
        payload['pointGroups'] = pointGroups
    if category is not None:
        payload['category'] = category
    return await get_client().call_tool("PATCH", f"/api/points/insights/{id}/edit", get_user_token(), payload=payload, common_key='insight', wrapper_key='insight', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Insight By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_insight_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a insight by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/points/insights/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Projects', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_projects(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all projects records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/v2/projects"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='project', wrapper_key='projects', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Project By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_project_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single project by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/v2/projects/{id}", get_user_token(), common_key='project', wrapper_key='project', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Project', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_project(
    name: str,
    description: str,
    properties_json: str = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new project.

    Args:
        name: Project name.
        description: Project description.
        properties_json: Optional JSON object of project properties. Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    if properties_json:
        payload["properties"] = json.loads(properties_json)
    return await get_client().call_tool("POST", "/api/v2/projects", get_user_token(), payload=payload, common_key='project', wrapper_key='project', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Project', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_project(
    id: int,
    name: str = None,
    description: str = None,
    properties_json: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing project.

    Args:
        name: Optional. Project name. Leave unset to keep unchanged.
        description: Optional. Project description. Leave unset to keep unchanged.
        properties_json: Optional. Optional JSON object of project properties. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if properties_json:
        payload["properties"] = json.loads(properties_json)
    return await get_client().call_tool("PATCH", f"/api/v2/projects/{id}", get_user_token(), payload=payload, common_key='project', wrapper_key='project', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Project By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_project_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a project by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/v2/projects/{id}", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Reports', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_reports(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all reports records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/reports"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='report', wrapper_key='reports', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Report By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_report_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single report by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/reports/{id}", get_user_token(), common_key='report', wrapper_key='report', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Report', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_report(
    name: str,
    description: str,
    source: str,
    columns: list[str],
    filters: list[ReportFilterInput] = [],
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new report.

    Args:
        name: Report name.
        description: Report description.
        source: Report data source.
        columns: List of report columns.
        filters: List of report filters. Defaults to []. Each item is an object with:
            Example — [{"column": "e.is_published", "condition": "eq", "value": "1", "glue": "and"}]
            - column (str): Column name.
            - condition (str): Filter condition.
            - value (str): Filter value.
            - glue (str): Filter glue.
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['source'] = source
    payload['columns'] = columns
    if filters:
        payload['filters'] = [item.model_dump(exclude_none=True) for item in filters]
    return await get_client().call_tool("POST", "/api/reports/new", get_user_token(), payload=payload, common_key='report', wrapper_key='report', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Report', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_report(
    id: int,
    name: str = None,
    description: str = None,
    source: str = None,
    columns: list[str] = None,
    filters: list[ReportFilterInput] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing report.

    Args:
        name: Optional. Report name. Leave unset to keep unchanged.
        description: Optional. Report description. Leave unset to keep unchanged.
        source: Optional. Report data source. Leave unset to keep unchanged.
        columns: Optional. List of report columns. Leave unset to keep unchanged.
        filters: Optional. List of report filters. Leave unset to keep unchanged. Each item is an object with:
            Example — [{"column": "e.is_published", "condition": "eq", "value": "1", "glue": "and"}]
            - column (str): Column name.
            - condition (str): Filter condition.
            - value (str): Filter value.
            - glue (str): Filter glue.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if source is not None:
        payload['source'] = source
    if columns is not None:
        payload['columns'] = columns
    if filters is not None:
        payload['filters'] = [item.model_dump(exclude_none=True) for item in filters]
    return await get_client().call_tool("PATCH", f"/api/reports/{id}/edit", get_user_token(), payload=payload, common_key='report', wrapper_key='report', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Report By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_report_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a report by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/reports/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Sms', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_sms(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all sms records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/smses"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='sms', wrapper_key='smses', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Sms By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_sms_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single sms by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/smses/{id}", get_user_token(), common_key='sms', wrapper_key='sms', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Sms', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_sms(
    name: str,
    message: str,
    lists: list[int],
    language: str = '',
    category: int = 0,
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new sms.

    Args:
        name: SMS name.
        message: SMS message text.
        lists: Segment IDs to send to.
        language: Language code. Defaults to "".
        category: Category ID. Defaults to 0.
        isPublished: Whether published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['message'] = message
    payload['lists'] = lists
    if language:
        payload['language'] = language
    if category:
        payload['category'] = category
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/smses/new", get_user_token(), payload=payload, common_key='sms', wrapper_key='sms', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Sms', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_sms(
    id: int,
    name: str = None,
    message: str = None,
    lists: list[int] = None,
    language: str = None,
    category: int = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing sms.

    Args:
        name: Optional. SMS name. Leave unset to keep unchanged.
        message: Optional. SMS message text. Leave unset to keep unchanged.
        lists: Optional. Segment IDs to send to. Leave unset to keep unchanged.
        language: Optional. Language code. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if message is not None:
        payload['message'] = message
    if lists is not None:
        payload['lists'] = lists
    if language is not None:
        payload['language'] = language
    if category is not None:
        payload['category'] = category
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/smses/{id}/edit", get_user_token(), payload=payload, common_key='sms', wrapper_key='sms', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Sms By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_sms_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a sms by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/smses/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Stages', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_stages(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all stages records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/stages"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='stage', wrapper_key='stages', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Stage By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_stage_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single stage by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/stages/{id}", get_user_token(), common_key='stage', wrapper_key='stage', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Stage', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_stage(
    name: str,
    description: str,
    weight: int,
    category: int = 0,
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new stage.

    Args:
        name: Stage name.
        description: Stage description.
        weight: Stage weight.
        category: Category ID. Defaults to 0.
        isPublished: Whether published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['weight'] = weight
    if category:
        payload['category'] = category
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/stages/new", get_user_token(), payload=payload, common_key='stage', wrapper_key='stage', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Stage', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_stage(
    id: int,
    name: str = None,
    description: str = None,
    weight: int = None,
    category: int = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing stage.

    Args:
        name: Optional. Stage name. Leave unset to keep unchanged.
        description: Optional. Stage description. Leave unset to keep unchanged.
        weight: Optional. Stage weight. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if weight is not None:
        payload['weight'] = weight
    if category is not None:
        payload['category'] = category
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/stages/{id}/edit", get_user_token(), payload=payload, common_key='stage', wrapper_key='stage', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Stage By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_stage_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a stage by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/stages/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Messages', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_messages(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all messages records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/messages"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='message', wrapper_key='messages', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Message By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_message_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single message by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/messages/{id}", get_user_token(), common_key='message', wrapper_key='message', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Message', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_message(
    name: str,
    description: str,
    channels: list[MessageChannelInput],
    category: int = 0,
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new message.

    Args:
        name: Message name.
        description: Message description.
        channels: List of message channels. Each item is an object with:
            Example — [{"channel": "email", "channelId": 1, "isEnabled": true, "channelName": "Email"}]
            - channel (str): Channel name.
            - channelId (int): Channel-specific entity ID.
            - isEnabled (bool): Whether enabled.
            - channelName (str): Channel display name.
        category: Category ID. Defaults to 0.
        isPublished: Whether published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload["channels"] = {item.channel: {k: v for k, v in item.model_dump(exclude_none=True).items() if k != "channelName" or v} for item in channels}
    if category:
        payload['category'] = category
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/messages/new", get_user_token(), payload=payload, common_key='message', wrapper_key='message', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Message', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_message(
    id: int,
    name: str = None,
    description: str = None,
    channels: list[MessageChannelInput] = None,
    category: int = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing message.

    Args:
        name: Optional. Message name. Leave unset to keep unchanged.
        description: Optional. Message description. Leave unset to keep unchanged.
        channels: Optional. List of message channels. Leave unset to keep unchanged. Each item is an object with:
            Example — [{"channel": "email", "channelId": 1, "isEnabled": true, "channelName": "Email"}]
            - channel (str): Channel name.
            - channelId (int): Channel-specific entity ID.
            - isEnabled (bool): Whether enabled.
            - channelName (str): Channel display name.
        category: Optional. Category ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if channels is not None:
        payload["channels"] = {item.channel: {k: v for k, v in item.model_dump(exclude_none=True).items() if k != "channelName" or v} for item in channels}
    if category is not None:
        payload['category'] = category
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/messages/{id}/edit", get_user_token(), payload=payload, common_key='message', wrapper_key='message', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Message By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_message_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a message by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/messages/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Notifications', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_notifications(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all notifications records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/notifications"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='notification', wrapper_key='notifications', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Notification By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_notification_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single notification by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/notifications/{id}", get_user_token(), common_key='notification', wrapper_key='notification', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Notification', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_notification(
    name: str,
    heading: str,
    message: str,
    url: str = '',
    language: str = '',
    category: int = 0,
    button: str = '',
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new notification.

    Args:
        name: Notification name.
        heading: Notification heading.
        message: Notification message body.
        url: Notification URL. Defaults to "".
        language: Language code. Defaults to "".
        category: Category ID. Defaults to 0.
        button: Button label. Defaults to "".
        isPublished: Whether published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['heading'] = heading
    payload['message'] = message
    if url:
        payload['url'] = url
    if language:
        payload['language'] = language
    if category:
        payload['category'] = category
    if button:
        payload['button'] = button
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/notifications/new", get_user_token(), payload=payload, common_key='notification', wrapper_key='notification', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Notification', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_notification(
    id: int,
    name: str = None,
    heading: str = None,
    message: str = None,
    url: str = None,
    language: str = None,
    category: int = None,
    button: str = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing notification.

    Args:
        name: Optional. Notification name. Leave unset to keep unchanged.
        heading: Optional. Notification heading. Leave unset to keep unchanged.
        message: Optional. Notification message body. Leave unset to keep unchanged.
        url: Optional. Notification URL. Leave unset to keep unchanged.
        language: Optional. Language code. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        button: Optional. Button label. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if heading is not None:
        payload['heading'] = heading
    if message is not None:
        payload['message'] = message
    if url is not None:
        payload['url'] = url
    if language is not None:
        payload['language'] = language
    if category is not None:
        payload['category'] = category
    if button is not None:
        payload['button'] = button
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/notifications/{id}/edit", get_user_token(), payload=payload, common_key='notification', wrapper_key='notification', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Notification By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_notification_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a notification by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/notifications/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Devices', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_devices(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all devices records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/devices"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='device', wrapper_key='devices', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Device By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_device_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single device by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/devices/{id}", get_user_token(), common_key='device', wrapper_key='device', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Device', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_device(
    lead: int,
    device: str,
    deviceBrand: str,
    deviceModel: str,
    deviceOsName: str,
    deviceOsShortName: str = '',
    deviceOsVersion: str = '',
    deviceOsPlatform: str = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new device.

    Args:
        lead: Contact ID.
        device: Device name.
        deviceBrand: Device brand.
        deviceModel: Device model.
        deviceOsName: Device OS name.
        deviceOsShortName: Device OS short name. Defaults to "".
        deviceOsVersion: Device OS version. Defaults to "".
        deviceOsPlatform: Device OS platform. Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['lead'] = lead
    payload['device'] = device
    payload['deviceBrand'] = deviceBrand
    payload['deviceModel'] = deviceModel
    payload['deviceOsName'] = deviceOsName
    if deviceOsShortName:
        payload['deviceOsShortName'] = deviceOsShortName
    if deviceOsVersion:
        payload['deviceOsVersion'] = deviceOsVersion
    if deviceOsPlatform:
        payload['deviceOsPlatform'] = deviceOsPlatform
    return await get_client().call_tool("POST", "/api/devices/new", get_user_token(), payload=payload, common_key='device', wrapper_key='device', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Device', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_device(
    id: int,
    lead: int = None,
    device: str = None,
    deviceBrand: str = None,
    deviceModel: str = None,
    deviceOsName: str = None,
    deviceOsShortName: str = None,
    deviceOsVersion: str = None,
    deviceOsPlatform: str = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing device.

    Args:
        lead: Optional. Contact ID. Leave unset to keep unchanged.
        device: Optional. Device name. Leave unset to keep unchanged.
        deviceBrand: Optional. Device brand. Leave unset to keep unchanged.
        deviceModel: Optional. Device model. Leave unset to keep unchanged.
        deviceOsName: Optional. Device OS name. Leave unset to keep unchanged.
        deviceOsShortName: Optional. Device OS short name. Leave unset to keep unchanged.
        deviceOsVersion: Optional. Device OS version. Leave unset to keep unchanged.
        deviceOsPlatform: Optional. Device OS platform. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if lead is not None:
        payload['lead'] = lead
    if device is not None:
        payload['device'] = device
    if deviceBrand is not None:
        payload['deviceBrand'] = deviceBrand
    if deviceModel is not None:
        payload['deviceModel'] = deviceModel
    if deviceOsName is not None:
        payload['deviceOsName'] = deviceOsName
    if deviceOsShortName is not None:
        payload['deviceOsShortName'] = deviceOsShortName
    if deviceOsVersion is not None:
        payload['deviceOsVersion'] = deviceOsVersion
    if deviceOsPlatform is not None:
        payload['deviceOsPlatform'] = deviceOsPlatform
    return await get_client().call_tool("PATCH", f"/api/devices/{id}/edit", get_user_token(), payload=payload, common_key='device', wrapper_key='device', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Device By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_device_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a device by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/devices/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Focus', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_focus(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all focus records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/focus"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='focus', wrapper_key='focus', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Focus By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_focus_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single focus by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/focus/{id}", get_user_token(), common_key='focus', wrapper_key='focus', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Focus', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_focus(
    name: str,
    description: str,
    type: str,
    website: str,
    style: str = 'bar',
    html: str = '',
    htmlMode: str = '',
    editor: str = '',
    category: int = 0,
    isPublished: bool = True,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new focus.

    Args:
        name: Focus item name.
        description: Focus item description.
        type: Focus type.
        website: Website URL.
        style: Focus style. Defaults to "bar".
        html: Focus HTML. Defaults to "".
        htmlMode: HTML mode. Defaults to "".
        editor: Editor content. Defaults to "".
        category: Category ID. Defaults to 0.
        isPublished: Whether published. Defaults to True.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['name'] = name
    payload['description'] = description
    payload['type'] = type
    payload['website'] = website
    if style:
        payload['style'] = style
    if html:
        payload['html'] = html
    if htmlMode:
        payload['htmlMode'] = htmlMode
    if editor:
        payload['editor'] = editor
    if category:
        payload['category'] = category
    if isPublished:
        payload['isPublished'] = isPublished
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/focus/new", get_user_token(), payload=payload, common_key='focus', wrapper_key='focus', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Focus', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_focus(
    id: int,
    name: str = None,
    description: str = None,
    type: str = None,
    website: str = None,
    style: str = None,
    html: str = None,
    htmlMode: str = None,
    editor: str = None,
    category: int = None,
    isPublished: bool = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing focus.

    Args:
        name: Optional. Focus item name. Leave unset to keep unchanged.
        description: Optional. Focus item description. Leave unset to keep unchanged.
        type: Optional. Focus type. Leave unset to keep unchanged.
        website: Optional. Website URL. Leave unset to keep unchanged.
        style: Optional. Focus style. Leave unset to keep unchanged.
        html: Optional. Focus HTML. Leave unset to keep unchanged.
        htmlMode: Optional. HTML mode. Leave unset to keep unchanged.
        editor: Optional. Editor content. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        isPublished: Optional. Whether published. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if name is not None:
        payload['name'] = name
    if description is not None:
        payload['description'] = description
    if type is not None:
        payload['type'] = type
    if website is not None:
        payload['website'] = website
    if style is not None:
        payload['style'] = style
    if html is not None:
        payload['html'] = html
    if htmlMode is not None:
        payload['htmlMode'] = htmlMode
    if editor is not None:
        payload['editor'] = editor
    if category is not None:
        payload['category'] = category
    if isPublished is not None:
        payload['isPublished'] = isPublished
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/focus/{id}/edit", get_user_token(), payload=payload, common_key='focus', wrapper_key='focus', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Focus By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_focus_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a focus by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/focus/{id}/delete", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Contact Categories', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_contact_categories(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all contact_categories records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/v2/contactcategories"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='contact_category', wrapper_key='member', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Category By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_category_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single contact category by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/v2/contactcategories/{id}", get_user_token(), common_key='contact_category', wrapper_key='contactcategory', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Contact Category', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_contact_category(
    category: int,
    lead: int,
    manuallyRemoved: bool = False,
    manuallyAdded: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new contact category.

    Args:
        category: Category ID.
        lead: Contact ID.
        manuallyRemoved: Whether manually removed. Defaults to False.
        manuallyAdded: Whether manually added. Defaults to False.
    """
    payload: dict[str, Any] = {}
    payload['category'] = f"/api/v2/categories/{category}"
    payload['lead'] = f"/api/v2/contacts/{lead}"
    if manuallyRemoved:
        payload['manuallyRemoved'] = manuallyRemoved
    if manuallyAdded:
        payload['manuallyAdded'] = manuallyAdded
    payload["dateAdded"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).replace(microsecond=0).isoformat()
    return await get_client().call_tool("POST", "/api/v2/contactcategories", get_user_token(), payload=payload, common_key='contact_category', wrapper_key='contactcategory', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Contact Category', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_contact_category(
    id: int,
    category: int = None,
    lead: int = None,
    manuallyRemoved: bool = None,
    manuallyAdded: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing contact category.

    Args:
        category: Optional. Category ID. Leave unset to keep unchanged.
        lead: Optional. Contact ID. Leave unset to keep unchanged.
        manuallyRemoved: Optional. Whether manually removed. Leave unset to keep unchanged.
        manuallyAdded: Optional. Whether manually added. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if category is not None:
        payload['category'] = f"/api/v2/categories/{category}"
    if lead is not None:
        payload['lead'] = f"/api/v2/contacts/{lead}"
    if manuallyRemoved is not None:
        payload['manuallyRemoved'] = manuallyRemoved
    if manuallyAdded is not None:
        payload['manuallyAdded'] = manuallyAdded
    return await get_client().call_tool("PATCH", f"/api/v2/contactcategories/{id}", get_user_token(), payload=payload, common_key='contact_category', wrapper_key='contactcategory', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Replace Contact Category', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def replace_contact_category(
    id: int,
    category: int = None,
    lead: int = None,
    manuallyRemoved: bool = None,
    manuallyAdded: bool = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Replace an existing contact category using PUT.

    Args:
        category: Optional. Category ID. Leave unset to keep unchanged.
        lead: Optional. Contact ID. Leave unset to keep unchanged.
        manuallyRemoved: Optional. Whether manually removed. Leave unset to keep unchanged.
        manuallyAdded: Optional. Whether manually added. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if category is not None:
        payload['category'] = f"/api/v2/categories/{category}"
    if lead is not None:
        payload['lead'] = f"/api/v2/contacts/{lead}"
    if manuallyRemoved is not None:
        payload['manuallyRemoved'] = manuallyRemoved
    if manuallyAdded is not None:
        payload['manuallyAdded'] = manuallyAdded
    payload['dateAdded'] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).replace(microsecond=0).isoformat()
    return await get_client().call_tool("PUT", f"/api/v2/contactcategories/{id}", get_user_token(), payload=payload, common_key='contact_category', wrapper_key='contactcategory', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Contact Category By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_contact_category_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a contact category by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/v2/contactcategories/{id}", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Monitorings', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_monitorings(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all monitorings records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/v2/monitorings"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='monitoring', wrapper_key='member', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Monitoring By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_monitoring_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single monitoring by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/v2/monitorings/{id}", get_user_token(), common_key='monitoring', wrapper_key='monitoring', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Create Monitoring', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def create_monitoring(
    title: str,
    description: str,
    category: int,
    lists: list[int],
    networkType: str,
    properties_json: str = '',
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Create a new monitoring.

    Args:
        title: Monitoring title.
        description: Monitoring description.
        category: Category ID.
        lists: Segment IDs.
        networkType: Network type.
        properties_json: Optional JSON object of properties. Defaults to "".
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    payload: dict[str, Any] = {}
    payload['title'] = title
    payload['description'] = description
    payload['category'] = f"/api/v2/categories/{category}"
    payload['lists'] = [f"/api/v2/segments/{item}" for item in lists]
    payload['networkType'] = networkType
    if properties_json:
        payload["properties"] = json.loads(properties_json)
    if publishUp:
        payload['publishUp'] = publishUp
    if publishDown:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("POST", "/api/v2/monitorings", get_user_token(), payload=payload, common_key='monitoring', wrapper_key='monitoring', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Monitoring', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_monitoring(
    id: int,
    title: str = None,
    description: str = None,
    category: int = None,
    lists: list[int] = None,
    networkType: str = None,
    properties_json: str = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Update an existing monitoring.

    Args:
        title: Optional. Monitoring title. Leave unset to keep unchanged.
        description: Optional. Monitoring description. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        lists: Optional. Segment IDs. Leave unset to keep unchanged.
        networkType: Optional. Network type. Leave unset to keep unchanged.
        properties_json: Optional. Optional JSON object of properties. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if title is not None:
        payload['title'] = title
    if description is not None:
        payload['description'] = description
    if category is not None:
        payload['category'] = f"/api/v2/categories/{category}"
    if lists is not None:
        payload['lists'] = [f"/api/v2/segments/{item}" for item in lists]
    if networkType is not None:
        payload['networkType'] = networkType
    if properties_json:
        payload["properties"] = json.loads(properties_json)
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PATCH", f"/api/v2/monitorings/{id}", get_user_token(), payload=payload, common_key='monitoring', wrapper_key='monitoring', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Replace Monitoring', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def replace_monitoring(
    id: int,
    title: str = None,
    description: str = None,
    category: int = None,
    lists: list[int] = None,
    networkType: str = None,
    properties_json: str = None,
    publishUp: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    publishDown: Annotated[str, BeforeValidator(validate_iso_datetime)] = None,
    ctx: Context = None,
) -> dict[str, Any]:
    """Replace an existing monitoring using PUT.

    Args:
        title: Optional. Monitoring title. Leave unset to keep unchanged.
        description: Optional. Monitoring description. Leave unset to keep unchanged.
        category: Optional. Category ID. Leave unset to keep unchanged.
        lists: Optional. Segment IDs. Leave unset to keep unchanged.
        networkType: Optional. Network type. Leave unset to keep unchanged.
        properties_json: Optional. Optional JSON object of properties. Leave unset to keep unchanged.
        publishUp: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        publishDown: ISO 8601 format (2026-06-22T15:00:00-04:00). Optional. Leave unset to keep unchanged.
        id: The unique ID of the record.
    """
    payload: dict[str, Any] = {}
    if title is not None:
        payload['title'] = title
    if description is not None:
        payload['description'] = description
    if category is not None:
        payload['category'] = f"/api/v2/categories/{category}"
    if lists is not None:
        payload['lists'] = [f"/api/v2/segments/{item}" for item in lists]
    if networkType is not None:
        payload['networkType'] = networkType
    if properties_json:
        payload["properties"] = json.loads(properties_json)
    if publishUp is not None:
        payload['publishUp'] = publishUp
    if publishDown is not None:
        payload['publishDown'] = publishDown
    return await get_client().call_tool("PUT", f"/api/v2/monitorings/{id}", get_user_token(), payload=payload, common_key='monitoring', wrapper_key='monitoring', include_all_fields=ALLOW_ALL_AGGREGATE, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Monitoring By Id', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def delete_monitoring_by_id(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete a monitoring by ID.

    Args:
        id: The unique ID of the record to delete.
    """
    await get_client().call_tool("DELETE", f"/api/v2/monitorings/{id}", get_user_token(), filter_response=False)
    return {"deleted": True, "id": id}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Campaign Events', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_campaign_events(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all campaign_events records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    path = "/api/campaigns/events"
    data = await get_client().call_tool(
        "GET", path, get_user_token(),
        common_key='campaign_event', wrapper_key='events', list_mode=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Campaign Event By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_campaign_event_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single campaign event by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/campaigns/events/{id}", get_user_token(), common_key='campaign_event', wrapper_key='event', include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List Contact Owners', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_contact_owners(
    filter: str = '',
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List Contact Owners.

    Args:
        filter: Filter text. Defaults to "".
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = '/api/contacts/list/owners'
    params: dict[str, Any] = {}
    params['filter'] = filter
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='user',
        wrapper_key='users',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List Contact Fields', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_contact_fields(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List Contact Fields.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = '/api/contacts/list/fields'
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='field',
        wrapper_key='fields',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Notes', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_notes(
    id: int,
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Notes.

    Args:
        id: Contact ID..
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{id}/notes"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='note',
        wrapper_key='notes',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Devices', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_devices(
    id: int,
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Devices.

    Args:
        id: Contact ID..
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{id}/devices"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='device',
        wrapper_key='devices',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Segments', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_segments(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Segments.

    Args:
        id: Contact ID..
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{id}/segments"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='segment',
        wrapper_key='lists',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Companies', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_companies(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Companies.

    Args:
        id: Contact ID..
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{id}/companies"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='company',
        wrapper_key='companies',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Campaigns', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_campaigns(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Campaigns.

    Args:
        id: Contact ID..
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{id}/campaigns"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='campaign',
        wrapper_key='campaigns',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Activity', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_activity(
    id: int,
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Activity.

    Args:
        id: Contact ID..
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{id}/activity"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='activity',
        wrapper_key='events',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get All Contacts Activity', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_all_contacts_activity(
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get All Contacts Activity.

    Args:
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = '/api/contacts/activity'
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='activity',
        wrapper_key='events',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List Contact Segments', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_contact_segments(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List Contact Segments.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = '/api/contacts/list/segments'
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='segment',
        wrapper_key='lists',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Add Contact DNC', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def add_contact_dnc(
    id: int,
    channel: str,
    reason: int = 3,
    comments: str = '',
    channel_id: int = 0,
    ctx: Context = None,
) -> dict[str, Any]:
    """Add Contact DNC.

    Args:
        channel: Channel, such as email or sms..
        id: Contact ID..
        reason: DNC reason code. Defaults to 3.
        comments: DNC comments. Defaults to "".
        channel_id: Channel-specific ID. Defaults to 0.
    """
    url_path = f"/api/contacts/{id}/dnc/{channel}/add"
    payload: dict[str, Any] = {}
    payload['reason'] = reason
    payload['comments'] = comments
    if channel_id:
        payload["channelId"] = channel_id
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        payload=payload,
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Remove Contact DNC', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def remove_contact_dnc(
    id: int,
    channel: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Remove Contact DNC.

    Args:
        channel: Channel..
        id: Contact ID..
    """
    url_path = f"/api/contacts/{id}/dnc/{channel}/remove"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Add Contact UTM', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def add_contact_utm(
    id: int,
    utm_campaign: str = '',
    utm_content: str = '',
    utm_medium: str = '',
    utm_source: str = '',
    utm_term: str = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Add Contact UTM.

    Args:
        id: Contact ID..
        utm_campaign: UTM campaign. Defaults to "".
        utm_content: UTM content. Defaults to "".
        utm_medium: UTM medium. Defaults to "".
        utm_source: UTM source. Defaults to "".
        utm_term: UTM term. Defaults to "".
    """
    url_path = f"/api/contacts/{id}/utm/add"
    payload: dict[str, Any] = {}
    payload['utm_campaign'] = utm_campaign
    payload['utm_content'] = utm_content
    payload['utm_medium'] = utm_medium
    payload['utm_source'] = utm_source
    payload['utm_term'] = utm_term
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        payload=payload,
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Remove Contact UTM', readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
)
async def remove_contact_utm(
    id: int,
    utmid: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Remove Contact UTM.

    Args:
        utmid: UTM tag ID..
        id: Contact ID..
    """
    url_path = f"/api/contacts/{id}/utm/{utmid}/remove"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Add Contact To Company', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def add_contact_to_company(
    company_id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Add Contact To Company.

    Args:
        contact_id: Contact ID..
        company_id: Company ID..
    """
    url_path = f"/api/companies/{company_id}/contact/{contact_id}/add"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Remove Contact From Company', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def remove_contact_from_company(
    company_id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Remove Contact From Company.

    Args:
        contact_id: Contact ID..
        company_id: Company ID..
    """
    url_path = f"/api/companies/{company_id}/contact/{contact_id}/remove"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Batch Add Contacts To Company', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def batch_add_contacts_to_company(
    company_id: int,
    contact_ids: list[int],
    ctx: Context = None,
) -> dict[str, Any]:
    """Batch Add Contacts To Company.

    Args:
        company_id: Company ID.
        contact_ids: Contact IDs.
    """
    results: list[Any] = []
    for contact_id in contact_ids:
        url_path = f"/api/companies/{company_id}/contact/{contact_id}/add"
        data = await get_client().call_tool(
            "POST",
            url_path,
            get_user_token(),
            common_key=None,
            wrapper_key=None,
            list_mode=False,
            filter_response=False,
            common_fields=COMMON_FIELDS,
        )
        results.append(data if isinstance(data, dict) else {"result": data})
    return {"results": results}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Add Contact To Segment', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def add_contact_to_segment(
    id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Add Contact To Segment.

    Args:
        contact_id: Contact ID..
        id: Segment ID..
    """
    url_path = f"/api/segments/{id}/contact/{contact_id}/add"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Remove Contact From Segment', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def remove_contact_from_segment(
    id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Remove Contact From Segment.

    Args:
        contact_id: Contact ID..
        id: Segment ID..
    """
    url_path = f"/api/segments/{id}/contact/{contact_id}/remove"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Add Contacts To Segment', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def add_contacts_to_segment(
    id: int,
    contact_ids: list[int],
    ctx: Context = None,
) -> dict[str, Any]:
    """Add Contacts To Segment.

    Args:
        id: Segment ID..
        contact_ids: Contact IDs.
    """
    url_path = f"/api/segments/{id}/contacts/add"
    payload: dict[str, Any] = {}
    payload['contact_ids'] = contact_ids
    payload["ids"] = contact_ids
    payload.pop("contact_ids", None)
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        payload=payload,
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Add Contact To Campaign', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def add_contact_to_campaign(
    id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Add Contact To Campaign.

    Args:
        contact_id: Contact ID..
        id: Campaign ID..
    """
    url_path = f"/api/campaigns/{id}/contact/{contact_id}/add"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Remove Contact From Campaign', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def remove_contact_from_campaign(
    id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Remove Contact From Campaign.

    Args:
        contact_id: Contact ID..
        id: Campaign ID..
    """
    url_path = f"/api/campaigns/{id}/contact/{contact_id}/remove"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Campaign Contacts', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_campaign_contacts(
    id: int,
    limit: int = 100,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Campaign Contacts.

    Args:
        id: Campaign ID..
        limit: Maximum results. Defaults to 100.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/campaigns/{id}/contacts"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='campaign_contact',
        wrapper_key='contacts',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Clone Campaign', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def clone_campaign(
    campaign_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Clone Campaign.

    Args:
        campaign_id: Campaign ID to clone..
    """
    url_path = f"/api/campaigns/clone/{campaign_id}"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key='campaign',
        wrapper_key='campaign',
        list_mode=False,
        filter_response=True,
        include_all_fields=ALLOW_ALL_AGGREGATE,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Export Campaign', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def export_campaign(
    campaign_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Export Campaign.

    Args:
        campaign_id: Campaign ID to export..
    """
    url_path = f"/api/campaigns/export/{campaign_id}"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Import Campaign', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def import_campaign(
    campaign_json: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Import Campaign.

    Args:
        campaign_json: JSON array of campaign export data.
    """
    url_path = '/api/campaigns/import'
    payload: dict[str, Any] = {}
    payload['campaign_json'] = campaign_json
    payload = json.loads(campaign_json)
    if isinstance(payload, dict) and "result" in payload:
        payload = payload["result"]
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        payload=payload,
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Campaign Events', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_campaign_events(
    contact_id: int,
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Campaign Events.

    Args:
        contact_id: Contact ID..
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/campaigns/events/contact/{contact_id}"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='campaign_event_log',
        wrapper_key='events',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Campaign Events For Campaign', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_campaign_events_for_campaign(
    campaign_id: int,
    contact_id: int,
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Campaign Events For Campaign.

    Args:
        contact_id: Contact ID..
        campaign_id: Campaign ID..
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/campaigns/{campaign_id}/events/contact/{contact_id}"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='campaign_event_log',
        wrapper_key='events',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Update Contact Campaign Event', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def update_contact_campaign_event(
    event_id: int,
    contact_id: int,
    date_triggered: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    trigger_date: Annotated[str, BeforeValidator(validate_iso_datetime)] = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Update Contact Campaign Event.

    Args:
        contact_id: Contact ID..
        event_id: Campaign event ID..
        date_triggered: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
        trigger_date: ISO 8601 format (2026-06-22T15:00:00-04:00). Defaults to "".
    """
    url_path = f"/api/campaigns/events/{event_id}/contact/{contact_id}/edit"
    payload: dict[str, Any] = {}
    payload['date_triggered'] = date_triggered
    payload['trigger_date'] = trigger_date
    payload["dateTriggered"] = date_triggered
    if trigger_date:
        payload["triggerDate"] = trigger_date
    payload.pop("date_triggered", None)
    payload.pop("trigger_date", None)
    data = await get_client().call_tool(
        "PUT",
        url_path,
        get_user_token(),
        payload=payload,
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        include_all_fields=ALLOW_ALL_AGGREGATE,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Send Email', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)
)
async def send_email(
    id: int,
    lists: list[int] = [],
    limit: int = 0,
    batch: int = 0,
    ctx: Context = None,
) -> dict[str, Any]:
    """Send Email.

    Sends the email via the backend's configured SMTP transport (outbound
    external delivery outside the Mautic API).

    Args:
        id: Email ID..
        lists: Segment IDs. Defaults to [].
        limit: Maximum recipients. Defaults to 0.
        batch: Batch size. Defaults to 0.
    """
    url_path = f"/api/emails/{id}/send"
    payload: dict[str, Any] = {}
    payload['lists'] = lists
    payload['limit'] = limit
    payload['batch'] = batch
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        payload=payload,
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Send Email To Contact', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)
)
async def send_email_to_contact(
    id: int,
    contact_id: int,
    asset_attachments: list[int] = [],
    tokens_json: str = '',
    ctx: Context = None,
) -> dict[str, Any]:
    """Send Email To Contact.

    Sends the email to the contact via the backend's configured SMTP transport
    (outbound external delivery outside the Mautic API).

    Args:
        contact_id: Contact ID..
        id: Email ID..
        asset_attachments: Asset IDs to attach. Defaults to [].
        tokens_json: Optional JSON object of token replacements. Defaults to "".
    """
    url_path = f"/api/emails/{id}/contact/{contact_id}/send"
    payload: dict[str, Any] = {}
    payload['asset_attachments'] = asset_attachments
    payload['tokens_json'] = tokens_json
    payload["assetAttachments"] = asset_attachments
    if tokens_json:
        payload["tokens"] = json.loads(tokens_json)
    payload.pop("asset_attachments", None)
    payload.pop("tokens_json", None)
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        payload=payload,
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Reply To Email', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)
)
async def reply_to_email(
    tracking_hash: str,
    ctx: Context = None,
) -> dict[str, Any]:
    """Reply To Email.

    Sends the reply via the backend's configured SMTP transport (outbound
    external delivery outside the Mautic API).

    Args:
        tracking_hash: Email tracking hash..
    """
    url_path = f"/api/emails/reply/{tracking_hash}"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Form Fields', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_form_fields(
    form_id: int,
    fields: list[int],
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete Form Fields.

    Args:
        form_id: Form ID..
        fields: Form field IDs to delete.
    """
    url_path = f"/api/forms/{form_id}/fields/delete"
    params: dict[str, Any] = {}
    if fields:
        params['fields[]'] = fields
    data = await get_client().call_tool(
        "DELETE",
        url_path,
        get_user_token(),
        params=params,
        common_key='form',
        wrapper_key='form',
        list_mode=False,
        filter_response=True,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Form Actions', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_form_actions(
    form_id: int,
    actions: list[int],
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete Form Actions.

    Args:
        form_id: Form ID..
        actions: Form action IDs to delete.
    """
    url_path = f"/api/forms/{form_id}/actions/delete"
    params: dict[str, Any] = {}
    if actions:
        params['actions[]'] = actions
    data = await get_client().call_tool(
        "DELETE",
        url_path,
        get_user_token(),
        params=params,
        common_key='form',
        wrapper_key='form',
        list_mode=False,
        filter_response=True,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List Form Submissions', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_form_submissions(
    form_id: int,
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List Form Submissions.

    Args:
        form_id: Form ID..
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/forms/{form_id}/submissions"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='submission',
        wrapper_key='submissions',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Form Submissions', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_form_submissions(
    form_id: int,
    contact_id: int,
    limit: int = 50,
    start: int = 0,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Form Submissions.

    Args:
        contact_id: Contact ID..
        form_id: Form ID..
        limit: Maximum results. Defaults to 50.
        start: Start offset. Defaults to 0.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/forms/{form_id}/submissions/contact/{contact_id}"
    params: dict[str, Any] = {}
    params['limit'] = limit
    params['start'] = start
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        params=params,
        common_key='submission',
        wrapper_key='submissions',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Form Submission', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_form_submission(
    form_id: int,
    submission_id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Form Submission.

    Args:
        submission_id: Submission ID..
        form_id: Form ID..
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/forms/{form_id}/submissions/{submission_id}"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='submission',
        wrapper_key='submission',
        list_mode=False,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List Point Action Types', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_point_action_types(
    ctx: Context = None,
) -> dict[str, Any]:
    """List Point Action Types.
    """
    url_path = '/api/points/actions/types'
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Adjust Contact Points', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def adjust_contact_points(
    lead_id: int,
    operator: str,
    delta: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Adjust Contact Points.

    Args:
        delta: Point delta..
        operator: Point operator, such as plus, minus, times, divide, or set..
        lead_id: Contact ID..
    """
    url_path = f"/api/contacts/{lead_id}/points/{operator}/{delta}"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Point Groups', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_point_groups(
    contact_id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Point Groups.

    Args:
        contact_id: Contact ID..
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{contact_id}/points/groups"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='point_group',
        wrapper_key='groups',
        list_mode=True,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Contact Point Group', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_contact_point_group(
    contact_id: int,
    group_id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Contact Point Group.

    Args:
        group_id: Point group ID..
        contact_id: Contact ID..
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = f"/api/contacts/{contact_id}/points/groups/{group_id}"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='point_group_score',
        wrapper_key=None,
        list_mode=False,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Adjust Contact Point Group', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
)
async def adjust_contact_point_group(
    contact_id: int,
    group_id: int,
    operator: str,
    value: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Adjust Contact Point Group.

    Args:
        value: Point value..
        operator: Point operator..
        group_id: Point group ID..
        contact_id: Contact ID..
    """
    url_path = f"/api/contacts/{contact_id}/points/groups/{group_id}/{operator}/{value}"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List Point Trigger Event Types', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_point_trigger_event_types(
    ctx: Context = None,
) -> dict[str, Any]:
    """List Point Trigger Event Types.
    """
    url_path = '/api/points/triggers/events/types'
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'advanced', 'mautic'}, annotations=ToolAnnotations(title='Delete Point Trigger Events', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def delete_point_trigger_events(
    trigger_id: int,
    events: list[int],
    ctx: Context = None,
) -> dict[str, Any]:
    """Delete Point Trigger Events.

    Args:
        trigger_id: Trigger ID..
        events: Trigger event IDs to delete.
    """
    url_path = f"/api/points/triggers/{trigger_id}/events/delete"
    params: dict[str, Any] = {}
    if events:
        params['events[]'] = events
    data = await get_client().call_tool(
        "DELETE",
        url_path,
        get_user_token(),
        params=params,
        common_key='trigger',
        wrapper_key='trigger',
        list_mode=False,
        filter_response=True,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Send SMS To Contact', readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)
)
async def send_sms_to_contact(
    id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Send SMS To Contact.

    Sends the SMS via the backend's configured SMS gateway (outbound external
    delivery outside the Mautic API).

    Args:
        contact_id: Contact ID..
        id: SMS ID..
    """
    url_path = f"/api/smses/{id}/contact/{contact_id}/send"
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Add Contact To Stage', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def add_contact_to_stage(
    id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Add Contact To Stage.

    Args:
        contact_id: Contact ID..
        id: Stage ID..
    """
    url_path = f"/api/stages/{id}/contact/{contact_id}/add"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Remove Contact From Stage', readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False)
)
async def remove_contact_from_stage(
    id: int,
    contact_id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Remove Contact From Stage.

    Args:
        contact_id: Contact ID..
        id: Stage ID..
    """
    url_path = f"/api/stages/{id}/contact/{contact_id}/remove"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Current User', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_current_user(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Current User.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    url_path = '/api/users/self'
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key='user',
        wrapper_key=None,
        list_mode=False,
        filter_response=True,
        include_all_fields=include_all_fields,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Webhook Triggers', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_webhook_triggers(
    ctx: Context = None,
) -> dict[str, Any]:
    """Get Webhook Triggers.
    """
    url_path = '/api/hooks/triggers'
    data = await get_client().call_tool(
        "GET",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'primary', 'mautic'}, annotations=ToolAnnotations(title='Generate Focus JS', readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def generate_focus_js(
    id: int,
    ctx: Context = None,
) -> dict[str, Any]:
    """Generate Focus JS.

    Args:
        id: Focus item ID..
    """
    url_path = f"/api/focus/{id}/js"
    data = await get_client().call_tool(
        "POST",
        url_path,
        get_user_token(),
        common_key=None,
        wrapper_key=None,
        list_mode=False,
        filter_response=False,
        common_fields=COMMON_FIELDS,
    )
    return data if isinstance(data, dict) else {"result": data}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Downloads', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_downloads(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all downloads records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().call_tool("GET", "/api/v2/downloads", get_user_token(), common_key='download', wrapper_key="member", list_mode=True, include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False, common_fields=COMMON_FIELDS)
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Download By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_download_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single download by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/v2/downloads/{id}", get_user_token(), common_key='download', wrapper_key=None, include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='List All Ip Addresses', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def list_all_ip_addresses(
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """List all ip_addresses records.

    Args:
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    data = await get_client().call_tool("GET", "/api/v2/ip_addresses", get_user_token(), common_key='ip_address', wrapper_key="member", list_mode=True, include_all_fields=include_all_fields if ALLOW_ALL_AGGREGATE else False, common_fields=COMMON_FIELDS)
    return {"items": json_to_toon(data)}


@mcp.tool(
    tags={'basic', 'mautic'}, annotations=ToolAnnotations(title='Get Ip Address By Id', readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
)
async def get_ip_address_by_id(
    id: int,
    include_all_fields: bool = False,
    ctx: Context = None,
) -> dict[str, Any]:
    """Get a single ip address by ID.

    Args:
        id: The unique ID of the record.
        include_all_fields: Default False (common fields only). Set True for all fields.
    """
    return await get_client().call_tool("GET", f"/api/v2/ip_addresses/{id}", get_user_token(), common_key='ip_address', wrapper_key=None, include_all_fields=include_all_fields, common_fields=COMMON_FIELDS)



def main():
    """Run the Mautic MCP server."""
    if not os.getenv("MAUTIC_BASE_URL"):
        print("ERROR: MAUTIC_BASE_URL environment variable is required", file=sys.stderr)
        print("Example: export MAUTIC_BASE_URL=http://mautic-app", file=sys.stderr)
        sys.exit(1)
    port_env = os.getenv("MCP_SERVER_PORT")
    if not port_env:
        print("ERROR: MCP_SERVER_PORT environment variable is required", file=sys.stderr)
        print("Example: export MCP_SERVER_PORT=9585", file=sys.stderr)
        sys.exit(1)
    host = "0.0.0.0"
    port = int(port_env)
    path = "/mcp"
    if IS_STATEFUL:
        app = mcp.http_app(path=path)
    else:
        app = mcp.http_app(path=path, stateless_http=True)
    app = AuthMiddleware(app)
    print(f"Starting Mautic MCP server on http://{host}:{port}{path}")
    import uvicorn
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
