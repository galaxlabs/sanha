"""Client portal accounts, managed by administrators from the Client page.

The Client record already creates its User (Client role, role and module profile, user permissions) when saved.
This module shows that account's state, repairs anything missing in one step, sets a password that meets
SANHA's password rule (with a generator), updates the person's details, enables/disables the account and,
if wanted, emails a reset link. Passwords are never stored or logged here; only the time they were set.
"""
import secrets
import string

import frappe
from frappe.utils import cint, now_datetime

ADMIN_ROLES = {"Admin", "System Manager"}
MIN_LENGTH = 10
SYMBOLS = "!@#$%^&*-_=+?"


def _require_admin():
    user = frappe.session.user
    if user != "Administrator" and not (ADMIN_ROLES & set(frappe.get_roles(user))):
        frappe.throw("Only administrators can manage client accounts.", frappe.PermissionError)
    return user


def _client(client):
    doc = frappe.get_doc("Client", client)
    if not (doc.email or "").strip():
        frappe.throw("This client has no email address; add one and save the client first.")
    return doc


def _has_password(user):
    return bool(frappe.db.sql("SELECT 1 FROM `__Auth` WHERE doctype='User' AND name=%s AND fieldname='password' LIMIT 1", (user,)))


def _min_score():
    settings = frappe.get_single("System Settings")
    return max(3, cint(settings.minimum_password_score) if cint(settings.enable_password_policy) else 0)


def policy_problems(password, user_data=()):
    """Plain reasons why a password is not accepted (empty list = accepted)."""
    from frappe.utils.password_strength import test_password_strength
    problems = []
    if len(password or "") < MIN_LENGTH:
        problems.append(f"کم از کم {MIN_LENGTH} حروف / at least {MIN_LENGTH} characters")
    if not any(c.isupper() for c in password or ""):
        problems.append("ایک بڑا انگریزی حرف / one capital letter")
    if not any(c.islower() for c in password or ""):
        problems.append("ایک چھوٹا انگریزی حرف / one small letter")
    if not any(c.isdigit() for c in password or ""):
        problems.append("ایک ہندسہ / one number")
    if not any(c in SYMBOLS or (not c.isalnum() and not c.isspace()) for c in password or ""):
        problems.append("ایک علامت جیسے ! @ # / one symbol such as ! @ #")
    if password and not problems:
        score = cint(test_password_strength(password, list(user_data)).get("score"))
        if score < _min_score():
            problems.append("پاس ورڈ آسانی سے اندازہ لگایا جا سکتا ہے؛ نام یا عام الفاظ استعمال نہ کریں / too easy to guess")
    return problems


def _generate():
    alphabet = string.ascii_letters + string.digits + SYMBOLS
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(14))
        if not policy_problems(value):
            return value


@frappe.whitelist()
def account(client):
    """State of the client's portal account and what (if anything) is missing."""
    _require_admin()
    doc = _client(client)
    email = doc.email.strip().lower()
    exists = frappe.db.exists("User", email)
    user = frappe.get_doc("User", email) if exists else None
    roles = {row.role for row in (user.get("roles") or [])} if user else set()
    perms = frappe.get_all("User Permission", filters={"user": email}, fields=["allow", "for_value"], limit_page_length=50)
    checks = {
        "user_exists": bool(user),
        "enabled": bool(user and user.enabled),
        "client_role": "Client" in roles,
        "client_permission": any(p.allow == "Client" and p.for_value == doc.name for p in perms),
        "user_permission": any(p.allow == "User" and p.for_value == email for p in perms),
        "password_set": bool(user) and _has_password(email),
    }
    return {
        "client": doc.name, "email": email, "checks": checks,
        # The portal login name is the user id (the client email); Frappe also keeps a short username.
        "username": (user.username or user.name) if user else "", "short_username": (user.username or "") if user else "",
        "missing": [key for key, ok in checks.items() if not ok],
        "user": {"first_name": user.first_name, "last_name": user.last_name, "mobile_no": user.mobile_no, "enabled": user.enabled,
                 "last_login": str(user.last_login or "") or None, "password_set_on": str(user.last_password_reset_date or "") or None,
                 "user_type": user.user_type} if user else None,
        "rule": f"کم از کم {MIN_LENGTH} حروف، بڑا اور چھوٹا حرف، ہندسہ اور علامت / at least {MIN_LENGTH} characters with capital, small, number and symbol",
    }


@frappe.whitelist(methods=["POST"])
def repair(client):
    """Create or fix the user, role, profiles and permissions in one step (same as saving the client)."""
    _require_admin()
    doc = _client(client)
    doc.provision_access()
    user = frappe.get_doc("User", doc.email.strip().lower())
    if not user.enabled:
        user.enabled = 1
        user.save(ignore_permissions=True)
    frappe.db.commit()
    return account(client)


@frappe.whitelist()
def suggest_password():
    """A strong password that meets the rule (the administrator can change it before saving)."""
    _require_admin()
    return {"password": _generate()}


@frappe.whitelist(methods=["POST"])
def check_password(password, client=None):
    _require_admin()
    data = ()
    if client and frappe.db.exists("Client", client):
        row = frappe.db.get_value("Client", client, ["client_name", "business_name", "email"], as_dict=True)
        data = tuple(filter(None, [row.client_name, row.business_name, row.email]))
    problems = policy_problems(password or "", data)
    return {"ok": not problems, "problems": problems}


@frappe.whitelist(methods=["POST"])
def set_password(client, password):
    """Set the client's portal password (after the account is repaired if needed)."""
    admin = _require_admin()
    doc = _client(client)
    email = doc.email.strip().lower()
    if not frappe.db.exists("User", email):
        doc.provision_access()
    problems = policy_problems(password or "", tuple(filter(None, [doc.client_name, doc.business_name, email])))
    if problems:
        frappe.throw("پاس ورڈ قاعدے کے مطابق نہیں: " + "، ".join(problems))
    from frappe.utils.password import update_password
    update_password(email, password, logout_all_sessions=True)
    frappe.db.set_value("User", email, "last_password_reset_date", frappe.utils.today(), update_modified=False)
    frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Client", "reference_name": doc.name,
                    "content": frappe.utils.escape_html(f"Portal password set by {admin}")}).insert(ignore_permissions=True)
    frappe.db.commit()
    return {"set": True, "when": str(now_datetime())[:16], "account": account(client)}


@frappe.whitelist(methods=["POST"])
def update_user(client, first_name=None, last_name=None, mobile_no=None, enabled=None):
    """Update the person's details on the portal account."""
    _require_admin()
    doc = _client(client)
    user = frappe.get_doc("User", doc.email.strip().lower())
    if first_name is not None and first_name.strip():
        user.first_name = first_name.strip()[:140]
    if last_name is not None:
        user.last_name = last_name.strip()[:140]
    if mobile_no is not None:
        user.mobile_no = mobile_no.strip()[:20]
    if enabled is not None:
        user.enabled = cint(enabled)
    user.save(ignore_permissions=True)
    frappe.db.commit()
    return account(client)


@frappe.whitelist(methods=["POST"])
def send_reset_link(client):
    """Email the client a link to choose their own password (uses one email)."""
    _require_admin()
    doc = _client(client)
    user = frappe.get_doc("User", doc.email.strip().lower())
    user.reset_password(send_email=True)
    return {"sent_to": user.email}
