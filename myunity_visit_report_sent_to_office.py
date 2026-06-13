from curl_cffi import requests
from datetime import datetime, timedelta
from urllib.parse import urlencode


def run(headers, user_input):
    """Fetch Visit Report filtered to 'Sent To Office' status for the last N days."""
    try:
        base_url = BASE_URL
    except NameError:
        base_url = "https://p3.devero.com"

    # Parse optional days_back (default 3)
    days_back = user_input.get("days_back", 3)
    try:
        days_back = int(days_back)
        if days_back < 1:
            days_back = 3
    except (TypeError, ValueError):
        days_back = 3

    # Compute date range (last N days including today)
    today = datetime.now()
    start_date = (today - timedelta(days=days_back - 1)).strftime("%m/%d/%Y")
    end_date = today.strftime("%m/%d/%Y")

    # Session key from headers
    session_key = headers.get("hhsossessionkey", "")

    # Request headers
    req_headers = {
        "Cookie": headers.get("Cookie", ""),
        "hhsossessionkey": session_key,
        "Content-Type": "application/x-www-form-urlencoded",
        "response-type": "application/json",
        "referer": f"{base_url}/app",
    }

    # Base form data for the report query
    base_params = {
        "actionToPerform": "update",
        "reportId": "21",
        "requestFromPage": "Visit Report",
        "runElastic": "false",
        "order": "visitDate",
        "desc": "1",
        "daysOutstanding": "0",
        "selectedPatientId": "-1",
        "selectedChartId": "-1",
        "startDate": start_date,
        "endDate": end_date,
        "showToBeSigned": "-1",
        "showSharedForm": "-1",
        "filterDateCategory": "filterDateModified",
        "selectedActivityStatuses": "Submitted",
        "selectedUserId": "-1",
        "hhsosSessionKey": session_key,
        "currentStateName": "home.runReport",
    }

    # First get total count
    count_params = dict(base_params)
    count_params.update({
        "start": "0",
        "nextStart": "100",
        "previousStart": "0",
        "pagingPageNum": "1",
        "maxResults": "100",
    })

    count_response = _post_count(base_url, count_params, req_headers)

    if count_response.status_code == 200:
        try:
            count_data = count_response.json()
            if isinstance(count_data, list) and len(count_data) > 0:
                total_count = count_data[0]
            else:
                total_count = 0
        except Exception:
            total_count = 0
    else:
        # Check for session expiry
        if count_response.status_code in (302, 401, 403) or "login" in count_response.text.lower()[:500]:
            return {"status_code": 401, "body": {"error": "Session expired"}}
        return {"status_code": count_response.status_code, "body": {"error": "Failed to get report count"}}

    # Fetch all pages of report data
    all_records = []
    page_size = 100
    start = 0
    page_num = 1

    while start < total_count:
        page_params = dict(base_params)
        page_params.update({
            "start": str(start),
            "nextStart": str(start + page_size),
            "previousStart": str(max(0, start - page_size)),
            "pagingPageNum": str(page_num),
            "maxResults": str(page_size),
        })

        response = _post_report(base_url, page_params, req_headers)

        if response.status_code != 200:
            if response.status_code in (302, 401, 403) or "login" in response.text.lower()[:500]:
                return {"status_code": 401, "body": {"error": "Session expired"}}
            return {"status_code": response.status_code, "body": {"error": f"Failed to fetch report page {page_num}"}}

        try:
            data = response.json()
        except Exception:
            # Check if response is a login redirect
            if "login" in response.text.lower()[:500]:
                return {"status_code": 401, "body": {"error": "Session expired"}}
            return {"status_code": 500, "body": {"error": "Invalid JSON response"}}

        report_data = data.get("reportData")
        if not report_data:
            break

        for item in report_data:
            activity = item.get("activity", {})
            patient = item.get("patient", {})
            form = item.get("form", {})
            form_version = item.get("formVersion", {})

            activity_id = activity.get("activityId")
            form_version_id = form_version.get("formVersionId") if form_version else None

            # Build hyperlink to view the form (pageNum=1 for direct navigation)
            hyperlink = f"{base_url}/app#/dynamicFormInternalRoute?activityId={activity_id}&formVersionId={form_version_id}&pageNum=1"

            # Extract values array fields
            values = item.get("values") or []
            zip_code = values[5] if len(values) > 5 else ""

            # Extract ClockIn GPS from activityVisitDataInfo
            visit_data_info = item.get("activityVisitDataInfo") or {}
            clock_in_gps = visit_data_info.get("inDeviceGps", "")

            # Extract Visit Posted mark date
            visit_posted = ""
            for m in (item.get("marks") or []):
                mark_info = m.get("mark", {})
                if mark_info.get("markName") == "Visit Posted":
                    visit_posted = m.get("displayDate") or m.get("effectiveDate") or ""
                    break

            record = {
                "activity_id": activity_id,
                "form_version_id": form_version_id,
                "patient_name": f"{patient.get('lastName', '')}, {patient.get('firstName', '')}",
                "medical_record_number": item.get("medicalRecordNum", ""),
                "visit_date": item.get("visitDate", ""),
                "form_name": form.get("displayName", "") if form else "",
                "clinician": item.get("userName", ""),
                "agency": item.get("agency", ""),
                "insurance": item.get("insuranceName", ""),
                "date_created": item.get("dateCreated", ""),
                "date_sent_to_office": item.get("dateFirstSentToOffice", ""),
                "date_modified": item.get("dateModified", ""),
                "chart_number": item.get("chartNumber", ""),
                "episode_number": item.get("episodeNumber", ""),
                "episode_start_date": item.get("episodeStartDate", ""),
                "episode_end_date": item.get("episodeEndDate", ""),
                "billing_code": values[3] if len(values) > 3 else "",
                "time_in": values[0] if len(values) > 0 else "",
                "time_out": values[1] if len(values) > 1 else "",
                "zip_code": zip_code,
                "clock_in_gps": clock_in_gps,
                "visit_posted": visit_posted,
                "marks": [
                    {
                        "mark_name": m.get("mark", {}).get("markName", ""),
                        "date": m.get("displayDate") or m.get("effectiveDate"),
                    }
                    for m in (item.get("marks") or [])
                ],
                "hyperlink": hyperlink,
            }
            all_records.append(record)

        # Move to next page
        if len(report_data) < page_size:
            break
        start += page_size
        page_num += 1

    return {
        "status_code": 200,
        "body": {
            "total_count": total_count,
            "records": all_records,
        },
    }


# === PRIVATE ===


def _post_count(base_url, params, req_headers):
    """Post to the report count endpoint."""
    return requests.post(
        f"{base_url}/runReportCount.action",
        data=urlencode(params),
        headers=req_headers,
        impersonate="chrome131",
        timeout=30,
    )


def _post_report(base_url, params, req_headers):
    """Post to the report data endpoint."""
    return requests.post(
        f"{base_url}/runReport.action",
        data=urlencode(params),
        headers=req_headers,
        impersonate="chrome131",
        timeout=60,
    )
