"""Build static full-text indexes without reading SQL or rebuilding the site.

Usage: python scripts/build_search_index.py [site-directory]
Input: site/data/content.json. Requires only the Python standard library.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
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
    source = output / "data/content.json"
    raw = source.read_bytes()
    pages = json.loads(raw)
    citations = {"citace", "ezdroje"}
    groups = {"core": [page for page in pages if page["type"] not in citations],
              "citations": [page for page in pages if page["type"] in citations]}
    assets = output / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    report = {"version": 2, "source": "data/content.json",
              "source_sha256": hashlib.sha256(raw).hexdigest(), "indexes": {}}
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
    print(json.dumps(build_search_index(output.resolve()), ensure_ascii=False, indent=2))
