from curl_cffi import requests
from urllib.parse import urlencode
import json
import re


def run(headers, user_input):
    """Read a patient's visit note (all pages) by activityId and formVersionId."""
    try:
        base_url = BASE_URL
    except NameError:
        base_url = "https://p3.devero.com"

    # Validate inputs
    activity_id = user_input.get("activity_id")
    form_version_id = user_input.get("form_version_id")

    if not activity_id:
        return {"status_code": 400, "body": {"error": "activity_id is required"}}
    if not form_version_id:
        return {"status_code": 400, "body": {"error": "form_version_id is required"}}

    session_key = headers.get("hhsossessionkey", "")

    req_headers = {
        "Cookie": headers.get("Cookie", ""),
        "hhsossessionkey": session_key,
        "Content-Type": "application/x-www-form-urlencoded",
        "response-type": "application/json",
        "referer": f"{base_url}/app",
    }

    # Step 1: Get form schema for page 1 to determine total pages
    form_json_resp = _fetch_form_json(base_url, session_key, form_version_id, 1, req_headers)
    if form_json_resp.status_code != 200:
        return _check_session_error(form_json_resp, "Failed to fetch form schema")

    try:
        form_json_data = form_json_resp.json()
    except Exception:
        if "login" in form_json_resp.text.lower()[:500]:
            return {"status_code": 401, "body": {"error": "Session expired"}}
        return {"status_code": 500, "body": {"error": "Invalid form schema response"}}

    form_meta = form_json_data.get("data", {})
    total_pages = form_meta.get("totalNumPages", 1)
    form_display_name = form_meta.get("formDisplayName", "")

    # Step 2: For each page, fetch field definitions and values
    all_field_defs = {}  # key -> {label, type, options}
    all_values = {}
    metadata = {}

    for page_num in range(1, total_pages + 1):
        # Fetch form JSON for this page (we already have page 1)
        if page_num == 1:
            page_form_data = form_meta
        else:
            fj_resp = _fetch_form_json(base_url, session_key, form_version_id, page_num, req_headers)
            if fj_resp.status_code != 200:
                continue
            try:
                page_form_data = fj_resp.json().get("data", {})
            except Exception:
                continue

        # Parse field definitions from this page
        form_defs_str = page_form_data.get("formDefinitions", {}).get(str(page_num), "")
        if form_defs_str:
            try:
                form_def_tree = json.loads(form_defs_str)
                page_fields = _extract_field_defs(form_def_tree)
                all_field_defs.update(page_fields)
            except Exception:
                pass

        # Fetch field values for this page
        values_resp = _fetch_form_values(
            base_url, session_key, form_version_id, activity_id, page_num, req_headers
        )
        if values_resp.status_code != 200:
            if page_num == 1:
                return _check_session_error(values_resp, "Failed to fetch form values")
            continue

        try:
            values_data = values_resp.json()
        except Exception:
            if page_num == 1:
                if "login" in values_resp.text.lower()[:500]:
                    return {"status_code": 401, "body": {"error": "Session expired"}}
                return {"status_code": 500, "body": {"error": "Invalid form values response"}}
            continue

        # Extract values
        page_values = values_data.get("values", {})
        all_values.update(page_values)

        # Extract metadata from page 1
        if page_num == 1:
            metadata = _extract_metadata(values_data)

    # Step 3: Build the resolved output
    resolved_fields = _resolve_values(all_values, all_field_defs)

    return {
        "status_code": 200,
        "body": {
            "form_name": form_display_name,
            "total_pages": total_pages,
            "metadata": metadata,
            "fields": resolved_fields,
        },
    }


# === PRIVATE ===


def _fetch_form_json(base_url, session_key, form_version_id, page_num, req_headers):
    """Fetch form schema/definitions for a page."""
    params = {
        "actionToPerform": "fetchFormJsonByVersion",
        "hhsosSessionKey": session_key,
        "formVersionId": str(form_version_id),
        "pageNum": str(page_num),
        "currentStateName": "home.dynamicForm",
    }
    return requests.post(
        f"{base_url}/formJson.action",
        data=urlencode(params),
        headers=req_headers,
        impersonate="chrome131",
        timeout=30,
    )


def _fetch_form_values(base_url, session_key, form_version_id, activity_id, page_num, req_headers):
    """Fetch field values for an activity/page."""
    params = {
        "actionToPerform": "dbDrivenFormFetch",
        "hhsosSessionKey": session_key,
        "formVersionId": str(form_version_id),
        "activityId": str(activity_id),
        "pageNum": str(page_num),
        "patientId": "",
        "isFreshDbForm": "false",
        "isReadOnly": "false",
        "groupId": "",
        "groupMemberId": "",
        "fieldValuesJson": "",
        "createAsPRN": "",
        "episodeId": "",
        "chartId": "",
        "currentStateName": "home.dynamicForm",
    }
    return requests.post(
        f"{base_url}/buildDbForm.action",
        data=urlencode(params),
        headers=req_headers,
        impersonate="chrome131",
        timeout=30,
    )


