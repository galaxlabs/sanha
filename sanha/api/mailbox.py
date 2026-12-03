"""Portal mailbox: emails Frappe pulls from a configured incoming Email Account (IMAP), plus emails sent from the portal.

Frappe stores every pulled email as a Communication. This module lists them, shows one email (cleaned HTML and
attachments), marks read/unread, links an email to a Query (so it appears in the Query history and the material
memory), and asks Frappe to pull new emails now. A received email whose subject or text names a Query number is
linked to that Query automatically.
"""
import re

import frappe
from frappe.utils import cint

ACCESS_ROLES = {"Admin", "System Manager", "Evaluation"}
ADMIN_ROLES = {"Admin", "System Manager"}
QUERY_ID = re.compile(r"Query-\d{10}")


def _roles():
    return set(frappe.get_roles(frappe.session.user))


def _require_access():
    if frappe.session.user != "Administrator" and not (ACCESS_ROLES & _roles()):
        frappe.throw("Only administrators and the Evaluation team can open the mailbox.", frappe.PermissionError)


def _require_admin():
    if frappe.session.user != "Administrator" and not (ADMIN_ROLES & _roles()):
        frappe.throw("Only administrators can do this.", frappe.PermissionError)


def _base_filters():
    return {"communication_type": "Communication", "communication_medium": "Email"}


@frappe.whitelist()
def overview():
    """Configured incoming accounts and counts for the folder tabs."""
    _require_access()
    accounts = frappe.get_all("Email Account", filters={"enable_incoming": 1},
                              fields=["name", "email_id", "use_imap", "enable_incoming", "modified"], limit_page_length=20)
    base = _base_filters()
    return {
        "accounts": accounts,
        "can_sync": frappe.session.user == "Administrator" or bool(ADMIN_ROLES & _roles()),
        "counts": {
            "inbox": frappe.db.count("Communication", {**base, "sent_or_received": "Received"}),
            "unread": frappe.db.count("Communication", {**base, "sent_or_received": "Received", "seen": 0}),
            "unlinked": frappe.db.count("Communication", {**base, "sent_or_received": "Received", "reference_doctype": ["in", ["", None]]}),
            "sent": frappe.db.count("Communication", {**base, "sent_or_received": "Sent"}),
        },
    }


@frappe.whitelist()
def list_messages(folder="inbox", search=None, account=None, unread_only=0, start=0, limit=50):
    _require_access()
    filters = _base_filters()
    if folder == "sent":
        filters["sent_or_received"] = "Sent"
    else:
        filters["sent_or_received"] = "Received"
        if folder == "unlinked":
            filters["reference_doctype"] = ["in", ["", None]]
    if account:
        filters["email_account"] = account
    if cint(unread_only):
        filters["seen"] = 0
    or_filters = None
    needle = (search or "").strip()
    if needle:
        like = f"%{needle}%"
        or_filters = [["subject", "like", like], ["sender", "like", like], ["sender_full_name", "like", like],
                      ["recipients", "like", like], ["reference_name", "like", like]]
    page = min(max(cint(limit), 1), 200)
    rows = frappe.get_all("Communication", filters=filters, or_filters=or_filters,
                          fields=["name", "subject", "sender", "sender_full_name", "recipients", "cc", "creation", "communication_date",
                                  "seen", "has_attachment", "reference_doctype", "reference_name", "email_account", "sent_or_received", "delivery_status"],
                          order_by="communication_date desc, creation desc", start=cint(start), limit_page_length=page + 1)
    return {"rows": rows[:page], "has_more": len(rows) > page}


def _attachments(name):
    return frappe.get_all("File", filters={"attached_to_doctype": "Communication", "attached_to_name": name},
                          fields=["name", "file_name", "file_url", "file_size", "is_private"], limit_page_length=50)


@frappe.whitelist()
def get_message(name, mark_seen=1):
    """One email: cleaned HTML, people, link and attachments. Opening it marks it as read."""
    _require_access()
    doc = frappe.get_doc("Communication", name)
    if doc.communication_medium != "Email" or doc.communication_type != "Communication":
        frappe.throw("Not an email.")
    from sanha.api.templates import clean_html
    if cint(mark_seen) and doc.sent_or_received == "Received" and not doc.seen:
        frappe.db.set_value("Communication", name, "seen", 1, update_modified=False)
    return {"name": doc.name, "subject": doc.subject, "sender": doc.sender, "sender_full_name": doc.sender_full_name,
            "recipients": doc.recipients, "cc": doc.cc, "date": str(doc.communication_date or doc.creation),
            "sent_or_received": doc.sent_or_received, "reference_doctype": doc.reference_doctype, "reference_name": doc.reference_name,
            "email_account": doc.email_account, "in_reply_to": doc.in_reply_to, "html": clean_html(doc.content or ""),
            "attachments": _attachments(doc.name), "query_hint": sorted(set(QUERY_ID.findall(f"{doc.subject or ''} {doc.content or ''}")))[:5]}


@frappe.whitelist(methods=["POST"])
def set_seen(name, seen=1):
    _require_access()
    frappe.db.set_value("Communication", name, "seen", 1 if cint(seen) else 0, update_modified=False)
    return {"name": name, "seen": cint(seen)}


def _link(name, query, by):
    frappe.db.set_value("Communication", name, {"reference_doctype": "Query", "reference_name": query}, update_modified=False)
    subject = frappe.db.get_value("Communication", name, "subject") or ""
    frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Query", "reference_name": query,
                    "content": frappe.utils.escape_html(f"Email linked to this Query by {by}: \"{subject[:200]}\"")}).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def link_query(name, query):
    """Attach an email to a Query; it then shows in the Query history and is read by the material memory."""
    _require_access()
    query = (query or "").strip()
    if not frappe.db.exists("Query", query):
        frappe.throw(f"Query {query} not found.")
    _link(name, query, frappe.session.user)
    return {"name": name, "query": query}


@frappe.whitelist(methods=["POST"])
def unlink_query(name):
    _require_access()
    frappe.db.set_value("Communication", name, {"reference_doctype": None, "reference_name": None}, update_modified=False)
    return {"name": name}


@frappe.whitelist(methods=["POST"])
def sync_now():
    """Ask Frappe to pull new emails from every incoming account now (runs in the background)."""
    _require_admin()
    accounts = frappe.get_all("Email Account", filters={"enable_incoming": 1}, pluck="name")
    if not accounts:
        frappe.throw("No incoming email account is configured yet.")
    for account in accounts:
        frappe.enqueue("frappe.email.doctype.email_account.email_account.pull_from_email_account", queue="long",
                       timeout=1800, email_account=account, job_id=f"sanha-mailbox-pull-{account}", deduplicate=True)
    return {"queued": accounts}


def auto_link(doc, method=None):
    """Doc event: a received email that names exactly one existing Query is linked to it."""
    if doc.communication_medium != "Email" or doc.sent_or_received != "Received" or doc.reference_doctype:
        return
    found = [q for q in sorted(set(QUERY_ID.findall(f"{doc.subject or ''} {doc.content or ''}"))) if frappe.db.exists("Query", q)]
    if len(found) == 1:
        _link(doc.name, found[0], "automatic Query number match")
