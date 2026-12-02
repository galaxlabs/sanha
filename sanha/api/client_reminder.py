"""Monthly bilingual (Urdu + English) email to clients who have not submitted a Query for a while.

Off until an administrator enables it in Client Reminder Settings. Each client gets at most one email
in a month; clients marked "no reminder email" are skipped. Every email is queued with a reference to the
Client, so it appears in the email log.
"""
import html

import frappe
from frappe.utils import add_days, cint, date_diff, format_date, get_url, getdate, nowdate

ADMIN_ROLES = {"Admin", "System Manager"}
SETTINGS = "Client Reminder Settings"
MIN_GAP_DAYS = 27  # one email a month at most
SUBJECT = "SANHA Halal Pakistan – ہم آپ کی حلال کمپلائنس میں مدد کے لیے حاضر ہیں | We are here to support your halal compliance"


def _require_admin():
    user = frappe.session.user
    if user != "Administrator" and not (ADMIN_ROLES & set(frappe.get_roles(user))):
        frappe.throw("Only administrators can manage the monthly client email.", frappe.PermissionError)


def _settings():
    doc = frappe.get_single(SETTINGS)
    return frappe._dict(
        enabled=cint(doc.enabled),
        inactive_days=cint(doc.inactive_days) or 30,
        send_day=min(max(cint(doc.send_day) or 1, 1), 28),
        include_never=cint(doc.include_never),
        exclude_expired=cint(doc.exclude_expired),
        reply_to=(doc.reply_to or "karachi@sanha.org.pk").strip(),
        portal_link=(doc.portal_link or "https://portal.sanha.org.pk").strip(),
        max_per_run=cint(doc.max_per_run) or 200,
        last_run=str(doc.last_run or "") or None,
        last_run_count=cint(doc.last_run_count),
    )


def _emails(client):
    found = []
    for value in [client.email] + frappe.get_all("Contact Email", filters={"parenttype": "Client", "parent": client.name}, pluck="email_id"):
        for part in (value or "").replace(";", ",").split(","):
            part = part.strip().lower()
            if part and "@" in part and part not in found and not part.endswith("@nomail.com"):
                found.append(part)
    return found


def eligible(settings=None):
    """Clients due for the email today, with the reason each one is skipped otherwise."""
    settings = settings or _settings()
    today = getdate(nowdate())
    rows = frappe.db.sql(
        """SELECT c.name, c.client_name, c.status, c.email, c.no_reminder_email, c.last_reminder_sent,
                  MAX(q.creation) AS last_query
           FROM `tabClient` c
           LEFT JOIN `tabQuery` q ON q.client_name = c.name AND IFNULL(q.workflow_state, 'Draft') != 'Draft'
           GROUP BY c.name""",
        as_dict=True,
    )
    due, skipped = [], []
    for row in rows:
        days = date_diff(today, getdate(row.last_query)) if row.last_query else None
        item = {"client": row.name, "client_name": row.client_name or row.name, "status": row.status or "",
                "last_query": str(row.last_query)[:10] if row.last_query else None, "days": days,
                "last_reminder_sent": str(row.last_reminder_sent) if row.last_reminder_sent else None}
        emails = _emails(row)
        item["emails"] = emails
        reason = None
        if cint(row.no_reminder_email):
            reason = "excluded"
        elif days is not None and days <= settings.inactive_days:
            reason = "active"
        elif days is None and not settings.include_never:
            reason = "never_submitted"
        elif settings.exclude_expired and (row.status or "").lower() == "expired":
            reason = "expired"
        elif not emails:
            reason = "no_email"
        elif row.last_reminder_sent and date_diff(today, getdate(row.last_reminder_sent)) < MIN_GAP_DAYS:
            reason = "sent_recently"
        if reason:
            item["reason"] = reason
            skipped.append(item)
        else:
            due.append(item)
    due.sort(key=lambda item: -(item["days"] if item["days"] is not None else 100000))
    return due, skipped


