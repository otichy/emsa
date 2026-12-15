"""Sync public content from HTML, then rebuild full-text/autocomplete indexes.

Usage: python scripts/build_search_index.py [site-directory]
The JSON supplies canonical page paths and IDs; HTML supplies titles and bodies.
Requires only the Python standard library. Does not read SQL or rewrite HTML.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r"[^\W_]+(?:[.'’][^\W_]+)*", re.UNICODE)


class TextExtractor(HTMLParser):
    BLOCKS = {"br", "p", "div", "td", "th", "tr", "li", "ul", "ol", "dl", "dt", "dd",
              "article", "section", "details", "summary", "h1", "h2", "h3", "h4", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored += 1
        if tag in self.BLOCKS:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.ignored = max(0, self.ignored - 1)
        if tag in self.BLOCKS:
            self.parts.append(" ")

    def handle_data(self, text):
        if not self.ignored:
            self.parts.append(text)


def plain(fragment):
    parser = TextExtractor()
    parser.feed(fragment)
    parser.close()
    return re.sub(r"\s+", " ", "".join(parser.parts)).strip()


class PageContent(HTMLParser):
    """Capture exact inner HTML, excluding the surrounding site navigation."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
            "meta", "param", "source", "track", "wbr"}

    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0] + [match.end() for match in re.finditer("\n", source)]
        self.stack = []
        self.headings = []
        self.bodies = []
        self.metadata = []
        self.has_metadata = False
        self.feed(source)
        self.close()
        if len(self.headings) != 1 or len(self.bodies) != 1:
            raise ValueError("Expected one <h1> and one <article class=\"prose\"> inside <main>")
        if not plain(self.headings[0]):
            raise ValueError("The page heading is empty")

    def source_offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attributes):
        if tag in self.VOID:
            return
        attributes = dict(attributes)
        inside_main = any(entry["tag"] == "main" for entry in self.stack)
        is_metadata = tag == "dl" and "metadata" in attributes.get("class", "").split()
        if inside_main and is_metadata:
            self.has_metadata = True
        capture = None
        if inside_main:
            if tag == "h1":
                capture = "heading"
            elif tag == "article" and "prose" in attributes.get("class", "").split():
                capture = "body"
            elif tag in {"dt", "dd"}:
                parent = next((entry for entry in reversed(self.stack) if entry["tag"] == "dl"), None)
                if parent and parent["metadata"]:
                    capture = tag
        self.stack.append({"tag": tag, "capture": capture,
                           "start": self.source_offset() + len(self.get_starttag_text()),
                           "metadata": is_metadata})

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        position = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i]["tag"] == tag), None)
        if position is None:
            return
        for entry in self.stack[position:]:
            if not entry["capture"]:
                continue
            if entry["tag"] != tag:
                raise ValueError(f"Unclosed <{entry['tag']}> before </{tag}>")
            fragment = self.source[entry["start"]:self.source_offset()]
            if entry["capture"] == "heading":
                self.headings.append(fragment)
            elif entry["capture"] == "body":
                self.bodies.append(fragment)
            else:
                self.metadata.append((entry["capture"], plain(fragment)))
        del self.stack[position:]

    def metadata_values(self, previous):
        if not self.has_metadata:
            return previous
        existing = {field["label"]: field["values"] for field in previous}
        fields = []
        label = None
        for tag, text in self.metadata:
            if tag == "dt":
                label = text
            elif label is not None:
                # Preserve grouping when an original value itself has a semicolon.
                values = existing.get(label)
                if values is None or re.sub(r"\s+", " ", "; ".join(values)).strip() != text:
                    values = [value.strip() for value in re.split(r";\s*", text) if value.strip()]
                if fields and fields[-1]["label"] == label:
                    fields[-1]["values"].extend(values)
                else:
                    fields.append({"label": label, "values": list(values)})
        return fields


