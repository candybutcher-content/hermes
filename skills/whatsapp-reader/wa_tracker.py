# /// script
# requires-python = ">=3.11"
# dependencies = ["openpyxl"]
# ///
"""Add jobs, hackathons, business opportunities and project matches from the inbox to opportunities.xlsx, once each."""
import argparse
import io
import json
import re
import sys
from datetime import date
from pathlib import Path

CONTENT = Path(__file__).resolve().parents[3]
BOOK = "opportunities.xlsx"
SHEETS = {
    "jobs": ("Jobs", ["Title", "Organisation", "Type", "Location", "Pay", "Deadline", "Eligibility", "Fit", "Why", "Next step", "Status", "Link", "Source", "Found", "Notes"]),
    "hackathons": ("Hackathons", ["Name", "Organiser", "Theme", "Mode", "Deadline", "Starts", "Ends", "Prize", "Team size", "Eligibility", "Fit", "Why", "Related project", "Next step", "Status", "Link", "Source", "Found", "Notes"]),
    "business": ("Business", ["Idea", "Who pays", "How it earns", "Claimed result", "Proof", "Fit", "Why", "Related project", "First step", "Risk", "Status", "Link", "Source", "Found", "Notes"]),
    "projects": ("Project matches", ["Project", "Item", "Why it helps", "Priority", "Status", "Link", "Saved in", "Found", "Notes"]),
}
CHOICES = {
    "jobs": {"Type": ["Job", "Internship", "Programme", "Paid gig", "Job source"], "Fit": ["Strong", "Possible", "Poor"],
             "Status": ["New", "To apply", "Applied", "Interview", "Offer", "Rejected", "Closed", "Skipped"]},
    "hackathons": {"Mode": ["Online", "In person", "Hybrid"], "Fit": ["Strong", "Possible", "Poor"],
                   "Status": ["New", "To register", "Registered", "Building", "Submitted", "Won", "Closed", "Skipped"]},
    "business": {"Proof": ["Claim only", "Partly shown", "Checked"], "Fit": ["Strong", "Possible", "Poor"],
                 "Status": ["New", "Exploring", "Testing", "Running", "Dropped"]},
    "projects": {"Priority": ["High", "Medium", "Low"], "Status": ["New", "Used", "Dropped"]},
}
IDENTITY = {"jobs": ("Title", "Organisation"), "hackathons": ("Name",), "business": ("Idea",), "projects": ("Project", "Item")}
DATES = {"Deadline", "Starts", "Ends", "Found"}
WIDTHS = {"Why": 46, "Why it helps": 60, "Next step": 34, "First step": 40, "Eligibility": 34, "Title": 32, "Name": 32, "Organiser": 26, "Theme": 34, "Prize": 26, "Idea": 34, "Item": 34, "How it earns": 40,
          "Claimed result": 30, "Risk": 36, "Link": 40, "Notes": 36, "Saved in": 30, "Who pays": 24, "Project": 22, "Related project": 22, "Pay": 24}
LAST_ROW = 2000
HELP = [
    "How this workbook works", "",
    "Jobs: jobs, internships, programmes and paid gigs from the WhatsApp Inbox.",
    "Hackathons: hackathons, coding and quant competitions, and short coding events.",
    "Business: ways to earn money seen in posts. \"Claimed result\" is what the post says, not a fact, unless Proof says Checked.",
    "Project matches: which saved post helps which project.", "",
    "You can edit every cell. Change Status as you go, sort, filter, or add your own rows and columns at the right.",
    "Keep the header names: new finds are placed by header.",
    "The same link or the same name is added only once. A repeat only fills cells that are still empty.",
    "Deadlines: red is within 7 days, grey has passed.",
    "If this file is open in Excel when new finds arrive, they wait in opportunities-pending.jsonl and go in on the next run.",
]


def key(text):
    return re.sub(r"[\W_]+", " ", str(text or "").lower()).strip()


