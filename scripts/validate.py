"""Check every local link and verify the recovered grammar against the dump."""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

from lxml import html

from build import ROOT, Site, plain
from editorial import OLD_DEPARTMENT, OLD_DEPARTMENT_URL


def validate(source, output):
    site = Site(source, output)
    pages = json.loads((output / "data/content.json").read_text(encoding="utf-8"))
    errors = []
    historical_fragments = []
    docs = {}
    ids = {}
    all_files = {Path(os.path.abspath(p)) for p in output.rglob("*") if p.is_file()}
    for path in output.rglob("*.html"):
        doc = html.parse(str(path))
        docs[path.resolve()] = doc
        names = doc.xpath('//@id | //a/@name')
        ids[path.resolve()] = set(names)
        duplicate_ids = [name for name, count in Counter(doc.xpath('//@id')).items() if count > 1]
        if duplicate_ids:
            errors.append({"page": path.relative_to(output).as_posix(), "duplicate_ids": duplicate_ids})
        if doc.xpath('//script[not(@src)] | //embed | //object | //iframe | //@onclick'):
            errors.append({"page": path.relative_to(output).as_posix(), "error": "Unexpected executable legacy content"})
        for attribute in doc.xpath('//@href | //@src'):
            link = urlsplit(attribute)
            if link.scheme or link.netloc:
                continue
            target = Path(os.path.abspath(path.parent / unquote(link.path))) if link.path else path.resolve()
            if target not in all_files or not target.is_relative_to(output.resolve()):
                errors.append({"page": path.relative_to(output).as_posix(), "missing_file": attribute})
    for path, doc in docs.items():
        for attribute in doc.xpath('//@href'):
            link = urlsplit(attribute)
            if link.scheme or link.netloc or not link.fragment:
                continue
            target = Path(os.path.abspath(path.parent / unquote(link.path))) if link.path else path
            if target in ids and unquote(link.fragment) not in ids[target]:
                historical_fragments.append({"page": path.relative_to(output).as_posix(), "link": attribute})

    # Compare browser-visible text in every book body with the original current field.
    # This catches truncation, lost table cells, mojibake and omitted paragraphs.
    by_id = {page["id"]: page for page in pages}
    if set(by_id) != set(site.nodes):
        errors.append({"error": "Published-node coverage mismatch"})
    checked_characters = 0
    for nid in site.books:
        original = plain(site.textfield(nid, "body"))
        recovered = plain(by_id[nid]["html"])
        if original != recovered:
            errors.append({"node": nid, "error": "Book text differs from source", "original_length": len(original), "recovered_length": len(recovered)})
        checked_characters += len(original)
        doc = docs[(output / site.paths[nid]).resolve()]
        body = doc.xpath('//article[@class="prose"]')
        if not body or plain(html.tostring(body[0], encoding="unicode")) != original:
            errors.append({"node": nid, "error": "Rendered chapter body differs from source"})

    combined = docs[(output / "cela-mluvnice.html").resolve()]
    sections = combined.xpath('//section[starts-with(@id,"kapitola-")]')
    if [int(s.get("id").removeprefix("kapitola-")) for s in sections] != site.grammar_order:
        errors.append({"error": "Combined-book ordering mismatch"})
    for section in sections:
        nid = int(section.get("id").removeprefix("kapitola-"))
        body = section.xpath('./div[@class="prose"]')[0]
        if plain(html.tostring(body, encoding="unicode")) != plain(site.textfield(nid, "body")):
            errors.append({"node": nid, "error": "Combined-book text differs from source"})

    for page in pages:
        if OLD_DEPARTMENT.search(plain(page["html"])) or OLD_DEPARTMENT_URL.search(page["html"]):
            errors.append({"node": page["id"], "error": "Outdated department reference remains"})
        for field in page["metadata"]:
            if any(OLD_DEPARTMENT.search(value) for value in field["values"]):
                errors.append({"node": page["id"], "error": "Outdated department metadata remains"})
        if re.search(r"Deneme Bonusu|sweet bonanza", page["html"], re.I):
            errors.append({"node": page["id"], "error": "Injected advertising remains"})
    result = {"html_files_checked": len(docs), "published_nodes_checked": len(by_id),
              "book_bodies_compared": len(site.books), "book_text_characters_compared": checked_characters,
              "combined_book_sections_checked": len(sections), "errors": errors,
              "unresolved_source_fragments": historical_fragments}
    (output / "data/validation-report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "unresolved_source_fragments"}, ensure_ascii=False, indent=2))
    print(f"Unresolved source fragment references: {len(historical_fragments)} (see data/validation-report.json)")
    return bool(errors)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "emsa_backup_2026-12-14.sql"
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "site"
    sys.exit(validate(source.resolve(), output.resolve()))
