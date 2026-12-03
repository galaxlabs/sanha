"""In-Query assistant for SANHA staff (Evaluation, Shariah Board, Admin).

Scope is fixed in two places: the code only gathers halal-evaluation information (this Query, its saved
review, team comments, SANHA policies, approved knowledge sources, E-Numbers and public chemistry), and
the instruction forbids any other work. Requests to write code or create images, video, audio or voice
are refused by code before any AI call. Each question and answer is saved with its sources.
"""
import json
import re

import frappe

ASSISTANT_ROLES = {"Evaluation", "SB User", "Admin", "System Manager"}
CAS = re.compile(r"\b\d{2,7}-\d{2}-\d\b")
CREATE_VERBS = r"(?:write|create|make|generate|build|draw|design|compose|record|produce|clone|imitate|بنا|بناؤ|بنائیں|بنادو|بنا دو|لکھ دو|ریکارڈ|نقل)"
OFF_SCOPE_OBJECTS = r"(?:code|program|script|software|app|website|html|css|javascript|python|sql|image|picture|photo|logo|drawing|video|animation|voice|audio|song|music|podcast|speech|کوڈ|پروگرام|ویب سائٹ|تصویر|ڈرائنگ|لوگو|ویڈیو|آواز|گانا|موسیقی)"
OFF_SCOPE = re.compile(CREATE_VERBS + r".{0,60}?" + OFF_SCOPE_OBJECTS + r"|" + OFF_SCOPE_OBJECTS + r".{0,40}?" + CREATE_VERBS, re.IGNORECASE)
REFUSAL = ("معذرت، یہ اسسٹنٹ صرف اسی Query کی حلال جانچ میں مدد کرتا ہے: مادہ، اجزاء، دستاویزات، ماخذ اور پالیسی۔ "
           "کوڈ لکھنا، تصویر، ویڈیو یا آواز بنانا یا ان کی نقل کرنا اس کے دائرے میں نہیں۔")


MODEL_REFUSAL = re.compile(r"جواب نہیں دے سکتا|صرف (?:اسی|موجودہ) (?:Query|کوئری)|دائرے (?:میں|سے) (?:نہیں|باہر)|can(?:not|'t) (?:answer|help)|only answer questions", re.IGNORECASE)
URDU_LETTERS = re.compile(r"[\u0600-\u06FF]")


def _search_text(doc, question):
    """A short English web search phrase for the question and this material (company names are removed later)."""
    material = (doc.raw_material or "").strip()
    if not URDU_LETTERS.search(question or ""):
        return f"{material} {question}"[:300]
    from sanha.api.chat import _call_llm
    prompt = [{"role": "system", "content": "Turn the staff question into ONE short English web search query (at most 12 words) about the raw material. Translate Urdu and Roman Urdu terms (ملک فیٹ = milk fat, بالائی = cream). No company names. Reply with the query only."},
              {"role": "user", "content": f"Raw material: {material}\nQuestion: {question}"}]
    try:
        reply = str(_call_llm(frappe.get_single("AI Agent Config").as_dict(), prompt, purpose="query_assistant_search", reference=doc.name) or "")
    except Exception:
        reply = ""
    reply = re.sub(r"[\"\n]+", " ", reply).strip()
    if not reply or reply.startswith("AI provider unavailable") or URDU_LETTERS.search(reply):
        return material
    return reply[:200]


def _require_assistant_user():
    user = frappe.session.user
    if user != "Administrator" and not (ASSISTANT_ROLES & set(frappe.get_roles(user))):
        frappe.throw("The Query assistant is for Evaluation, Shariah Board and Admin staff.", frappe.PermissionError)
    return user


