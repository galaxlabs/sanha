"""SANHA terminology for every AI text (review, in-Query assistant, material memory). Administrators edit it on the AI settings page."""
import frappe

DEFAULT_GLOSSARY = """milk fat / butterfat = دودھ کی چکنائی (چربی نہیں)
cream = بالائی
fat (vegetable, milk) = چکنائی
animal body fat, tallow, lard = چربی (صرف جانور کی چربی کے لیے)
butter = مکھن
ghee = گھی
gelatin = جیلاٹن
emulsifier = ایملسیفائر
enzyme = خامرہ (اینزائم)
processing aid = پروسیسنگ ایڈ"""

ADMIN_ROLES = {"Admin", "System Manager"}


def glossary():
    value = (frappe.db.get_single_value("AI Agent Config", "ai_glossary") or "").strip()
    return value or DEFAULT_GLOSSARY


def glossary_instruction():
    """One paragraph to append to an AI instruction."""
    return ("\nSANHA terminology (binding; use these Urdu words exactly, never the wrong alternative shown in brackets):\n" + glossary() + "\n")


def _require_admin():
    user = frappe.session.user
    if user != "Administrator" and not (ADMIN_ROLES & set(frappe.get_roles(user))):
        frappe.throw("Only administrators can change the terminology.", frappe.PermissionError)


@frappe.whitelist()
def get_glossary():
    _require_admin()
    saved = (frappe.db.get_single_value("AI Agent Config", "ai_glossary") or "").strip()
    return {"glossary": saved or DEFAULT_GLOSSARY, "customised": bool(saved)}


@frappe.whitelist(methods=["POST"])
def save_glossary(glossary=None, reset=0):
    _require_admin()
    value = "" if frappe.utils.cint(reset) else (glossary or "").strip()[:8000]
    frappe.db.set_single_value("AI Agent Config", "ai_glossary", value)
    frappe.db.commit()
    return get_glossary()
