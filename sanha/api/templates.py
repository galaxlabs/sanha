"""Staff templates for emails and portal messages, and the portal email composer.

Templates are plain text with placeholders such as {client_name} or {query}. An email is wrapped in the
SANHA layout (logo, footer), sent through the queue, stored as a Communication on the Query (or Client),
and so appears in the Query history, the email log and the material memory.
"""
import html
import re

import frappe
from frappe.utils import cint, format_date, nowdate

from sanha.api.messaging import is_staff

ADMIN_ROLES = {"Admin", "System Manager"}
PLACEHOLDERS = {
    "client_name": "کلائنٹ کا نام",
    "query": "Query نمبر",
    "raw_material": "خام مال",
    "manufacturer": "Manufacturer",
    "supplier": "Supplier",
    "status": "Query کی حالت",
    "sender_name": "بھیجنے والے کا نام",
    "date": "آج کی تاریخ",
    "portal_link": "پورٹل لنک",
}
PORTAL = "https://portal.sanha.org.pk"
LOGO_URL = "https://evaluation.sanha.org.pk/files/sanha-logo.png"
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def _require_staff():
    if not is_staff(frappe.session.user):
        frappe.throw("Only SANHA staff can use templates.", frappe.PermissionError)


def _require_admin():
    user = frappe.session.user
    if user != "Administrator" and not (ADMIN_ROLES & set(frappe.get_roles(user))):
        frappe.throw("Only administrators can change templates.", frappe.PermissionError)


DEFAULTS = [
    ("Email", "دستاویزات درکار / Documents required", "Documents required for {raw_material} ({query})",
     "محترم {client_name}،\nالسلام علیکم۔\n\nآپ کی {query} ({raw_material}) کی جانچ کے لیے درج ذیل دستاویزات درکار ہیں:\n- \n- \n\nبراہ کرم یہ دستاویزات پورٹل پر اسی Query میں لگا دیں: {portal_link}\n\nDear {client_name},\nFor the evaluation of your {query} ({raw_material}) we need the following documents:\n- \n- \n\nPlease upload them to the same query on the portal: {portal_link}\n\nRegards,\n{sender_name}\nEvaluation Department, SANHA Halal Pakistan"),
    ("Email", "میعاد ختم سرٹیفیکیٹ / Expired certificate", "Halal certificate expired – {raw_material} ({query})",
     "محترم {client_name}،\nالسلام علیکم۔\n\nQuery {query} ({raw_material}) کے ساتھ لگا حلال سرٹیفیکیٹ میعاد ختم ہو چکا ہے۔ براہ کرم {manufacturer} سے تازہ سرٹیفیکیٹ لے کر پورٹل پر لگا دیں۔\n\nDear {client_name},\nThe halal certificate attached to {query} ({raw_material}) has expired. Please obtain the current certificate from {manufacturer} and upload it to the portal: {portal_link}\n\nRegards,\n{sender_name}\nEvaluation Department, SANHA Halal Pakistan"),
    ("Email", "Query واپس / Query returned", "{query} returned for correction",
     "محترم {client_name}،\nالسلام علیکم۔\n\nآپ کی {query} ({raw_material}) درج ذیل وجہ سے واپس کی گئی ہے:\n- \n\nدرستی کے بعد دوبارہ جمع کرا دیں۔\n\nDear {client_name},\nYour {query} ({raw_material}) has been returned for the following reason:\n- \n\nPlease correct it and submit again: {portal_link}\n\nRegards,\n{sender_name}\nEvaluation Department, SANHA Halal Pakistan"),
    ("Email", "Manufacturer کی تصدیق / Manufacturer clarification", "Manufacturer details needed – {raw_material} ({query})",
     "محترم {client_name}،\nالسلام علیکم۔\n\nQuery {query} ({raw_material}) میں Manufacturer ({manufacturer}) اور Supplier ({supplier}) کی تفصیل واضح نہیں۔ براہ کرم اصل Manufacturer کا نام، پتہ اور اس کی دستاویزات فراہم کریں۔\n\nDear {client_name},\nFor {query} ({raw_material}) the manufacturer ({manufacturer}) and supplier ({supplier}) details are not clear. Please share the actual manufacturer's name, address and documents.\n\nRegards,\n{sender_name}\nEvaluation Department, SANHA Halal Pakistan"),
    ("Email", "عام یاد دہانی / General follow-up", "Follow-up on {query}",
     "محترم {client_name}،\nالسلام علیکم۔\n\nQuery {query} ({raw_material}) کے بارے میں یاد دہانی: \n\nDear {client_name},\nA reminder about {query} ({raw_material}): \n\nRegards,\n{sender_name}\nEvaluation Department, SANHA Halal Pakistan"),
    ("Message", "MSDS / Specification درکار", "",
     "السلام علیکم۔ {query} ({raw_material}) کے لیے MSDS اور Specification درکار ہیں، براہ کرم اسی Query میں لگا دیں۔ / Please upload the MSDS and specification for {raw_material} to {query}."),
    ("Message", "حلال سرٹیفیکیٹ ختم", "",
     "السلام علیکم۔ {query} ({raw_material}) کا حلال سرٹیفیکیٹ میعاد ختم ہو چکا ہے، تازہ سرٹیفیکیٹ لگا دیں۔ / The halal certificate on {query} has expired; please upload the current one."),
    ("Message", "Manufacturer واضح کریں", "",
     "السلام علیکم۔ {query} میں Manufacturer ({manufacturer}) اور Supplier ({supplier}) واضح کر دیں۔ / Please confirm the manufacturer and supplier for {query}."),
    ("Message", "جائزہ جاری ہے", "",
     "السلام علیکم۔ {query} ({raw_material}) زیر جائزہ ہے، فیصلہ ہوتے ہی آپ کو اطلاع مل جائے گی۔ / {query} is under review; you will be notified of the decision."),
    ("Message", "منظوری کی اطلاع", "",
     "السلام علیکم۔ {query} ({raw_material}) منظور ہو گئی ہے۔ شکریہ۔ / {query} ({raw_material}) has been approved. Thank you."),
]