LOGO_URL = "https://evaluation.sanha.org.pk/files/sanha-logo.png"
STYLE = """
  body { margin: 0; padding: 24px 12px; background: #eef2f1; font-family: Tahoma, Arial, sans-serif; color: #1f2937; }
  .mail { max-width: 640px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #dbe4e3; }
  .head { text-align: center; padding: 22px 16px 12px; border-bottom: 3px solid #2c9f98; }
  .head img { height: 68px; }
  .head h1 { margin: 8px 0 0; font-size: 18px; color: #1f5f5b; }
  .subject { padding: 10px 20px; background: #f3f8f7; font-size: 13px; color: #475569; }
  .section { padding: 20px 24px; line-height: 1.9; font-size: 15px; }
  .ur { direction: rtl; text-align: right; font-family: "Noto Nastaliq Urdu", "Jameel Noori Nastaleeq", Tahoma, Arial, sans-serif; }
  .en { direction: ltr; text-align: left; border-top: 1px dashed #cbd5e1; }
  ul { margin: 6px 0 12px; padding-inline-start: 22px; }
  .button { text-align: center; margin: 18px 0 6px; }
  .button a { background: #2c9f98; color: #ffffff; text-decoration: none; padding: 11px 26px; border-radius: 8px; display: inline-block; }
  .foot { padding: 14px 20px 18px; font-size: 12px; color: #6b7280; text-align: center; background: #f8fafa; border-top: 1px solid #e5e7eb; line-height: 1.7; }
"""


def render(item, settings=None):
    """Subject and HTML body for one client, in the design of the first approved preview.
    The <style> block gives the exact look; the same rules are repeated inline for mail programs that drop <style>."""
    settings = settings or _settings()
    name = html.escape(item.get("client_name") or "")
    link = html.escape(settings.portal_link)
    reply = html.escape(settings.reply_to)
    year = getdate(nowdate()).year
    if item.get("last_query"):
        months = max(1, round((item.get("days") or 30) / 30))
        when = html.escape(format_date(item["last_query"], "dd-MM-yyyy"))
        ur_line = f"ہم نے دیکھا کہ SANHA پورٹل پر آپ کی آخری خام مال کی Query {when} کو جمع ہوئی تھی، یعنی تقریباً {months} ماہ پہلے۔ امید ہے آپ کا کام بخوبی چل رہا ہے۔"
        en_line = f"We noticed that your last raw material query on the SANHA portal was submitted on {when}, about {months} month(s) ago. We hope your operations are running smoothly."
    else:
        ur_line = "ہم نے دیکھا کہ SANHA پورٹل پر آپ کی طرف سے ابھی تک کوئی خام مال کی Query جمع نہیں ہوئی۔ امید ہے آپ کا کام بخوبی چل رہا ہے۔"
        en_line = "We noticed that no raw material query has been submitted from your account on the SANHA portal yet. We hope your operations are running smoothly."
    s_section = "padding:20px 24px;line-height:1.9;font-size:15px;"
    s_ur = s_section + "direction:rtl;text-align:right;font-family:'Noto Nastaliq Urdu','Jameel Noori Nastaleeq',Tahoma,Arial,sans-serif;"
    s_en = s_section + "direction:ltr;text-align:left;border-top:1px dashed #cbd5e1;"
    s_link = "background:#2c9f98;color:#ffffff;text-decoration:none;padding:11px 26px;border-radius:8px;display:inline-block;"
    button = lambda text: f'<div class="button" style="text-align:center;margin:18px 0 6px"><a href="{link}" style="{s_link}">{text}</a></div>'
    body = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><style>{STYLE}</style></head>
