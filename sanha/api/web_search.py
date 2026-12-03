"""Internet search for the in-Query assistant (Tavily). Off until an administrator saves a key and enables it.

The key is stored encrypted in AI Agent Config and never returned to the browser. Searches run only when
staff ask for them, are counted against a daily limit, and company and client names are removed from the
search text before it leaves the server.
"""
import re

import frappe
import requests
from frappe.utils import cint, nowdate

ADMIN_ROLES = {"Admin", "System Manager"}
TAVILY_URL = "https://api.tavily.com/search"


def _require_admin():
    user = frappe.session.user
    if user != "Administrator" and not (ADMIN_ROLES & set(frappe.get_roles(user))):
        frappe.throw("Only administrators can change internet search settings.", frappe.PermissionError)


def _config():
    return frappe.get_single("AI Agent Config")


def _counter_key():
    return f"sanha:web-search:{nowdate()}"


def _used_today():
    return cint(frappe.cache().get_value(_counter_key()) or 0)


def _api_key(config):
    try:
        return config.get_password("tavily_api_key", raise_exception=False) or ""
    except Exception:
        return ""


@frappe.whitelist()
def settings():
    """Current settings for the admin page. The key itself is never returned."""
    _require_admin()
    config = _config()
    return {"enabled": cint(config.get("web_search_enabled")), "daily_limit": cint(config.get("web_search_daily_limit") or 50),
            "key_saved": bool(_api_key(config)), "used_today": _used_today(),
            "domains": "\n".join(allowed_domains(config)), "domains_customised": bool((config.get("web_search_domains") or "").strip())}


@frappe.whitelist(methods=["POST"])
def save_settings(enabled=0, daily_limit=50, api_key=None, domains=None):
    """Save the switch and the limit; a new key is saved only when one is typed."""
    _require_admin()
    config = _config()
    if api_key and str(api_key).strip():
        config.tavily_api_key = str(api_key).strip()
    enabled = cint(enabled)
    if enabled and not (api_key and str(api_key).strip()) and not _api_key(config):
        frappe.throw("Save a Tavily API key before enabling internet search.")
    config.web_search_enabled = enabled
    config.web_search_daily_limit = max(0, min(cint(daily_limit), 1000))
    if domains is not None:
        config.web_search_domains = str(domains).strip()[:8000]
    config.save(ignore_permissions=True)
    frappe.db.commit()
    return settings()


def available():
    config = _config()
    return bool(cint(config.get("web_search_enabled")) and _api_key(config))


DEFAULT_DOMAINS = [
    # Chemistry, food science and regulators
    "pubchem.ncbi.nlm.nih.gov", "ncbi.nlm.nih.gov", "fao.org", "who.int", "efsa.europa.eu", "fda.gov", "ecfr.gov", "ec.europa.eu",
    "echa.europa.eu", "food.gov.uk", "foodstandards.gov.au", "usda.gov", "sciencedirect.com", "springer.com", "mdpi.com", "nature.com",
    "britannica.com", "ift.org", "ifst.org", "drap.gov.pk", "psqca.com.pk",
    # Halal, Islamic and OIC sources
    "oic-oci.org", "smiic.org", "sanha.org.pk", "sanha.co.za", "halal.gov.my", "jakim.gov.my", "muis.gov.sg", "halalmui.org", "ifanca.org", "gac.org.sa",
]


def allowed_domains(config=None):
    """Sites the search may use (administrator list, or the default)."""
    config = config or _config()
    lines = [re.sub(r"^https?://|/.*$|^www\\.", "", line.strip().lower()) for line in (config.get("web_search_domains") or "").splitlines()]
    lines = [line for line in lines if line and "." in line]
    return lines or DEFAULT_DOMAINS


def _allowed(url, domains):
    host = re.sub(r"^https?://", "", url.lower()).split("/")[0].split(":")[0]
    return any(host == d or host.endswith("." + d) for d in domains)


STOP_WORDS = {"what", "with", "from", "that", "this", "does", "have", "used", "made", "same", "halal", "about", "which", "there", "their", "into", "also"}


def _redact(text, doc):
    """Remove client, manufacturer and supplier names: only the material and the question topic are searched."""
    for name in (doc.get("client_name"), doc.get("manufacturer"), doc.get("supplier")):
        name = (name or "").strip()
        if len(name) >= 3:
            text = re.sub(re.escape(name), " ", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def search_for_query(doc, question, max_results=5, search_text=None):
    """Returns (results, status). Each result: id W1.., title, url, content. Never raises for provider problems."""
    config = _config()
    if not cint(config.get("web_search_enabled")):
        return [], "disabled"
    key = _api_key(config)
    if not key:
        return [], "no_key"
    limit = cint(config.get("web_search_daily_limit") or 50)
    if _used_today() >= limit:
        return [], "daily_limit_reached"
    text = _redact(search_text or f"{doc.raw_material or ''} {question or ''}", doc)[:350]
    if len(text) < 3:
        return [], "nothing_to_search"
    try:
        response = requests.post(TAVILY_URL, json={"query": text, "search_depth": "basic", "max_results": max_results, "include_answer": False, "include_domains": allowed_domains(config)[:300]},
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, timeout=(5, 20))
        frappe.cache().set_value(_counter_key(), _used_today() + 1, expires_in_sec=60 * 60 * 26)
        if response.status_code >= 400:
            return [], f"provider_error_{response.status_code}"
        rows = (response.json() or {}).get("results") or []
    except Exception:
        return [], "provider_unreachable"
    results = []
    for row in rows[:max_results]:
        url = str(row.get("url") or "")
        if not url.startswith("https://") and not url.startswith("http://"):
            continue
        if not _allowed(url, allowed_domains(config)):
            continue
        results.append({"id": f"W{len(results) + 1}", "kind": "web", "title": str(row.get("title") or url)[:200], "url": url,
                        "text": str(row.get("content") or "")[:1500],
                        "scope": "Public web page found by search; unverified, not evidence about this supplier's product."})
    words = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", text)} - STOP_WORDS
    if words:
        results = [r for r in results if any(w in (r["title"] + " " + r["text"]).lower() for w in words)]
        for index, row in enumerate(results):
            row["id"] = f"W{index + 1}"
    return results, "retrieved" if results else "no_relevant_results"