def _saved_review(query):
    row = frappe.db.sql("""SELECT result_json FROM `tabAI Query Review` WHERE query=%s AND status='Complete'
                           ORDER BY modified DESC LIMIT 1""", (query,))
    if not row:
        return {}
    try:
        data = json.loads(row[0][0] or "{}")
    except ValueError:
        return {}
    keep = ("document_checks", "components", "document_facts", "summaries", "assessment", "department_notes", "follow_up_questions", "findings")
    return {key: data.get(key) for key in keep if data.get(key)}


def _history(query, limit=6):
    rows = frappe.get_all("Query Assistant Message", filters={"query": query, "refused": 0}, fields=["question", "answer"],
                          order_by="creation desc", limit_page_length=limit)
    messages = []
    for row in reversed(rows):
        # Older refusals were saved before they were flagged; leave them out too.
        if MODEL_REFUSAL.search(row.answer or "") and len(row.answer or "") < 400:
            continue
        messages.append({"role": "user", "content": row.question})
        messages.append({"role": "assistant", "content": row.answer})
    return messages


def _context(doc, message):
    from sanha.api.chat import _e_number_context, _knowledge_context
    from sanha.api.public_references import chemistry
    from sanha.api.staff_review import policy_references, team_comment_references

    public = []
    for term in ([doc.raw_material] + CAS.findall(message or ""))[:4]:
        sources, status = chemistry(term)
        public.append({"term": term, "status": status, "sources": [{"title": s.get("title"), "url": s.get("url"), "text": s.get("text", "")[:1500]} for s in sources]})
    return {
        "query": {field: doc.get(field) for field in ("name", "raw_material", "query_types", "supplier", "manufacturer", "manufacturer_contact", "workflow_state")},
        "documents": [{"row": i + 1, "type": row.documents, "issue_date": str(row.issue_date or ""), "expiry_date": str(row.expiry_date or "")} for i, row in enumerate(doc.documents or [])],
        "saved_review": _saved_review(doc.name),
        "team_comments": team_comment_references(doc, []),
        "material_memory": __import__("sanha.api.material_memory", fromlist=["memory_references"]).memory_references(doc),
        "sanha_policies": policy_references(),
        "knowledge_sources": _knowledge_context(" ".join([doc.raw_material or "", message or ""]), True),
        "e_numbers": _e_number_context(" ".join([doc.raw_material or "", message or ""])),
        "public_chemistry": public,
    }


INSTRUCTION = """You are the SANHA in-Query assistant for SANHA staff (Evaluation, Shariah Board, Admin). Answer in Urdu.
Scope: helping staff evaluate THIS Query. In scope (answer these): the material and anything about what it is, its synonyms and Urdu/English names, ingredients, composition, how it is made, raw-material origin (animal, plant, synthetic, microbial), processing aids, food science and chemistry terms that help judge it, its documents, the related SANHA policies, approved knowledge sources, E-Numbers, earlier decisions and team comments. Example: on a butter Query, "is milk fat the same as cream (بالائی)?" is in scope and must be answered. Staff may write Urdu or Roman Urdu for English terms (ملک فیٹ = milk fat, بالائی = cream, جیلاٹن = gelatin); understand them. When in doubt, answer. Refuse, in one polite sentence, ONLY clearly unrelated tasks: writing code, creating or editing images, video, audio or voice, imitating a voice, or topics with no link to evaluating this material.
Rules:
- Use only the supplied context and the conversation. Name the source of each fact (document row, saved review, team comment, SANHA policy, knowledge source title, E-Number code, PubChem).
- When you add general industrial or chemical knowledge that no supplied source confirms, start that part with "عام صنعتی علم:" and never present it as evidence about this supplier's product.
- SANHA policies are binding rules; follow them. Team comments and approved material memory are SANHA's own experience; consider them first.
- A halal declaration is the manufacturer's own statement; a halal certificate is issued by a certification body. Never confuse them.
- web_results (W1, W2...) are public web pages found by an internet search the staff member asked for. Cite each one you use with its title and full URL, say that it is unverified public information, and never treat it as evidence about this supplier's product. If web_search_status is not "retrieved", say in one line that the internet search gave no usable result.
- Never approve, reject or decide the Query; final decisions belong to SANHA staff and the Shariah Board.
- Write common English words in Urdu spelling; keep scientific names, codes and company names as written.
Context:
"""