<body style="margin:0;padding:24px 12px;background:#eef2f1;font-family:Tahoma,Arial,sans-serif;color:#1f2937">
  <div class="mail" style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #dbe4e3">
    <div class="head" style="text-align:center;padding:22px 16px 12px;border-bottom:3px solid #2c9f98">
      <img src="{LOGO_URL}" alt="SANHA" style="height:68px">
      <h1 style="margin:8px 0 0;font-size:18px;color:#1f5f5b">SANHA Halal Pakistan</h1>
    </div>
    <div class="subject" style="padding:10px 20px;background:#f3f8f7;font-size:13px;color:#475569"><strong>Subject:</strong> {html.escape(SUBJECT)}</div>

    <div class="section ur" dir="rtl" style="{s_ur}">
      <p>محترم {name}،</p>
      <p>السلام علیکم۔</p>
      <p>{ur_line}</p>
      <p>اگر آپ نے کوئی نیا خام مال شامل کیا ہے، سپلائر یا مینوفیکچرر بدلا ہے، یا آپ کی کسی دستاویز کی میعاد ختم ہونے والی ہے، تو پورٹل پر یہ کام جلد ہو سکتے ہیں:</p>
      <ul style="margin:6px 0 12px;padding-right:22px">
        <li>نئے خام مال کی Query دستاویزات کے ساتھ جمع کرائیں</li>
        <li>پچھلی Queries کی حالت دیکھیں اور منظوریاں ڈاؤن لوڈ کریں</li>
        <li>حلال سرٹیفکیٹ، ایم ایس ڈی ایس اور اسپیسیفکیشن تازہ رکھیں</li>
      </ul>
      {button('پورٹل پر جائیں')}
      <p>کسی مدد یا سوال کے لیے اس ای میل کا جواب دیں، یا ہماری ایویلیوایشن ٹیم سے {reply} یا ‎+92 21 35295263 پر رابطہ کریں۔</p>
      <p>SANHA Halal Pakistan پر اعتماد کا شکریہ۔</p>
      <p>والسلام،<br>شعبہ ایویلیوایشن<br>SANHA Halal Associates Pakistan (Pvt.) Ltd.</p>
    </div>

    <div class="section en" dir="ltr" style="{s_en}">
      <p>Dear {name},</p>
      <p>Assalam-o-Alaikum.</p>
      <p>{en_line}</p>
      <p>If you have introduced new raw materials, changed suppliers or manufacturers, or have documents close to expiry, the portal lets you handle them quickly:</p>
      <ul style="margin:6px 0 12px;padding-left:22px">
        <li>Submit a new raw material query with its supporting documents</li>
        <li>Check the status of earlier queries and download approvals</li>
        <li>Keep halal certificates, MSDS and specifications up to date</li>
      </ul>
      {button('Go to the portal')}
      <p>If you need help with a submission or have a question about your certification, reply to this email or contact our evaluation team at {reply} or +92 21 35295263.</p>
      <p>Thank you for your continued trust in SANHA Halal Pakistan.</p>
      <p>Kind regards,<br>Evaluation Department<br>SANHA Halal Associates Pakistan (Pvt.) Ltd.</p>
    </div>

    <div class="foot" style="padding:14px 20px 18px;font-size:12px;color:#6b7280;text-align:center;background:#f8fafa;border-top:1px solid #e5e7eb;line-height:1.7">
      Suite 103, 2nd Floor, Plot 11-C, Lane 9, Zamzama Commercial Lane 5, D.H.A. Phase 5, Karachi, Pakistan<br>
      © {year} SANHA Halal Pakistan · آپ کو یہ پیغام اس لیے ملا کہ آپ کی کمپنی کا SANHA پر سرٹیفیکیشن اکاؤنٹ ہے۔<br>
      You are receiving this message because your company holds a SANHA certification account.
    </div>
  </div>
