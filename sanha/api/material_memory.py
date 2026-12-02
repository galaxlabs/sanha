"""Material memory: what SANHA learned about a material from its own decisions and team comments.

When a Query reaches a final decision, the AI drafts or updates a Draft memory entry for that material
from the decision, the team comments and the saved review. Nothing is used until an administrator
approves it. Approved entries are given to the AI review and the in-Query assistant as Y references.
"""
import json
import re

import frappe
from frappe.utils import now_datetime

from sanha.api.decision_support import FINAL_STATES

ADMIN_ROLES = {"Admin", "System Manager"}
COMMON = {"care", "food", "grade", "type", "health", "product", "products", "general", "halal", "material", "with", "from", "pure"}


def material_key(material):
    """Lower case, single spaces, no punctuation: the same material always gets the same key."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (material or "").lower())).strip()[:140]


def _require_admin():
    user = frappe.session.user
    if user != "Administrator" and not (ADMIN_ROLES & set(frappe.get_roles(user))):
        frappe.throw("Only administrators can manage material memory.", frappe.PermissionError)
    return user


def on_query_update(doc, method=None):
    """Doc event: a Query just reached a final decision; draft memory in the background."""
    if doc.workflow_state in FINAL_STATES and doc.has_value_changed("workflow_state") and (doc.raw_material or "").strip():
        frappe.enqueue("sanha.api.material_memory.draft_for_query", query=doc.name, queue="long", timeout=600, enqueue_after_commit=True)


def _evidence(doc):
    from sanha.api.staff_review import team_comment_references
    row = frappe.db.sql("""SELECT result_json FROM `tabAI Query Review` WHERE query=%s AND status='Complete' ORDER BY modified DESC LIMIT 1""", (doc.name,))
    review = {}
    if row:
        try:
            data = json.loads(row[0][0] or "{}")
            review = {key: data.get(key) for key in ("document_facts", "components", "document_checks", "summaries") if data.get(key)}
        except ValueError:
            review = {}
    comments = [json.loads(ref["text"]) for ref in team_comment_references(doc, []) if json.loads(ref["text"]).get("this_query")]
    return {"query": doc.name, "material": doc.raw_material, "decision": doc.workflow_state, "manufacturer": doc.manufacturer,
            "supplier": doc.supplier, "query_types": doc.query_types, "team_comments": comments, "saved_review": review}


INSTRUCTION = """You maintain SANHA's material memory: short, reusable knowledge about one raw material, learned from SANHA's own final decisions and staff comments.
Write in Urdu (keep scientific names, codes and company names as written). Return compact JSON: {"material_type": text, "summary": text, "halal_points": text}.
- summary (<= 900 characters): what the material is, its usual sources and manufacturing route, and what SANHA decided before and why, naming the Query IDs.
- halal_points (<= 700 characters): the halal-critical points staff should check next time (animal or alcohol origin, processing aids, coatings, carriers, certificates or declarations needed), each tied to the evidence.
- material_type: the exact type or grade if the evidence shows it (for example PET, PP, glass, sodium caseinate), otherwise an empty string.
Use only the supplied evidence and the existing memory. Mark general industrial knowledge with "عام صنعتی علم:". Never invent decisions or sources."""


@frappe.whitelist()
def draft_for_query(query):
    """Draft or update a Draft memory entry from one decided Query. Approved entries are never changed here."""
    doc = frappe.get_doc("Query", query)
    if doc.workflow_state not in FINAL_STATES or not (doc.raw_material or "").strip():
        return {"status": "skipped"}
    key = material_key(doc.raw_material)
    approved = frappe.get_all("Material Memory", filters={"material_key": key, "status": "Approved"}, fields=["summary", "halal_points", "material_type"], limit_page_length=1)
    draft_name = frappe.db.get_value("Material Memory", {"material_key": key, "status": "Draft"})
    draft = frappe.get_doc("Material Memory", draft_name) if draft_name else None
    queries = [name for name in (draft.source_queries or "").split(",") if name.strip()] if draft else []
    if doc.name in queries and draft and draft.summary:
        return {"status": "already_included", "name": draft.name}
    from sanha.api.chat import _call_llm
    config = frappe.get_single("AI Agent Config").as_dict()
    existing = {"approved_memory": approved[0] if approved else None,
                "current_draft": {"summary": draft.summary, "halal_points": draft.halal_points} if draft else None}
    reply = _call_llm(config, [{"role": "system", "content": INSTRUCTION},
                               {"role": "user", "content": json.dumps({"existing": existing, "new_evidence": _evidence(doc)}, ensure_ascii=False, default=str)[:30000]}],
                      purpose="material_memory", reference=doc.name)
    try:
        parsed = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", str(reply or "").strip()))
    except ValueError:
        frappe.log_error(title="Material memory: unreadable AI reply", message=str(reply)[:2000])
        return {"status": "unreadable_reply"}
    entry = draft or frappe.new_doc("Material Memory")
    entry.material = doc.raw_material.strip()[:140]
    entry.material_key = key
    entry.material_type = str(parsed.get("material_type") or "")[:140]
    entry.summary = str(parsed.get("summary") or "")[:2000]
    entry.halal_points = str(parsed.get("halal_points") or "")[:1600]
    entry.status = "Draft"
    entry.source_queries = ",".join(sorted(set(queries + [doc.name])))[:2000]
    entry.generated_on = now_datetime()
    entry.save(ignore_permissions=True) if entry.name else entry.insert(ignore_permissions=True)
    frappe.db.commit()
    return {"status": "drafted", "name": entry.name}


def memory_references(doc, limit=3):
    """Approved memory for this material (Y references). Matching is by the material's main words."""
    key = material_key(doc.raw_material)
    if not key:
        return []
    query_words = set(key.split())
    rows = frappe.get_all("Material Memory", filters={"status": "Approved"},
                          fields=["name", "material", "material_key", "material_type", "summary", "halal_points", "source_queries", "approved_on"],
                          order_by="approved_on desc", limit_page_length=500)
    scored = []
    for row in rows:
        # Every distinctive word of the remembered material must appear: "PET Bottle" never matches "Glass bottle".
        memory_words = [w for w in (row.material_key or "").split() if len(w) >= 3 and w not in COMMON]
        if row.material_key == key:
            score = 100
        elif memory_words and all(word in query_words for word in memory_words):
            score = len(memory_words)
        else:
            score = 0
        if score:
            scored.append((score, row))
    scored.sort(key=lambda item: -item[0])
    return [{"id": f"Y{i + 1}", "kind": "material_memory", "title": f"SANHA memory: {row.material}",
             "text": json.dumps({"material": row.material, "type": row.material_type, "summary": row.summary,
                                 "halal_points": row.halal_points, "learned_from": row.source_queries}, ensure_ascii=False),
             "scope": "SANHA-approved memory from earlier decisions; general guidance, not evidence about this supplier's product."}
            for i, (_, row) in enumerate(scored[:limit])]


