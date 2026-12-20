"""Offline WCAG HTML accessibility inspector, broken local link checker, and HTML report renderer."""
from __future__ import annotations

import datetime as dt
import html
import os
import re
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .readability import analyze_readability, strip_markdown_to_prose

SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache"})
_MD_LINK_HREF_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)")
_MD_HEADING_ID_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*$", re.M)


class _DocHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang: str | None = None
        self.has_viewport = False
        self.title_text: list[str] = []
        self.ids: set[str] = set()
        self.headings: list[tuple[int, str]] = []
        self.images: list[dict[str, Any]] = []
        self.links: list[dict[str, Any]] = []
        self.buttons: list[dict[str, Any]] = []
        self.assets: list[str] = []
        self.label_fors: set[str] = set()
        self.controls: list[dict[str, Any]] = []
        self.prose_parts: list[str] = []

        self._skip_depth = 0
        self._in_title = False
        self._cur_heading: tuple[int, list[str]] | None = None
        self._cur_link: dict[str, Any] | None = None
        self._cur_button: dict[str, Any] | None = None
        self._in_label_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        amap = {k.lower(): ("" if v is None else v) for k, v in attrs}
        if amap.get("id"):
            self.ids.add(amap["id"])

        if t in ("script", "style", "noscript", "svg"):
            self._skip_depth += 1
            return

        if t == "html":
            self.html_lang = amap.get("lang", "").strip() or None
        elif t == "meta" and amap.get("name", "").strip().lower() == "viewport":
            self.has_viewport = True
        elif t == "title":
            self._in_title = True
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._cur_heading = (int(t[1]), [])
        elif t == "img":
            has_alt = "alt" in amap
            src = amap.get("src", "").strip()
            self.images.append({"src": src, "has_alt": has_alt, "alt": amap.get("alt", "")})
            if src:
                self.assets.append(src)
            if self._cur_link is not None and amap.get("alt", "").strip():
                self._cur_link["text_parts"].append(amap["alt"].strip())
            if self._cur_button is not None and amap.get("alt", "").strip():
                self._cur_button["text_parts"].append(amap["alt"].strip())
        elif t == "a":
            href = amap.get("href")
            self._cur_link = {
                "href": href,
                "aria_label": amap.get("aria-label", "").strip() or amap.get("aria-labelledby", "").strip() or amap.get("title", "").strip(),
                "text_parts": [],
            }
        elif t == "button":
            self._cur_button = {
                "aria_label": amap.get("aria-label", "").strip() or amap.get("aria-labelledby", "").strip() or amap.get("title", "").strip(),
                "text_parts": [],
            }
        elif t == "label":
            self._in_label_depth += 1
            if amap.get("for"):
                self.label_fors.add(amap["for"].strip())
        elif t in ("input", "select", "textarea"):
            itype = amap.get("type", "text").strip().lower()
            if t == "input" and itype in ("hidden", "submit", "button", "reset", "image"):
                return
            self.controls.append({
                "tag": t,
                "id": amap.get("id", "").strip(),
                "name": amap.get("name", "").strip(),
                "aria": bool(amap.get("aria-label", "").strip() or amap.get("aria-labelledby", "").strip() or amap.get("title", "").strip()),
                "wrapped_in_label": self._in_label_depth > 0,
            })
        elif t == "link" and amap.get("href"):
            rel = amap.get("rel", "").lower()
            if "stylesheet" in rel or "icon" in rel:
                self.assets.append(amap["href"].strip())

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if t == "title":
            self._in_title = False
        elif t in ("h1", "h2", "h3", "h4", "h5", "h6") and self._cur_heading is not None:
            lvl, parts = self._cur_heading
            self.headings.append((lvl, " ".join("".join(parts).split())))
            self._cur_heading = None
            self.prose_parts.append("\n\n")
        elif t == "a" and self._cur_link is not None:
            self._cur_link["text"] = " ".join("".join(self._cur_link["text_parts"]).split())
            self.links.append(self._cur_link)
            self._cur_link = None
        elif t == "button" and self._cur_button is not None:
            self._cur_button["text"] = " ".join("".join(self._cur_button["text_parts"]).split())
            self.buttons.append(self._cur_button)
            self._cur_button = None
        elif t == "label":
            self._in_label_depth = max(0, self._in_label_depth - 1)
        elif t in ("p", "li", "div", "section", "article", "br", "tr"):
            self.prose_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_text.append(data)
            return
        if self._cur_heading is not None:
            self._cur_heading[1].append(data)
        if self._cur_link is not None:
            self._cur_link["text_parts"].append(data)
        if self._cur_button is not None:
            self._cur_button["text_parts"].append(data)
        self.prose_parts.append(data)