def ensure_defaults():
    if frappe.db.count("Portal Template"):
        return
    for kind, title, subject, body in DEFAULTS:
        frappe.get_doc({"doctype": "Portal Template", "title": title, "kind": kind, "subject": subject, "body": body, "enabled": 1}).insert(ignore_permissions=True)
    frappe.db.commit()


@frappe.whitelist()
def list_templates(kind=None, include_disabled=0):
    _require_staff()
    ensure_defaults()
    filters = {}
    if kind in ("Email", "Message"):
        filters["kind"] = kind
    if not cint(include_disabled):
        filters["enabled"] = 1
    rows = frappe.get_all("Portal Template", filters=filters, fields=["name", "title", "kind", "subject", "body", "enabled", "modified"], order_by="kind asc, title asc", limit_page_length=500)
    return {"templates": rows, "placeholders": PLACEHOLDERS}


@frappe.whitelist(methods=["POST"])
def save_template(title, kind, body, subject=None, enabled=1, name=None):
    _require_admin()
    if kind not in ("Email", "Message"):
        frappe.throw("Kind must be Email or Message.")
    if not (title or "").strip() or not (body or "").strip():
        frappe.throw("Title and text are required.")
    unknown = set(re.findall(r"\{(\w+)\}", (subject or "") + body)) - set(PLACEHOLDERS)
    if unknown:
        frappe.throw("Unknown placeholder: " + ", ".join(sorted(unknown)))
    doc = frappe.get_doc("Portal Template", name) if name else frappe.new_doc("Portal Template")
    doc.update({"title": title.strip()[:140], "kind": kind, "subject": (subject or "").strip()[:250], "body": body.strip()[:10000], "enabled": cint(enabled)})
    doc.save(ignore_permissions=True)
    return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
def delete_template(name):
    _require_admin()
    frappe.delete_doc("Portal Template", name, ignore_permissions=True)
    return {"deleted": name}


def _context(query=None, client=None):
    values = {key: "" for key in PLACEHOLDERS}
    values.update({"date": format_date(nowdate(), "dd-MM-yyyy"), "portal_link": PORTAL,
                   "sender_name": frappe.db.get_value("User", frappe.session.user, "full_name") or ""})
    recipients = []
    if query:
        doc = frappe.get_doc("Query", query)
        doc.check_permission("read")
        client = client or doc.get("client_name")
        values.update({"query": doc.name, "raw_material": (doc.raw_material or "").strip(), "manufacturer": (doc.manufacturer or "").strip(),
                       "supplier": (doc.supplier or "").strip(), "status": doc.workflow_state or ""})
        values["portal_link"] = f"{PORTAL}/queries/{doc.name}"
        if doc.owner and "@" in doc.owner:
            recipients.append({"email": doc.owner, "label": "Query بنانے والا"})
    if client and frappe.db.exists("Client", client):
        row = frappe.db.get_value("Client", client, ["client_name", "email"], as_dict=True)
        values["client_name"] = row.client_name or client
        emails = [row.email] + frappe.get_all("Contact Email", filters={"parenttype": "Client", "parent": client}, pluck="email_id")
        for email in emails:
            for part in (email or "").replace(";", ",").split(","):
                part = part.strip()
                if EMAIL_RE.match(part) and part.lower() not in {r["email"].lower() for r in recipients}:
                    recipients.append({"email": part, "label": "کلائنٹ"})
    return values, recipients, client


def _fill(text, values):
    # A value that is not known yet keeps its {placeholder}, so it can still be filled or noticed before sending.
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1)) or m.group(0)), text or "")


@frappe.whitelist()
def render(template=None, query=None, client=None):
    """A template filled for one Query or Client, plus suggested recipients."""
    _require_staff()
    values, recipients, client = _context(query, client)
    subject = body = ""
    if template:
        row = frappe.db.get_value("Portal Template", template, ["subject", "body"], as_dict=True)
        if not row:
            frappe.throw("Template not found.")
        subject, body = _fill(row.subject, values), _fill(row.body, values)
    return {"subject": subject, "body": body, "recipients": recipients, "client": client, "values": values}


