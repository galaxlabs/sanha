"""Code-made document checks for the AI review.

Everything here is deterministic: the AI receives these results as facts, it does not produce them.
"""
import json
import re

import frappe
from frappe.utils import getdate, nowdate

SAFETY_SHEET_TYPE = re.compile(r"\b(m?sds|safety\s*data)\b", re.IGNORECASE)
COMPOSITION_HEADING = re.compile(
    r"composition|ingredients?|hazardous\s+components?|information\s+on\s+ingredients|section\s*3\b|\bcas\b",
    re.IGNORECASE,
)
CAS_PATTERN = re.compile(r"\b(\d{2,7})-(\d{2})-(\d)\b")
PERCENT_PATTERN = re.compile(r"(?:[<>≤≥]\s*)?\d{1,3}(?:[.,]\d+)?\s*(?:(?:-|–|to)\s*\d{1,3}(?:[.,]\d+)?\s*)?%")
# Detection only: a name found in the text is reported, not accepted. Acceptance needs the approved list.
KNOWN_HALAL_BODIES = (
    "JAKIM", "MUI", "BPJPH", "IFANCA", "HMC", "HFA", "ESMA", "MUIS", "SANHA", "AL-WAIZ", "ALWAIZ",
    "ICCV", "HCA", "GAC", "IFRC", "Halal Development Council", "Punjab Halal", "PHA",
    "Halal Certification Services", "Halal Food Council", "Islamic Food and Nutrition Council",
)
MAX_COMPONENTS = 6
CERTIFICATE_SIGNS = re.compile(r"certificate\s*(?:no\.?|number|#)|certification\s+(?:body|authority)|halal\s+certificate\s+(?:no|number)", re.IGNORECASE)
DECLARATION_SIGNS = re.compile(r"\bwe\s+(?:hereby\s+)?(?:declare|confirm|certify)\b|\bdeclaration\b|to\s+whom\s+it\s+may\s+concern", re.IGNORECASE)


def document_kind(doc_type):
    """certificate, declaration or questionnaire, from the declared document type."""
    lowered = (doc_type or "").lower()
    if "questionnaire" in lowered:
        return "questionnaire"
    if "declaration" in lowered:
        return "declaration"
    if "halal" in lowered and "certificate" in lowered:
        return "certificate"
    return None


def looks_like_certificate(text):
    """A certification body's name or a certificate number appears in the text."""
    if CERTIFICATE_SIGNS.search(text or ""):
        return True
    return any(re.search(r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])", text or "", re.IGNORECASE) for name in KNOWN_HALAL_BODIES)


def looks_like_declaration(text):
    return bool(DECLARATION_SIGNS.search(text or ""))


def valid_cas(cas):
    """CAS registry check digit: weighted sum of the other digits, right to left, modulo 10."""
    match = CAS_PATTERN.fullmatch(cas or "")
    if not match:
        return False
    digits = (match.group(1) + match.group(2))[::-1]
    return sum((index + 1) * int(digit) for index, digit in enumerate(digits)) % 10 == int(match.group(3))


def extract_components(text):
    """Components listed with a valid CAS number: name before the number on the same line, and any percentage."""
    found, seen = [], set()
    for line in re.split(r"[\r\n]+", text or ""):
        for match in CAS_PATTERN.finditer(line):
            cas = match.group(0)
            if cas in seen or not valid_cas(cas):
                continue
            seen.add(cas)
            cells = [cell.strip() for cell in line.split("|")] if "|" in line else None
            if cells:
                # Table row (Excel sheet or table text): the name is the first text cell, the amount follows the CAS cell.
                position = next(i for i, cell in enumerate(cells) if cas in cell)
                name = next((cell for cell in cells[:position] if re.search(r"[A-Za-z]{3}", cell)), "")[:80]
                rest = " ".join(cells[position + 1:])
                percent = PERCENT_PATTERN.search(rest) or re.search(r"(?:[<>≤≥]\s*)?\d{1,3}(?:[.,]\d+)?(?:\s*(?:-|–|to)\s*\d{1,3}(?:[.,]\d+)?)?", rest)
            else:
                before = re.sub(r"(?i)\bcas(?:\s*(?:no\.?|number|#))?\s*[:.]?\s*$", "", line[:match.start()]).strip(" :;,-–\t")
                name = re.split(r"\s{2,}|\t", before)[-1][-80:].strip(" :;,-–") if before else ""
                percent = PERCENT_PATTERN.search(line)
            found.append({"cas": cas, "name": name, "percent": percent.group(0).strip() if percent else ""})
            if len(found) >= 10:
                return found
    return found


def _document_text(item, sources):
    return " ".join(s.get("text", "") for s in sources if s.get("id", "").startswith(item["id"] + ":")).strip()


def _page_ids(item, sources):
    return [s["id"] for s in sources if s.get("id", "").startswith(item["id"] + ":")]


