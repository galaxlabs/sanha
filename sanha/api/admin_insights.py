"""Read-only insights for SANHA staff: the outgoing email log (administrators) and client activity."""
import re
from email.header import decode_header, make_header

import frappe
from frappe.utils import cint, date_diff, getdate, nowdate

from sanha.api.messaging import is_staff

ADMIN_ROLES = {"Admin", "System Manager"}
BUCKETS = (("0-3", 0, 90), ("3-6", 91, 182), ("6-12", 183, 365), ("12+", 366, None))


def _require_admin():
    user = frappe.session.user
    if user != "Administrator" and not (ADMIN_ROLES & set(frappe.get_roles(user))):
        frappe.throw("Only administrators can see the email log.", frappe.PermissionError)


def _subject_from_message(message):
    """Subject header of a stored MIME message; folded header lines are joined and encoded words decoded."""
    head = (message or "")[:20000].split("\n\n", 1)[0].replace("\r\n", "\n")
    match = re.search(r"(?im)^subject:[ \t]*(.*(?:\n[ \t].*)*)", head)
    if not match:
        return ""
    raw = re.sub(r"\n[ \t]+", " ", match.group(1)).strip()
    try:
        return str(make_header(decode_header(raw)))
    except Exception:
        return raw


ACCOUNT_WORDS = re.compile(r"(?i)password|welcome|verif|login|sign.?in|registration|account|otp")


def _kind(row, subject):
    if row.reference_doctype == "Client":
        return "reminder"
    if row.reference_doctype == "Query":
        return "query"
    if row.reference_doctype == "User" or ACCOUNT_WORDS.search(subject or ""):
        return "account"
    return "other"


@frappe.whitelist()
def email_log(status=None, search=None, limit=200, from_date=None, to_date=None, kind=None, start=0):
    """Outgoing emails: recipients, subject, kind, client, status and error. Message bodies are never returned."""
    _require_admin()
    filters = {}
    if status:
        filters["status"] = status
    if from_date and to_date:
        filters["creation"] = ["between", [from_date + " 00:00:00", to_date + " 23:59:59"]]
    elif from_date:
        filters["creation"] = [">=", from_date + " 00:00:00"]
    elif to_date:
        filters["creation"] = ["<=", to_date + " 23:59:59"]
    page = min(cint(limit) or 200, 500)
    needle = (search or "").strip().lower()
    # When searching or filtering by kind, look further back so matches are not cut off by the page size.
    scan = 2000 if (needle or kind) else page
    rows = frappe.get_all("Email Queue", filters=filters,
                          fields=["name", "creation", "modified", "status", "error", "sender", "reference_doctype", "reference_name", "communication", "message"],
                          order_by="creation desc", start=0 if (needle or kind) else cint(start), limit_page_length=scan)
    names = [row.name for row in rows]
    recipients = {}
    if names:
        for entry in frappe.get_all("Email Queue Recipient", filters={"parent": ["in", names]},
                                    fields=["parent", "recipient", "status", "error"], limit_page_length=0):
            recipients.setdefault(entry.parent, []).append({"recipient": entry.recipient, "status": entry.status, "error": (entry.error or "")[:300]})
    query_names = [row.reference_name for row in rows if row.reference_doctype == "Query" and row.reference_name]
    query_client = dict(frappe.get_all("Query", filters={"name": ["in", query_names]}, fields=["name", "client_name"], as_list=True)) if query_names else {}
    client_ids = set(query_client.values()) | {row.reference_name for row in rows if row.reference_doctype == "Client" and row.reference_name}
    client_names = dict(frappe.get_all("Client", filters={"name": ["in", list(client_ids)]}, fields=["name", "client_name"], as_list=True)) if client_ids else {}
    output, counts, kinds = [], {}, {}
    for row in rows:
        subject = (frappe.db.get_value("Communication", row.communication, "subject") if row.communication else "") or _subject_from_message(row.message)
        client_id = query_client.get(row.reference_name) if row.reference_doctype == "Query" else (row.reference_name if row.reference_doctype == "Client" else None)
        item = {"name": row.name, "created": str(row.creation), "updated": str(row.modified), "status": row.status,
                "error": (row.error or "")[:300], "sender": row.sender, "subject": subject, "kind": _kind(row, subject),
                "client": client_id, "client_name": client_names.get(client_id) or client_id,
                "reference_doctype": row.reference_doctype, "reference_name": row.reference_name,
                "recipients": recipients.get(row.name, [])}
        if kind and item["kind"] != kind:
            continue
        if needle and needle not in " ".join([subject or "", row.sender or "", row.reference_name or "", item["client_name"] or ""] + [r["recipient"] or "" for r in item["recipients"]]).lower():
            continue
        counts[row.status] = counts.get(row.status, 0) + 1
        kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1
        output.append(item)
    has_more = len(rows) == scan if not (needle or kind) else len(output) > cint(start) + page
    if needle or kind:
        output = output[cint(start): cint(start) + page]
    return {"rows": output, "counts": counts, "kinds": kinds, "has_more": has_more}