def clean_html(body):
    """Formatted text from the editor, with scripts, event handlers and unknown tags removed."""
    from frappe.utils.html_utils import sanitize_html
    return sanitize_html(body or "", linkify=True)


def plain_text(body):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", body or ""))).strip()


def email_html(body, is_html=False):
    """Text wrapped in the SANHA email layout. Plain text is escaped and links become clickable; formatted text is cleaned."""
    if is_html:
        paragraphs = f'<div dir="auto">{clean_html(body)}</div>'
    else:
        safe = html.escape(body or "")
        safe = re.sub(r"(https?://[^\s<]+)", r'<a href="\1" style="color:#1f5f5b">\1</a>', safe)
        paragraphs = "".join(f'<p dir="auto" style="margin:0 0 12px">{part.replace(chr(10), "<br>")}</p>' for part in re.split(r"\n\s*\n", safe) if part.strip())
    year = frappe.utils.getdate(nowdate()).year
    return f"""<div style="margin:0;padding:24px 12px;background:#eef2f1;font-family:Tahoma,Arial,sans-serif;color:#1f2937">
<div style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #dbe4e3">
<div style="text-align:center;padding:22px 16px 12px;border-bottom:3px solid #2c9f98"><img src="{LOGO_URL}" alt="SANHA" style="height:68px">
<h1 style="margin:8px 0 0;font-size:18px;color:#1f5f5b">SANHA Halal Pakistan</h1></div>
<div style="padding:20px 24px;line-height:1.9;font-size:15px">{paragraphs}</div>
<div style="padding:14px 20px 18px;font-size:12px;color:#6b7280;text-align:center;background:#f8fafa;border-top:1px solid #e5e7eb;line-height:1.7">
Suite 103, 2nd Floor, Plot 11-C, Lane 9, Zamzama Commercial Lane 5, D.H.A. Phase 5, Karachi, Pakistan<br>
karachi@sanha.org.pk · +92 21 35295263 · © {year} SANHA Halal Pakistan</div></div></div>"""


@frappe.whitelist()
def preview_email(body, is_html=0):
    _require_staff()
    return {"html": email_html(body, cint(is_html))}


def _addresses(value):
    items = value if isinstance(value, list) else frappe.parse_json(value) if str(value or "").strip().startswith("[") else str(value or "").replace(";", ",").split(",")
    output = []
    for item in items:
        item = str(item).strip()
        if not item:
            continue
        if not EMAIL_RE.match(item):
            frappe.throw(f"Not a valid email address: {item}")
        if item.lower() not in {o.lower() for o in output}:
            output.append(item)
    return output


@frappe.whitelist(methods=["POST"])
def send_email(recipients, subject, body, query=None, client=None, cc=None, template=None, is_html=0, reply_to_message=None):
    """Send one email from the portal. It is stored on the Query (or Client) and shown in its history and the email log."""
    _require_staff()
    to, copy = _addresses(recipients), _addresses(cc) if cc else []
    if not to:
        frappe.throw("Add at least one recipient.")
    if len(to) + len(copy) > 10:
        frappe.throw("At most 10 recipients per email.")
    is_html = cint(is_html)
    if not (subject or "").strip() or not (plain_text(body) if is_html else (body or "").strip()):
        frappe.throw("Subject and text are required.")
    if re.search(r"\{(\w+)\}", subject + body):
        frappe.throw("Some placeholders are still unfilled: " + ", ".join(sorted(set(re.findall(r"\{(\w+)\}", subject + body)))))
    original = None
    if reply_to_message:
        original = frappe.db.get_value("Communication", reply_to_message, ["name", "reference_doctype", "reference_name"], as_dict=True)
        if original and not query and original.reference_doctype == "Query":
            query = original.reference_name
    if query:
        frappe.get_doc("Query", query).check_permission("read")
    doctype, name = ("Query", query) if query else (("Client", client) if client and frappe.db.exists("Client", client) else (None, None))
    from frappe.core.doctype.communication.email import make
    result = make(doctype=doctype, name=name, content=email_html(body, is_html), subject=subject.strip()[:250],
                  recipients=", ".join(to), cc=", ".join(copy) or None, send_email=True, communication_medium="Email",
                  sender_full_name=frappe.db.get_value("User", frappe.session.user, "full_name"), print_letterhead=False)
    new_name = result.get("name") if isinstance(result, dict) else None
    if original and new_name:
        # Keep the conversation together: the reply points at the email it answers.
        frappe.db.set_value("Communication", new_name, "in_reply_to", original.name, update_modified=False)
    if doctype == "Query":
        frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Query", "reference_name": query,
                        "content": frappe.utils.escape_html(f"Email sent from the portal: \"{subject.strip()[:200]}\" to {', '.join(to)}")}).insert(ignore_permissions=True)
    return {"communication": result.get("name") if isinstance(result, dict) else None, "sent_to": to}
