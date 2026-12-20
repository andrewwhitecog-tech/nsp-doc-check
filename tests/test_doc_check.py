"""Unit & end-to-end tests for nsp-doc-check."""
from __future__ import annotations

import json
from pathlib import Path

from nsp_doc_check.audit import audit_target
from nsp_doc_check.cli import main
from nsp_doc_check.readability import analyze_readability, count_syllables


def test_readability_plain_vs_dense():
    plain = "The clinic opens at eight. Bring your card and photo ID. Ask the front desk if you need help."
    dense = (
        "Notwithstanding the aforementioned administrative prerequisites, prospective beneficiaries "
        "must expeditiously substantiate multidisciplinary eligibility documentation prior to "
        "institutional consideration and comprehensive determination."
    )
    r_plain = analyze_readability(plain)
    r_dense = analyze_readability(dense)
    assert count_syllables("documentation") >= 4
    assert r_plain["fk_grade"] < 6.0
    assert r_dense["fk_grade"] > 14.0
    assert r_plain["flesch_reading_ease"] > r_dense["flesch_reading_ease"]


def test_html_wcag_and_broken_links_detection(tmp_path: Path):
    (tmp_path / "good.html").write_text(
        '<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Community Guide</title></head><body><h1 id="top">Welcome</h1><h2>Hours</h2>'
        '<p>We are open every day. Come visit us.</p><a href="#top">Back to top</a>'
        '<label for="q">Search</label><input id="q" type="text"></body></html>',
        encoding="utf-8",
    )
    rep_good = audit_target(tmp_path / "good.html")
    assert rep_good["passed"] is True
    assert rep_good["errors"] == 0

    (tmp_path / "bad.html").write_text(
        '<html><head><title></title></head><body><h1>Main</h1><h3>Skipped</h3>'
        '<img src="missing.png"><a href="nowhere.html"></a><button></button>'
        '<a href="#ghost">Jump</a><input type="text" name="email"></body></html>',
        encoding="utf-8",
    )
    rep_bad = audit_target(tmp_path / "bad.html")
    assert rep_bad["passed"] is False
    codes = {iss["code"] for iss in rep_bad["files"][0]["issues"]}
    assert {
        "MISSING_HTML_LANG",
        "MISSING_TITLE",
        "IMG_MISSING_ALT",
        "EMPTY_LINK_LABEL",
        "EMPTY_BUTTON_LABEL",
        "BROKEN_LOCAL_LINK",
        "BROKEN_FRAGMENT",
        "BROKEN_LOCAL_ASSET",
        "UNLABELED_FORM_CONTROL",
        "SKIPPED_HEADING_LEVEL",
    }.issubset(codes)


def test_cli_markdown_and_html_report(tmp_path: Path):
    (tmp_path / "guide.md").write_text("# Guide\n\nSee [next page](missing.md).\n", encoding="utf-8")
    html_out = tmp_path / "audit.html"
    json_out = tmp_path / "audit.json"
    rc = main([str(tmp_path), "--html-out", str(html_out), "--json-out", str(json_out), "--fail-on-error"])
    assert rc == 2
    assert html_out.is_file()
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["errors"] == 1
    assert "Readability" in html_out.read_text(encoding="utf-8")
