"""Error-shape and validation contracts (Section 6.8 D5)."""

from __future__ import annotations

from ..harness import Scenario, scenario

ERROR_TOOLS = [
    "get_contact_by_id", "update_contact", "delete_contact_by_id",
    "get_company_by_id", "delete_form_by_id", "get_project_by_id",
    "get_download_by_id", "get_ip_address_by_id", "get_form_submission",
    "list_contact_owners", "list_all_contacts",
]


@scenario("errors", "structured_errors_and_bounds", tools=ERROR_TOOLS)
def structured_errors_and_bounds(sc: Scenario) -> None:
    missing = 999999
    sc.allow(missing)
    sc.expect_error("missing contact get", "get_contact_by_id", {"id": missing},
                    contains=("404", "not found", "does not exist"))
    sc.expect_error("missing contact update", "update_contact",
                    {"id": missing, "firstname": "Missing"},
                    contains=("404", "not found", "does not exist"))
    sc.expect_error("missing contact delete", "delete_contact_by_id", {"id": missing},
                    contains=("404", "not found", "does not exist"))
    sc.expect_error("missing company get", "get_company_by_id", {"id": missing},
                    contains=("404", "not found", "does not exist"))
    sc.expect_error("missing form delete", "delete_form_by_id", {"id": missing},
                    contains=("404", "not found", "does not exist"))
    sc.expect_error("missing project get", "get_project_by_id", {"id": missing},
                    contains=("404", "not found", "not found"))
    sc.expect_error("missing download get", "get_download_by_id", {"id": missing},
                    contains=("404", "not found", "not found"))
    sc.expect_error("missing ip address get", "get_ip_address_by_id", {"id": missing},
                    contains=("404", "not found", "not found"))
    sc.expect_error("missing form submission", "get_form_submission",
                    {"form_id": missing, "submission_id": missing},
                    contains=("404", "not found", "does not exist"))

    # Pagination bounds are rejected by the client validator before the backend.
    sc.expect_error("limit zero rejected", "list_contact_owners", {"limit": 0},
                    contains=("limit", "positive integer", "validation", "must be"))
    sc.expect_error("limit negative rejected", "list_contact_owners", {"limit": -5},
                    contains=("limit", "positive integer", "validation", "must be"))
    sc.expect_error("start negative rejected", "list_contact_owners", {"start": -1},
                    contains=("start", "non-negative", "validation", "must be"))

    valid = sc.call("valid list bounds", "list_contact_owners", {"limit": 10, "start": 0})
    sc.call("list contacts smoke", "list_all_contacts", {})
    if valid.is_error:
        raise AssertionError(f"valid pagination call failed: {valid.error}")
