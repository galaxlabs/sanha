"""Checks a client's Query before submission. It never blocks submission.

Findings are made by code: expired documents, an MSDS without a composition section, a "certificate"
that reads like a declaration, and documents that do not name the raw material. The client may draft
an email to the supplier from a template; the client sends it, the system does not. When the client
submits anyway, the same findings are recorded on the Query as a team comment for SANHA staff.
"""
import re

import frappe
from frappe.utils import getdate, nowdate

ASSISTANT_NAME = "SANHA AI Assistant"
PRODUCT_DOCUMENTS = re.compile(r"\b(coa|msds|sds|tds|pds|spec|specification|certificate|declaration)\b", re.IGNORECASE)
GENERIC_WORDS = {"with", "from", "food", "grade", "type", "liquid", "powder", "solution", "natural", "pure", "material",
                 "product", "products", "item", "items", "pvt", "ltd", "limited", "brand", "pack", "packing"}

TEMPLATES = {
    "expired": {
        "subject": "Request for an updated {document} – {material}",
        "body": ("Dear {supplier} team,\n\n"
                 "We are submitting {material} for halal evaluation with SANHA Halal Pakistan. "
                 "The {document} we hold expired on {expiry}, and an expired document cannot be accepted.\n\n"
                 "Could you please send us the current, valid {document} for {material}? If the product is certified by a halal "
                 "certification body, please also share the certificate showing the certificate number, scope and validity.\n\n"
                 "Thank you for your support.\n\nKind regards,\n{client}"),
    },
    "mismatch": {
        "subject": "Please confirm the {document} for {material}",
        "body": ("Dear {supplier} team,\n\n"
                 "We are preparing {material} for halal evaluation with SANHA Halal Pakistan. "
                 "The {document} we received does not appear to name {material}, so it may belong to a different product.\n\n"
                 "Could you please send us the {document} issued specifically for {material}, showing the product name as supplied to us?\n\n"
                 "Thank you for your support.\n\nKind regards,\n{client}"),
    },
    "sds_without_composition": {
        "subject": "Request for the complete Safety Data Sheet – {material}",
        "body": ("Dear {supplier} team,\n\n"
                 "We are submitting {material} for halal evaluation with SANHA Halal Pakistan. "
                 "The document we hold appears to be a product label or a shortened sheet rather than a complete Safety Data Sheet.\n\n"
                 "Could you please send the full SDS/MSDS for {material}, including Section 3 (composition / information on ingredients) "
                 "with the CAS numbers of the components?\n\n"
                 "Thank you for your support.\n\nKind regards,\n{client}"),
    },
    "certificate_reads_like_declaration": {
        "subject": "Request for the halal certificate – {material}",
        "body": ("Dear {supplier} team,\n\n"
                 "We are submitting {material} for halal evaluation with SANHA Halal Pakistan. "
                 "The halal document we hold is a declaration by the manufacturer, not a certificate issued by a halal certification body.\n\n"
                 "If {material} is certified, could you please send the halal certificate showing the certification body, the certificate number, "
                 "the scope and the validity?\n\n"
                 "Thank you for your support.\n\nKind regards,\n{client}"),
    },
}

MESSAGES = {
    "expired": "The {document} expired on {expiry}. Expired documents are not accepted, and the Query may be returned. Attach a valid {document} if you have one, or request it from your supplier.",
    "mismatch": "The {document} does not appear to mention {material}. Please make sure it belongs to this material.",
    "sds_without_composition": "The {document} does not contain a composition section (Section 3). It may be a label or an incomplete sheet. Please request the complete SDS from your supplier.",
    "certificate_reads_like_declaration": "The {document} reads like the manufacturer's own declaration, not a certificate from a halal certification body.",
}
TEAM_LABELS = {
    "expired": "دستاویز کی میعاد ختم",
    "mismatch": "دستاویز میں خام مال کا نام نہیں ملا",
    "sds_without_composition": "ایم ایس ڈی ایس میں اجزاء کا حصہ نہیں",
    "certificate_reads_like_declaration": "سرٹیفکیٹ کی جگہ ڈیکلریشن",
}