@frappe.whitelist()
def inactive_clients():
    """How long each client has gone without submitting a Query (drafts excluded). Staff only."""
    if not is_staff(frappe.session.user):
        frappe.throw("Client activity is available to SANHA staff only.", frappe.PermissionError)
    rows = frappe.db.sql(
        """SELECT c.name, c.client_name, c.status, MAX(q.creation) AS last_query, COUNT(q.name) AS total
           FROM `tabClient` c
           LEFT JOIN `tabQuery` q ON q.client_name = c.name AND IFNULL(q.workflow_state, 'Draft') != 'Draft'
           GROUP BY c.name, c.client_name, c.status""",
        as_dict=True,
    )
    today = getdate(nowdate())
    buckets = {label: 0 for label, _, _ in BUCKETS}
    buckets["never"] = 0
    clients = []
    for row in rows:
        days = date_diff(today, getdate(row.last_query)) if row.last_query else None
        if days is None:
            bucket = "never"
        else:
            bucket = next(label for label, low, high in BUCKETS if days >= low and (high is None or days <= high))
        buckets[bucket] += 1
        clients.append({"client": row.name, "client_name": row.client_name or row.name, "status": row.status,
                        "last_query": str(row.last_query)[:10] if row.last_query else None,
                        "days": days, "bucket": bucket, "total_queries": cint(row.total)})
    clients.sort(key=lambda item: (item["days"] is not None, -(item["days"] or 0)))
    return {"clients": clients, "buckets": buckets}


SECRET_PARAMS = re.compile(r"(?i)((?:key|token|reset_password_key|api_secret|password)=)[A-Za-z0-9_\-.%]{6,}")


@frappe.whitelist()
def email_message(name):
    """One outgoing email as it was sent: subject, recipients and body. Reset keys and tokens are hidden."""
    from email import message_from_string
    from email import policy as email_policy
    _require_admin()
    row = frappe.db.get_value("Email Queue", name, ["message", "sender", "status", "creation", "communication", "reference_doctype", "reference_name"], as_dict=True)
    if not row:
        frappe.throw("Email not found.")
    parsed = message_from_string(row.message or "", policy=email_policy.default)
    html = text = ""
    for part in parsed.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        try:
            content = part.get_content()
        except Exception:
            continue
        if part.get_content_type() == "text/html" and not html:
            html = str(content)
        elif part.get_content_type() == "text/plain" and not text:
            text = str(content)
    if not html and not text and row.communication:
        html = frappe.db.get_value("Communication", row.communication, "content") or ""
    subject = (frappe.db.get_value("Communication", row.communication, "subject") if row.communication else "") or _subject_from_message(row.message)
    return {"name": name, "subject": subject, "sender": row.sender, "status": row.status, "created": str(row.creation),
            "recipients": frappe.get_all("Email Queue Recipient", filters={"parent": name}, pluck="recipient"),
            "reference_doctype": row.reference_doctype, "reference_name": row.reference_name,
            "html": SECRET_PARAMS.sub(r"\1[hidden]", html)[:300000], "text": SECRET_PARAMS.sub(r"\1[hidden]", text)[:100000],
            "body_removed": not (html or text)}
