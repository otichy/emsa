"""Reconstruct the public Drupal content as portable, offline HTML.

Usage: python scripts/build.py [dump.sql] [output-directory]
The SQL is parsed as data; no SQL or embedded server code is executed.
"""
from __future__ import annotations

import fnmatch
import hashlib
import html as stdhtml
import json
import posixpath
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, quote, unquote, urlsplit

from lxml import etree, html

from drupal_dump import read_tables
from build_search_index import build_search_index
from editorial import DEPARTMENT_NAME, DEPARTMENT_URL, update_department

ROOT = Path(__file__).resolve().parents[1]
TITLE = "Mluvnice současné angličtiny na pozadí češtiny"
LOCAL_HOSTS = {
    "mluvniceanglictiny.cz", "www.mluvniceanglictiny.cz",
    "emsa.ff.cuni.cz", "emsa.silent.ff.cuni.cz",
}
SPAM_DOMAINS = {
    "fbasportsonline.com", "hungrytigerpizza.com", "mphomewares.com",
    "www.ace-athletics.com", "www.brooklyntattooshop.com",
    "monroecarecenter.org", "www.automotivesolutions2.com",
}
# Confirmed errors in the original automatic cross-reference markup. The
# displayed text is left unchanged; these only correct link destinations.
ROUTE_REPAIRS = {
    "en/authors": "authors", "en/project": "project",
    "14.36.l–2": "14.36.1", "12.12.lj": "12.12.1#j",
    "8.882.1": "8.82.1", "8.22.21#a": "8.82.21#a",
    "12.12#j": "12.12.1#j", "3.32.21.22": "3.32.21",
}
# Times and an abbreviation were mistakenly made into chapter links by Drupal.
FALSE_REFERENCE_ROUTES = {"3.15", "8.15", "10.30", "8.05", "8.48", "2.os."}


def esc(value):
    return stdhtml.escape(str(value), quote=True)


def plain(fragment):
    root = html.fragment_fromstring(fragment or "", create_parent="div")
    # Keep words separated at paragraph, line, and table-cell boundaries.
    for element in root.iter():
        if element.tag in {"br", "p", "div", "td", "th", "li", "tr"}:
            element.tail = " " + (element.tail or "")
    return re.sub(r"\s+", " ", root.text_content()).strip()


def json_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def add_duskova_portrait(fragment, image_url):
    """Restore the portrait slot on the author page using the supplied photo."""
    document = html.fragment_fromstring(fragment, create_parent="div")
    table = document.find(".//table")
    if table is None:
        raise ValueError("The author profile table is missing")
    cells = table.xpath("./tbody/tr[1]/td")
    if len(cells) != 2:
        raise ValueError("Expected the two-column Dušková profile")
    table.set("class", "author-profiles")
    cells[0].set("class", "author-bio")
    cells[1].clear()
    cells[1].set("class", "author-portrait-cell")
    cells[1].append(html.fragment_fromstring(
        f'<figure class="author-portrait"><img src="{esc(image_url)}" width="1707" height="2560" '
        'alt="Prof. PhDr. Libuše Dušková, DrSc." loading="lazy" decoding="async">'
        '<figcaption><a href="https://genderaveda.cz/wp-content/uploads/2022/02/duskova01-scaled-1.jpg">'
        'Zdroj fotografie</a></figcaption></figure>'))
    return esc(document.text or "") + "".join(html.tostring(element, encoding="unicode", method="html") for element in document)


