# Mautic MCP Multitenant Proxy Server

This repository contains a Model Context Protocol (MCP) server that acts
as a secure, multi-tenant proxy between an AI Assistant and the
Mautic backend API. It exposes **198 MCP tools** covering **28 resource domains**
with full CRUD, actions, lookup, and system operations.

## ✨ Features

- **🔑 Identity Passthrough** — Extracts the `Authorization: Bearer <token>`
  header from incoming HTTP requests and forwards it to the Mautic
  API without server-side authentication.
- **👥 Multi-Tenancy** — Uses Python `contextvars` to maintain thread-safe
  user identity isolation, ensuring all AI-driven actions are scoped to
  the authenticated user's permissions.
- **📊 Full Mautic Coverage** — 198 tools mapped to Mautic
  API endpoints across 28 resource domains.
- **⚡ TOON Optimization** — Bulk list responses are automatically compressed
  using TOON (Token-Optimized Object Notation) to reduce token consumption
  and maximize context window efficiency.
- **🚀 Efficient Gets** — GET responses return only commonly used fields by
  default. Full objects are available via an `include_all_fields` flag.
- **🧪 Comprehensive Testing** — 234 automated tests covering all tool domains,
  run via the test runner pipeline.
- **🏷️ Tool Annotations** — All tools expose standard MCP ToolAnnotations hints
  (readOnlyHint, destructiveHint, idempotentHint, openWorldHint). The tags field carries
  grouping metadata (basic/primary/advanced + mautic).

## 🔧 Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `MAUTIC_BASE_URL` | Yes | Docker-internal URL of the Mautic API (e.g. `http://mautic-app`) |
| `MCP_SERVER_PORT` | Yes | Port number the MCP server listens on |
| `ALLOW_ALL_AGGREGATE` | No | When `true`, aggregate listing tools honor the `include_all_fields` parameter. When `false` (default), the parameter is silently forced to `False` for aggregate list operations. |
| `IS_STATEFUL` | No | When `true`, uses stateful Streamable HTTP with session tracking. When `false` (default), uses stateless mode. |
| `MAUTIC_PUBLIC_URL` | No | External-facing URL of your Mautic instance (e.g. `https://mautic.example.com`). Used for the outbound `Host` header and to replace internal URLs in responses. Falls back to `MAUTIC_BASE_URL` if unset. |

## 📦 Installation & Local Development

1. Ensure you have Python 3.12+ installed.
2. Install dependencies:
   ```bash
   pip install fastmcp httpx pydantic uvicorn toon-mcp-server
   ```
3. Run the server:
   ```bash
   export MAUTIC_BASE_URL=http://mautic-app
   export MAUTIC_PUBLIC_URL=https://mautic.example.com
   export MCP_SERVER_PORT=80
   python -m src.main
   ```

## 🐳 Docker Deployment

Build and run the server using Docker:

```bash
docker build -t mautic-mcp:latest .
docker run -d --name mautic-mcp \
    -e MAUTIC_BASE_URL="http://mautic-app" \
    -e MAUTIC_PUBLIC_URL="https://mautic.example.com" \
    -e MCP_SERVER_PORT=80 \
    mautic-mcp:latest
```

The MCP server serves at `http://mautic-mcp:80/mcp` (Streamable HTTP).

## ⚠️ Important Notes

- **📋 `include_all_fields`** — The `include_all_fields` parameter (available on all `get_*` and `list_*` tools) controls whether all available fields are included in responses. Defaults to `False` for performance; set to `True` only when additional fields are needed.
- **🔒 `ALLOW_ALL_AGGREGATE`** — Controls whether aggregate listing tools respect the `include_all_fields` parameter. When set to `false` (default), all aggregate list operations silently return only default fields regardless of the caller's request.
- **⚡ TOON Compression** — All bulk list responses are automatically compressed using TOON (Token-Optimized Object Notation) to reduce token consumption by 30-60%.
- **📝 Required Fields & Defaults** — Each `create_*` tool requires specific key fields (e.g. `name` for resources). All other fields default to empty strings or reasonable values.

## 🛠️ API Tool Mapping

The server implements 198 MCP tools organized into the following categories:

### 👤 Contacts (17 tools)
- `add_contact_dnc` — Add Contact DNC
- `add_contact_utm` — Add Contact UTM
- `adjust_contact_point_group` — Adjust Contact Point Group
- `adjust_contact_points` — Adjust Contact Points
- `create_contact` — Create a new contact
- `delete_contact_by_id` — Delete a contact by ID
- `get_all_contacts_activity` — Get All Contacts Activity
- `get_contact_activity` — Get Contact Activity
- `get_contact_by_id` — Get a single contact by ID
- `get_contact_devices` — Get Contact Devices
- `get_contact_point_group` — Get Contact Point Group
- `get_contact_point_groups` — Get Contact Point Groups
- `list_all_contacts` — List all contacts
- `list_contact_owners` — List Contact Owners
- `remove_contact_dnc` — Remove Contact DNC
- `remove_contact_utm` — Remove Contact UTM
- `update_contact` — Update an existing contact

