"""Exercise the generated site in Edge, over HTTP and directly from disk.

Requires Playwright; browser binaries can use the installed Microsoft Edge.
"""
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

temporary_tools = Path(os.environ.get("TEMP", ".")) / "emsa-preview-tools"
if temporary_tools.exists():
    sys.path.insert(0, str(temporary_tools))
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".reference"
OUTPUT.mkdir(exist_ok=True)


def run():
    results = []
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1100}, device_scale_factor=1, color_scheme="light")
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8765/", wait_until="networkidle")
        assert page.locator("h1").inner_text() == "Mluvnice současné angličtiny na pozadí češtiny"
        assert page.locator(".contents a").count() == 673
        assert page.locator("a[href*=fbasportsonline]").count() == 0
        assert page.locator('.faculty-brand img:visible').evaluate('(img) => img.complete && img.naturalWidth > 0')
        assert page.locator('.faculty-brand').get_attribute('href') == 'https://www.ff.cuni.cz/'
        assert page.locator('.brand').inner_text() == 'Mluvnice angličtiny'
        assert page.locator('.department a').inner_text() == 'Oddělení anglického jazyka'
        assert page.locator('.department a').get_attribute('href') == 'https://oajd.ff.cuni.cz/'
        assert 'Oddělením anglického jazyka' in page.locator('article.prose').inner_text()
        faces = page.evaluate('''async () => {
          const regular = await document.fonts.load('400 18px "Silka"');
          const italic = await document.fonts.load('italic 400 18px "Silka"');
          return {regular: regular.map(face => face.status), italic: italic.map(face => face.status)};
        }''')
        assert faces == {"regular": ["loaded"], "italic": ["loaded"]}, faces
        page.screenshot(path=str(OUTPUT / "homepage-desktop.png"), full_page=False)
        results.append("Desktop home page: full 673-page contents; no advertising")

        # Header suggestions load a small independent index on demand.
        assert not page.evaluate('Boolean(window.MLUVNICE_SUGGESTIONS)')
        page.locator('#site-query').fill('podmet')
        page.locator('#site-query-suggestions').wait_for(state='visible')
        assert page.locator('#site-query-suggestions [role=option]').count() > 1
        assert not page.evaluate('Boolean(window.MLUVNICE_SEARCH)')
        page.locator('#site-query').press('Escape')
        assert page.locator('#site-query').get_attribute('aria-expanded') == 'false'
        page.locator('#site-query').fill('8.33')
        page.locator('#site-query-suggestions').wait_for(state='visible')
        page.locator('#site-query').press('ArrowDown')
        assert page.locator('#site-query').get_attribute('aria-activedescendant')
        page.locator('#site-query').press('Enter')
        page.wait_for_url('**/8.33/index.html')
        page.locator('#site-query').fill('podmet')
        page.locator('#site-query-suggestions').wait_for(state='visible')
        page.locator('#site-query').press('Enter')
        page.wait_for_url('**/hledat.html?q=podmet')
        assert page.locator('#search-results h2 a').count() > 0
        page.locator('#query').fill('faktiv')
        page.locator('#query-suggestions').wait_for(state='visible')
        completion = page.locator('#query-suggestions [role=option]').filter(has_text='Doplnit a hledat').first
        completed_query = completion.locator('.suggestion-title').inner_text()
        completion.click()
        assert page.locator('#query').input_value() == completed_query
        assert page.locator('#search-results h2 a').count() > 0
        results.append('Autocomplete: lazy loading, Czech accent folding, keyboard selection/Escape, chapter navigation, ordinary Enter and word completion')

        page.goto("http://127.0.0.1:8765/8.44.3/index.html", wait_until="networkidle")
        assert page.locator(".supplement").is_visible()
        assert "Distribuce v registrech" in page.locator(".supplement").inner_text()
        cdp = page.context.new_cdp_session(page)
        cdp.send('DOM.enable')
        cdp.send('CSS.enable')
        document = cdp.send('DOM.getDocument')['root']['nodeId']
        italic_node = cdp.send('DOM.querySelector', {'nodeId': document, 'selector': 'article.prose i'})['nodeId']
        fonts = cdp.send('CSS.getPlatformFontsForNode', {'nodeId': italic_node})['fonts']
        # Font exports can use opaque internal family names. Check that glyphs
        # are drawn with the loaded webfont rather than a system fallback.
        assert any(font['isCustomFont'] and font['glyphCount'] > 0 for font in fonts), fonts
        cdp.detach()
        results.append("Self-hosted Silka: regular and italic webfonts load; chapter italics render using the custom font")
        page.screenshot(path=str(OUTPUT / "chapter-desktop.png"), full_page=False)
        results.append("Chapter: original formatting, supplemental text, chapter navigation")

        page.goto("http://127.0.0.1:8765/hledat.html?q=podmet", wait_until="networkidle")
        assert page.locator("#search-results>li").count() > 0
        assert "Nalezeno 0" not in page.locator("#search-status").inner_text()
        assert page.locator("mark").count() > 0
        page.locator("#query").fill("8.33")
        page.locator("#fulltext-search button").click()
        assert "8.33" in page.locator("#search-results h2").first.inner_text()
        page.locator("#search-results h2 a").first.click()
        assert "/8.33/" in page.url
        results.append("Search: Czech accents, highlighted results, chapter-number ranking and navigation")

        # Body-only phrases must match, even when none of the terms is in a title.
        page.goto('http://127.0.0.1:8765/hledat.html?q=' + quote('"průběhové plusquamperfektum"'), wait_until="networkidle")
        assert page.locator('#search-results h2 a[href="8.82.22/index.html"]').count() == 1
        assert not page.evaluate('Boolean(window.MLUVNICE_SEARCH.citations)')
        page.locator("#query").fill("podmet")
        page.locator("#fulltext-search button").click()
        without_accents = page.locator("#search-status").inner_text()
        page.locator("#query").fill("podmět")
        page.locator("#fulltext-search button").click()
        assert page.locator("#search-status").inner_text() == without_accents

        # Each word is required; prefixes allow Czech inflections without stemming.
        page.locator("#query").fill("podmet sloves")
        page.locator("#fulltext-search button").click()
        assert page.locator("#search-results h2 a").count() > 0
        page.locator("#query").fill("zzzxqvnosuchword404")
        page.locator("#fulltext-search button").click()
        assert "Nalezeno 0" in page.locator("#search-status").inner_text()
        page.locator("#query").fill("a")
        page.locator("#fulltext-search button").click()
        assert page.locator("#search-results h2 a").count() == 40
        page.locator(".more-results button").click()
        assert page.locator("#search-results h2 a").count() == 80
        results.append("Prebuilt word index: body-only exact phrases, Czech accent equivalence, AND/prefix queries, zero results and pagination")

        # A failed optional download has a visible retry path, including file://.
        page.route("**/assets/search-citations.js", lambda route: route.abort())
        page.locator("#query").fill('"overwhelmed by sadness"')
        page.locator("#scope").select_option("citations")
        page.wait_for_function('document.getElementById("search-status").textContent.startsWith("Nepodařilo")')
        page.unroute("**/assets/search-citations.js")
        page.locator("#fulltext-search button").click()
        page.wait_for_function('document.getElementById("search-status").textContent.startsWith("Nalezeno")')
        assert page.locator('#search-results h2 a[href="node/702/index.html"]').count() == 1
        assert page.evaluate('window.MLUVNICE_SEARCH.core.documents.length') == 680
        assert page.evaluate('window.MLUVNICE_SEARCH.citations.documents.length') == 296
        results.append("Citation index: loaded only on demand; full-text phrase lookup; download failure and retry")

        page.goto("http://127.0.0.1:8765/citace/index.html", wait_until="networkidle")
        assert page.locator(".catalogue>li").count() == 296
        page.locator("#catalogue-filter").fill("Klégr")
        assert 0 < page.locator(".catalogue>li:visible").count() < 296
        results.append("Citation catalogue: all 296 records; author filter works")

        page.set_viewport_size({"width": 390, "height": 844})
        for path in ["/", "/8.44.3/index.html", "/3.11.23/index.html", "/hledat.html?q=sloveso"]:
            page.goto("http://127.0.0.1:8765" + path, wait_until="networkidle")
            assert not page.locator(".section-nav").get_attribute("open")
            dimensions = page.evaluate("({width:innerWidth, scroll:document.documentElement.scrollWidth})")
            assert dimensions["scroll"] <= dimensions["width"] + 1, (path, dimensions)
        page.goto("http://127.0.0.1:8765/8.44.3/index.html", wait_until="networkidle")
        page.screenshot(path=str(OUTPUT / "chapter-mobile.png"), full_page=False)
        page.locator('#site-query').fill('podmet')
        page.locator('#site-query-suggestions').wait_for(state='visible')
        bounds = page.locator('#site-query-suggestions').bounding_box()
        assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= 391, bounds
        page.locator('#site-query').press('Escape')
        results.append("Mobile: collapsed navigation; no horizontal page overflow on home, chapter, table and search pages")

        # The institutional header, nav, and footer must fit intermediate widths
        # as well as a small phone; original logo proportions remain intact.
        for width in [320, 700, 800, 900, 1100, 1440]:
            page.set_viewport_size({"width": width, "height": 900})
            page.goto("http://127.0.0.1:8765/8.44.3/index.html", wait_until="networkidle")
            dimensions = page.evaluate('({width:innerWidth, scroll:document.documentElement.scrollWidth})')
            assert dimensions["scroll"] <= dimensions["width"] + 1, (width, dimensions)
            logo = page.locator('.faculty-logo:visible').evaluate('(img) => ({width:img.width,height:img.height,nw:img.naturalWidth,nh:img.naturalHeight})')
            assert abs(logo['width'] / logo['height'] - logo['nw'] / logo['nh']) < .06
        page.locator('.site-footer').scroll_into_view_if_needed()
        assert page.locator('.footer-brand img').evaluate('(img) => img.complete && img.naturalWidth > 0')
        results.append("FF UK branding: original colour/inverse logos load, proportions are preserved, header/navigation/footer fit 320–1440 px")

        # A manual choice overrides the system and survives navigation/reload.
        page.goto('http://127.0.0.1:8765/', wait_until='networkidle')
        assert page.locator('html').get_attribute('data-theme') == 'light'
        page.get_by_role('switch', name='Tmavý režim').click()
        assert page.get_by_role('switch').get_attribute('aria-checked') == 'true'
        assert page.locator('html').get_attribute('data-theme') == 'dark'
        assert page.locator('.faculty-logo-dark').is_visible()
        page.locator('#site-query').fill('podmet')
        page.locator('#site-query-suggestions').wait_for(state='visible')
        page.screenshot(path=str(OUTPUT / 'dark-autocomplete-desktop.png'), full_page=False)
        page.locator('#site-query').press('Escape')
        page.goto('http://127.0.0.1:8765/8.44.3/index.html', wait_until='networkidle')
        assert page.locator('html').get_attribute('data-theme') == 'dark'
        page.reload(wait_until='networkidle')
        assert page.locator('html').get_attribute('data-theme') == 'dark'
        page.emulate_media(color_scheme='dark')
        page.get_by_role('switch').click()
        assert page.locator('html').get_attribute('data-theme') == 'light'
        page.emulate_media(color_scheme='light')
        page.get_by_role('switch').click()
        page.emulate_media(media='print')
        assert page.evaluate('getComputedStyle(document.body).backgroundColor') == 'rgb(255, 255, 255)'
        page.emulate_media(media='screen')
        for width in [320, 390, 800, 900, 1100, 1440]:
            page.set_viewport_size({'width':width, 'height':900})
            page.goto('http://127.0.0.1:8765/3.11.23/index.html', wait_until='networkidle')
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), width
        page.set_viewport_size({'width':390, 'height':844})
        page.goto('http://127.0.0.1:8765/8.44.3/index.html', wait_until='networkidle')
        page.screenshot(path=str(OUTPUT / 'dark-chapter-mobile.png'), full_page=False)
        page.get_by_role('switch').click()
        system_context = browser.new_context(color_scheme='dark')
        system_page = system_context.new_page()
        system_page.goto('http://127.0.0.1:8765/', wait_until='networkidle')
        assert system_page.locator('html').get_attribute('data-theme') == 'dark'
        system_page.emulate_media(color_scheme='light')
        system_page.wait_for_function('document.documentElement.dataset.theme === "light"')
        assert system_page.locator('html').get_attribute('data-theme') == 'light'
        system_context.close()
        results.append('Department attribution and links updated; theme switch, OS preference, saved choice, inverse logo, responsive dark layout and white printing verified')

        # file:// must work without fetch, a server, or any internet connection.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.route("https://**/*", lambda route: route.abort())
        page.route("http://**/*", lambda route: route.abort())
        page.goto((ROOT / "site/hledat.html").as_uri() + "?q=podmet", wait_until="load")
        assert page.evaluate('''async () => (await document.fonts.load('400 18px "Silka"')).some(face => face.status === 'loaded')''')
        assert page.locator("#search-results h2 a").count() > 0
        page.locator('#site-query').fill('8.33')
        page.locator('#site-query-suggestions').wait_for(state='visible')
        page.locator('#site-query-suggestions [role=option]').first.click()
        assert '/8.33/' in page.url
        assert page.url.startswith('file://')
        page.goto((ROOT / "site/hledat.html").as_uri() + "?q=podmet", wait_until="load")
        page.locator("#query").fill("gerundium")
        page.locator("#fulltext-search button").click()
        assert page.locator("#search-results h2 a").count() > 0
        page.locator("#search-results h2 a").first.click()
        assert page.url.startswith("file://")
        assert page.locator("article.prose").count() == 1
        page.goto((ROOT / "site/hledat.html").as_uri() + '?scope=citations&q=' + quote('"overwhelmed by sadness"'), wait_until="networkidle")
        assert page.locator('#search-results h2 a[href="node/702/index.html"]').count() == 1
        results.append("Offline file://: local scripts, search submission and chapter navigation work")
        assert not errors, errors
        browser.close()
    report = {"checks": results, "javascript_errors": errors}
    (ROOT / "site/data/browser-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    run()
