import frappe


def execute():
    """Fill Client.username from the existing portal user (the client email) for clients created before the field existed."""
    for name, email in frappe.get_all("Client", filters={"email": ["is", "set"]}, fields=["name", "email"], as_list=True):
        login = (email or "").strip().lower()
        if login and frappe.db.exists("User", login):
            frappe.db.set_value("Client", name, "username", login, update_modified=False)
