"""Check a generated website before publishing, without the source database.

Usage: python scripts/check_static_site.py [site-directory]
Only the Python standard library is needed (including on GitHub Actions).
"""
import json
import os
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.ids = set()

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        for name in ["href", "src"]:
            if name in attributes:
                self.links.append(attributes[name])
        if attributes.get("id"):
            self.ids.add(attributes["id"])
        if tag == "a" and attributes.get("name"):
            self.ids.add(attributes["name"])


def check(output):
    output = output.resolve()
    files = {Path(os.path.abspath(path)) for path in output.rglob("*") if path.is_file()}
    required = ["index.html", ".nojekyll", "hledat.html", "assets/search-index.js",
                "assets/search-citations.js", "assets/search-suggestions.js", "assets/autocomplete.js", "assets/theme.js"]
    errors = [f"Missing required file: {name}" for name in required if output / name not in files]
    documents = {}
    for path in files:
        if path.suffix.lower() == ".sql":
            errors.append(f"Database dump in publication directory: {path.name}")
        if path.suffix == ".html":
            parser = Links()
            parser.feed(path.read_text(encoding="utf-8"))
            documents[path] = parser
    for path in files:
        links = documents[path].links if path in documents else []
        if path.suffix == ".css":
            links = re.findall(r'url\([\s\'"]*([^\s\'"\)]+)', path.read_text(encoding="utf-8"))
        for link in links:
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            target = Path(os.path.abspath(path.parent / unquote(url.path))) if url.path else path
            if target not in files:
                errors.append(f"{path.relative_to(output)}: missing {link}")
            elif url.fragment and target in documents and unquote(url.fragment) not in documents[target].ids:
                errors.append(f"{path.relative_to(output)}: missing anchor {link}")
    print(json.dumps({"html_files": len(documents), "files": len(files), "errors": errors}, ensure_ascii=False, indent=2))
    return bool(errors)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "site"
    sys.exit(check(output))
