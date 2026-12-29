from __future__ import annotations

import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
JOURNAL_DAYS = ("2026-08-19", "2026-08-18", "2026-08-17", "2026-08-16", "2026-08-15")
REQUIRED = [
    "index.html",
    "development.html",
    "assets/home.css",
    "assets/home.js",
    "assets/development.css",
    "assets/development.js",
    "assets/product.css",
    "assets/journal.css",
    "33D84490-07CF-4D02-8492-7CB91EC9B585.png",
    "foundry-spec.html",
    "works/index.html",
    "journal/index.html",
    *[f"journal/{day}.html" for day in JOURNAL_DAYS],
    "foundry-growth-engine/templates/journal-index.html",
    "products/foundry-growth-engine.html",
    "products/ultimate-loop.html",
    "products/webai-bridge.html",
    "products/bridgepatch.html",
    "products/axis.html",
    "products/nagi.html",
    "products/trace.html",
]

class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        for key in ("href", "src"):
            if key in data:
                self.refs.append((key, data[key]))


def assert_local_links(html_path: Path) -> None:
    parser = LinkParser()
    parser.feed(html_path.read_text(encoding="utf-8"))
    for _, ref in parser.refs:
        if not ref or ref.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        parsed = urlparse(ref)
        if parsed.scheme in {"http", "https"} or ref.startswith("//"):
            continue
        clean = ref.split("#", 1)[0].split("?", 1)[0]
        if not clean:
            continue
        target = (html_path.parent / clean).resolve()
        if target.is_dir():
            target = target / "index.html"
        assert target.exists(), f"broken local ref in {html_path.relative_to(ROOT)}: {ref}"


