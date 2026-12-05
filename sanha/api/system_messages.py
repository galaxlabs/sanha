"""System notices in portal Messages.

Every automated email the system sends about a Query (Frappe Notification, stored as an "Automated Message"
Communication) is also placed in the recipient's Messages, in a separate read-only conversation "SANHA اطلاعات".
No user account is created: these messages are marked is_system and grouped under the pseudo contact __system__.
"""
import re

import frappe

SYSTEM_CONTACT = "__system__"
SYSTEM_NAME = "SANHA اطلاعات"
PORTAL = "https://portal.sanha.org.pk"


def _text(value, limit):
    import html
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))).strip()[:limit]


def from_communication(doc, method=None):
    """Doc event (Communication after_insert): copy an automated Query email into each recipient's Messages."""
    if doc.communication_type != "Automated Message" or doc.sent_or_received != "Sent" or doc.reference_doctype != "Query" or not doc.reference_name:
        return
    emails = {part.strip().lower() for part in re.split(r"[,;]", doc.recipients or "") if "@" in part}
    if not emails:
        return
    users = frappe.get_all("User", filters={"name": ["in", list(emails)], "enabled": 1}, pluck="name")
    users += [u for u in frappe.get_all("User", filters={"email": ["in", list(emails)], "enabled": 1}, pluck="name") if u not in users]
    if not users:
        return
    query = frappe.db.get_value("Query", doc.reference_name, ["name", "raw_material", "workflow_state"], as_dict=True) or {}
    subject = _text(doc.subject, 200)
    lines = [subject] if subject else []
    if query:
        lines.append(f"{query.name} · {_text(query.raw_material, 120)} · حالت / Status: {query.workflow_state}")
    lines.append(f"{PORTAL}/queries/{doc.reference_name}")
    message = "\n".join(lines)
    for user in users:
        if user in ("Administrator", "Guest"):
            continue
        frappe.get_doc({"doctype": "Portal Message", "sender": "Administrator", "recipient": user, "message": message,
                        "query_reference": doc.reference_name, "is_system": 1, "subject": subject[:140]}).insert(ignore_permissions=True)


def unread_count(user):
    return frappe.db.count("Portal Message", {"recipient": user, "is_system": 1, "read_at": ["is", "not set"]})


def contact_row(user):
    total = frappe.db.count("Portal Message", {"recipient": user, "is_system": 1})
    if not total:
        return None
    last = frappe.db.get_value("Portal Message", {"recipient": user, "is_system": 1}, "creation", order_by="creation desc")
    recent = frappe.db.sql("SELECT COUNT(name) FROM `tabPortal Message` WHERE recipient=%s AND is_system=1 AND creation >= NOW() - INTERVAL 1 DAY", (user,))[0][0]
    return {"name": SYSTEM_CONTACT, "full_name": SYSTEM_NAME, "departments": ["System"], "unread": unread_count(user),
            "last_received_at": str(last) if last else None, "total_messages": total, "new_messages": int(recent), "is_system": 1}


def conversation(user):
    rows = frappe.get_all("Portal Message", filters={"recipient": user, "is_system": 1},
                          fields=["name", "sender", "recipient", "message", "query_reference", "creation", "delivered_at", "read_at", "subject"],
                          order_by="creation desc", limit_page_length=200)
    for row in rows:
        row.sender = SYSTEM_CONTACT
        row.is_system = 1
    return rows[::-1]


def mark_read(user):
    from frappe.utils import now_datetime
    now = now_datetime()
    frappe.db.sql("UPDATE `tabPortal Message` SET read_at=%s, delivered_at=COALESCE(delivered_at, %s) WHERE recipient=%s AND is_system=1 AND read_at IS NULL", (now, now, user))


TEAM_ROLES = ("Admin", "Evaluation")


def _team(roles):
    users = frappe.get_all("Has Role", filters={"parenttype": "User", "role": ["in", list(roles)]}, pluck="parent")
    return [u for u in frappe.get_all("User", filters={"name": ["in", list(set(users))], "enabled": 1, "user_type": "System User"}, pluck="name")
            if u not in ("Administrator", "Guest")]


def _client_told(doc):
    try:
        from sanha.api.client_check import summary_for_staff
        return summary_for_staff(doc)
    except Exception:
        frappe.log_error(title="Client AI check summary failed", message=frappe.get_traceback())
        return None


def _notify(users, subject, message, doc):
    for user in users:
        frappe.get_doc({"doctype": "Portal Message", "sender": "Administrator", "recipient": user, "message": message,
                        "query_reference": doc.name, "is_system": 1, "subject": subject[:140]}).insert(ignore_permissions=True)


def on_query_update(doc, method=None):
    """Doc event (Query on_update): when a client submits a Query, tell Admin and Evaluation in Messages (no email), with what
    the client AI check had told the client; when it goes to the Shariah Board, tell SB members the same."""
    if not doc.has_value_changed("workflow_state"):
        return
    told = _client_told(doc) if doc.workflow_state in ("Submitted", "Submitted to SB") else None
    if doc.workflow_state == "Submitted to SB":
        if told:
            subject = f"🤖 Client AI check / کلائنٹ کو AI کی رہنمائی: {doc.name} – {_text(doc.raw_material, 100)}"
            _notify(_team(["SB User"]), subject, "\n".join([subject, told, f"{PORTAL}/queries/{doc.name}"]), doc)
        return
    if doc.workflow_state != "Submitted":
        return
    users = frappe.get_all("Has Role", filters={"parenttype": "User", "role": ["in", list(TEAM_ROLES)]}, pluck="parent")
    users = frappe.get_all("User", filters={"name": ["in", list(set(users))], "enabled": 1, "user_type": "System User"}, pluck="name")
    client = doc.get("client_name")
    client_title = (frappe.db.get_value("Client", client, "client_name") if client and frappe.db.exists("Client", client) else client) or ""
    subject = f"📥 New query / نئی Query: {doc.name} – {_text(doc.raw_material, 120)}"
    message = "\n".join([subject, f"Client / کلائنٹ: {client_title} · Manufacturer: {_text(doc.manufacturer, 120) or '—'}",
                         *([told] if told else []), f"{PORTAL}/queries/{doc.name}"])
    for user in users:
        if user in ("Administrator", "Guest"):
            continue
        frappe.get_doc({"doctype": "Portal Message", "sender": "Administrator", "recipient": user, "message": message,
                        "query_reference": doc.name, "is_system": 1, "subject": subject[:140]}).insert(ignore_permissions=True)
