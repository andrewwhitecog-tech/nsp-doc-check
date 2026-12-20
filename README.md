# nsp-doc-check

**Offline plain-language readability (Flesch-Kincaid), WCAG HTML accessibility, and broken internal link auditor (MIT License, Python 3.10+ stdlib only).**

Built for nonprofits, teachers, clinics, local governments, open-source maintainers, and small web publishers who want their handouts, guides, and static websites to be clear, accessible to screen readers, and free of broken links — 100% offline with zero third-party installs.

## Features

1. **Plain-Language Readability Metrics**
   - Computes Flesch Reading Ease, Flesch-Kincaid Grade Level, average sentence length, complex-word share, and flags overly long sentences (`> 28` words).
2. **WCAG HTML Static Accessibility Audit**
   - Catches missing `<html lang>`, empty `<title>`, missing `alt` on `<img>`, skipped heading levels (`<h1> -> <h3>`), empty links/buttons without `aria-label`, unlabeled form inputs, and missing mobile viewport tags.
3. **Offline Broken Internal Link & Asset Checker**
   - Checks relative `href`/`src` links, local images/stylesheets, and in-page `#anchor` targets across HTML and Markdown folders with zero network requests.
4. **Offline Accessible HTML & JSON Reports**
   - Outputs a single self-contained HTML report (`--html-out`) and CI-ready exit code (`--fail-on-error`).

## Quick Start

```powershell
scoop bucket add northstarprime https://github.com/andrewwhitecog-tech/scoop-northstarprime
scoop install northstarprime/nsp-doc-check
```

```bash
doc-check ./my_docs_or_site --max-grade 9 --html-out report.html --fail-on-error
```

## License

MIT — free to use, share, fork, and bundle everywhere.
