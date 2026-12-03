"""Material memory: what SANHA learned about a material from its own decided Queries.

The AI reads everything recorded on each decided Query of a material: the Query's own fields, the saved
document review, team comments, the workflow history (who moved it to which state and when), portal
messages and emails linked to the Query, and in-Query assistant questions. It writes a Draft memory entry.
Nothing is used until an administrator approves it. Approved entries are given to the AI review and the
in-Query assistant as Y references.

Drafts are made automatically: when a Query reaches a final decision, and every day for a batch of older
decided materials that have no memory yet (BACKFILL_PER_DAY).
"""
import json
import re

import frappe
from frappe.utils import cint, now_datetime

from sanha.api.decision_support import FINAL_STATES

ADMIN_ROLES = {"Admin", "System Manager"}
COMMON = {"care", "food", "grade", "type", "health", "product", "products", "general", "halal", "material", "with", "from", "pure"}
BACKFILL_PER_DAY = 30
MAX_QUERIES_PER_DRAFT = 6
SKIP_FIELDS = {"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "doctype", "_user_tags", "_comments",
               "_assign", "_liked_by", "_seen", "amended_from", "naming_series", "client_name", "client", "contact_person",
               "email", "contact_no", "phone", "mobile", "user", "submitted_by",
               "supplier_contact", "manufacturer_contact", "client_code"}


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
        frappe.enqueue("sanha.api.material_memory.draft_for_query", query=doc.name, queue="long", timeout=900, enqueue_after_commit=True)


def _plain(value, limit=600):
    import html
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))).strip()[:limit]


def _role(user):
    if not user:
        return "unknown"
    roles = set(frappe.get_roles(user)) if frappe.db.exists("User", user) else set()
    for label, names in (("Shariah Board", {"SB User"}), ("Evaluation", {"Evaluation"}), ("Admin", {"Admin", "System Manager"}),
                         ("Certificate Manager", {"Certificate Manager"})):
        if roles & names:
            return label
    return "Client" if frappe.db.get_value("User", user, "user_type") == "Website User" else "Staff"


def _query_fields(doc):
    """Every filled field of the Query except people's names and contact details; child tables summarised."""
    meta = frappe.get_meta("Query")
    data = {}
    for field in meta.fields:
        if field.fieldname in SKIP_FIELDS or field.fieldtype in ("Section Break", "Column Break", "Tab Break", "HTML", "Button", "Password", "Attach Image"):
            continue
        value = doc.get(field.fieldname)
        if field.fieldtype == "Table":
            rows = []
            for row in (value or [])[:15]:
                cells = {k: _plain(v, 160) for k, v in row.as_dict().items() if k not in SKIP_FIELDS and k not in ("parent", "parentfield", "parenttype") and v not in (None, "", 0)}
                if cells:
                    rows.append(cells)
            if rows:
                data[field.label or field.fieldname] = rows
        elif value not in (None, "", 0):
            data[field.label or field.fieldname] = _plain(value, 500)
    return data


def _history(doc):
    """Workflow steps with role and date, oldest first."""
    steps = []
    for row in frappe.get_all("Comment", filters={"reference_doctype": "Query", "reference_name": doc.name, "comment_type": "Workflow"},
                              fields=["content", "owner", "creation"], order_by="creation asc", limit_page_length=60):
        steps.append({"date": str(row.creation)[:16], "by": _role(row.owner), "state": _plain(row.content, 80)})
    return steps


