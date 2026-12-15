"""End-to-end checks for the HTML -> JSON -> search update workflow."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_search_index import build_search_index, sync_content_from_html


class SearchUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        (self.root / "data").mkdir()
        self.pages = [
            {"id": 1, "type": "book", "path": "chapter/index.html", "title": "Old title",
             "title_html": "Old title", "html": "Oldword", "parent": None, "aliases": ["original-route"],
             "metadata": [{"label": "Hidden field", "values": ["retain this"]}]},
            {"id": 2, "type": "citace", "path": "citation/index.html", "title": "Citation",
             "html": "Old citation", "metadata": [{"label": "Publisher", "values": ["A; B", "C"]}]},
        ]
        self.manifest = self.root / "data/content.json"
        self.manifest.write_text(json.dumps(self.pages, ensure_ascii=False), encoding="utf-8")
        self.write_page(1, '1 <i>Nový</i> název &amp; příklad', '<p>Synchronizace <em>češtiny</em>.<br>Další věta.</p>')
        self.write_page(2, "Citation", '<dl class="metadata"><dt>Publisher</dt><dd>A; B; C</dd></dl><p>Abstractnewword.</p>')

    def tearDown(self):
        self.temporary.cleanup()

    def write_page(self, page_id, title, body):
        path = self.root / self.pages[page_id - 1]["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('<!doctype html><html><nav>Navonlyword</nav><main><h1>' + title +
                        '</h1><article class="prose">' + body +
                        '</article><section>Relatedonlyword</section></main><footer>Footeronlyword</footer></html>', encoding="utf-8")

    def read_index(self, name):
        text = (self.root / "assets" / name).read_text(encoding="utf-8")
        assignment = text.splitlines()[-1].split("=", 1)[1]
        return json.loads(assignment.rstrip(";"))

    def test_html_edits_update_json_indexes_and_autocomplete(self):
        report = build_search_index(self.root)
        pages = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.assertEqual(pages[0]["title"], "1 Nový název & příklad")
        self.assertEqual(pages[0]["title_html"], '1 <i>Nový</i> název &amp; příklad')
        self.assertIn('<em>češtiny</em>', pages[0]["html"])
        self.assertEqual(pages[0]["aliases"], ["original-route"])
        self.assertEqual(pages[0]["metadata"], self.pages[0]["metadata"])
        self.assertEqual(pages[1]["metadata"][0]["values"], ["A; B", "C"])
        index = self.read_index("search-index.js")
        self.assertIn("synchronizace", index["vocabulary"])
        self.assertNotIn("oldword", index["vocabulary"])
        for excluded in ["navonlyword", "relatedonlyword", "footeronlyword"]:
            self.assertNotIn(excluded, index["vocabulary"])
        self.assertIn("abstractnewword", self.read_index("search-citations.js")["vocabulary"])
        self.assertEqual(self.read_index("search-suggestions.js")["chapters"][0]["title"], pages[0]["title"])
        self.assertEqual(report["html_sync"]["pages_read"], 2)
        # A second manual edit must reach search without changing JSON by hand.
        self.write_page(1, "New heading", "<p>Replacementonlyword.</p>")
        build_search_index(self.root)
        index = self.read_index("search-index.js")
        self.assertIn("replacementonlyword", index["vocabulary"])
        self.assertNotIn("synchronizace", index["vocabulary"])

    def test_changed_metadata_syncs_from_definition_list(self):
        self.write_page(2, "Citation", '<dl class="metadata"><dt>Author</dt><dd>Jane; John</dd></dl>')
        pages, _, _ = sync_content_from_html(self.root)
        self.assertEqual(pages[1]["metadata"], [{"label": "Author", "values": ["Jane", "John"]}])

    def test_repeat_run_is_idempotent_and_does_not_rewrite_html(self):
        html_path = self.root / self.pages[0]["path"]
        original_html = html_path.read_bytes()
        build_search_index(self.root)
        first = {path: path.read_bytes() for path in [self.manifest, *sorted((self.root / "assets").glob("*.js"))]}
        timestamp = self.manifest.stat().st_mtime_ns
        report = build_search_index(self.root)
        self.assertEqual(report["html_sync"]["pages_updated"], 0)
        self.assertEqual(self.manifest.stat().st_mtime_ns, timestamp)
        self.assertEqual(first, {path: path.read_bytes() for path in first})
        self.assertEqual(html_path.read_bytes(), original_html)

    def test_empty_section_body_is_valid(self):
        self.write_page(1, "Section heading", "")
        pages, _, _ = sync_content_from_html(self.root)
        self.assertEqual(pages[0]["html"], "")

    def test_missing_or_malformed_html_leaves_json_and_indexes_untouched(self):
        build_search_index(self.root)
        snapshot = {path: path.read_bytes() for path in [self.manifest, *sorted((self.root / "assets").glob("*.js"))]}
        bad = self.root / self.pages[1]["path"]
        for text in [None, "<main><h1>Missing body</h1></main>", '<main><h1>Title</h1><article class="prose"><p>Unclosed body</main>']:
            if text is None:
                bad.unlink()
            else:
                bad.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                build_search_index(self.root)
            self.assertEqual(snapshot, {path: path.read_bytes() for path in snapshot})

    def test_page_paths_cannot_escape_the_site(self):
        self.pages[0]["path"] = "../outside.html"
        self.manifest.write_text(json.dumps(self.pages), encoding="utf-8")
        original = self.manifest.read_bytes()
        with self.assertRaisesRegex(ValueError, "outside the site"):
            build_search_index(self.root)
        self.assertEqual(self.manifest.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
