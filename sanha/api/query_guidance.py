"""Checklist for a Query: which documents its Query Type needs, what is still missing, and what to fix.

Rule-based (no AI): the documents each Query Type needs are set by SANHA administrators in Settings > Query Types.
"""
import json
import re

import frappe
from frappe.utils import add_days, getdate, nowdate

ADMIN_ROLES = {"Admin", "System Manager", "Administrator"}
SOON_DAYS = 30
NAME_LIMITS = {"raw_material": 80, "manufacturer": 70, "supplier": 70}
ADDRESS_WORDS = re.compile(r"\b(road|rd|street|st|avenue|plot|floor|suite|block|sector|phase|zone|estate|industrial area|p\.?\s?o\.? box|"
                           r"tel|phone|ph|fax|mobile|cell|email|e-mail|www|http|jalan|lot|korangi|site area)\b|@|\+?\d[\d\s-]{6,}",
                           re.IGNORECASE)
LABELS = {"raw_material": "Raw Material", "manufacturer": "Manufacturer", "supplier": "Supplier",
          "manufacturer_contact": "Manufacturer Email / Phone", "supplier_contact": "Supplier Email / Phone"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\+?\d[\d\s()-]{6,}\d")


def contact_advice(field, value):
    """A contact box should hold one email (or a phone number), not an address or a company name."""
    value = (value or "").strip()
    if not value:
        return None
    emails = EMAIL.findall(value)
    rest = EMAIL.sub("", value)
    rest = PHONE.sub("", rest).strip(" ,;/|-")
    if emails and not rest:
        return None
    if not emails and PHONE.fullmatch(value):
        return None
    suggestion = emails[0] if emails else ""
    text = f"{LABELS[field]}: write only an email address or a phone number of the company (e.g. info@company.com or +92 21 1234567); the postal address or name is not needed here."
    if suggestion:
        text += f' For example: "{suggestion}".'
    return {"field": field, "text": text, "suggestion": suggestion}


def _short_name(value):
    """The part before the address: first line, cut at the first comma, dash, bracket or address word."""
    first = re.split(r"[\n\r]", value.strip())[0]
    match = ADDRESS_WORDS.search(first)
    if match:
        first = first[:match.start()]
    first = re.split(r",|;| - | – |\(", first)[0]
    return re.sub(r"\s+", " ", first).strip(" .,-")


def name_advice(field, value):
    """Advice when a name field holds an address, contact details or a long text instead of a plain name."""
    value = (value or "").strip()
    if not value:
        return None
    too_long = len(value) > NAME_LIMITS[field]
    has_address = field != "raw_material" and bool(ADDRESS_WORDS.search(value) or value.count(",") >= 2 or "\n" in value)
    if not (too_long or has_address):
        return None
    short = _short_name(value)
    what = "the company name" if field != "raw_material" else "the material name as on its documents"
    text = f"{LABELS[field]}: only {what} is needed here; address, phone, email or long descriptions are not required."
    if short and short.lower() != value.lower() and len(short) >= 3:
        text += f' For example: "{short}".'
    return {"field": field, "text": text, "suggestion": short if short and short.lower() != value.lower() else ""}


def _require_admin():
    if frappe.session.user != "Administrator" and not ADMIN_ROLES.intersection(frappe.get_roles()):
        frappe.throw("Only administrators can change the document rules.", frappe.PermissionError)


def _rules(query_type):
    if not query_type or not frappe.db.exists("Query Types", query_type):
        return None
    doc = frappe.get_doc("Query Types", query_type)
    return {
        "query_type": doc.name,
        "guidance": doc.get("client_guidance") or "",
        "documents": [{"document_type": row.document_type, "requirement": row.requirement or "Required", "note": row.note or ""}
                      for row in doc.get("documents_needed") or []],
    }


@frappe.whitelist()
def check(values):
    """Checklist for the Query as it is on the screen (saved or not). `values`: query_types, raw_material, manufacturer, supplier,
    workflow_state and documents [{documents, attachment, issue_date, expiry_date}]."""
    values = json.loads(values) if isinstance(values, str) else (values or {})
    state = values.get("workflow_state") or "Draft"
    rows = [row for row in values.get("documents") or [] if isinstance(row, dict)]
    rules = _rules(values.get("query_types"))
    items = []

    def add(kind, text):
        items.append({"kind": kind, "text": text})

    if not (values.get("raw_material") or "").strip():
        add("missing", "Enter the raw material name exactly as on its documents.")
    if not rules:
        add("missing", "Choose the Query Type to see which documents are needed.")
    if not (values.get("manufacturer") or "").strip():
        add("missing", "Enter the manufacturer name as written on its halal certificate or specification.")

    if not any(row.get("attachment") for row in rows):
        add("missing", "Attach at least one document (for example the halal certificate or MSDS) before submitting.")

    attached = {}
    for row in rows:
        if row.get("documents") and row.get("attachment"):
            attached.setdefault(row["documents"], []).append(row)
    documents = []
    for need in (rules or {}).get("documents", []):
        have = need["document_type"] in attached
        documents.append({**need, "attached": have})
        if not have and need["requirement"] == "Required":
            add("missing", f"{need['document_type']} is required for {rules['query_type']}." + (f" {need['note']}" if need["note"] else ""))
        elif not have:
            add("info", f"{need['document_type']} is recommended." + (f" {need['note']}" if need["note"] else ""))

    today, soon = getdate(nowdate()), getdate(add_days(nowdate(), SOON_DAYS))
    for index, row in enumerate(rows, start=1):
        label = row.get("documents") or f"Document row {index}"
        if not row.get("documents"):
            add("missing", f"Row {index}: choose the document type.")
        if not row.get("attachment"):
            add("missing", f"{label}: the file is not attached yet.")
        if row.get("expiry_date"):
            try:
                expiry = getdate(row["expiry_date"])
            except Exception:
                continue
            if expiry < today:
                add("missing", f"{label} expired on {expiry}. Please attach a valid one.")
            elif expiry <= soon:
                add("warn", f"{label} expires on {expiry}; a renewed copy will be needed soon.")
        elif row.get("documents") == "Halal Certificate":
            add("warn", "Halal Certificate: enter its expiry date.")

    names = [advice for advice in (name_advice(field, values.get(field)) for field in NAME_LIMITS) if advice]
    names += [advice for advice in (contact_advice(field, values.get(field)) for field in ("manufacturer_contact", "supplier_contact")) if advice]
    for advice in names:
        add("warn", advice["text"])

    supplier, manufacturer = (values.get("supplier") or "").strip(), (values.get("manufacturer") or "").strip()
    if manufacturer and not supplier:
        add("info", "Supplier is empty. If you buy directly from the manufacturer, write the manufacturer's name in Supplier too.")

    blocking = [item for item in items if item["kind"] == "missing"]
    from sanha.auto_submission import auto_submission_enabled
    auto = state == "Draft" and auto_submission_enabled()
    if state in ("Draft", "Returned"):
        next_step = "Ready to submit." if not blocking else f"{len(blocking)} item(s) to complete before submitting."
        if auto:
            next_step += " Saved drafts that are complete are submitted automatically 5 minutes after saving." if not blocking \
                else " It will not be submitted until these are done."
    else:
        next_step = f"Status: {state}. SANHA will inform you of any further need."
    return {"query_type": (rules or {}).get("query_type"), "guidance": (rules or {}).get("guidance", ""), "documents": documents,
            "items": items, "ready": not blocking, "next_step": next_step, "names": names}


@frappe.whitelist()
def rules(query_type=None):
    """Document rules of one Query Type, or of all types."""
    if query_type:
        return _rules(query_type)
    return [_rules(name) for name in frappe.get_all("Query Types", pluck="name", order_by="name asc")]


@frappe.whitelist()
def suggest(query_type):
    """Administrators: which documents past approved queries of this type carried, with how often (a starting point only)."""
    _require_admin()
    total = frappe.db.count("Query", {"query_types": query_type, "workflow_state": ["in", ["Approved", "Halal"]]})
    rows = frappe.db.sql("""SELECT d.documents, COUNT(DISTINCT q.name) FROM `tabQuery` q
        JOIN `tabDocuments` d ON d.parent = q.name AND d.parenttype = 'Query'
        WHERE q.query_types = %s AND q.workflow_state IN ('Approved', 'Halal') AND IFNULL(d.documents, '') != ''
        GROUP BY d.documents ORDER BY 2 DESC""", (query_type,))
    return {"approved": total, "documents": [{"document_type": name, "queries": int(count),
                                               "share": round(100 * int(count) / total) if total else 0} for name, count in rows]}


@frappe.whitelist(methods=["POST"])
def save_rules(query_type, documents, guidance=""):
    _require_admin()
    documents = json.loads(documents) if isinstance(documents, str) else documents
    doc = frappe.get_doc("Query Types", query_type)
    doc.client_guidance = (guidance or "").strip()[:2000]
    doc.set("documents_needed", [])
    seen = set()
    for row in documents or []:
        name = (row.get("document_type") or "").strip()
        if not name or name in seen:
            continue
        if not frappe.db.exists("Document Types", name):
            frappe.throw(f"Document type {name} was not found.")
        seen.add(name)
        doc.append("documents_needed", {"document_type": name,
                                        "requirement": "Recommended" if row.get("requirement") == "Recommended" else "Required",
                                        "note": (row.get("note") or "").strip()[:500]})
    doc.save(ignore_permissions=True)
    frappe.db.commit()
    return _rules(query_type)