def _conversation(doc):
    """What was asked and told about this Query: team comments, portal messages, emails, assistant questions."""
    items = []
    for row in frappe.get_all("Comment", filters={"reference_doctype": "Query", "reference_name": doc.name, "comment_type": "Comment"},
                              fields=["content", "owner", "creation"], order_by="creation asc", limit_page_length=40):
        items.append({"date": str(row.creation)[:16], "type": "comment", "by": _role(row.owner), "text": _plain(row.content)})
    if frappe.db.exists("DocType", "Portal Message"):
        for row in frappe.get_all("Portal Message", filters={"query_reference": doc.name}, fields=["sender", "recipient", "message", "creation"],
                                  order_by="creation asc", limit_page_length=40):
            items.append({"date": str(row.creation)[:16], "type": "message", "by": _role(row.sender), "to": _role(row.recipient), "text": _plain(row.message)})
    for row in frappe.get_all("Communication", filters={"reference_doctype": "Query", "reference_name": doc.name, "communication_type": "Communication"},
                              fields=["subject", "content", "sent_or_received", "sender", "creation"], order_by="creation asc", limit_page_length=20):
        items.append({"date": str(row.creation)[:16], "type": "email " + (row.sent_or_received or "").lower(), "by": _role(row.sender),
                      "subject": _plain(row.subject, 160), "text": _plain(row.content, 500)})
    if frappe.db.exists("DocType", "Query Assistant Message"):
        for row in frappe.get_all("Query Assistant Message", filters={"query": doc.name}, fields=["question", "answer", "owner", "creation"],
                                  order_by="creation asc", limit_page_length=10):
            items.append({"date": str(row.creation)[:16], "type": "assistant", "by": _role(row.owner), "text": _plain(row.question, 300), "answer": _plain(row.answer, 400)})
    items.sort(key=lambda item: item["date"])
    return items[-60:]


def _evidence(doc):
    row = frappe.db.sql("""SELECT result_json FROM `tabAI Query Review` WHERE query=%s AND status='Complete' ORDER BY modified DESC LIMIT 1""", (doc.name,))
    review = {}
    if row:
        try:
            data = json.loads(row[0][0] or "{}")
            review = {key: data.get(key) for key in ("document_facts", "components", "document_checks", "summaries") if data.get(key)}
        except ValueError:
            review = {}
    return {"query": doc.name, "decision": doc.workflow_state, "fields": _query_fields(doc), "workflow_history": _history(doc),
            "conversation": _conversation(doc), "saved_review": review}


NONE_REQUESTED = "ریکارڈ میں کوئی درخواست نہیں"

INSTRUCTION = """You maintain SANHA's material memory: short, reusable knowledge about one raw material, learned from SANHA's own decided Queries.
For each Query you get: its fields, the saved document review, the workflow history (which role moved it to which state, when),
and the conversation (team comments, portal messages, emails, assistant questions) with the role of each writer.
Write in Urdu (keep scientific names, codes, document names and company names of manufacturers/suppliers as written).
Never write the client's company name, any person's name, email address or phone number; use roles (Evaluation, Shariah Board, client, supplier).
Return compact JSON: {"material_type": text, "summary": text, "halal_points": text, "past_requests": text}.
- summary (<= 900 characters): what the material is, how it is made, and what SANHA decided before and why, naming the Query IDs. If the material can be made by more than one route (for example synthetic, fermentation, animal or plant extraction), name the routes as general industrial knowledge and say which route the evidence shows for each Query.
- halal_points (<= 700 characters): the halal-critical points staff should check next time for THIS material (origin route, animal or alcohol involvement, processing aids, carriers, coatings, the documents that settled it before), each tied to the evidence or marked as general industrial knowledge.
- past_requests (<= 700 characters): ONLY requests and replies that appear in the conversation items. For each one give the Query ID, who asked whom (roles) and what, and what was answered, staying close to the original words. A workflow state change, an approval, or a remark such as "from synthetic source" is NOT a request. Do not assume that documents were requested because they exist on the Query. If no conversation item contains a request, return exactly: "ریکارڈ میں کوئی درخواست نہیں" and nothing else.
- material_type: the CATEGORY or GRADE of the material in a few words, never its own product or trade name. Examples: "Pak pure desi ghee" -> "ghee (milk fat)"; "Spout Orange" -> "PP plastic"; "Glycerine (Vegetable)" -> "vegetable glycerin, food grade"; "BOPP Film" -> "BOPP film (polypropylene)". Use the evidence; if the category is not clear, return an empty string.
Use only the supplied evidence and the existing approved memory. Mark general industrial knowledge with "عام صنعتی علم:". Never invent decisions, requests, replies or sources."""