def _is_external_or_special(ref: str) -> bool:
    low = ref.strip().lower()
    return (
        not low
        or low.startswith(("http://", "https://", "mailto:", "tel:", "javascript:", "data:", "//"))
    )


def _resolve_local_ref(ref: str, file_path: Path, site_root: Path) -> tuple[bool, str]:
    parsed = urllib.parse.urlsplit(ref.strip())
    path_part = urllib.parse.unquote(parsed.path)
    frag = parsed.fragment

    if not path_part:
        return True, frag

    if path_part.startswith("/"):
        cand = site_root / path_part.lstrip("/")
    else:
        cand = (file_path.parent / path_part).resolve()

    if cand.is_file():
        return True, frag
    if cand.is_dir() and (cand / "index.html").is_file():
        return True, frag
    return False, frag


def audit_html_file(path: Path, site_root: Path, *, max_grade: float = 11.0) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    parser = _DocHTMLParser()
    parser.feed(raw)
    issues: list[dict[str, str]] = []

    if not parser.html_lang:
        issues.append({"severity": "ERROR", "code": "MISSING_HTML_LANG", "message": "Missing lang attribute on <html> (WCAG 3.1.1)."})
    if not "".join(parser.title_text).strip():
        issues.append({"severity": "ERROR", "code": "MISSING_TITLE", "message": "Missing or empty <title> element (WCAG 2.4.2)."})
    if not parser.has_viewport:
        issues.append({"severity": "WARN", "code": "MISSING_VIEWPORT", "message": "Missing <meta name='viewport'> for mobile readability."})

    for img in parser.images:
        if not img["has_alt"]:
            issues.append({"severity": "ERROR", "code": "IMG_MISSING_ALT", "message": f"Image missing alt attribute: {img['src'] or '(no src)'} (WCAG 1.1.1)."})

    # Heading order check
    levels = [lvl for lvl, _ in parser.headings]
    if levels and levels[0] != 1:
        issues.append({"severity": "WARN", "code": "NO_LEADING_H1", "message": f"First heading is <h{levels[0]}> instead of <h1>."})
    for prev, cur in zip(levels, levels[1:]):
        if cur > prev + 1:
            issues.append({"severity": "WARN", "code": "SKIPPED_HEADING_LEVEL", "message": f"Skipped heading level from <h{prev}> to <h{cur}>."})

    for lk in parser.links:
        if lk["href"] is not None and not lk["text"] and not lk["aria_label"]:
            issues.append({"severity": "ERROR", "code": "EMPTY_LINK_LABEL", "message": f"Link href={lk['href']!r} has no visible text or aria-label (WCAG 2.4.4)."})
        href = (lk["href"] or "").strip()
        if href and not _is_external_or_special(href):
            if href.startswith("#"):
                target_id = href[1:]
                if target_id and target_id not in parser.ids:
                    issues.append({"severity": "ERROR", "code": "BROKEN_FRAGMENT", "message": f"In-page anchor #{target_id} not found in document."})
            else:
                ok, _frag = _resolve_local_ref(href, path, site_root)
                if not ok:
                    issues.append({"severity": "ERROR", "code": "BROKEN_LOCAL_LINK", "message": f"Broken relative link: {href}"})

    for btn in parser.buttons:
        if not btn["text"] and not btn["aria_label"]:
            issues.append({"severity": "ERROR", "code": "EMPTY_BUTTON_LABEL", "message": "Button element has no visible text or aria-label (WCAG 4.1.2)."})

    for ctl in parser.controls:
        has_label = ctl["aria"] or ctl["wrapped_in_label"] or (ctl["id"] and ctl["id"] in parser.label_fors)
        if not has_label:
            ident = ctl["id"] or ctl["name"] or ctl["tag"]
            issues.append({"severity": "ERROR", "code": "UNLABELED_FORM_CONTROL", "message": f"Form control '{ident}' has no <label> or aria-label (WCAG 1.3.1)."})

    for asset in parser.assets:
        if not _is_external_or_special(asset):
            ok, _ = _resolve_local_ref(asset, path, site_root)
            if not ok:
                issues.append({"severity": "ERROR", "code": "BROKEN_LOCAL_ASSET", "message": f"Missing local asset: {asset}"})

    read = analyze_readability(" ".join(parser.prose_parts))
    if read["words"] >= 40 and read["fk_grade"] > max_grade:
        issues.append({
            "severity": "WARN",
            "code": "HIGH_READING_GRADE",
            "message": f"Flesch-Kincaid grade {read['fk_grade']} exceeds plain-language target ({max_grade}).",
        })

    return {
        "path": path.relative_to(site_root).as_posix() if path != site_root else path.name,
        "kind": "html",
        "readability": read,
        "issues": issues,
    }