def _extract_field_defs(tree):
    """Recursively extract field definitions from the form definition tree."""
    fields = {}

    def _recurse(node):
        if not isinstance(node, dict):
            return
        node_type = node.get("nodeType", "")
        if node_type == "FIELD":
            key = node.get("additionalProperties", {}).get("key", "")
            if key:
                inp = node.get("inputDescriptor", {})
                field_display = inp.get("fieldDisplay", "")
                label = node.get("formFieldLabel", "")
                # Clean HTML from label
                label = re.sub(r"<[^>]+>", "", label).strip()

                entry = {"label": label, "type": field_display}

                # Extract options for radio/select
                td = inp.get("typeDescriptor", {})
                opts = td.get("options", [])
                if opts:
                    entry["options"] = {}
                    for opt in opts:
                        meaning = str(opt.get("meaning", ""))
                        display = opt.get("display", opt.get("label", ""))
                        # Clean HTML entities
                        display = display.replace("&nbsp;", " ").strip()
                        display = re.sub(r"<[^>]+>", "", display).strip()
                        entry["options"][meaning] = display

                fields[key] = entry

        # Recurse into nested structures
        for k, v in node.items():
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        _recurse(item)

    _recurse(tree)
    return fields


def _extract_metadata(values_data):
    """Extract useful metadata from the buildDbForm response."""
    visit_data = values_data.get("visitData") or {}

    # Parse GPS
    clock_in_gps = ""
    in_gps_raw = visit_data.get("inDeviceGps", "")
    if in_gps_raw:
        if isinstance(in_gps_raw, str):
            try:
                gps_obj = json.loads(in_gps_raw)
                clock_in_gps = f"{gps_obj.get('latitude', '')},{gps_obj.get('longitude', '')}"
            except Exception:
                clock_in_gps = in_gps_raw
        elif isinstance(in_gps_raw, dict):
            clock_in_gps = f"{in_gps_raw.get('latitude', '')},{in_gps_raw.get('longitude', '')}"

    clock_out_gps = ""
    out_gps_raw = visit_data.get("outDeviceGps", "")
    if out_gps_raw:
        if isinstance(out_gps_raw, str):
            try:
                gps_obj = json.loads(out_gps_raw)
                clock_out_gps = f"{gps_obj.get('latitude', '')},{gps_obj.get('longitude', '')}"
            except Exception:
                clock_out_gps = out_gps_raw
        elif isinstance(out_gps_raw, dict):
            clock_out_gps = f"{out_gps_raw.get('latitude', '')},{out_gps_raw.get('longitude', '')}"

    # Activity marks
    activity_marks = []
    for am in (values_data.get("activityMarks") or []):
        mark_infos = am.get("markInfos", [])
        for mi in mark_infos:
            mark = mi.get("mark", {})
            activity_marks.append({
                "mark_name": mark.get("markName", ""),
                "marked_date": mi.get("markedDate", ""),
                "effective_date": mi.get("effectiveDate", ""),
            })

    return {
        "activity_id": values_data.get("activityId"),
        "form_version_id": values_data.get("formVersionId"),
        "patient_name": values_data.get("patientName", ""),
        "patient_id": values_data.get("patientId", ""),
        "visit_date": values_data.get("visitDate", ""),
        "form_title": values_data.get("formTitle", ""),
        "agency": values_data.get("agencyDisplayName", ""),
        "owner_id": values_data.get("ownerId", ""),
        "episode_id": values_data.get("episodeId", ""),
        "chart_id": values_data.get("chartId", ""),
        "chart_num": values_data.get("chartNum"),
        "episode_num": values_data.get("episodeNum"),
        "is_read_only": values_data.get("isReadOnly", False),
        "activity_date_created": values_data.get("activityDateCreated", ""),
        "clock_in_time": visit_data.get("inDeviceDate", ""),
        "clock_out_time": visit_data.get("outDeviceDate", ""),
        "clock_in_gps": clock_in_gps,
        "clock_out_gps": clock_out_gps,
        "visit_status": visit_data.get("visitStatus", ""),
        "activity_marks": activity_marks,
    }


def _resolve_values(values, field_defs):
    """Resolve raw values using field definitions.

    - Checkboxes: 'on' -> true, 'off'/'' -> false
    - Radio/Select: numeric value -> resolved label (original value preserved)
    - Text fields: as-is
    - Skip empty/null values
    """
    resolved = {}

    for key, raw_value in values.items():
        # Skip empty values
        if raw_value is None or raw_value == "":
            continue

        field_def = field_defs.get(key)

        if field_def:
            field_type = field_def.get("type", "")

            if field_type == "CHECKBOX":
                # Represent as boolean
                resolved[key] = {
                    "value": raw_value == "on",
                    "type": "checkbox",
                }
                label = field_def.get("label")
                if label:
                    resolved[key]["label"] = label
            elif field_type in ("RADIO_SELECT", "SELECT") and field_def.get("options"):
                # Resolve to label
                options = field_def["options"]
                resolved_label = options.get(str(raw_value), raw_value)
                resolved[key] = {
                    "value": raw_value,
                    "display": resolved_label,
                    "type": "radio" if field_type == "RADIO_SELECT" else "select",
                }
                label = field_def.get("label")
                if label:
                    resolved[key]["label"] = label
            else:
                # Text, textarea, date, etc.
                resolved[key] = {
                    "value": raw_value,
                    "type": field_type.lower() if field_type else "text",
                }
                label = field_def.get("label")
                if label:
                    resolved[key]["label"] = label
        else:
            # No field definition found - return raw value
            # Skip common non-data values
            if raw_value == "off" or raw_value == "-1":
                continue
            resolved[key] = {"value": raw_value}

    return resolved


def _check_session_error(response, default_msg):
    """Check if a response indicates session expiry."""
    if response.status_code in (302, 401, 403):
        return {"status_code": 401, "body": {"error": "Session expired"}}
    try:
        text = response.text[:500].lower()
    except Exception:
        text = ""
    if "login" in text:
        return {"status_code": 401, "body": {"error": "Session expired"}}
    return {"status_code": response.status_code, "body": {"error": default_msg}}