def _draft(key, material, docs, fresh=False):
    """Draft or update the Draft memory entry for one material from the given decided Queries."""
    approved = frappe.get_all("Material Memory", filters={"material_key": key, "status": "Approved"}, fields=["summary", "halal_points", "material_type", "past_requests"], limit_page_length=1)
    approved_notes = frappe.get_all("Material Memory", filters={"material_key": key, "status": "Approved"}, fields=["notes"], limit_page_length=1)
    draft_name = frappe.db.get_value("Material Memory", {"material_key": key, "status": "Draft"})
    draft = frappe.get_doc("Material Memory", draft_name) if draft_name else None
    queries = [] if fresh else [name for name in ((draft.source_queries if draft else "") or "").split(",") if name.strip()]
    docs = [doc for doc in docs if fresh or doc.name not in queries or not (draft and draft.summary)]
    if not docs:
        return {"status": "already_included", "name": draft.name if draft else None}
    evidence, size = [], 0
    talk = {}
    for doc in docs[:MAX_QUERIES_PER_DRAFT]:
        facts = _evidence(doc)
        talk[doc.name] = len(facts["conversation"])
        item = json.dumps(facts, ensure_ascii=False, default=str)[:14000]
        if evidence and size + len(item) > 48000:
            break
        evidence.append(item)
        size += len(item)
    from sanha.api.chat import _call_llm
    config = frappe.get_single("AI Agent Config").as_dict()
    existing = {"approved_memory": approved[0] if approved else None,
                "current_draft": {"summary": draft.summary, "halal_points": draft.halal_points, "past_requests": draft.get("past_requests")} if draft and not fresh else None}
    payload = json.dumps({"material": material, "existing": existing}, ensure_ascii=False, default=str) + "\nNEW EVIDENCE (one JSON per Query):\n" + "\n".join(evidence)
    from sanha.api.ai_terms import glossary_instruction
    notes = [n for n in [draft.get("notes") if draft else None] + [a.get("notes") for a in approved_notes] if (n or "").strip()]
    if notes:
        payload = "ADMIN CORRECTIONS (binding; follow them exactly and fix any earlier wording):\n" + "\n".join(notes) + "\n\n" + payload
    reply = _call_llm(config, [{"role": "system", "content": INSTRUCTION + glossary_instruction()}, {"role": "user", "content": payload}],
                      purpose="material_memory", reference=docs[0].name)
    try:
        parsed = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", str(reply or "").strip()))
    except ValueError:
        frappe.log_error(title="Material memory: unreadable AI reply", message=str(reply)[:2000])
        return {"status": "unreadable_reply"}
    used = [doc.name for doc in docs[:len(evidence)]]
    parsed["past_requests"] = _checked_requests(str(parsed.get("past_requests") or ""), talk)
    entry = draft or frappe.new_doc("Material Memory")
    entry.material = (material or "").strip()[:140]
    entry.material_key = key
    entry.material_type = _clean_type(parsed.get("material_type"), material)
    entry.summary = str(parsed.get("summary") or "")[:2000]
    entry.halal_points = str(parsed.get("halal_points") or "")[:1600]
    entry.past_requests = str(parsed.get("past_requests") or "")[:1600]
    entry.status = "Draft"
    entry.source_queries = ",".join(sorted(set(queries + used)))[:2000]
    entry.generated_on = now_datetime()
    entry.save(ignore_permissions=True) if entry.name else entry.insert(ignore_permissions=True)
    frappe.db.commit()
    return {"status": "drafted", "name": entry.name, "queries": used}


def _checked_requests(value, talk):
    """Keep the AI's account of requests only where the record has conversation to support it."""
    value = value.strip()
    if not any(talk.values()):
        return NONE_REQUESTED
    named = set(re.findall(r"Query-\d+", value))
    if named and not any(talk.get(name) for name in named):
        return NONE_REQUESTED
    # A real account must not also end with "nothing requested".
    if value != NONE_REQUESTED and value.endswith(NONE_REQUESTED):
        value = value[: -len(NONE_REQUESTED)].rstrip(" ۔.")
    return value or NONE_REQUESTED