class Site:
    def __init__(self, source, out):
        self.source, self.out = source, out
        wanted = {"emsa_node", "emsa_book", "emsa_menu_links", "emsa_url_alias",
                  "emsa_taxonomy_term_data", "emsa_taxonomy_vocabulary",
                  "emsa_file_managed", "emsa_block", "emsa_block_custom"}
        self.tables = read_tables(source, lambda name: name in wanted or name.startswith("emsa_field_data_"))
        self.editorial_updates = Counter()
        for rows in self.tables.values():
            for row in rows:
                for key, value in row.items():
                    if isinstance(value, str):
                        updated = update_department(value)
                        if updated != value:
                            row[key] = updated
                            self.editorial_updates["department_fields_updated"] += 1
        self.nodes = {r["nid"]: r for r in self.tables["emsa_node"] if r["status"] == 1}
        self.terms = {r["tid"]: r for r in self.tables["emsa_taxonomy_term_data"]}
        self.files = {r["fid"]: r for r in self.tables["emsa_file_managed"]}
        self.fields = defaultdict(lambda: defaultdict(list))
        for table, rows in self.tables.items():
            if not table.startswith("emsa_field_data_"):
                continue
            field = table.removeprefix("emsa_field_data_")
            for row in rows:
                nid = row["entity_id"]
                if row["entity_type"] == "node" and not row["deleted"] and nid in self.nodes:
                    if row["revision_id"] != self.nodes[nid]["vid"]:
                        raise ValueError(f"Non-current field revision: {table}, node {nid}")
                    self.fields[nid][field].append(row)
        for fields in self.fields.values():
            for rows in fields.values():
                rows.sort(key=lambda r: r["delta"])

        self.aliases = defaultdict(list)
        self.routes = {}
        for row in sorted(self.tables["emsa_url_alias"], key=lambda r: r["pid"]):
            match = re.fullmatch(r"node/(\d+)", row["source"])
            if match and int(match[1]) in self.nodes:
                self.aliases[int(match[1])].append(row["alias"])
        self.paths = {}
        for nid in self.nodes:
            alias = self.aliases[nid][-1] if self.aliases[nid] else f"node/{nid}"
            self.paths[nid] = "index.html" if nid == 697 else self.safe_path(alias) + "/index.html"
            for route in [f"node/{nid}", *self.aliases[nid]]:
                self.routes[route] = self.paths[nid]
        self.routes.update({"": "index.html", "<front>": "index.html", "citace": "citace/index.html",
                            "contact": "kontakt/index.html", "kontakt": "kontakt/index.html",
                            "en/contact": "kontakt/index.html"})
        self.menus = {r["mlid"]: r for r in self.tables["emsa_menu_links"]}
        self.books = {r["nid"]: r for r in self.tables["emsa_book"] if r["nid"] in self.nodes}
        self.menu_nodes = {r["mlid"]: r["nid"] for r in self.books.values()}
        self.parents = {}
        self.children = defaultdict(list)
        for nid, book in self.books.items():
            parent = self.menu_nodes.get(self.menus[book["mlid"]]["plid"])
            self.parents[nid] = parent
            self.children[parent].append(nid)
        for siblings in self.children.values():
            siblings.sort(key=lambda nid: (self.menus[self.books[nid]["mlid"]]["weight"], self.nodes[nid]["title"], nid))
        self.order = []

        def walk(parent):
            for nid in self.children[parent]:
                self.order.append(nid)
                walk(nid)
        walk(None)
        if set(self.order) != set(self.books):
            raise ValueError("Book hierarchy is incomplete or cyclic")
        self.grammar_order = [nid for nid in self.order if self.books[nid]["bid"] != 687]
        self.chapter_terms = defaultdict(list)
        for nid in self.books:
            for row in self.fields[nid].get("field_chapter", []):
                self.chapter_terms[row["field_chapter_tid"]].append(nid)
        self.related = defaultdict(set)
        for nid in self.nodes:
            for row in self.fields[nid].get("field_kapitola_v_mluvnici", []):
                for chapter in self.chapter_terms[row["field_kapitola_v_mluvnici_tid"]]:
                    self.related[chapter].add(nid)
        self.cleanups = Counter()
        self.repairs = Counter()
        self.missing_assets = Counter()
        self.unresolved = Counter()
        self.body_html = {}
        self.title_html = {}
        self.public = []

    @staticmethod
    def safe_path(path):
        if not path or path.startswith("/") or "\\" in path or any(p in {"", ".", ".."} for p in path.split("/")):
            raise ValueError(f"Unsafe output path: {path!r}")
        return path

    def field(self, nid, name, suffix="value"):
        rows = self.fields[nid].get(name, [])
        return [r.get(f"{name}_{suffix}") for r in rows if r.get(f"{name}_{suffix}") is not None]

    def textfield(self, nid, name):
        return "\n\n".join(str(v) for v in self.field(nid, name))

    def relative(self, current, target):
        path, sep, fragment = target.partition("#")
        result = posixpath.relpath(path or current, posixpath.dirname(current) or ".")
        return result + ("#" + quote(fragment, safe="./:-_") if sep else "")

    def link(self, current, nid, label=None, *, aria_current=None):
        state = f' aria-current="{esc(aria_current)}"' if aria_current else ""
        return f'<a href="{esc(self.relative(current, self.paths[nid]))}"{state}>{esc(label or self.nodes[nid]["title"])}</a>'

    def resolve(self, url, current, nid):
        if not url or url.startswith("#"):
            return url
        parts = urlsplit(url)
        if parts.scheme in {"mailto", "tel"}:
            return url
        if parts.scheme and parts.scheme not in {"http", "https"}:
            self.cleanups["non_web_link_removed"] += 1
            return None
        if parts.netloc and parts.hostname not in LOCAL_HOSTS:
            return url
        query = parse_qs(parts.query)
        route = unquote(query.get("q", [parts.path])[0]).strip("/")
        if route.startswith("index.php/"):
            route = route[10:]
        if route == "index.php":
            route = ""
        original_route = route + ("#" + unquote(parts.fragment) if parts.fragment else "")
        fragment = unquote(parts.fragment)
        if route in FALSE_REFERENCE_ROUTES:
            self.repairs[(nid, url, "removed false automatic link")] += 1
            return None
        if original_route in ROUTE_REPAIRS:
            repaired = ROUTE_REPAIRS[original_route]
            route, _, fragment = repaired.partition("#")
            self.repairs[(nid, url, repaired)] += 1
        if route not in self.routes:
            # A range points to its first section; the original range label stays.
            match = re.fullmatch(r"(\d+(?:\.\d+)*)[–-]\d+", route)
            if match and match[1] in self.routes:
                self.repairs[(nid, url, match[1])] += 1
                route = match[1]
            else:
                # Old links sometimes appended the subsection letter to the URL.
                match = re.fullmatch(r"(\d+(?:\.\d+)*)([a-j])\.?", route)
                if match and match[1] in self.routes:
                    route, fragment = match[1], match[2]
                    self.repairs[(nid, url, route + "#" + fragment)] += 1
        if route not in self.routes:
            # Some source links are relative to the Drupal installation root.
            route = posixpath.normpath(route)
        target = self.routes.get(route)
        match = re.fullmatch(r"taxonomy/term/(\d+)", route)
        if not target and match and self.chapter_terms.get(int(match[1])):
            target = self.paths[self.chapter_terms[int(match[1])][0]]
        if target:
            return self.relative(current, target + ("#" + fragment if fragment else ""))
        self.unresolved[(nid, url)] += 1
        # A visible historical URL remains useful without pretending a local file exists.
        return "https://mluvniceanglictiny.cz/" + quote(route, safe="/.") + ("#" + parts.fragment if parts.fragment else "")

    def clean_html(self, raw, current, nid):
        doc = html.fragment_fromstring(raw or "", create_parent="div")
        for a in list(doc.iter("a")):
            if urlsplit(a.get("href", "")).hostname in SPAM_DOMAINS:
                item = a.getparent() if a.getparent().tag == "li" else a
                item.drop_tree()
                self.cleanups["injected_advertising_links_removed"] += 1
        for el in list(doc.iter()):
            if not isinstance(el.tag, str):
                if el.getparent() is not None:
                    el.drop_tree()
                continue
            if el.tag in {"script", "style", "iframe", "object", "embed", "form", "input", "button"}:
                if el.tag in {"iframe", "object", "embed"}:
                    self.missing_assets[(nid, el.get("src") or el.get("data") or el.tag)] += 1
                self.cleanups[f"{el.tag}_removed"] += 1
                # libxml treats legacy <embed> as a container, so its children
                # can include the rest of a chapter. Unwrap it without loss.
                if el.tag == "embed":
                    el.drop_tag()
                else:
                    el.drop_tree()
                continue
            if el.tag == "img":
                self.missing_assets[(nid, el.get("src", ""))] += 1
                alt = el.get("alt", "").strip()
                el.tail = (alt + " " if alt else "") + (el.tail or "")
                el.drop_tree()
                continue
            for key in list(el.attrib):
                if key.lower().startswith("on") or key in {"style", "width", "height", "border", "cellpadding", "cellspacing", "valign", "align"}:
                    del el.attrib[key]
            if el.tag == "a":
                if el.get("name") and not el.get("id"):
                    el.set("id", el.get("name"))
                if "href" in el.attrib:
                    href = self.resolve(el.get("href"), current, nid)
                    if href is None:
                        del el.attrib["href"]
                    else:
                        el.set("href", href)
                if el.get("target") == "_blank":
                    el.set("rel", "noopener noreferrer")
        # The original supplemental text used an unavailable Drupal onclick handler.
        for el in doc.xpath('.//div[@class="hidden"]'):
            el.set("class", "supplement")
        # A number of original (a), (b), ... labels lost their anchor markup.
        # Restore only labels starting a text node at a paragraph boundary in
        # chapters that already use lettered subsection anchors.
        existing_ids = set(doc.xpath('.//@id'))
        if nid in self.books and "a" in existing_ids:
            for text_node in list(doc.xpath('.//text()')):
                match = re.match(r"\s*\(([a-j])\)", str(text_node))
                if not match or match[1] in existing_ids:
                    continue
                element = text_node.getparent()
                boundary = element.tag in {"p", "br"} if text_node.is_tail else element.tag in {"div", "p"}
                if not boundary:
                    continue
                anchor = etree.Element("a", id=match[1])
                if text_node.is_tail:
                    element.tail = ""
                    element.addnext(anchor)
                else:
                    element.text = ""
                    element.insert(0, anchor)
                anchor.tail = str(text_node)
                existing_ids.add(match[1])
                self.cleanups["missing_subsection_anchors_restored"] += 1
        used = Counter()
        for el in doc.iter():
            if not isinstance(el.tag, str) or not el.get("id"):
                continue
            original_id = el.get("id")
            used[original_id] += 1
            if used[original_id] > 1:
                new_id = f"{original_id}--{used[original_id]}"
                el.set("id", new_id)
                if el.get("name") == original_id:
                    el.set("name", new_id)
                self.cleanups["duplicate_anchor_ids_disambiguated"] += 1
        return (esc(doc.text or "") + "".join(html.tostring(el, encoding="unicode", method="html") for el in doc))

    def metadata(self, nid):
        result = []
        labels = {
            "field_autor": "Autor", "field_editor": "Editor", "field_p_ekladatel_": "Překladatel",
            "field_kniha": "Kniha", "field_periodikum_nebo_s_rie": "Periodikum / série",
            "field_ro_n_k": "Ročník", "field__slo": "Číslo", "field__slo_v_edici": "Číslo v edici",
            "field_edice": "Edice", "field_rok_vyd_n_": "Rok vydání", "field_rok": "Rok",
            "field_m_sto_vyd_n_": "Místo vydání", "field_vydavatel": "Vydavatel",
            "field_instituce": "Instituce", "field_strany": "Strany", "field_vyd_n_": "Vydání",
            "field_isbn_issn": "ISBN / ISSN", "field_jazyk": "Jazyk",
            "field_typ_publikace": "Typ publikace", "field_typ_z_znamu": "Typ záznamu",
            "field_alternativn_n_zev": "Alternativní název", "field_kl_ov_slova": "Klíčová slova",
            "field_autori": "Autoři", "field_kapitola": "Kapitola publikace",
        }
        for name, label in labels.items():
            values = []
            for row in self.fields[nid].get(name, []):
                if f"{name}_tid" in row:
                    values.append(self.terms[row[f"{name}_tid"]]["name"])
                elif row.get(f"{name}_value") is not None:
                    values.append(plain(str(row[f"{name}_value"])))
            if values:
                result.append({"label": label, "values": values})
        return result

    def citation_html(self, nid, current):
        parts = ['<dl class="metadata">']
        for field in self.metadata(nid):
            parts.append(f'<dt>{esc(field["label"])}</dt><dd>{esc("; ".join(field["values"]))}</dd>')
        parts.append("</dl>")
        for name, label in [("field_abstrakt_fulltext", "Abstrakt"), ("field_bibliografie_fulltext", "Bibliografie"), ("field_fulltext", "Text uložený v databázi")]:
            text = self.textfield(nid, name)
            if text:
                section = f'<div class="plain-text">{esc(text)}</div>'
                if name == "field_fulltext":
                    parts.append(f'<details class="fulltext"><summary>{label}</summary><p class="muted">Textový přepis z původní databáze; může obsahovat chyby převodu z PDF.</p>{section}</details>')
                else:
                    parts.append(f"<h2>{label}</h2>{section}")
        for name in ["field_www_odkaz", "field_odkaz"]:
            for row in self.fields[nid].get(name, []):
                url = self.resolve(row[f"{name}_url"], current, nid)
                if url:
                    parts.append(f'<p><a href="{esc(url)}">{esc(row.get(f"{name}_title") or "Původní externí odkaz")}</a></p>')
        chapters = set()
        for row in self.fields[nid].get("field_kapitola_v_mluvnici", []):
            chapters.update(self.chapter_terms[row["field_kapitola_v_mluvnici_tid"]])
        if chapters:
            parts.append('<h2>Související kapitoly</h2><ul>' + "".join(f"<li>{self.link(current, c)}</li>" for c in sorted(chapters, key=self.order.index)) + "</ul>")
        attachments = []
        for name in ["field_pdf_soubor", "field_pdf_soubor_chr_n_n_", "field_obal"]:
            for row in self.fields[nid].get(name, []):
                if name == "field_obal" and row.get("field_obal_value"):
                    self.missing_assets[(nid, row["field_obal_value"])] += 1
                fid = row.get(f"{name}_fid")
                if fid in self.files:
                    file = self.files[fid]
                    attachments.append(file["filename"])
                    self.missing_assets[(nid, file["uri"])] += 1
        if attachments:
            parts.append('<p class="source-note">Přílohy původního záznamu: ' + esc("; ".join(attachments)) + ". Soubory nejsou součástí databázové zálohy.</p>")
        return "".join(parts)

    def toc(self, current, parent=None, full=False, selected=None):
        items = []
        for nid in self.children[parent]:
            sub = self.toc(current, nid, True, selected) if full and self.children[nid] else ""
            active = nid == selected
            state = ("page" if self.paths[nid] == current else "location") if active else None
            item_class = ' class="current-section"' if active else ""
            items.append(f"<li{item_class}>{self.link(current, nid, aria_current=state)}{sub}</li>")
        return '<ul class="toc">' + "".join(items) + "</ul>" if items else ""

    def sidebar(self, current, nid=None):
        selected = self.books.get(nid, {}).get("bid")
        parts = ['<nav aria-label="Oddíly mluvnice"><section class="sidebar-main" aria-label="Obsah mluvnice"><h2>Mluvnice</h2>',
                 self.toc(current, selected=selected),
                 f'<a class="all-toc" href="{self.relative(current, "index.html")}#obsah">Úplný obsah →</a></section>']
        if nid in self.books:
            trail, parent = [], self.parents[nid]
            while parent is not None:
                trail.append(parent)
                parent = self.parents[parent]
            if trail:
                parts.append('<section class="sidebar-context" aria-label="V této kapitole"><h2>V této kapitole</h2><ul class="trail">' + "".join(f'<li>{self.link(current, n)}</li>' for n in reversed(trail)) + "</ul>")
                siblings = self.children[self.parents[nid]]
                parts.append('<ul class="siblings">' + "".join(
                    ('<li class="current">' if n == nid else '<li>') + self.link(current, n, aria_current="page" if n == nid else None) + '</li>'
                    for n in siblings) + '</ul></section>')
        parts.append('</nav>')
        return "".join(parts)

    def shell(self, current, title, content, nid=None, kind="Mluvnice", extra_scripts=""):
        rel = lambda path: esc(self.relative(current, path))
        description = esc(plain(content)[:180])
        crumb = f'<a href="{rel("index.html")}">Mluvnice</a>'
        if nid in self.books:
            trail, parent = [], self.parents[nid]
            while parent is not None:
                trail.append(parent)
                parent = self.parents[parent]
            crumb += "".join(" <span aria-hidden=\"true\">/</span> " + self.link(current, p) for p in reversed(trail))
        nav = [("index.html#obsah", "Obsah"), ("citace/index.html", "Citační databáze"),
               (self.paths[376], "O autorech"), (self.paths[381], "O projektu")]
        active_title = esc(title)
        if nid is not None:
            active_title = self.title_html[nid]
        navigation = "".join(
            f'<a href="{rel(path)}"' + (' aria-current="page"' if path.split("#")[0] == current else '') + f'>{label}</a>'
            for path, label in nav)
        return f'''<!doctype html>
<html lang="{'en' if nid in {698, 699, 700} else 'cs'}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · Mluvnice angličtiny</title><meta name="description" content="{description}">
<script src="{rel('assets/theme.js')}"></script><link rel="stylesheet" href="{rel('assets/style.css')}">
<script src="{rel('assets/site.js')}" defer></script><script src="{rel('assets/autocomplete.js')}" defer></script>{extra_scripts}</head>
<body><a class="skip-link" href="#text">Přejít k textu</a>
<header class="site-header"><div class="identity-row">
<a class="faculty-brand" href="https://www.ff.cuni.cz/"><img class="faculty-logo faculty-logo-light" src="{rel('assets/brand/ff-uk-colour.png')}" width="3251" height="1326" alt="Filozofická fakulta Univerzity Karlovy"><img class="faculty-logo faculty-logo-dark" src="{rel('assets/brand/ff-uk-white.png')}" width="1950" height="796" alt="Filozofická fakulta Univerzity Karlovy"></a>
<div class="project-identity"><a class="brand" href="{rel('index.html')}">Mluvnice angličtiny</a><p class="brand-author">Libuše Dušková a kol.</p><p class="department"><a href="{DEPARTMENT_URL}">{DEPARTMENT_NAME}</a></p></div></div>
<div class="navigation-bar"><div class="header-inner"><nav aria-label="Hlavní navigace">{navigation}<button class="theme-toggle" type="button" role="switch" aria-checked="false" aria-label="Tmavý režim" hidden><svg class="theme-icon theme-icon-moon" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79Z"></path></svg><svg class="theme-icon theme-icon-sun" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42"></path></svg></button></nav>
<form class="search" role="search" action="{rel('hledat.html')}" method="get"><label class="sr-only" for="site-query">Hledat v mluvnici</label><input id="site-query" name="q" type="search" placeholder="Hledat v textu…" required><button type="submit">Hledat</button></form></div></div></header>
<div class="layout"><aside><details class="section-nav" open><summary>Navigace v mluvnici</summary>{self.sidebar(current, nid)}</details></aside>
<main id="text" tabindex="-1"><div class="breadcrumbs">{crumb}</div><p class="eyebrow">{esc(kind)}</p><h1>{active_title}</h1>{content}</main></div>
<footer class="site-footer"><div class="footer-inner"><a class="footer-brand" href="https://www.ff.cuni.cz/"><img src="{rel('assets/brand/ff-uk-white.png')}" width="1950" height="796" alt="Filozofická fakulta Univerzity Karlovy" loading="lazy"></a>
<div class="footer-content"><p class="footer-title">{TITLE}</p><p>Libuše Dušková a kol.</p><nav aria-label="Doplňující informace"><a href="{rel(self.paths[377])}#citace">Jak citovat</a><a href="{rel('cela-mluvnice.html')}">Celá mluvnice / tisk</a><a href="{rel('o-obnove.html')}">O této obnově</a><a href="{rel('kontakt/index.html')}">Kontakt</a></nav><p class="institution-links"><a href="https://cuni.cz/">Univerzita Karlova</a> · <a href="https://www.ff.cuni.cz/">Filozofická fakulta</a></p></div></div></footer>
</body></html>'''

    def write(self, path, text):
        self.safe_path(path)
        target = self.out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    def redirect(self, path, target):
        if path == target:
            return
        href = self.relative(path, target)
        self.write(path, f'<!doctype html><html lang="cs"><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={esc(href)}"><title>Přesměrování</title><p><a href="{esc(href)}">Přejít na stránku</a></p></html>')

    def build(self):
        self.out.mkdir(parents=True, exist_ok=True)
        self.write(".nojekyll", "")
        (self.out / "assets").mkdir(exist_ok=True)
        for filename in ["style.css", "site.js", "search.js", "autocomplete.js", "theme.js"]:
            shutil.copyfile(ROOT / "static" / filename, self.out / "assets" / filename)
        image_assets = self.out / "assets" / "images"
        image_assets.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "static" / "images" / "libuse-duskova.jpg", image_assets / "libuse-duskova.jpg")
        brand_assets = self.out / "assets" / "brand"
        brand_assets.mkdir(exist_ok=True)
        for source, target in {
            "LOGO_FF_horizontal-CZ_barevne.png": "ff-uk-colour.png",
            "LOGO_FF_horizontal-CZ_inverzni.png": "ff-uk-white.png",
        }.items():
            shutil.copyfile(ROOT / "brand" / source, brand_assets / target)
        font_assets = self.out / "assets" / "fonts"
        font_assets.mkdir(exist_ok=True)
        for filename in [
            "silka-regular-webfont.woff2", "silka-regular-webfont.woff",
            "silka-regularitalic-webfont.woff2", "silka-regularitalic-webfont.woff",
            "Silka_webfont_license.pdf",
        ]:
            matches = list((ROOT / "brand").rglob(filename))
            if len(matches) != 1:
                raise ValueError(f"Expected one brand font asset named {filename}, found {len(matches)}")
            shutil.copyfile(matches[0], font_assets / filename)
        # Clean once before rendering, so each source change is counted once.
        for nid, node in self.nodes.items():
            current = self.paths[nid]
            title = self.textfield(nid, "field_titlehtml") or esc(node["title"])
            self.title_html[nid] = self.clean_html(title, current, nid)
            self.body_html[nid] = self.clean_html(self.textfield(nid, "body"), current, nid)
            if nid == 376:
                self.body_html[nid] = add_duskova_portrait(self.body_html[nid], self.relative(current, "assets/images/libuse-duskova.jpg"))
            if node["type"] in {"citace", "ezdroje"}:
                self.body_html[nid] += self.citation_html(nid, current)
            self.public.append({
                "id": nid, "type": node["type"], "title": plain(self.title_html[nid]),
                "path": current, "aliases": self.aliases[nid],
                "parent": self.parents.get(nid), "book": self.books.get(nid, {}).get("bid"),
                "html": self.body_html[nid], "title_html": self.title_html[nid],
                "metadata": self.metadata(nid),
            })

        # Original page-specific exercise, corpus, and reference blocks.
        blocks = {r["bid"]: r for r in self.tables["emsa_block_custom"]}
        supplements = defaultdict(list)
        for nid in self.books:
            seen = set()
            for block in self.tables["emsa_block"]:
                if block["module"] != "block" or not block["status"] or block["visibility"] != 1:
                    continue
                bid = int(block["delta"])
                if bid in seen or bid not in blocks or bid in {9, 10, 18}:
                    continue
                if any(fnmatch.fnmatchcase(alias, pattern.strip()) for alias in self.aliases[nid] for pattern in block["pages"].splitlines() if pattern.strip()):
                    supplements[nid].append(self.clean_html(blocks[bid]["body"], self.paths[nid], nid))
                    seen.add(bid)

        for nid, node in self.nodes.items():
            current = self.paths[nid]
            content = '<article class="prose">' + self.body_html[nid] + "</article>"
            if nid == 697:
                self.title_html[nid] = TITLE
                content += f'''<div class="reading-start"><a class="primary-link" href="{self.relative(current, self.paths[380])}">Začít číst →</a><a href="cela-mluvnice.html">Celá mluvnice na jedné stránce</a></div>
<section class="contents" id="obsah"><h2>Obsah mluvnice</h2><p class="muted">Původní členění a číslování kapitol.</p>'''
                for root in self.children[None]:
                    content += f'<section class="toc-section"><h3>{self.link(current, root)}</h3>{self.toc(current, root, True)}</section>'
                content += "</section>"
            elif nid in self.books:
                if self.children[nid]:
                    content += '<section class="subchapters"><h2>Podkapitoly</h2>' + self.toc(current, nid) + "</section>"
                if supplements[nid]:
                    content += '<section class="related"><h2>Doplňující odkazy</h2>' + "".join(supplements[nid]) + "</section>"
                if self.related[nid]:
                    content += '<section class="related"><h2>Související publikace</h2><ul>' + "".join(f"<li>{self.link(current, r)}</li>" for r in sorted(self.related[nid], key=lambda r: self.nodes[r]["title"])) + "</ul></section>"
                reading_order = ([n for n in self.order if self.books[n]["bid"] == 687]
                                 if self.books[nid]["bid"] == 687 else self.grammar_order)
                position = reading_order.index(nid)
                content += '<nav class="page-turn" aria-label="Čtení po kapitolách">'
                if position:
                    previous = reading_order[position-1]
                    content += '<div><span>← Předchozí</span>' + self.link(current, previous) + "</div>"
                else:
                    content += "<div></div>"
                if position + 1 < len(reading_order):
                    following = reading_order[position+1]
                    content += '<div><span>Následující →</span>' + self.link(current, following) + "</div>"
                content += "</nav>"
            kind = "Citační databáze" if node["type"] in {"citace", "ezdroje"} else "Elektronické vydání"
            self.write(current, self.shell(current, plain(self.title_html[nid]), content, nid, kind))

        catalogue = '<p>Bibliografické záznamy, abstrakty a texty dochované v původní databázi.</p><label for="catalogue-filter">Filtrovat názvy a bibliografické údaje</label><input class="catalogue-filter" id="catalogue-filter" type="search" placeholder="Autor, název, rok…"><p id="catalogue-count" role="status"></p><ul class="catalogue">'
        for nid in sorted(self.nodes, key=lambda n: self.nodes[n]["title"].casefold()):
            if self.nodes[nid]["type"] not in {"citace", "ezdroje"}:
                continue
            metadata = self.metadata(nid)
            summary = " · ".join("; ".join(m["values"]) for m in metadata if m["label"] in {"Autor", "Rok vydání", "Rok"})
            catalogue += f'<li>{self.link("citace/index.html", nid)}<p class="muted">{esc(summary)}</p></li>'
        catalogue += "</ul>"
        self.write("citace/index.html", self.shell("citace/index.html", "Citační databáze", catalogue, kind="Související literatura"))

        search_content = '''<p>Hledání v úplném textu kapitol, cvičení a bibliografických záznamů. Lze hledat i bez diakritiky a zadat začátek slova. Přesné sousloví uzavřete do uvozovek, například <code>"present perfect"</code>.</p>
<form id="fulltext-search" class="fulltext-search"><label for="query">Hledaný výraz</label><div><input id="query" name="q" type="search" required autocomplete="off"><button type="submit">Hledat</button></div><label for="scope">Oblast hledání</label><select id="scope"><option value="grammar">Mluvnice a cvičení</option><option value="all">Veškerý obsah</option><option value="citations">Citační databáze</option></select></form>
<p id="search-status" role="status" aria-live="polite"></p><ol id="search-results" class="search-results"></ol><noscript><p>Pro fulltextové hledání zapněte JavaScript. Bez něj lze hledat přímo na stránce <a href="cela-mluvnice.html">celé mluvnice</a> pomocí Ctrl+F.</p></noscript>'''
        self.write("hledat.html", self.shell("hledat.html", "Hledat v textu", search_content, extra_scripts='<script src="assets/search-index.js" defer></script><script src="assets/search.js" defer></script>'))

        self.write("kontakt/index.html", self.shell("kontakt/index.html", "Kontakt", f'<p>Kontakt uvedený v původním projektu:</p><p><a href="mailto:ondrej.tichy@ff.cuni.cz">ondrej.tichy@ff.cuni.cz</a></p><p><a href="{DEPARTMENT_URL}">{DEPARTMENT_NAME}</a>, Filozofická fakulta Univerzity Karlovy.</p>'))
        self.build_single_page()
        for nid in self.nodes:
            for route in [f"node/{nid}", *self.aliases[nid]]:
                self.redirect(self.safe_path(route) + "/index.html", self.paths[nid])
        self.redirect("contact/index.html", "kontakt/index.html")

        about = '''<div class="prose"><p>Tato statická verze zpřístupňuje text původní elektronické Mluvnice současné angličtiny na pozadí češtiny a související obsah ze zálohy databáze z 14. prosince 2026.</p>
<p>Text, číslování, příklady, tabulky a poznámky jsou zachovány. Odkazy mezi kapitolami vedou na místní stránky; jednoznačné chyby v adresách byly opraveny a chybějící kotvy u písmen pododdílů doplněny. Dříve rozbalovaný doplňkový text je přímo viditelný. Navigace a hledání jsou přizpůsobeny statické verzi. Texty o projektu a nápověda popisují původní web.</p>
<p>Databázová záloha neobsahuje binární soubory obrázků, PDF ani zvukových nahrávek. Obrazové prvky a přehrávače Flash byly vynechány; u bibliografických záznamů jsou uvedeny názvy nedochovaných příloh. Externí odkazy jsou převzaty z původního webu a mohou být neaktuální.</p>
<p>Z úvodní stránky bylo odstraněno sedm vložených reklamních odkazů nesouvisejících s mluvnicí. Odborný text nebyl redakčně upravován.</p>
<p>Na žádost správce webu byl název pracoviště ve všech tvarech aktualizován na Oddělení anglického jazyka a jeho domovský odkaz na https://oajd.ff.cuni.cz/.</p>
<p>Autorství a informace o původním souhlasu s elektronickým vydáním zůstávají zachovány. Obnova nepřidává novou licenci k původním textům.</p></div>'''
        self.write("o-obnove.html", self.shell("o-obnove.html", "O této obnově", about))
        json_write(self.out / "data" / "content.json", self.public)
        build_search_index(self.out)
        report = {
            "source": self.source.name,
            "source_sha256": self.source_hash(),
            "published_nodes": len(self.nodes),
            "node_types": dict(Counter(n["type"] for n in self.nodes.values())),
            "book_pages": len(self.books), "grammar_pages": len(self.grammar_order),
            "exercise_pages": len(self.order) - len(self.grammar_order),
            "book_pages_with_body": sum(bool(self.textfield(n, "body")) for n in self.books),
            "book_sections_without_body": [{"id": n, "title": self.nodes[n]["title"], "children": len(self.children[n])} for n in self.order if not self.textfield(n, "body")],
            "cleanups": dict(self.cleanups),
            "editorial_updates": dict(self.editorial_updates),
            "link_repairs": [{"node": nid, "original": url, "destination": target, "occurrences": count} for (nid, url, target), count in sorted(self.repairs.items())],
            "missing_assets": [{"node": nid, "reference": ref, "occurrences": count} for (nid, ref), count in sorted(self.missing_assets.items())],
            "unresolved_original_links": [{"node": nid, "url": url, "occurrences": count} for (nid, url), count in sorted(self.unresolved.items())],
            "preserved_aliases": sum(len(v) for v in self.aliases.values()),
            "notes": ["Only current published node data was exported; no users, credentials, sessions, logs, or unrelated databases.",
                      "The dump contains attachment metadata, not attachment bytes.",
                      "Seven unrelated advertising links were removed from node 697.",
                      "Empty book sections retain their headings and child navigation.",
                      "Unresolved original internal links point to the historical site and are listed here.",
                      "Citation full texts are database transcriptions, not reconstructed PDFs."],
        }
        json_write(self.out / "data" / "extraction-report.json", report)
        self.write("README.txt", "Mluvnice současné angličtiny na pozadí češtiny\nLibuše Dušková a kol.\n\nOpen index.html in your browser. The site, chapter links, and search work offline.\nFor the entire grammar and printing, open cela-mluvnice.html.\n\nTo publish, upload this directory's contents to any static web host.\nNo database, Drupal, PHP, or build step is required.\n\nRecovered from emsa_backup_2026-12-14.sql: 673 book pages, 7 project/author\npages, 294 citations, and 2 electronic-resource records.\nThe original text's authorship and permissions are retained.\n\nThe source dump has no image, PDF, or audio files. Available database text\ntranscriptions are included. Seven injected advertising links were removed.\nSee o-obnove.html and data/extraction-report.json for recovery details.\n")
        print(json.dumps({k: report[k] for k in ["published_nodes", "book_pages", "grammar_pages", "exercise_pages", "book_pages_with_body", "cleanups"]}, ensure_ascii=False, indent=2))
        print(f"Built {len(list(self.out.rglob('*.html')))} HTML files in {self.out}")

    def source_hash(self):
        digest = hashlib.sha256()
        with self.source.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def build_single_page(self):
        current = "cela-mluvnice.html"
        path_nodes = {path: nid for nid, path in self.paths.items()}
        parts = ['<p class="muted">Úplný text mluvnice v původním pořadí. Pro tisk použijte tiskovou funkci prohlížeče.</p><p><button class="print-button" type="button">Vytisknout</button></p>']
        parts.append('<nav class="single-toc" aria-label="Obsah úplného textu"><ul>' + "".join(f'<li><a href="#kapitola-{nid}">{esc(self.nodes[nid]["title"])}</a></li>' for nid in self.children[None] if nid != 687) + '</ul></nav>')
        for nid in self.grammar_order:
            doc = html.fragment_fromstring(self.body_html[nid], create_parent="div")
            for element in doc.iter():
                if not isinstance(element.tag, str):
                    continue
                for attr in ["id", "name"]:
                    if element.get(attr):
                        element.set(attr, f"n{nid}-{element.get(attr)}")
                if element.tag == "a" and element.get("href"):
                    url = element.get("href")
                    parsed = urlsplit(url)
                    if parsed.netloc or parsed.scheme:
                        continue
                    target_path = posixpath.normpath(posixpath.join(posixpath.dirname(self.paths[nid]), unquote(parsed.path))) if parsed.path else self.paths[nid]
                    target_nid = path_nodes.get(target_path)
                    if target_nid in self.grammar_order:
                        element.set("href", f"#n{target_nid}-{unquote(parsed.fragment)}" if parsed.fragment else f"#kapitola-{target_nid}")
                    else:
                        element.set("href", self.relative(current, target_path) + ("#" + parsed.fragment if parsed.fragment else ""))
            fragment = esc(doc.text or "") + "".join(html.tostring(e, encoding="unicode") for e in doc)
            parts.append(f'<section class="book-section" id="kapitola-{nid}"><h2><a href="{esc(self.relative(current, self.paths[nid]))}">{esc(plain(self.title_html[nid]))}</a></h2><div class="prose">{fragment}</div></section>')
        self.write(current, self.shell(current, "Celá mluvnice", "".join(parts)))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "emsa_backup_2026-12-14.sql"
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "site"
    Site(source.resolve(), output.resolve()).build()
