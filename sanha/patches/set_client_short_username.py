import frappe


def execute():
    """Client.username = the portal user's own short username (not the email)."""
    for name, email in frappe.get_all("Client", filters={"email": ["is", "set"]}, fields=["name", "email"], as_list=True):
        login = (email or "").strip().lower()
        if login and frappe.db.exists("User", login):
            short = frappe.db.get_value("User", login, "username") or login
            frappe.db.set_value("Client", name, "username", short, update_modified=False)