</body></html>"""
    return SUBJECT, body


def _send(item, settings):
    subject, body = render(item, settings)
    frappe.sendmail(recipients=item["emails"], subject=subject, message=body, reply_to=settings.reply_to,
                    reference_doctype="Client", reference_name=item["client"], delayed=True)
    frappe.db.set_value("Client", item["client"], "last_reminder_sent", nowdate(), update_modified=False)


def run(force=False):
    """Queue the email for every due client (up to max_per_run). Returns how many were queued."""
    settings = _settings()
    if not settings.enabled and not force:
        return 0
    due, _ = eligible(settings)
    sent = 0
    for item in due[: settings.max_per_run]:
        try:
            _send(item, settings)
            sent += 1
            frappe.db.commit()
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title=f"Monthly client email failed: {item['client']}")
    frappe.db.set_single_value(SETTINGS, {"last_run": frappe.utils.now(), "last_run_count": sent})
    frappe.db.commit()
    return sent


def daily():
    """Scheduler: on the chosen day of the month, send if enabled."""
    settings = _settings()
    if settings.enabled and getdate(nowdate()).day == settings.send_day:
        run()


@frappe.whitelist()
def overview():
    """Settings, who is due now and who is skipped (with the reason)."""
    _require_admin()
    settings = _settings()
    due, skipped = eligible(settings)
    reasons = {}
    for item in skipped:
        reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
    return {"settings": settings, "due": due, "skipped": skipped[:300], "skipped_counts": reasons,
            "next_send": str(_next_send(settings.send_day))}


def _next_send(day):
    today = getdate(nowdate())
    if today.day <= day:
        return today.replace(day=day)
    following = add_days(today.replace(day=1), 32).replace(day=day)
    return following


@frappe.whitelist(methods=["POST"])
def save_settings(enabled=0, inactive_days=30, send_day=1, include_never=0, exclude_expired=0, reply_to=None, portal_link=None, max_per_run=200):
    _require_admin()
    doc = frappe.get_single(SETTINGS)
    doc.enabled = cint(enabled)
    doc.inactive_days = min(max(cint(inactive_days), 7), 730)
    doc.send_day = min(max(cint(send_day), 1), 28)
    doc.include_never = cint(include_never)
    doc.exclude_expired = cint(exclude_expired)
    doc.reply_to = (reply_to or "karachi@sanha.org.pk").strip()
    doc.portal_link = (portal_link or "https://portal.sanha.org.pk").strip()
    doc.max_per_run = min(max(cint(max_per_run), 1), 1000)
    doc.save(ignore_permissions=True)
    return overview()


@frappe.whitelist()
def preview(client=None):
    """The email as a client would see it (first due client, or the one given)."""
    _require_admin()
    settings = _settings()
    due, skipped = eligible(settings)
    pool = due + skipped
    item = next((row for row in pool if row["client"] == client), None) if client else (due[0] if due else (pool[0] if pool else None))
    if not item:
        item = {"client": "", "client_name": "Sample Client (Pvt) Ltd", "last_query": None, "days": None}
    subject, body = render(item, settings)
    return {"client": item.get("client"), "client_name": item.get("client_name"), "subject": subject, "html": body}


@frappe.whitelist(methods=["POST"])
def send_test():
    """Send the sample email only to the signed-in administrator's own address."""
    _require_admin()
    email = frappe.db.get_value("User", frappe.session.user, "email")
    if not email or "@" not in email:
        frappe.throw("Your user account has no email address.")
    sample = preview()
    frappe.sendmail(recipients=[email], subject="[TEST] " + sample["subject"], message=sample["html"],
                    reply_to=_settings().reply_to, delayed=False)
    return {"sent_to": email}


@frappe.whitelist(methods=["POST"])
def send_now():
    """Send to every client due today, even before the monthly day. Runs in the background."""
    _require_admin()
    due, _ = eligible()
    frappe.enqueue("sanha.api.client_reminder.run", queue="long", force=True, enqueue_after_commit=True)
    return {"queued_for": len(due)}


@frappe.whitelist(methods=["POST"])
def set_excluded(client, excluded=1):
    """Keep one client out of (or back in) the monthly email."""
    _require_admin()
    frappe.db.set_value("Client", client, "no_reminder_email", cint(excluded), update_modified=False)
    return {"client": client, "excluded": cint(excluded)}