@frappe.whitelist(methods=["POST"])
def ask(query, message, web=0):
    """One question from staff about this Query. The answer and its context summary are saved."""
    user = _require_assistant_user()
    text = (message or "").strip() if isinstance(message, str) else ""
    if not 2 <= len(text) <= 2000:
        frappe.throw("Question must contain 2–2000 characters.")
    doc = frappe.get_doc("Query", query)
    doc.check_permission("read")
    if OFF_SCOPE.search(text):
        answer, sources, refused, provider = REFUSAL, [], True, None
    else:
        from sanha.api.chat import _call_llm
        context = _context(doc, text)
        web_status = None
        if frappe.utils.cint(web):
            from sanha.api.web_search import search_for_query
            context["web_results"], web_status = search_for_query(doc, text, search_text=_search_text(doc, text))
            context["web_search_status"] = web_status
        from sanha.api.ai_terms import glossary_instruction
        messages = [{"role": "system", "content": INSTRUCTION.replace("Context:\n", glossary_instruction() + "Context:\n") + json.dumps(context, ensure_ascii=False, default=str)[:60000]}]
        messages += _history(doc.name)
        messages.append({"role": "user", "content": text})
        config = frappe.get_single("AI Agent Config").as_dict()
        answer = str(_call_llm(config, messages, purpose="query_assistant", reference=doc.name) or "").strip()
        provider = getattr(frappe.local, "ai_last_call", None)
        refused = bool(MODEL_REFUSAL.search(answer)) and len(answer) < 400
        sources = ([{"kind": "policy", "title": p["title"]} for p in context["sanha_policies"]]
                   + [{"kind": "knowledge", "title": k.get("title"), "url": k.get("url")} for k in context["knowledge_sources"]]
                   + [{"kind": "e_number", "title": e.get("code")} for e in context["e_numbers"]]
                   + [{"kind": "pubchem", "title": s.get("title"), "url": s.get("url")} for p in context["public_chemistry"] for s in p["sources"]]
                   + [{"kind": "team_comment", "title": t["title"]} for t in context["team_comments"]]
                   + [{"kind": "material_memory", "title": m["title"]} for m in context["material_memory"]]
                   + [{"kind": "web", "title": w["title"], "url": w["url"]} for w in context.get("web_results", [])])
    if refused:
        sources = []
    saved = frappe.get_doc({"doctype": "Query Assistant Message", "query": doc.name, "user": user,
                            "question": text, "answer": answer, "refused": 1 if refused else 0,
                            "sources": json.dumps(sources, ensure_ascii=False, default=str)[:20000],
                            "provider": json.dumps(provider, default=str)[:500] if provider else ""}).insert(ignore_permissions=True)
    return {"name": saved.name, "answer": answer, "refused": refused, "sources": sources, "created": str(saved.creation),
            "web_search_status": locals().get("web_status")}


@frappe.whitelist()
def web_search_available():
    """Whether the internet search option can be offered in the assistant."""
    _require_assistant_user()
    from sanha.api.web_search import available
    return {"available": available()}


@frappe.whitelist()
def history(query):
    """Saved questions and answers for this Query, oldest first."""
    _require_assistant_user()
    frappe.get_doc("Query", query).check_permission("read")
    rows = frappe.get_all("Query Assistant Message", filters={"query": query},
                          fields=["name", "user", "question", "answer", "refused", "sources", "creation"], order_by="creation asc", limit_page_length=200)
    for row in rows:
        row["user_name"] = frappe.db.get_value("User", row.user, "full_name") or row.user
        try:
            row["sources"] = json.loads(row.sources or "[]")
        except ValueError:
            row["sources"] = []
    return rows