### 🏢 Companies (9 tools)
- `add_contact_to_company` — Add Contact To Company
- `batch_add_contacts_to_company` — Batch Add Contacts To Company
- `create_company` — Create a new company
- `delete_company_by_id` — Delete a company by ID
- `get_company_by_id` — Get a single company by ID
- `get_contact_companies` — Get Contact Companies
- `list_all_companies` — List all companies
- `remove_contact_from_company` — Remove Contact From Company
- `update_company` — Update an existing company

### 🎯 Segments (10 tools)
- `add_contact_to_segment` — Add Contact To Segment
- `add_contacts_to_segment` — Add Contacts To Segment
- `create_segment` — Create a new segment
- `delete_segment_by_id` — Delete a segment by ID
- `get_contact_segments` — Get Contact Segments
- `get_segment_by_id` — Get a single segment by ID
- `list_all_segments` — List all segments
- `list_contact_segments` — List Contact Segments
- `remove_contact_from_segment` — Remove Contact From Segment
- `update_segment` — Update an existing segment

### 📣 Campaigns & Campaign Events (17 tools)
- `add_contact_to_campaign` — Add Contact To Campaign
- `clone_campaign` — Clone Campaign
- `create_campaign` — Create a new campaign
- `delete_campaign_by_id` — Delete a campaign by ID
- `export_campaign` — Export Campaign
- `get_campaign_by_id` — Get a single campaign by ID
- `get_campaign_contacts` — Get Campaign Contacts
- `get_campaign_event_by_id` — Get a single campaign event by ID
- `get_contact_campaign_events` — Get Contact Campaign Events
- `get_contact_campaign_events_for_campaign` — Get Contact Campaign Events For Campaign
- `get_contact_campaigns` — Get Contact Campaigns
- `import_campaign` — Import Campaign
- `list_all_campaign_events` — List all campaign events
- `list_all_campaigns` — List all campaigns
- `remove_contact_from_campaign` — Remove Contact From Campaign
- `update_campaign` — Update an existing campaign
- `update_contact_campaign_event` — Update Contact Campaign Event

### 📧 Emails (8 tools)
- `create_email` — Create a new email
- `delete_email_by_id` — Delete a email by ID
- `get_email_by_id` — Get a single email by ID
- `list_all_emails` — List all emails
- `reply_to_email` — Reply To Email
- `send_email` — Send Email
- `send_email_to_contact` — Send Email To Contact
- `update_email` — Update an existing email

### 📝 Forms & Submissions (10 tools)
- `create_form` — Create a new form
- `delete_form_actions` — Delete Form Actions
- `delete_form_by_id` — Delete a form by ID
- `delete_form_fields` — Delete Form Fields
- `get_contact_form_submissions` — Get Contact Form Submissions
- `get_form_by_id` — Get a single form by ID
- `get_form_submission` — Get Form Submission
- `list_all_forms` — List all forms
- `list_form_submissions` — List Form Submissions
- `update_form` — Update an existing form

### 📄 Pages (5 tools)
- `create_page` — Create a new page
- `delete_page_by_id` — Delete a page by ID
- `get_page_by_id` — Get a single page by ID
- `list_all_pages` — List all pages
- `update_page` — Update an existing page

### 📎 Assets (5 tools)
- `create_asset` — Create a new asset
- `delete_asset_by_id` — Delete a asset by ID
- `get_asset_by_id` — Get a single asset by ID
- `list_all_assets` — List all assets
- `update_asset` — Update an existing asset

### 🏷️ Tags (5 tools)
- `create_tag` — Create a new tag
- `delete_tag_by_id` — Delete a tag by ID
- `get_tag_by_id` — Get a single tag by ID
- `list_all_tags` — List all tags
- `update_tag` — Update an existing tag

### 🗂️ Categories (5 tools)
- `create_category` — Create a new category
- `delete_category_by_id` — Delete a category by ID
- `get_category_by_id` — Get a single category by ID
- `list_all_categories` — List all categories
- `update_category` — Update an existing category

### 🔤 Fields (6 tools)
- `create_field` — Create a new field
- `delete_field_by_id` — Delete a field by ID
- `get_field_by_id` — Get a single field by ID
- `list_all_fields` — List all fields
- `list_contact_fields` — List Contact Fields
- `update_field` — Update an existing field

### 🗒️ Notes (6 tools)
- `create_note` — Create a new note
- `delete_note_by_id` — Delete a note by ID
- `get_contact_notes` — Get Contact Notes
- `get_note_by_id` — Get a single note by ID
- `list_all_notes` — List all notes
- `update_note` — Update an existing note

### 🔔 Webhooks (6 tools)
- `create_webhook` — Create a new webhook
- `delete_webhook_by_id` — Delete a webhook by ID
- `get_webhook_by_id` — Get a single webhook by ID
- `get_webhook_triggers` — Get Webhook Triggers
- `list_all_webhooks` — List all webhooks
- `update_webhook` — Update an existing webhook