def same_opening(a, b, link):
    """One page or post can list many openings, so the same link counts only with a shared word in the name."""
    from wa_inbox import POST_RE
    return bool(link) and not POST_RE.search(str(b["Link"])) and link == link_key(b["Link"]) and bool(
        {w for w in key(a).split() if len(w) > 3} & {w for w in key(next(iter(b.values()))).split() if len(w) > 3})


def link_key(url):
    from wa_inbox import post_key
    return post_key(str(url)) if str(url or "").startswith(("http://", "https://")) else ""


def complete(book):
    """Add the sheets that this workbook does not have yet."""
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    for place, (kind, (name, headers)) in enumerate(SHEETS.items()):
        if name in book.sheetnames:
            continue
        ws = book.create_sheet(name, place)
        ws.append(headers)
        ws.row_dimensions[1].height = 24
        ws.freeze_panes = "C2" if kind == "projects" else "B2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"
        for n, h in enumerate(headers, 1):
            col = get_column_letter(n)
            c = ws.cell(1, n)
            c.font, c.fill = Font(name="Arial", size=10, bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3A4D")
            c.alignment = Alignment(vertical="center")
            ws.column_dimensions[col].width = WIDTHS.get(h, 15)
            if h in CHOICES[kind]:
                dv = DataValidation(type="list", formula1=f'"{",".join(CHOICES[kind][h])}"', allow_blank=True)
                ws.add_data_validation(dv)
                dv.add(f"{col}2:{col}{LAST_ROW}")
            if h == "Deadline":
                area = f"{col}2:{col}{LAST_ROW}"
                ws.conditional_formatting.add(area, FormulaRule(formula=[f"AND(ISNUMBER({col}2),{col}2<TODAY())"], font=Font(color="999999"), stopIfTrue=True))
                ws.conditional_formatting.add(area, FormulaRule(formula=[f"AND(ISNUMBER({col}2),{col}2<=TODAY()+7)"], font=Font(color="C00000", bold=True)))
    if "How to use" in book.sheetnames:
        book.remove(book["How to use"])
    ws = book.create_sheet("How to use")
    ws.column_dimensions["A"].width = 120
    for n, line in enumerate(HELP, 1):
        ws.cell(n, 1, line).font = Font(name="Arial", size=14 if n == 1 else 10, bold=n == 1)
    return book


def new_book():
    from openpyxl import Workbook
    book = Workbook()
    book.remove(book.active)
    return complete(book)


def columns(ws):
    return {c.value: c.column for c in ws[1] if c.value}


def put(ws, row, col, header, value):
    from openpyxl.styles import Alignment, Font
    c = ws.cell(row, col)
    if header in DATES and isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            pass
    c.value = value
    if isinstance(value, str):
        c.data_type = "s"  # Text from a post must never become a formula.
    c.font, c.alignment = Font(name="Arial", size=10), Alignment(vertical="top", wrap_text=True)
    if isinstance(value, date):
        c.number_format = "d mmm yyyy"
    if header == "Link" and link_key(value):
        c.hyperlink, c.font = value, Font(name="Arial", size=10, color="0563C1", underline="single")


def add(book, kind, item):
    """Returns 'added' or 'already there' with the row number."""
    name, headers = SHEETS[kind]
    ws, given = book[name], {key(k): v for k, v in item.items() if v not in (None, "")}
    values = {h: given[key(h)] for h in headers if key(h) in given}
    missing = [h for h in IDENTITY[kind][:1 if kind == "jobs" else None] if h not in values]
    if missing:
        raise ValueError(f"{kind}: missing {', '.join(missing)} in {json.dumps(item, ensure_ascii=False)[:120]}")
    for h, allowed in CHOICES[kind].items():
        if h in values:
            values[h] = next((a for a in allowed if key(a) == key(values[h])), None)
            if values[h] is None:
                raise ValueError(f"{kind}: {h} must be one of {', '.join(allowed)}")
    cols = columns(ws)
    lost = [h for h in headers if h not in cols]
    if lost:
        raise ValueError(f"sheet {name} has no column {', '.join(lost)}")
    ident, link = [key(values.get(h)) for h in IDENTITY[kind]], link_key(values.get("Link"))
    last = 1
    for row in range(2, ws.max_row + 1):
        old = {h: ws.cell(row, cols[h]).value for h in headers}
        if not any(old.values()):
            continue
        last = row
        same_name = [key(old[h]) for h in IDENTITY[kind]] == ident
        if same_name or (kind in ("jobs", "hackathons") and same_opening(values[headers[0]], old, link)):
            for h, v in values.items():
                if old[h] in (None, ""):
                    put(ws, row, cols[h], h, v)
            return "already there", row
    values = {"Status": "New", "Found": date.today().isoformat()} | values
    for h, v in values.items():
        put(ws, last + 1, cols[h], h, v)
    return "added", last + 1


def rows(path):
    """Every filled row as (where, text), for the duplicate check of the inbox."""
    from openpyxl import load_workbook
    if not path.exists():
        return
    book = load_workbook(path, read_only=True, data_only=True)
    for name, _ in SHEETS.values():
        for n, row in enumerate(book[name].iter_rows(values_only=True) if name in book.sheetnames else [], 1):
            cells = [str(v) for v in row if v]
            if n > 1 and cells:
                yield f"{path.name}, {name}, row {n}: {cells[0]}", " ".join(cells)
    book.close()


def save(book, path):
    data = io.BytesIO()
    book.save(data)
    if path.exists():
        path.with_name(f"{path.stem}.backup.xlsx").write_bytes(path.read_bytes())
    path.write_bytes(data.getvalue())


def run(path, items):
    from openpyxl import load_workbook
    waiting = path.with_name(f"{path.stem}-pending.jsonl")
    late = [tuple(json.loads(x)) for x in waiting.read_text(encoding="utf-8").splitlines()] if waiting.exists() else []
    todo, bad, lines = late + items, [], []
    if not todo:
        print("Nothing to add.")
        return 0
    try:
        book = complete(load_workbook(path)) if path.exists() else new_book()
        for kind, item in todo:
            try:
                result, row = add(book, kind, item)
                lines.append(f"{result}: {SHEETS[kind][0]} row {row}: {item.get(IDENTITY[kind][-1].lower()) if kind == 'projects' else next(iter(item.values()))}")
            except ValueError as e:
                bad.append(f"NOT added, {e}")
        save(book, path)
    except PermissionError:
        waiting.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in todo), encoding="utf-8")
        print(f"{path.name} is open in Excel. {len(todo)} finds wait in {waiting.name} and go in on the next run.")
        return 0
    if late:
        waiting.write_text("", encoding="utf-8")
    print("\n".join(lines + bad))
    return 1 if bad else 0


def main(argv=None, stdin=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", nargs="?", help='JSON file, or - for stdin: {"jobs": [...], "hackathons": [...], "business": [...], "projects": [...]}. Without it, only waiting finds are added.')
    p.add_argument("--book", type=Path, default=CONTENT / BOOK)
    p.add_argument("--fields", action="store_true", help="print the fields and allowed values")
    a = p.parse_args(argv)
    if a.fields:
        for kind, (_, headers) in SHEETS.items():
            print(f"{kind}: " + "; ".join(h.lower().replace(" ", "_") + (f" ({' | '.join(CHOICES[kind][h])})" if h in CHOICES[kind] else "") for h in headers))
        return 0
    data = {}
    if a.file:
        data = json.loads((stdin or sys.stdin).read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8"))
    if unknown := set(data) - set(SHEETS):
        print(f"Unknown: {', '.join(unknown)}. Use {', '.join(SHEETS)}.")
        return 1
    return run(a.book, [(kind, item) for kind in SHEETS for item in data.get(kind, [])])


if __name__ == "__main__":
    for s in (sys.stdout, sys.stdin):
        s.reconfigure(encoding="utf-8")
    sys.exit(main())
