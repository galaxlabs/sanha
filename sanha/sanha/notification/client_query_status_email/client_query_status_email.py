import html
import re

import frappe

PORTAL = "https://portal.sanha.org.pk"
SUBJECT_LABELS = {"Approved": "✅ Approved / منظور", "Halal": "✅ Approved / منظور", "Returned": "↩️ Returned / واپس، درستی درکار",
                  "Rejected": "❌ Not approved / مسترد", "Haram": "❌ Not approved / مسترد", "Doubtful": "⚠️ Clarification needed / وضاحت درکار"}


def get_context(context):
	"""Values for the client status email: the client's display name, the portal link and the latest team comment."""
	doc = context.get("doc")
	if not doc:
		return
	client = doc.get("client_name")
	context["client_title"] = (frappe.db.get_value("Client", client, "client_name") if client and frappe.db.exists("Client", client) else client) or "Client"
	context["status_subject"] = SUBJECT_LABELS.get(doc.get("workflow_state"), "📢 " + str(doc.get("workflow_state") or ""))
	context["portal_link"] = f"{PORTAL}/queries/{doc.get('name')}"
	# Latest comment written by SANHA staff (not by the client) on this Query.
	from sanha.api.messaging import is_staff
	rows = frappe.get_all("Comment", filters={"reference_doctype": "Query", "reference_name": doc.get("name"), "comment_type": "Comment"},
	                      fields=["content", "owner"], order_by="creation desc", limit_page_length=10)
	latest = next((row for row in rows if row.owner and is_staff(row.owner)), None)
	text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", latest.content or "")) if latest else "").strip()
	context["team_note"] = text[:800]
