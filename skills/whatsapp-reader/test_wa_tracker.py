import io
import json

import wa_tracker as t
from openpyxl import load_workbook

JOB = {"title": "AI intern", "organisation": "Acme", "type": "internship", "deadline": "2027-01-05", "link": "https://acme.com/job?id=1&utm_source=x"}


def add(book, **data):
    return t.main(["-", "--book", str(book)], io.StringIO(json.dumps(data)))


def test_a_find_is_added_once_and_a_repeat_keeps_what_the_owner_wrote(tmp_path):
    book = tmp_path / "o.xlsx"
    assert add(book, jobs=[JOB]) == 0
    b = load_workbook(book)
    b["Jobs"]["K2"] = "Applied"
    b["Jobs"]["Q1"], b["Jobs"]["Q2"] = "My column", "mine"
    b.save(book)

    assert add(book, jobs=[{**JOB, "title": "Intern, AI", "status": "New", "pay": "100", "link": "https://www.acme.com/job?id=1"},
                           {**JOB, "link": "https://other.site/9"}, {**JOB, "title": "Other", "link": ""}]) == 0

    ws = load_workbook(book)["Jobs"]
    assert [ws.cell(r, 1).value for r in range(2, 5)] == ["AI intern", "Other", None]
    assert (ws["K2"].value, ws["E2"].value, ws["Q2"].value) == ("Applied", "100", "mine")
    assert ws["F2"].value.year == 2027


def test_a_page_with_many_openings_loses_none(tmp_path):
    book = tmp_path / "o.xlsx"
    names = ["Data analyst", "Backend engineer"]
    add(book, jobs=[{"title": n, "link": "https://acme.com/careers"} for n in names],
        hackathons=[{"name": f"Hack event {n}", "link": "https://www.instagram.com/p/X1/"} for n in "ab"])
    b = load_workbook(book)
    assert (b["Jobs"].max_row, b["Hackathons"].max_row) == (3, 3)


def test_an_older_workbook_gets_the_new_sheet_and_keeps_its_rows(tmp_path):
    book = tmp_path / "o.xlsx"
    add(book, jobs=[JOB])
    b = load_workbook(book)
    del b["Hackathons"]
    b.save(book)
    add(book, hackathons=[{"name": "Hack 2027", "mode": "online", "deadline": "2027-02-01"}])
    b = load_workbook(book)
    assert b.sheetnames == ["Jobs", "Hackathons", "Business", "Project matches", "How to use"]
    assert b["Jobs"]["A2"].value == "AI intern" and b["Hackathons"]["E2"].value.year == 2027


def test_one_post_can_give_many_ideas_and_help_many_projects(tmp_path):
    book, link = tmp_path / "o.xlsx", "https://www.instagram.com/p/X1/"
    add(book, business=[{"idea": "A", "link": link}, {"idea": "B", "link": link}], projects=[{"project": p, "item": "I", "link": link} for p in "xyx"])
    b = load_workbook(book)
    assert (b["Business"].max_row, b["Project matches"].max_row) == (3, 3)


def test_text_from_a_post_never_becomes_a_formula_or_a_script_link(tmp_path):
    book = tmp_path / "o.xlsx"
    add(book, jobs=[{"title": '=HYPERLINK("http://evil","x")', "link": "javascript:alert(1)"}])
    ws = load_workbook(book)["Jobs"]
    assert ws["A2"].data_type == "s" and ws["L2"].hyperlink is None


def test_finds_wait_while_excel_holds_the_file(tmp_path, monkeypatch, capsys):
    book = tmp_path / "o.xlsx"
    def locked(*a):
        raise PermissionError
    with monkeypatch.context() as m:
        m.setattr(t, "save", locked)
        assert add(book, jobs=[JOB]) == 0
    assert "wait" in capsys.readouterr().out
    assert t.main(["--book", str(book)]) == 0
    assert load_workbook(book)["Jobs"]["A2"].value == "AI intern"
    capsys.readouterr()
    t.main(["--book", str(book)])
    assert "Nothing to add" in capsys.readouterr().out


def test_a_wrong_value_is_reported_and_the_rest_is_saved(tmp_path, capsys):
    book = tmp_path / "o.xlsx"
    assert add(book, jobs=[{"title": "A", "fit": "great"}, {"organisation": "no title"}, JOB]) == 1
    out = capsys.readouterr().out
    assert out.count("NOT added") == 2 and load_workbook(book)["Jobs"]["A2"].value == "AI intern"