### ✨ Dynamic Content (5 tools)
- `create_dynamic_content` — Create a new dynamic content
- `delete_dynamic_content_by_id` — Delete a dynamic content by ID
- `get_dynamic_content_by_id` — Get a single dynamic content by ID
- `list_all_dynamic_contents` — List all dynamic contents
- `update_dynamic_content` — Update an existing dynamic content

### ⭐ Points, Triggers & Insights (23 tools)
- `create_insight` — Create a new insight
- `create_point` — Create a new point
- `create_point_group` — Create a new point group
- `create_trigger` — Create a new trigger
- `delete_insight_by_id` — Delete a insight by ID
- `delete_point_by_id` — Delete a point by ID
- `delete_point_group_by_id` — Delete a point group by ID
- `delete_point_trigger_events` — Delete Point Trigger Events
- `delete_trigger_by_id` — Delete a trigger by ID
- `get_insight_by_id` — Get a single insight by ID
- `get_point_by_id` — Get a single point by ID
- `get_point_group_by_id` — Get a single point group by ID
- `get_trigger_by_id` — Get a single trigger by ID
- `list_all_insights` — List all insights
- `list_all_point_groups` — List all point groups
- `list_all_points` — List all points
- `list_all_triggers` — List all triggers
- `list_point_action_types` — List Point Action Types
- `list_point_trigger_event_types` — List Point Trigger Event Types
- `update_insight` — Update an existing insight
- `update_point` — Update an existing point
- `update_point_group` — Update an existing point group
- `update_trigger` — Update an existing trigger

### 🪜 Stages (7 tools)
- `add_contact_to_stage` — Add Contact To Stage
- `create_stage` — Create a new stage
- `delete_stage_by_id` — Delete a stage by ID
- `get_stage_by_id` — Get a single stage by ID
- `list_all_stages` — List all stages
- `remove_contact_from_stage` — Remove Contact From Stage
- `update_stage` — Update an existing stage

### 📱 SMS (6 tools)
- `create_sms` — Create a new sms
- `delete_sms_by_id` — Delete a sms by ID
- `get_sms_by_id` — Get a single sms by ID
- `list_all_sms` — List all sms
- `send_sms_to_contact` — Send SMS To Contact
- `update_sms` — Update an existing sms

### 💬 Messages (5 tools)
- `create_message` — Create a new message
- `delete_message_by_id` — Delete a message by ID
- `get_message_by_id` — Get a single message by ID
- `list_all_messages` — List all messages
- `update_message` — Update an existing message

### 📢 Notifications (5 tools)
- `create_notification` — Create a new notification
- `delete_notification_by_id` — Delete a notification by ID
- `get_notification_by_id` — Get a single notification by ID
- `list_all_notifications` — List all notifications
- `update_notification` — Update an existing notification

### 📱 Devices (5 tools)
- `create_device` — Create a new device
- `delete_device_by_id` — Delete a device by ID
- `get_device_by_id` — Get a single device by ID
- `list_all_devices` — List all devices
- `update_device` — Update an existing device

### 📁 Projects (5 tools)
- `create_project` — Create a new project
- `delete_project_by_id` — Delete a project by ID
- `get_project_by_id` — Get a single project by ID
- `list_all_projects` — List all projects
- `update_project` — Update an existing project

### 🎯 Focus (6 tools)
- `create_focus` — Create a new focus
- `delete_focus_by_id` — Delete a focus by ID
- `generate_focus_js` — Generate Focus JS
- `get_focus_by_id` — Get a single focus by ID
- `list_all_focus` — List all focus
- `update_focus` — Update an existing focus

### 📊 Reports (5 tools)
- `create_report` — Create a new report
- `delete_report_by_id` — Delete a report by ID
- `get_report_by_id` — Get a single report by ID
- `list_all_reports` — List all reports
- `update_report` — Update an existing report

### 🧩 Contact Categories (API v2) (6 tools)
- `create_contact_category` — Create a new contact category
- `delete_contact_category_by_id` — Delete a contact category by ID
- `get_contact_category_by_id` — Get a single contact category by ID
- `list_all_contact_categories` — List all contact categories
- `replace_contact_category` — Replace an existing contact category using PUT
- `update_contact_category` — Update an existing contact category

### ⬇️ Downloads (API v2) (2 tools)
- `get_download_by_id` — Get a single download by ID
- `list_all_downloads` — List all downloads

### 🌐 IP Addresses (API v2) (2 tools)
- `get_ip_address_by_id` — Get a single ip address by ID
- `list_all_ip_addresses` — List all ip addresses

### 📡 Monitorings (API v2) (6 tools)
- `create_monitoring` — Create a new monitoring
- `delete_monitoring_by_id` — Delete a monitoring by ID
- `get_monitoring_by_id` — Get a single monitoring by ID
- `list_all_monitorings` — List all monitorings
- `replace_monitoring` — Replace an existing monitoring using PUT
- `update_monitoring` — Update an existing monitoring

### ⚙️ System (1 tools)
- `get_current_user` — Get Current User