def audit_markdown_or_text_file(path: Path, site_root: Path, *, max_grade: float = 11.0) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    is_md = path.suffix.lower() in (".md", ".markdown")
    issues: list[dict[str, str]] = []

    if is_md:
        for m in _MD_LINK_HREF_RE.finditer(raw):
            ref = m.group(1).strip().strip("<>")
            if not _is_external_or_special(ref) and not ref.startswith("#"):
                ok, _ = _resolve_local_ref(ref, path, site_root)
                if not ok:
                    issues.append({"severity": "ERROR", "code": "BROKEN_LOCAL_LINK", "message": f"Broken relative link: {ref}"})

    prose = strip_markdown_to_prose(raw) if is_md else raw
    read = analyze_readability(prose)
    if read["words"] >= 40 and read["fk_grade"] > max_grade:
        issues.append({
            "severity": "WARN",
            "code": "HIGH_READING_GRADE",
            "message": f"Flesch-Kincaid grade {read['fk_grade']} exceeds plain-language target ({max_grade}).",
        })

    return {
        "path": path.relative_to(site_root).as_posix() if path != site_root else path.name,
        "kind": "markdown" if is_md else "text",
        "readability": read,
        "issues": issues,
    }


def audit_target(target: Path, *, max_grade: float = 11.0) -> dict[str, Any]:
    target = target.resolve()
    site_root = target.parent if target.is_file() else target
    files: list[Path] = []
    if target.is_file():
        files = [target]
    else:
        for dp, dnames, fnames in os.walk(target, followlinks=False):
            dnames[:] = [d for d in sorted(dnames) if d not in SKIP_DIRS and not (Path(dp) / d).is_symlink()]
            for fn in sorted(fnames):
                fp = Path(dp) / fn
                if fp.is_symlink():
                    continue
                if fp.suffix.lower() in (".html", ".htm", ".md", ".markdown", ".txt"):
                    files.append(fp)

    results = []
    errors = 0
    warnings = 0
    for fp in files:
        if fp.suffix.lower() in (".html", ".htm"):
            res = audit_html_file(fp, site_root, max_grade=max_grade)
        else:
            res = audit_markdown_or_text_file(fp, site_root, max_grade=max_grade)
        errors += sum(1 for x in res["issues"] if x["severity"] == "ERROR")
        warnings += sum(1 for x in res["issues"] if x["severity"] == "WARN")
        results.append(res)

    grades = [r["readability"]["fk_grade"] for r in results if r["readability"]["words"] > 0]
    return {
        "schema": "nsp-doc-check.audit.v1",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_name": target.name,
        "files_checked": len(results),
        "errors": errors,
        "warnings": warnings,
        "avg_fk_grade": round(sum(grades) / len(grades), 2) if grades else 0.0,
        "passed": errors == 0,
        "files": results,
    }


def render_html_report(rep: dict[str, Any]) -> str:
    status = "PASS" if rep["passed"] else "ACTION NEEDED"
    color = "#15803d" if rep["passed"] else "#b91c1c"
    rows = []
    for f in rep["files"]:
        rd = f["readability"]
        if not f["issues"]:
            rows.append(
                f"<tr><td><code>{html.escape(f['path'])}</code></td><td>{rd['words']}</td>"
                f"<td>Grade {rd['fk_grade']}</td><td><span class='ok'>Clean</span></td></tr>"
            )
        else:
            detail = "<br>".join(
                f"<strong>[{html.escape(i['severity'])}]</strong> <code>{html.escape(i['code'])}</code> {html.escape(i['message'])}"
                for i in f["issues"]
            )
            rows.append(
                f"<tr><td><code>{html.escape(f['path'])}</code></td><td>{rd['words']}</td>"
                f"<td>Grade {rd['fk_grade']}</td><td>{detail}</td></tr>"
            )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Readability & Accessibility Audit — {html.escape(str(rep['target_name']))}</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; max-width: 960px; margin: 2rem auto; padding: 0 1rem; color: #111827; line-height: 1.5; }}
  header {{ border-left: 6px solid {color}; padding: 0.75rem 1rem; background: #f9fafb; border-radius: 6px; margin-bottom: 1.5rem; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ border-bottom: 1px solid #e5e7eb; padding: 0.55rem; text-align: left; vertical-align: top; }}
  th {{ background: #f3f4f6; }}
  .ok {{ color: #15803d; font-weight: 700; }}
</style>
</head>
<body>
<header>
  <h1>Readability &amp; Accessibility Audit: {html.escape(str(rep['target_name']))}</h1>
  <p>Status: <strong style="color:{color}">{status}</strong> · Files: {rep['files_checked']} · Errors: {rep['errors']} · Warnings: {rep['warnings']} · Avg FK Grade: {rep['avg_fk_grade']}</p>
</header>
<table>
  <thead><tr><th>File</th><th>Words</th><th>Reading Grade</th><th>Findings</th></tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table>
</body>
</html>
"""
