"""Bulk import of Queries from an Excel or CSV file, for clients (their own account) and SANHA staff (a chosen client).

Flow: download the template -> fill one row per raw material -> upload -> check the rows -> create Draft Queries.
Documents cannot travel in a spreadsheet, so every Query is created as a Draft; documents are attached in each draft before submission.
"""
import base64
import csv
import io
import re

import frappe
from frappe.utils import cint

from sanha.api.messaging import is_staff

MAX_ROWS = 300
MAX_BYTES = 3 * 1024 * 1024
# (field, column heading, required, help)
COLUMNS = [
    ("raw_material", "Raw Material", True, "Name of the raw material exactly as on its documents, e.g. Glycerine (Vegetable)."),
    ("query_types", "Query Type", True, "Choose from the list (see the Query Types sheet)."),
    ("manufacturer", "Manufacturer", False, "Company that makes the material, as on the manufacturer's certificate or specification."),
    ("manufacturer_contact", "Manufacturer Contact", False, "Email or phone of the manufacturer (optional)."),
    ("supplier", "Supplier", False, "Company you buy from. If you buy directly from the manufacturer, write the manufacturer's name here too."),
    ("supplier_contact", "Supplier Contact", False, "Email or phone of the supplier (optional)."),
]
STAFF_COLUMN = ("client_code", "Client Code", False, "SANHA staff only: client code, if the file holds queries for several clients.")
HEADINGS = {re.sub(r"[^a-z]", "", heading.lower()): field for field, heading, _r, _h in COLUMNS + [STAFF_COLUMN]}
HEADINGS.update({"rawmaterialname": "raw_material", "material": "raw_material", "querytypes": "query_types", "type": "query_types",
                 "manufacturername": "manufacturer", "suppliername": "supplier", "clientcode": "client_code"})


def _query_types():
    return frappe.get_all("Query Types", pluck="name", order_by="name asc")


def _own_client():
    from sanha.api.auth import _find_client
    client = _find_client(frappe.session.user, frappe.db.get_value("User", frappe.session.user, "email"))
    return client.get("name") if client else None


def _target_client(client=None):
    """Clients always import into their own account; staff must name one (or give client codes per row)."""
    if is_staff(frappe.session.user):
        if not {"Admin", "System Manager", "Administrator"}.intersection(frappe.get_roles()) and frappe.session.user != "Administrator":
            frappe.throw("Bulk import for clients is done by SANHA administrators.", frappe.PermissionError)
        if client and not frappe.db.exists("Client", client):
            frappe.throw(f"Client {client} was not found.")
        return client or None
    if "Client" not in frappe.get_roles():
        frappe.throw("Bulk import is for portal clients and SANHA staff.", frappe.PermissionError)
    own = _own_client()
    if not own:
        frappe.throw("Your login is not linked to a client account. Please contact SANHA.", frappe.PermissionError)
    return own


@frappe.whitelist()
def template(fmt="xlsx"):
    """Download the import template: a Queries sheet with drop-downs, an Instructions sheet and the Query Types list."""
    staff = is_staff(frappe.session.user)
    columns = COLUMNS + ([STAFF_COLUMN] if staff else [])
    types = _query_types()
    if fmt == "csv":
        out = io.StringIO()
        csv.writer(out).writerow([c[1] for c in columns])
        frappe.response.filename = "SANHA-bulk-query-template.csv"
        frappe.response.filecontent = "﻿" + out.getvalue()
        frappe.response.type = "download"
        return

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    teal, light = PatternFill("solid", fgColor="2C9F98"), PatternFill("solid", fgColor="E6F4F3")
    book = Workbook()
    sheet = book.active
    sheet.title = "Queries"
    sheet.append([c[1] + (" *" if c[2] else "") for c in columns])
    for index, column in enumerate(columns, start=1):
        cell = sheet.cell(row=1, column=index)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), teal
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.column_dimensions[cell.column_letter].width = 34 if column[0] in ("raw_material", "manufacturer", "supplier") else 24
    sheet.row_dimensions[1].height = 30
    sheet.freeze_panes = "A2"

    lists = book.create_sheet("Query Types")
    lists.append(["Query Type"])
    lists["A1"].font, lists["A1"].fill = Font(bold=True, color="FFFFFF"), teal
    lists.column_dimensions["A"].width = 40
    for name in types:
        lists.append([name])
    if types:
        rule = DataValidation(type="list", formula1=f"='Query Types'!$A$2:$A${len(types) + 1}", allow_blank=True,
                              showErrorMessage=True, errorTitle="Query Type", error="Please choose a Query Type from the list.")
        sheet.add_data_validation(rule)
        rule.add(f"B2:B{MAX_ROWS + 1}")

    guide = book.create_sheet("Instructions")
    guide.column_dimensions["A"].width = 26
    guide.column_dimensions["B"].width = 90
    lines = [
        ("SANHA Halal Pakistan - Bulk Query Import", ""),
        ("", ""),
        ("How to use", "1. Fill one row per raw material in the 'Queries' sheet (do not rename the columns)."),
        ("", "2. Columns marked * are required. Choose the Query Type from the drop-down."),
        ("", f"3. Up to {MAX_ROWS} rows per file. Save the file and upload it in the portal: Queries > Bulk Import."),
        ("", "4. The portal checks every row and shows problems before anything is created."),
        ("", "5. Each row becomes a Draft query. Open each draft, attach its documents (halal certificate, specification, etc.) and submit it."),
        ("", ""),
        ("Columns", ""),
    ] + [(c[1] + (" *" if c[2] else ""), c[3]) for c in columns] + [
        ("", ""),
        ("Example", ""),
        ("Raw Material", "Glycerine (Vegetable)"),
        ("Query Type", types[0] if types else ""),
        ("Manufacturer", "Wilmar Oleochemicals"),
        ("Supplier", "ABC Traders (or the manufacturer's name if bought directly)"),
        ("", ""),
        ("Naming rule", "Write the manufacturer and supplier names exactly as on their certificates. Do not add city or 'Pvt Ltd' variations that differ from the documents."),
    ]
    for left, right in lines:
        guide.append([left, right])
    guide["A1"].font = Font(bold=True, size=14, color="1F5F5B")
    for row in guide.iter_rows(min_row=3):
        if row[0].value in ("How to use", "Columns", "Example", "Naming rule"):
            row[0].font, row[0].fill = Font(bold=True), light
        row[1].alignment = Alignment(wrap_text=True, vertical="top")

    out = io.BytesIO()
    book.save(out)
    frappe.response.filename = "SANHA-bulk-query-template.xlsx"
    frappe.response.filecontent = out.getvalue()
    frappe.response.type = "download"