def _clean_type(value, material):
    """Drop a type that only repeats the material's own name (e.g. "Pak pure desi ghee" for "Pak pure desi ghee")."""
    value = re.sub(r"\s+", " ", str(value or "")).strip()[:140]
    if not value:
        return ""
    words = lambda text: [w for w in re.findall(r"\w+", (text or "").lower()) if w not in COMMON]
    own, given = words(material), words(value)
    if not given or given == own or (len(given) >= 2 and all(w in own for w in given)):
        return ""
    return value


def _decided_queries_for(key, limit=MAX_QUERIES_PER_DRAFT):
    first = key.split(" ")[0]
    rows = frappe.get_all("Query", filters={"workflow_state": ["in", list(FINAL_STATES)], "raw_material": ["like", "%" + first + "%"]},
                          fields=["name", "raw_material", "modified"], order_by="modified desc", limit_page_length=500)
    return [row.name for row in rows if material_key(row.raw_material) == key][:limit]


@frappe.whitelist()
def draft_for_query(query):
    """Draft or update a Draft memory entry from one decided Query (plus up to five other decided Queries of the same material)."""
    doc = frappe.get_doc("Query", query)
    if doc.workflow_state not in FINAL_STATES or not (doc.raw_material or "").strip():
        return {"status": "skipped"}
    key = material_key(doc.raw_material)
    others = [name for name in _decided_queries_for(key) if name != doc.name][: MAX_QUERIES_PER_DRAFT - 1]
    return _draft(key, doc.raw_material, [doc] + [frappe.get_doc("Query", name) for name in others])


def _failed_keys():
    return set(json.loads(frappe.cache().get_value("sanha:material-memory:failed") or "[]"))


def backfill_candidates(limit=BACKFILL_PER_DAY):
    """Decided materials with no memory entry yet (any status), most-used first."""
    rows = frappe.db.sql("""SELECT raw_material, COUNT(*) AS total, MAX(modified) AS latest FROM `tabQuery`
                            WHERE workflow_state IN %(states)s AND IFNULL(raw_material, '') != ''
                            GROUP BY raw_material ORDER BY total DESC, latest DESC""", {"states": tuple(FINAL_STATES)}, as_dict=True)
    known = set(frappe.get_all("Material Memory", pluck="material_key", limit_page_length=0))
    failed = _failed_keys()
    seen, output = set(), []
    for row in rows:
        key = material_key(row.raw_material)
        if not key or key in known or key in failed or key in seen:
            continue
        seen.add(key)
        output.append((key, row.raw_material))
        if len(output) >= limit:
            break
    return output


def backfill(limit=BACKFILL_PER_DAY):
    """Make drafts for older decided materials. Runs daily; an administrator can also start it."""
    done, failed = [], _failed_keys()
    original = frappe.session.user
    frappe.set_user("Administrator")
    try:
        for key, material in backfill_candidates(cint(limit) or BACKFILL_PER_DAY):
            names = _decided_queries_for(key)
            if not names:
                failed.add(key)
                continue
            try:
                result = _draft(key, material, [frappe.get_doc("Query", name) for name in names])
            except Exception as error:
                frappe.db.rollback()
                frappe.log_error(title=f"Material memory backfill failed: {material}"[:140])
                result = {"status": "failed", "error": str(error)[:200]}
            if result.get("status") != "drafted":
                failed.add(key)
            done.append({"material": material, "status": result.get("status")})
            if "budget" in result.get("error", ""):
                break  # daily AI budget reached; continue tomorrow
    finally:
        frappe.set_user(original)
        frappe.cache().set_value("sanha:material-memory:failed", json.dumps(sorted(failed)), expires_in_sec=7 * 86400)
    frappe.cache().set_value("sanha:material-memory:last-backfill", json.dumps({"at": str(now_datetime()), "count": len(done),
                                                                               "drafted": sum(1 for d in done if d["status"] == "drafted")}))
    return done


def daily():
    frappe.enqueue("sanha.api.material_memory.backfill", queue="long", timeout=3600)