def run_checks(documents, sources):
    """Returns (checks, components). Checks are Urdu messages with the document pages they rest on."""
    checks, components = [], []
    today = getdate(nowdate())
    for item in documents:
        doc_type = str(item.get("type") or "")
        text = _document_text(item, sources)
        pages = _page_ids(item, sources)
        if SAFETY_SHEET_TYPE.search(doc_type) and text:
            listed = extract_components(text)
            if not COMPOSITION_HEADING.search(text):
                checks.append({"document": item["id"], "check": "sds_without_composition", "status": "warning", "sources": pages,
                               "message": "یہ دستاویز ایم ایس ڈی ایس کے طور پر لگائی گئی ہے، لیکن اس میں اجزاء کا حصہ (Section 3 / Composition) نہیں ملا۔ یہ لیبل یا نامکمل دستاویز ہو سکتی ہے؛ اصل ایم ایس ڈی ایس طلب کریں۔"})
            elif listed:
                checks.append({"document": item["id"], "check": "sds_components", "status": "ok", "sources": pages,
                               "message": f"ایم ایس ڈی ایس کے اجزاء کے حصے سے {len(listed)} اجزاء CAS نمبر کے ساتھ ملے۔"})
            for component in listed:
                component["document"] = item["id"]
                component["sources"] = pages
            components.extend(listed)
        kind = document_kind(doc_type)
        if kind == "certificate":
            expiry = item.get("expiry_date")
            if expiry:
                if getdate(expiry) < today:
                    checks.append({"document": item["id"], "check": "halal_certificate_expired", "status": "warning", "sources": pages,
                                   "message": f"حلال سرٹیفکیٹ کی درج شدہ میعاد ({getdate(expiry)}) ختم ہو چکی ہے۔"})
                else:
                    checks.append({"document": item["id"], "check": "halal_certificate_valid", "status": "ok", "sources": pages,
                                   "message": f"حلال سرٹیفکیٹ کی درج شدہ میعاد {getdate(expiry)} تک ہے۔"})
            else:
                checks.append({"document": item["id"], "check": "halal_certificate_no_expiry", "status": "warning", "sources": pages,
                               "message": "حلال سرٹیفکیٹ کی میعاد کی تاریخ درج نہیں۔"})
            if text:
                bodies = [name for name in KNOWN_HALAL_BODIES if re.search(r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])", text, re.IGNORECASE)]
                message = ("سرٹیفکیٹ میں یہ ادارہ پہچانا گیا: " + "، ".join(bodies[:3]) + "۔ (صرف پہچان؛ قبولیت منظور شدہ فہرست سے ہوگی)") if bodies \
                    else "سرٹیفکیٹ کے متن سے جاری کرنے والا ادارہ پہچانا نہیں جا سکا۔"
                checks.append({"document": item["id"], "check": "halal_certificate_issuer", "status": "ok" if bodies else "warning",
                               "sources": pages, "message": message})
    for item in documents:
        kind = document_kind(str(item.get("type") or ""))
        text = _document_text(item, sources)
        pages = _page_ids(item, sources)
        if kind == "declaration":
            dated = f" تاریخ: {item.get('issue_date')}۔" if item.get("issue_date") else ""
            checks.append({"document": item["id"], "check": "halal_declaration", "status": "info", "sources": pages,
                           "message": "یہ مینوفیکچرر یا سپلائر کا اپنا اعلان (ڈیکلریشن) ہے، کسی حلال ادارے کا جاری کردہ سرٹیفکیٹ نہیں۔" + dated})
            if text and looks_like_certificate(text):
                checks.append({"document": item["id"], "check": "declaration_reads_like_certificate", "status": "warning", "sources": pages,
                               "message": "یہ دستاویز ڈیکلریشن کے طور پر لگی ہے، لیکن متن میں سرٹیفکیشن ادارہ یا سرٹیفکیٹ نمبر ملا۔ اسے سرٹیفکیٹ کے طور پر جانچیں۔"})
        elif kind == "certificate" and text and looks_like_declaration(text) and not looks_like_certificate(text):
            checks.append({"document": item["id"], "check": "certificate_reads_like_declaration", "status": "warning", "sources": pages,
                           "message": "یہ دستاویز حلال سرٹیفکیٹ کے طور پر لگی ہے، لیکن متن ڈیکلریشن جیسا ہے: کسی حلال ادارے کا نام یا سرٹیفکیٹ نمبر نہیں ملا۔ اصل سرٹیفکیٹ طلب کریں۔"})
        elif kind == "questionnaire":
            checks.append({"document": item["id"], "check": "halal_questionnaire", "status": "info", "sources": pages,
                           "message": "یہ حلال سوالنامہ ہے؛ یہ نہ سرٹیفکیٹ ہے نہ ڈیکلریشن۔"})
    unique, seen = [], set()
    for component in components:
        if component["cas"] not in seen:
            seen.add(component["cas"])
            unique.append(component)
    return checks, unique[:MAX_COMPONENTS]


def _e_number_for(name):
    if len(name or "") < 5:
        return None
    rows = frappe.get_all("E-NUMBERS", filters={"name1": ["like", f"%{name[:60]}%"]}, fields=["code", "name1", "function", "uses"], limit_page_length=1)
    return rows[0] if rows else None


def component_references(components):
    """One citable M reference per component: public PubChem identity by CAS, plus a matching E-Number if any."""
    from sanha.api.public_references import chemistry
    references = []
    for index, component in enumerate(components, start=1):
        public, status = chemistry(component["cas"])
        identity = [json.loads(source["text"]) if source["text"].startswith("{") else source["text"] for source in public[:1]]
        description = [source["text"][:1500] for source in public[1:2]]
        e_number = _e_number_for(component.get("name") or (identity[0].get("Title") if identity and isinstance(identity[0], dict) else ""))
        references.append({
            "id": f"M{index}", "kind": "component_chemistry",
            "title": f"{component.get('name') or component['cas']} (CAS {component['cas']})",
            "url": public[0]["url"] if public else f"https://pubchem.ncbi.nlm.nih.gov/#query={component['cas']}",
            "text": json.dumps({"listed_name": component.get("name"), "cas": component["cas"], "percent": component.get("percent"),
                                "listed_in": component.get("document"), "pubchem_status": status, "pubchem_identity": identity,
                                "pubchem_description": description, "e_number": e_number}, ensure_ascii=False, default=str)[:4000],
            "scope": "Public identity of a component listed in the supplied documents; NOT evidence of this supplier's grade, source or halal status.",
        })
    return references
