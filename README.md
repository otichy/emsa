# Static Mluvnice angličtiny

Open **[index.html](index.html)** in a browser; it forwards to **[site/index.html](site/index.html)**. The generated website works directly from disk, including search, and can also be hosted by any static web server. It needs no Drupal, database, PHP, npm, or external services.

**[emsa-static.zip](emsa-static.zip)** contains the ready-to-use website. Extract it and open `index.html`, or upload its contents to a static host.

The main work is *Mluvnice současné angličtiny na pozadí češtiny*, Libuše Dušková and colleagues. The source is `emsa_backup_2026-12-14.sql`; the supplied [archived homepage](https://web.archive.org/web/20261105190726/https://mluvniceanglictiny.cz/) was used to check the original structure.

## Contents

- 664 grammar and reference pages, with their original hierarchy and numbering.
- 9 exercise pages, including their instructions and examples.
- 7 introductory, author, help, and project pages in Czech and English.
- 294 citation records and 2 electronic-resource records, including available metadata, abstracts, bibliographies, and database text transcriptions.
- Local chapter references, previous/next navigation, and related publication/exercise links.
- Client-side full-text search using prebuilt indexes, with Czech accent folding, word prefixes, exact quoted phrases, and highlighted matches.
- A [single-page grammar](site/cela-mluvnice.html) for reading, searching with Ctrl+F, and printing.
- Normalized public content in [content.json](site/data/content.json), plus extraction and validation reports in `site/data/`.

All 976 published nodes use their current field revisions. Of the 673 book pages, 636 have body text; the other 37 are section headings with child pages. Existing numbered aliases and `/node/ID/` routes have HTML landing pages. Links explicitly include `index.html` so they also work with `file://` and when hosted under a subdirectory.

## Build and preview

Python 3.10 or later is needed only for rebuilding, not for using the website.

For routine HTML edits, use the [search update command](#search-index) below. The following full build is for reconstructing the website from the SQL dump.

```powershell
python -m pip install -r requirements.txt
python scripts/build.py
python scripts/validate.py
python -m http.server 8765 --bind 127.0.0.1 --directory site
```

Then open <http://127.0.0.1:8765/>. Stop the preview server with Ctrl+C.

The scripts also accept explicit source and output paths:

```powershell
python scripts/build.py path/to/dump.sql path/to/output
python scripts/validate.py path/to/dump.sql path/to/output
```

## Search index

Search runs entirely in the browser. The index is generated ahead of time; no database or search server is used at runtime. The grammar index is loaded on the search page, and the citation index is loaded only when searching citations or all content. Normal chapter pages load neither full-text index.

Both search boxes offer chapter and word suggestions after two characters. Suggestions support Czech accent folding, mouse/touch selection, Up/Down, Enter, and Escape, with combobox/listbox semantics for assistive technology. Selecting a chapter opens it directly; selecting a word completes the query and searches. Enter without a selected suggestion runs the ordinary full-text search. The smaller `assets/search-suggestions.js` file loads only when suggestions are first needed and also works offline.

After editing the existing HTML pages under `site/`, run this command from the project folder:

```powershell
python scripts/build_search_index.py
```

Or supply a different site directory:

```powershell
python scripts/build_search_index.py path/to/site
```

The command performs both steps automatically:

1. Read each canonical HTML page listed in `site/data/content.json` and update its JSON title (`<main>`'s `<h1>`), body (the contents of `<article class="prose">`), and displayed bibliographic metadata. Page IDs, paths, hierarchy, aliases, and metadata not rendered in HTML are retained. The surrounding menus, footer, and related-page navigation are excluded from the indexed text.
2. Rebuild the grammar, citation, and autocomplete indexes from the synchronized JSON.

You do **not** need to copy HTML edits into JSON manually. Keep the `<main>`, `<h1>`, and `<article class="prose">` structure when editing a page. An empty article is valid for a section heading. If a listed file is missing or these elements cannot be read, the command stops before replacing the JSON or indexes. For a newly added page, first add a record with its unique `id`, `type`, and `path` to `data/content.json`; existing page records need no manual updates.

This command uses only the Python standard library and does not read the SQL dump or rewrite your HTML. Commit and push your edited HTML, updated `site/data/content.json`, regenerated `assets/search-index.js`, `assets/search-citations.js`, `assets/search-suggestions.js`, and `data/search-index-report.json` together to publish. The report records synchronization counts, index coverage, and the synchronized JSON checksum.

The full `python scripts/build.py` command also creates the JSON and indexes, but it **regenerates the HTML from the original SQL dump**. Use `build_search_index.py` for routine indexing after manual HTML edits, so those edits are preserved. The combined printable page and contents/catalogue pages are separate HTML files; this search command does not regenerate them.

The [search page](site/hledat.html) supports multiple words (all must match), Czech queries with or without accents, prefixes such as `podmet`, chapter numbers such as `8.33`, and exact phrases such as `"present perfect"`. Title and exact chapter matches rank first. The indexes load as local scripts, so search also works when opening the site directly with `file://`.

## Visual identity

The design follows the supplied [FF UK colour guide](brand/JVS%20FF%20UK_barvy.pdf) and [typography guide](brand/JVS%20FF%20UK_pismo.pdf), with the university and faculty websites as layout references. It uses cardinal red `#D22D40`, royal blue `#003657`, and the permitted blue/red tints. The faculty's original colour and inverse PNG logos are copied unchanged from `brand/` to `site/assets/brand/`, including their protective space and aspect ratios.

The masthead, navy navigation, red actions, faculty footer, and sans-serif typography apply across every page, including search and the printable edition. Content and reading order are unchanged. All branding assets are local, so the website remains usable offline.

The **sun/moon icon** in the main menu selects the dark or light theme. Its tooltip names the action and its accessible label is **Tmavý režim**. The initial theme follows the operating system; an explicit choice is saved locally and takes precedence on subsequent pages and visits. Dark mode uses the supplied inverse faculty logo and includes search/autocomplete, tables, and notes. Printing always uses a white background.

Silka Regular and Regular Italic are self-hosted from the supplied webfont package, in WOFF2 with WOFF fallbacks. They load locally through `@font-face`, including when the site is opened directly from disk; `font-display: swap` keeps text visible while they load. The accompanying webfont licence is copied to `site/assets/fonts/`. Arial remains the fallback for unavailable glyphs or blocked font downloads. The supplied package contains no bold face, so browsers synthesize bold headings and emphasis; an actual Silka Bold webfont can replace this later. No additional logo format is required. Larken appears only in the supplied logo artwork, as required by the guide.

To deploy, upload the **contents of `site/`** to the static host. The generated site is self-contained; the SQL dump and Python scripts are not part of the deployed website. It can be served from a subdirectory without configuration.

## Hosting with the server pointing to `/emsa`

If the server points to the project folder instead of `site/`, upload these two items, keeping the directory structure:

```text
emsa/
├── index.html          # Redirects to site/index.html
└── site/               # Copy this entire folder, including all subfolders
    ├── index.html
    ├── assets/         # CSS, JavaScript, search indexes, fonts, logos, portrait
    ├── data/
    ├── autori/
    └── ...             # All the other generated pages and chapter folders
```

Opening the root automatically forwards to `site/index.html`. The redirect uses a relative URL, so it works both when `/emsa` is the server's document root and when the public URL includes an `/emsa/` prefix. With JavaScript enabled, query parameters and anchors are preserved; an immediate HTML redirect and a clickable link provide fallbacks.

Only the root `index.html` and the complete generated `site/` folder are needed on this server. Keep the SQL backup, `.git/`, `.github/`, `scripts/`, `tests/`, `static/`, `brand/`, and local build files off the public server. After editing and reindexing locally, upload the changed files under `site/`.

To preview this same arrangement locally, run from the project folder:

```powershell
python -m http.server 8765 --bind 127.0.0.1
```

Then open <http://127.0.0.1:8765/>. The existing GitHub Pages workflow continues to publish `site/` directly; this root redirect is for servers hosting the project directory.

## GitHub Pages

The repository is `otichy/emsa`; the Pages URL is <https://otichy.github.io/emsa/>. The workflow in `.github/workflows/pages.yml` checks the generated files and publishes **only `site/`** on pushes to `main` that change the website or deployment workflow. It can also be started manually from the Actions tab. Pages must use **GitHub Actions** as its publishing source in the repository settings.

The deployment uses the checked-in generated website and does not need the database dump. Regenerate the site or search indexes locally as needed, then commit the changed files under `site/` and push them to `main`. Relative asset and chapter links work under the `/emsa/` project path. Before publishing, the workflow runs:

```powershell
python scripts/check_static_site.py site
```

This standard-library check verifies local HTML/CSS references and anchors, required search assets, and the absence of SQL files in the publication directory. The workflow also runs `python -m unittest discover -s tests -v` to check the HTML-to-JSON/index update process.

## Recovery details

The SQL is parsed as data rather than executed or imported. The extractor reads current published content, book/menu structure, aliases, taxonomy labels, and attachment metadata. It excludes accounts, credentials, sessions, logs, caches, revision history, and unrelated databases included in the full dump.

Original text, tables, italics, notes, phonetic characters, and author attribution are retained. The validator compares the complete visible text of every book page and every section of the combined edition against the original current body fields. It also checks local file links, anchors, duplicate IDs, node coverage, and reading order. Browser checks cover desktop/mobile layouts, search, catalogue filtering, and offline navigation.

Seven unrelated advertising links injected into the original homepage were removed. The original Flash wrappers were removed while retaining the surrounding text. The supplemental text in chapter 8.44.3 is shown directly. Duplicate anchor IDs are disambiguated, missing lettered subsection anchors are restored, clear destination typos/ranges are repaired, and mistakenly linked times are unlinked. These changes do not alter the wording of the grammar. Detailed adjustments are recorded in [extraction-report.json](site/data/extraction-report.json).

The dump contains no actual image, PDF, or audio files. Decorative images and Flash players are omitted, and citation pages identify missing attachments by filename. Database text transcriptions are preserved where available; they may contain errors from PDF extraction. Original external links are retained but are not downloaded or guaranteed to work. Ambiguous source references are documented in the reports rather than guessed. The original help/project pages describe the former website.

The original publication's permissions and authorship are retained; this reconstruction grants no new licence to its texts.

At the site's maintainer's request, the department attribution has been updated throughout the public text and metadata to **Oddělení anglického jazyka**, with the appropriate Czech inflected forms, and institutional home-page links now point to <https://oajd.ff.cuni.cz/>. Deep links to historical staff/publication resources retain their original destinations. This update is applied by `scripts/editorial.py` during extraction; the SQL backup is unchanged, and the search indexes are regenerated from the updated content.

## Files

| Path | Purpose |
| --- | --- |
| `site/` | Ready-to-use static website |
| `index.html` | Entry redirect when the server hosts the project directory |
| `static/` | CSS and browser JavaScript sources |
| `brand/` | Supplied FF UK identity guides and original logo artwork |
| `scripts/drupal_dump.py` | Non-executing MySQL INSERT reader |
| `scripts/build.py` | Content extraction and HTML generation |
| `scripts/build_search_index.py` | Sync canonical HTML to JSON, then rebuild search and autocomplete indexes |
| `scripts/check_static_site.py` | Database-free checks used by GitHub Pages |
| `scripts/validate.py` | Text fidelity, hierarchy, and link validation |
| `scripts/browser_check.py` | Optional Playwright checks using installed Edge |

The optional browser check requires `playwright` and a preview server on port 8765. It writes screenshots to `.reference/` and its result to `site/data/browser-report.json`.