def _material_words(material):
    return [word for word in re.split(r"[^A-Za-z0-9]+", (material or "").lower()) if len(word) >= 4 and word not in GENERIC_WORDS]


def _client_label(doc):
    return doc.get("client_name") or frappe.db.get_value("User", frappe.session.user, "full_name") or ""


def _draft(kind, values):
    template = TEMPLATES.get(kind)
    if not template:
        return None
    safe = {key: (value or "").strip() or f"[{key}]" for key, value in values.items()}
    return {"subject": template["subject"].format(**safe), "body": template["body"].format(**safe)}


def _findings(doc):
    from sanha.api.document_checks import run_checks
    from sanha.api.staff_review import read_documents

    today = getdate(nowdate())
    supplier = doc.get("supplier") or doc.get("manufacturer") or ""
    base = {"supplier": supplier, "material": doc.get("raw_material") or "", "client": _client_label(doc)}
    findings = []
    for index, row in enumerate(doc.documents or [], start=1):
        if row.expiry_date and getdate(row.expiry_date) < today:
            values = dict(base, document=row.documents or "document", expiry=str(getdate(row.expiry_date)))
            findings.append({"kind": "expired", "document": row.documents, "row": index,
                             "message": MESSAGES["expired"].format(**values), "draft": _draft("expired", values)})
    # Readable text only: no OCR and no AI call here, so the check is quick and free.
    try:
        documents, sources, _, _ = read_documents(doc, config=None, vision_budget=0)
    except Exception:
        documents, sources = [], []
    words = _material_words(doc.get("raw_material"))
    for item in documents:
        text = " ".join(source.get("text", "") for source in sources if source.get("id", "").startswith(item["id"] + ":")).lower()
        if not text or not words or not PRODUCT_DOCUMENTS.search(str(item.get("type") or "")):
            continue
        if not any(word in text for word in words):
            values = dict(base, document=item.get("type") or "document", expiry="")
            findings.append({"kind": "mismatch", "document": item.get("type"), "row": int(item["id"][1:]),
                             "message": MESSAGES["mismatch"].format(**values), "draft": _draft("mismatch", values)})
    checks, _ = run_checks(documents, sources)
    types = {item["id"]: item.get("type") for item in documents}
    for check in checks:
        if check["check"] in ("sds_without_composition", "certificate_reads_like_declaration"):
            values = dict(base, document=types.get(check["document"]) or "document", expiry="")
            findings.append({"kind": check["check"], "document": types.get(check["document"]), "row": int(check["document"][1:]),
                             "message": MESSAGES[check["check"]].format(**values), "draft": _draft(check["check"], values)})
    return findings


@frappe.whitelist()
def check(query):
    """Findings for the client before submission. Does not change anything."""
    doc = frappe.get_doc("Query", query)
    doc.check_permission("read")
    return {"query": doc.name, "findings": _findings(doc)}


@frappe.whitelist(methods=["POST"])
def record_advice(query):
    """The client submitted despite findings: recompute them on the server and leave a team comment for staff."""
    doc = frappe.get_doc("Query", query)
    doc.check_permission("read")
    findings = _findings(doc)
    if not findings:
        return {"recorded": False}
    lines = [f"• {TEAM_LABELS.get(item['kind'], item['kind'])}: {item.get('document') or ''} (دستاویز {item.get('row')})" for item in findings]
    who = frappe.db.get_value("User", frappe.session.user, "full_name") or frappe.session.user
    content = ("AI اسسٹنٹ نے جمع کرانے سے پہلے کلائنٹ کو یہ رائے دی تھی:\n" + "\n".join(lines)
               + f"\n\nکلائنٹ ({who}) نے پھر بھی Query جمع کرا دی۔ براہ کرم دیکھ کر فیصلہ کریں: واپس بھیجیں یا قبول کریں۔")
    frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "reference_doctype": "Query", "reference_name": doc.name,
                    "comment_email": "Administrator", "comment_by": ASSISTANT_NAME, "content": content}).insert(ignore_permissions=True)
    return {"recorded": True, "count": len(findings)}