@frappe.whitelist()
def admin_list(status=None, search=None):
    _require_admin()
    filters = {"status": status} if status else {}
    rows = frappe.get_all("Material Memory", filters=filters,
                          fields=["name", "material", "material_type", "status", "summary", "halal_points", "source_queries", "generated_on", "approved_by", "approved_on", "notes", "modified"],
                          order_by="modified desc", limit_page_length=500)
    needle = (search or "").strip().lower()
    return [row for row in rows if not needle or needle in (row.material or "").lower()]


@frappe.whitelist(methods=["POST"])
def admin_save(name, summary=None, halal_points=None, material_type=None, notes=None, status=None):
    """Edit an entry; approving or rejecting records who did it and when."""
    user = _require_admin()
    entry = frappe.get_doc("Material Memory", name)
    for field, value in (("summary", summary), ("halal_points", halal_points), ("material_type", material_type), ("notes", notes)):
        if value is not None:
            entry.set(field, value)
    if status in ("Draft", "Approved", "Rejected") and status != entry.status:
        if status == "Approved":
            # Only one approved entry per material: the newly approved one replaces the older one.
            for old in frappe.get_all("Material Memory", filters={"material_key": entry.material_key, "status": "Approved", "name": ["!=", entry.name]}, pluck="name"):
                frappe.db.set_value("Material Memory", old, "status", "Rejected")
            entry.approved_by = user
            entry.approved_on = now_datetime()
        entry.status = status
    entry.save(ignore_permissions=True)
    frappe.db.commit()
    return {"name": entry.name, "status": entry.status}


@frappe.whitelist(methods=["POST"])
def admin_generate(query):
    """Administrator asks for a draft from one decided Query (for example an older decision)."""
    _require_admin()
    return draft_for_query(query)