def main() -> None:
    for rel in REQUIRED:
        path = ROOT / rel
        assert path.exists(), f"missing required homepage asset: {rel}"

    index = (ROOT / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "assets/home.js").read_text(encoding="utf-8")
    for text in [
        "一からの新造、やめてください。",
        "ここ直せば、大体直ります。",
        "困っている一点を、実装仕様書と見積書に。",
        "中断した場所？ここからです。",
        "「何が起きた？」慌てずこれ見てください。",
        "YouTube",
        "LINE",
        "メルマガ",
        "COMING SOON",
        "こんな状況でも、スマホ1台でここまで作れます。",
    ]:
        assert text in index or text in js, f"missing adopted copy: {text}"

    # Keep the published UPDATE index available even if the live feed fails.
    for marker in ('id="updateFeed"', 'id="journalFeed"', 'id="updateAllLink"', 'id="journalIndexLink"'):
        assert marker in index, f"missing FGE homepage hook: {marker}"
    assert 'id="updateAllLink" href="updates/"' in index, "UPDATE should link to the update index"
    for literal in (
        "data/updates.json",
        "data/journals.json",
        "Array.isArray(updates)&&updates.length",
        "Array.isArray(journals)&&journals.length",
        "updateFeed.replaceChildren",
        "journalFeed.replaceChildren",
        "catch(_){/* reviewed FGE bundle not published yet: keep static fallback */}",
        "catch(_){/* keep static fallback */}",
    ):
        assert literal in js, f"missing safe FGE live-feed behavior: {literal}"
    assert "a.textContent=String(u.title" in js, "FGE update title must be inserted with textContent"
    assert "a.textContent=String(j.title" in js, "FGE journal title must be inserted with textContent"

    # JOURNAL is a first-class readable destination. The homepage fallback opens
    # the dated article directly; the index remains linked to the live dev record.
    for literal in (
        "function wireJournalNavigation()",
        "a.href='journal/'",
        "index.href='journal/'",
        "a.href=`journal/2026-${bits[0]}-${bits[1]}.html`",
        "idx.href='journal/'",
    ):
        assert literal in js, f"missing journal navigation behavior: {literal}"
    journal = (ROOT / "journal/index.html").read_text(encoding="utf-8")
    for day in JOURNAL_DAYS:
        assert f'id="j-{day}"' in journal, f"journal fallback missing item: {day}"
        assert f'href="{day}.html"' in journal, f"journal fallback must link to article: {day}"
        article = (ROOT / f"journal/{day}.html").read_text(encoding="utf-8")
        assert '<section class="card">' in article, f"journal article has no readable body sections: {day}"
        assert 'JOURNAL一覧へ' in article, f"journal article lacks return navigation: {day}"
        assert '../assets/journal.css' in article, f"journal article missing shared style: {day}"
    assert 'id="developmentLink" href="../development.html"' in journal, "journal index must keep the live development record link"
    assert "../data/journals.json" in journal, "journal index must upgrade from reviewed FGE data"
    template = (ROOT / "foundry-growth-engine/templates/journal-index.html").read_text(encoding="utf-8")
    assert template == journal, "published journal template must match the current journal index"
    for workflow in ("fge-hourly.yml", "fge-publish.yml"):
        publish = (ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8")
        assert "python scripts/prepare_journal_publish.py " in publish, f"{workflow} must preserve the journal fallback"
        assert "python scripts/check_homepage.py" in publish, f"{workflow} must validate before publishing"

    # Development is live, not a stale handwritten NOW page. Reviewed FGE text is
    # shown only after publish; raw public GitHub facts can update directly in-browser.
    development = (ROOT / "development.html").read_text(encoding="utf-8")
    devjs = (ROOT / "assets/development.js").read_text(encoding="utf-8")
    for marker in ('id="reviewedFeed"', 'id="activityFeed"', 'id="repoGrid"', 'id="dateFilter"', 'id="projectFilter"'):
        assert marker in development, f"missing live development hook: {marker}"
    for literal in (
        "data/updates.json",
        "data/journals.json",
        f"https://api.github.com/users/${{OWNER}}/events/public?per_page=100",
        f"https://api.github.com/users/${{OWNER}}/repos?type=owner&sort=updated&direction=desc&per_page=100",
        "params.get('date')",
        "history.replaceState",
        "textContent",
    ):
        assert literal in devjs, f"missing live development behavior: {literal}"
    assert "いま戦っていること。" not in development, "stale handwritten NOW section must not return"
    for day in ("2026-08-19", "2026-08-18", "2026-08-17", "2026-08-15"):
        article = (ROOT / f"journal/{day}.html").read_text(encoding="utf-8")
        assert f"../development.html?date={day}" in article, f"journal must link to dated dev record: {day}"

    # The rail's ALL INDEX is a real shelf, not a fake reset button.
    assert "window.location.href='works/'" in js, "ALL INDEX must open works/"
    works = (ROOT / "works/index.html").read_text(encoding="utf-8")
    assert 'href="works/#in-progress"' in index.split("</header>")[0], "missing header shortcut"
    assert 'id="in-progress"' in works.split('id="cards"')[0], "missing projects above catalog"
    assert 'href="#catalog"' in works and 'id="catalog"' in works, "missing jump to catalog"
    # Relative catalog URLs are shared with the homepage and resolve from the same root.
    assert "new URL('../',document.baseURI)" in works and ",catalogBase)" in works
    catalog = ROOT / "data/catalog.json"
    if catalog.is_file():
        for item in json.loads(catalog.read_text(encoding="utf-8")):
            ref = item.get("url") or item.get("salesUrl")
            if not ref or item.get("status") == "hidden":
                continue
            parsed = urlparse(ref)
            if parsed.scheme or parsed.netloc:
                continue
            target = ROOT / parsed.path
            assert (target / "index.html" if target.is_dir() else target).is_file(), f"broken catalog URL: {ref}"
    # The public shelf now loads the editorial catalog; cards are not all inline.
    for literal in ('id="cards"', "INVOICE PAYMENT OPS", "fetch('../data/catalog.json'",
                    "renderCards(items.filter(x=>x&&x.status!=='hidden'))",
                    "consultation_only", "consultation_required"):
        assert literal in works, f"works index missing catalog behavior: {literal}"

    css = (ROOT / "assets/home.css").read_text(encoding="utf-8")
    for bp in ("max-width:820px", "max-width:520px", "max-width:390px"):
        assert bp in css, f"missing responsive breakpoint: {bp}"
    assert "width:100%" in css, "homepage should include fluid-width rules"

    html_files = [
        ROOT / "index.html",
        ROOT / "development.html",
        ROOT / "foundry-spec.html",
        ROOT / "works/index.html",
        *sorted((ROOT / "journal").glob("*.html")),
        *sorted((ROOT / "products").glob("*.html")),
    ]
    for html in html_files:
        assert_local_links(html)

    print(f"homepage checks passed: {len(html_files)} html files; live DEVELOPMENT + JOURNAL linkage verified")

if __name__ == "__main__":
    main()