def memory_references(doc, limit=3):
    """Approved memory for this material (Y references). Matching is by the material's main words."""
    key = material_key(doc.raw_material)
    if not key:
        return []
    query_words = set(key.split())
    rows = frappe.get_all("Material Memory", filters={"status": "Approved"},
                          fields=["name", "material", "material_key", "material_type", "summary", "halal_points", "past_requests", "source_queries", "approved_on", "notes"],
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
                                 "halal_points": row.halal_points, "past_requests": row.past_requests,
                                 "admin_note": row.notes, "learned_from": row.source_queries}, ensure_ascii=False),
             "scope": "SANHA-approved memory from earlier decisions; general guidance, not evidence about this supplier's product."}
            for i, (_, row) in enumerate(scored[:limit])]


@frappe.whitelist()
def admin_list(status=None, search=None):
    _require_admin()
    filters = {"status": status} if status else {}
    rows = frappe.get_all("Material Memory", filters=filters,
                          fields=["name", "material", "material_type", "status", "summary", "halal_points", "past_requests", "source_queries", "generated_on", "approved_by", "approved_on", "notes", "modified"],
                          order_by="modified desc", limit_page_length=500)
    needle = (search or "").strip().lower()
    return [row for row in rows if not needle or needle in (row.material or "").lower()]


@frappe.whitelist()
def admin_progress():
    """How many decided materials exist, how many have memory, and the last daily batch."""
    _require_admin()
    total = frappe.db.sql("""SELECT COUNT(DISTINCT LOWER(TRIM(raw_material))) FROM `tabQuery` WHERE workflow_state IN %(s)s AND IFNULL(raw_material,'')!=''""",
                          {"s": tuple(FINAL_STATES)})[0][0]
    counts = dict(frappe.db.sql("SELECT status, COUNT(*) FROM `tabMaterial Memory` GROUP BY status"))
    last = json.loads(frappe.cache().get_value("sanha:material-memory:last-backfill") or "null")
    return {"decided_materials": cint(total), "counts": counts, "per_day": BACKFILL_PER_DAY, "last_batch": last}


@frappe.whitelist(methods=["POST"])
def admin_backfill(limit=10):
    """Start a batch now (in the background)."""
    _require_admin()
    limit = min(max(cint(limit), 1), 50)
    frappe.enqueue("sanha.api.material_memory.backfill", queue="long", timeout=3600, limit=limit)
    return {"queued": limit}


@frappe.whitelist(methods=["POST"])
def admin_save(name, summary=None, halal_points=None, material_type=None, notes=None, status=None, past_requests=None):
    """Edit an entry; approving or rejecting records who did it and when."""
    user = _require_admin()
    entry = frappe.get_doc("Material Memory", name)
    for field, value in (("summary", summary), ("halal_points", halal_points), ("material_type", material_type), ("notes", notes), ("past_requests", past_requests)):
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


@frappe.whitelist(methods=["POST"])
def admin_redo(name):
    """Make this Draft again from the decided Queries, without showing the AI the earlier draft text."""
    _require_admin()
    entry = frappe.get_doc("Material Memory", name)
    if entry.status != "Draft":
        frappe.throw("Only a Draft can be made again.")
    names = _decided_queries_for(entry.material_key) or [n for n in (entry.source_queries or "").split(",") if n.strip()][:MAX_QUERIES_PER_DRAFT]
    if not names:
        frappe.throw("No decided Query found for this material.")
    return _draft(entry.material_key, entry.material, [frappe.get_doc("Query", n) for n in names], fresh=True)


def redo_drafts(names):
    """Background: redo several Drafts (administrator request)."""
    done = []
    for name in names:
        try:
            entry = frappe.get_doc("Material Memory", name)
            if entry.status == "Draft":
                found = _decided_queries_for(entry.material_key)
                done.append(_draft(entry.material_key, entry.material, [frappe.get_doc("Query", n) for n in found], fresh=True).get("status"))
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title=f"Material memory redo failed: {name}")
    return done


@frappe.whitelist(methods=["POST"])
def admin_redo_all_drafts():
    """Redo every current Draft in the background (for example after the AI instruction changed)."""
    _require_admin()
    names = frappe.get_all("Material Memory", filters={"status": "Draft"}, pluck="name", limit_page_length=200)
    frappe.enqueue("sanha.api.material_memory.redo_drafts", queue="long", timeout=3600, names=names)
    return {"queued": len(names)}
