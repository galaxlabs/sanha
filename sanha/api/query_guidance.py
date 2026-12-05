"""Checklist for a Query: which documents its Query Type needs, what is still missing, and what to fix.

Rule-based (no AI): the documents each Query Type needs are set by SANHA administrators in Settings > Query Types.
"""
import json

import frappe
from frappe.utils import add_days, getdate, nowdate

ADMIN_ROLES = {"Admin", "System Manager", "Administrator"}
SOON_DAYS = 30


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

    supplier, manufacturer = (values.get("supplier") or "").strip(), (values.get("manufacturer") or "").strip()
    if supplier and manufacturer and supplier.lower() == manufacturer.lower():
        add("info", "Supplier is the same as the manufacturer; you may leave Supplier empty.")

    blocking = [item for item in items if item["kind"] == "missing"]
    if state in ("Draft", "Returned"):
        next_step = "Ready to submit." if not blocking else f"{len(blocking)} item(s) to complete before submitting."
    else:
        next_step = f"Status: {state}. SANHA will inform you of any further need."
    return {"query_type": (rules or {}).get("query_type"), "guidance": (rules or {}).get("guidance", ""), "documents": documents,
            "items": items, "ready": not blocking, "next_step": next_step}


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