def _read_rows(filename, data):
    raw = base64.b64decode(data.split(",", 1)[-1])
    if len(raw) > MAX_BYTES:
        frappe.throw("The file is larger than 3 MB.")
    name = (filename or "").lower()
    if name.endswith(".csv"):
        text = raw.decode("utf-8-sig", errors="replace")
        table = list(csv.reader(io.StringIO(text)))
    elif name.endswith(".xlsx"):
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        sheet = book["Queries"] if "Queries" in book.sheetnames else book.worksheets[0]
        table = [["" if value is None else str(value) for value in row] for row in sheet.iter_rows(values_only=True)]
    else:
        frappe.throw("Please upload the .xlsx template (or a .csv file).")
    if not table:
        frappe.throw("The file is empty.")
    header = [HEADINGS.get(re.sub(r"[^a-z]", "", (cell or "").lower())) for cell in table[0]]
    if "raw_material" not in header:
        frappe.throw("The 'Raw Material' column was not found. Please use the SANHA template.")
    rows = []
    for number, values in enumerate(table[1:], start=2):
        row = {field: re.sub(r"\s+", " ", (values[i] if i < len(values) else "") or "").strip() for i, field in enumerate(header) if field}
        if any(row.values()):
            rows.append({"row": number, **row})
    if len(rows) > MAX_ROWS:
        frappe.throw(f"The file has {len(rows)} rows; at most {MAX_ROWS} rows can be imported at once.")
    return rows


def _check(rows, client):
    types = {name.lower(): name for name in _query_types()}
    codes = {}
    staff = is_staff(frappe.session.user)
    seen = {}
    checked = []
    for row in rows:
        errors, warnings = [], []
        material = row.get("raw_material", "")
        if not material:
            errors.append("Raw Material is empty.")
        elif len(material) > 140:
            errors.append("Raw Material is longer than 140 characters.")
        qtype = types.get((row.get("query_types") or "").lower())
        if not row.get("query_types"):
            errors.append("Query Type is empty.")
        elif not qtype:
            errors.append(f"Query Type '{row.get('query_types')}' is not in the list.")
        target = client
        if staff and row.get("client_code"):
            code = row["client_code"]
            if code not in codes:
                codes[code] = frappe.db.get_value("Client", {"client_code": code}, "name")
            target = codes[code]
            if not target:
                errors.append(f"Client code '{code}' was not found.")
        if staff and not target and not errors:
            errors.append("Choose a client above, or give a Client Code in this row.")
        key = (target, material.lower(), (row.get("manufacturer") or "").lower(), (row.get("supplier") or "").lower())
        if material and key in seen:
            errors.append(f"Same as row {seen[key]} in this file.")
        else:
            seen[key] = row["row"]
        if material and target and not errors:
            existing = frappe.get_all("Query", filters={"client_name": target, "raw_material": material,
                                                        "manufacturer": row.get("manufacturer") or ["is", "not set"]},
                                      fields=["name", "workflow_state"], limit_page_length=1, ignore_permissions=True)
            if existing:
                warnings.append(f"A query for this material already exists: {existing[0].name} ({existing[0].workflow_state or 'Draft'}).")
        checked.append({**row, "query_types": qtype or row.get("query_types", ""), "client": target, "errors": errors, "warnings": warnings})
    return checked


@frappe.whitelist(methods=["POST"])
def preview(filename, data, client=None):
    """Read the uploaded file and check every row; nothing is created."""
    target = _target_client(client)
    rows = _check(_read_rows(filename, data), target)
    return {"rows": rows, "client": target, "ok": sum(1 for r in rows if not r["errors"]), "bad": sum(1 for r in rows if r["errors"])}


@frappe.whitelist(methods=["POST"])
def create(filename, data, client=None, skip_existing=0):
    """Create Draft Queries for every valid row (rows with errors are skipped)."""
    target = _target_client(client)
    rows = _check(_read_rows(filename, data), target)
    created, skipped = [], []
    for row in rows:
        if row["errors"] or (cint(skip_existing) and row["warnings"]):
            skipped.append(row["row"])
            continue
        doc = frappe.get_doc({"doctype": "Query", "workflow_state": "Draft", "client_name": row["client"],
                              **{field: row.get(field) or None for field, *_ in COLUMNS}})
        doc.insert()
        if doc.get("auto_submit_after"):
            # Drafts from a file have no documents yet; never submit them automatically.
            frappe.db.set_value("Query", doc.name, {"auto_submit_after": None, "auto_submit_user": None}, update_modified=False)
        created.append({"row": row["row"], "name": doc.name, "raw_material": doc.raw_material})
    frappe.db.commit()
    return {"created": created, "skipped": skipped}