def sync_content_from_html(output):
    source = output / "data/content.json"
    original = source.read_bytes()
    pages = json.loads(original)
    if not isinstance(pages, list):
        raise ValueError("data/content.json must contain a list of page records")
    root = output.resolve()
    changed = 0
    # Read and validate all pages before changing the JSON or any index file.
    for i, page in enumerate(pages):
        if not isinstance(page, dict) or not {"id", "type", "path"}.issubset(page) or not isinstance(page["path"], str):
            raise ValueError(f"Page record {i + 1} needs an id, type, and string path")
        path = (root / page["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"Page path is outside the site directory: {page['path']}")
        try:
            content = PageContent(path.read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError) as error:
            raise ValueError(f"Cannot read {page['path']}: {error}") from error
        updated = {**page, "title": plain(content.headings[0]), "title_html": content.headings[0],
                   "html": content.bodies[0], "metadata": content.metadata_values(page.get("metadata", []))}
        changed += updated != page
        pages[i] = updated
    raw = (json.dumps(pages, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if raw != original:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=source.parent, suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
            temporary.replace(source)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
    return pages, raw, {"source": "canonical HTML pages", "pages_read": len(pages), "pages_updated": changed}


def normalize(text):
    # Match the browser's NFD accent folding and lowercasing.
    return re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFD", text)).lower()


def make_index(pages):
    documents = []
    postings = defaultdict(list)
    for page in sorted(pages, key=lambda page: page["id"]):
        document = {key: page[key] for key in ["id", "title", "path", "type"]}
        document["text"] = plain(page["html"])
        ordinal = len(documents)
        documents.append(document)
        words = set(TOKEN.findall(normalize(document["title"] + " " + document["text"])))
        for word in words:
            postings[word].append(ordinal)
    # JavaScript compares UTF-16 code units during its binary prefix lookup.
    vocabulary = sorted(postings, key=lambda word: word.encode("utf-16-be"))
    return {"version": 2, "documents": documents, "vocabulary": vocabulary,
            "postings": [postings[word] for word in vocabulary]}


def make_suggestions(index):
    chapters = []
    variants = defaultdict(Counter)
    for document in index["documents"]:
        if document["type"] != "book":
            continue
        chapters.append({key: document[key] for key in ["title", "path"]})
        for word in TOKEN.findall(document["title"].lower() + " " + document["text"].lower()):
            if word.isalpha() and 3 <= len(word) <= 40:
                variants[normalize(word)][word] += 1
    frequencies = dict(zip(index["vocabulary"], map(len, index["postings"])))
    terms = []
    for word in sorted(variants):
        if frequencies.get(word, 0) < 2:
            continue
        display = min(variants[word], key=lambda value: (-variants[word][value], value))
        terms.append([display, word, frequencies[word]])
    return {"version": 1, "chapters": chapters, "terms": terms}


def build_search_index(output):
    pages, raw, sync_report = sync_content_from_html(output)
    citations = {"citace", "ezdroje"}
    groups = {"core": [page for page in pages if page["type"] not in citations],
              "citations": [page for page in pages if page["type"] in citations]}
    assets = output / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    report = {"version": 2, "source": "data/content.json",
              "source_sha256": hashlib.sha256(raw).hexdigest(), "html_sync": sync_report, "indexes": {}}
    core = None
    for name, documents in groups.items():
        index = make_index(documents)
        if name == "core":
            core = index
        payload = json.dumps(index, ensure_ascii=False, separators=(",", ":"))
        payload = payload.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        filename = "search-index.js" if name == "core" else "search-citations.js"
        target = assets / filename
        target.write_text('window.MLUVNICE_SEARCH=window.MLUVNICE_SEARCH||{};\n'
                          f'window.MLUVNICE_SEARCH.{name}=' + payload + ';\n', encoding="utf-8", newline="\n")
        report["indexes"][name] = {"path": f"assets/{filename}", "documents": len(documents),
                                    "terms": len(index["vocabulary"]), "bytes": target.stat().st_size}
    suggestions = make_suggestions(core)
    target = assets / "search-suggestions.js"
    payload = json.dumps(suggestions, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    target.write_text("window.MLUVNICE_SUGGESTIONS=" + payload + ";\n", encoding="utf-8", newline="\n")
    report["autocomplete"] = {"path": "assets/search-suggestions.js", "chapters": len(suggestions["chapters"]),
                               "terms": len(suggestions["terms"]), "bytes": target.stat().st_size}
    (output / "data/search-index-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site"
    try:
        report = build_search_index(output.resolve())
    except (OSError, ValueError) as error:
        raise SystemExit(f"Cannot rebuild search: {error}") from None
    print(json.dumps(report, ensure_ascii=False, indent=2))
