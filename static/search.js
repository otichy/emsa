"use strict";
(() => {
  const form = document.getElementById("fulltext-search");
  if (!form) return;
  const input = document.getElementById("query");
  const scope = document.getElementById("scope");
  const status = document.getElementById("search-status");
  const results = document.getElementById("search-results");
  const assets = new URL(".", document.currentScript.src);
  const normalize = value => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase("cs");
  const tokens = value => normalize(value).match(/[\p{L}\p{N}]+(?:[.'’][\p{L}\p{N}]+)*/gu) || [];
  const params = new URLSearchParams(location.search);
  let generation = 0;
  let citationLoad;
  input.value = params.get("q") || "";
  if ([...scope.options].some(option => option.value === params.get("scope"))) scope.value = params.get("scope");

  function parseQuery(query) {
    const phrases = [...query.matchAll(/"([^"]+)"/g)].map(match => normalize(match[1]).replace(/\s+/g, " ").trim());
    return {words: [...new Set(tokens(query))], phrases};
  }

  function loadCitations() {
    if (window.MLUVNICE_SEARCH?.citations?.version === 2) return Promise.resolve();
    if (!citationLoad) {
      citationLoad = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = new URL("search-citations.js", assets).href;
        script.onload = () => {
          if (window.MLUVNICE_SEARCH?.citations?.version === 2) resolve();
          else reject(new Error("Invalid citation index"));
        };
        script.onerror = () => {script.remove(); reject(new Error("Could not load citation index"));};
        document.head.append(script);
      }).catch(error => {citationLoad = null; throw error;});
    }
    return citationLoad;
  }

  function prefixDocuments(index, prefix) {
    // Vocabulary and posting lists are generated ahead of time. Each query
    // reads matching word lists rather than scanning every chapter's text.
    const {vocabulary, postings} = index;
    let low = 0, high = vocabulary.length;
    while (low < high) {
      const middle = (low + high) >>> 1;
      if (vocabulary[middle] < prefix) low = middle + 1;
      else high = middle;
    }
    const found = new Set();
    for (let i = low; i < vocabulary.length && vocabulary[i].startsWith(prefix); i++) {
      postings[i].forEach(ordinal => found.add(ordinal));
    }
    return found;
  }

  function queryIndex(index, query, selectedScope) {
    const lists = query.words.map(word => prefixDocuments(index, word)).sort((a, b) => a.size - b.size);
    if (!lists.length || !lists[0].size) return [];
    const matches = [];
    for (const ordinal of lists[0]) {
      if (!lists.every(list => list.has(ordinal))) continue;
      const page = index.documents[ordinal];
      if (selectedScope === "grammar" && page.type !== "book") continue;
      if (query.phrases.length) {
        const title = normalize(page.title), text = normalize(page.text);
        if (!query.phrases.every(phrase => title.includes(phrase) || text.includes(phrase))) continue;
      }
      const title = normalize(page.title);
      const titleWords = tokens(page.title);
      let score = query.words.reduce((sum, word) => sum + (titleWords.includes(word) ? 12 : titleWords.some(term => term.startsWith(word)) ? 6 : 0), 0);
      const normalizedQuery = normalize(input.value.trim().replace(/"/g, ""));
      if (title === normalizedQuery) score += 100;
      if (title.startsWith(normalizedQuery + " ")) score += 60;
      matches.push({page, score});
    }
    return matches;
  }

  function highlight(text, words) {
    const fragment = document.createDocumentFragment();
    // Map normalized offsets back to the original string, including combining
    // accents and surrogate pairs, so highlights preserve the displayed text.
    let normalized = "", offset = 0;
    const starts = [], ends = [];
    for (const character of text) {
      const folded = normalize(character);
      for (let i = 0; i < folded.length; i++) {
        starts.push(offset);
        ends.push(offset + character.length);
      }
      if (!folded.length && ends.length) ends[ends.length - 1] = offset + character.length;
      normalized += folded;
      offset += character.length;
    }
    const ranges = [];
    words.forEach(word => {
      let start = 0;
      while ((start = normalized.indexOf(word, start)) !== -1) {
        ranges.push([starts[start], ends[start + word.length - 1]]);
        start += word.length;
      }
    });
    ranges.sort((a, b) => a[0] - b[0]);
    const merged = [];
    ranges.forEach(range => {
      const last = merged[merged.length - 1];
      if (last && last[1] >= range[0]) last[1] = Math.max(last[1], range[1]);
      else merged.push(range);
    });
    let cursor = 0;
    merged.forEach(([start, end]) => {
      fragment.append(document.createTextNode(text.slice(cursor, start)));
      const mark = document.createElement("mark");
      mark.textContent = text.slice(start, end);
      fragment.append(mark);
      cursor = end;
    });
    fragment.append(document.createTextNode(text.slice(cursor)));
    return fragment;
  }

  async function search(updateUrl) {
    const request = ++generation;
    const query = parseQuery(input.value.trim());
    const selectedScope = scope.value;
    results.replaceChildren();
    results.setAttribute("aria-busy", "false");
    if (updateUrl) {
      const next = new URL(location.href);
      next.searchParams.set("q", input.value.trim());
      next.searchParams.set("scope", selectedScope);
      history.replaceState(null, "", next);
    }
    if (!query.words.length) {
      status.textContent = "Zadejte slovo, sousloví nebo číslo kapitoly.";
      return;
    }
    if (window.MLUVNICE_SEARCH?.core?.version !== 2) {
      status.textContent = "Nepodařilo se načíst vyhledávací index. Obnovte stránku a zkuste to znovu.";
      return;
    }
    let indexes = [window.MLUVNICE_SEARCH.core];
    if (selectedScope !== "grammar") {
      status.textContent = "Načítání citační databáze…";
      results.setAttribute("aria-busy", "true");
      try {
        await loadCitations();
      } catch (error) {
        if (request !== generation) return;
        status.textContent = "Nepodařilo se načíst citační databázi. Zkuste hledání znovu nebo zvolte mluvnici a cvičení.";
        results.setAttribute("aria-busy", "false");
        return;
      }
      if (request !== generation) return;
      indexes = selectedScope === "citations" ? [window.MLUVNICE_SEARCH.citations] : [...indexes, window.MLUVNICE_SEARCH.citations];
    }
    const matches = indexes.flatMap(index => queryIndex(index, query, selectedScope))
      .sort((a, b) => b.score - a.score || a.page.title.localeCompare(b.page.title, "cs", {numeric:true}));
    results.setAttribute("aria-busy", "false");
    status.textContent = `Nalezeno ${matches.length} stránek.`;
    if (!matches.length) {
      status.textContent += " Zkuste kratší výraz nebo rozšiřte oblast hledání.";
      return;
    }
    let shown = 0;
    function showMore() {
      results.querySelector(".more-results")?.remove();
      matches.slice(shown, shown + 40).forEach(({page}) => {
        const li = document.createElement("li");
        const heading = document.createElement("h2");
        const link = document.createElement("a");
        link.href = page.path;
        link.append(highlight(page.title, query.words));
        heading.append(link);
        li.append(heading);
        const text = normalize(page.text);
        const earliest = Math.min(...query.words.map(word => text.indexOf(word)).filter(position => position >= 0));
        let start = Number.isFinite(earliest) ? Math.max(0, earliest - 90) : 0;
        if (start) {
          const boundary = page.text.indexOf(" ", start);
          if (boundary >= start && boundary < start + 30) start = boundary + 1;
        }
        const excerpt = (start ? "…" : "") + page.text.slice(start, start + 310) + (page.text.length > start + 310 ? "…" : "");
        const p = document.createElement("p");
        p.append(highlight(excerpt, query.words));
        li.append(p);
        const label = document.createElement("small");
        label.textContent = ["citace", "ezdroje"].includes(page.type) ? "Citační databáze" : page.type === "book" ? "Mluvnice a cvičení" : "O projektu";
        li.append(label);
        results.append(li);
      });
      shown = Math.min(shown + 40, matches.length);
      if (shown < matches.length) {
        const li = document.createElement("li");
        li.className = "more-results";
        const button = document.createElement("button");
        button.textContent = `Další výsledky (${shown} z ${matches.length})`;
        button.addEventListener("click", showMore);
        li.append(button);
        results.append(li);
      }
    }
    showMore();
  }
  form.addEventListener("submit", event => {event.preventDefault(); search(true);});
  scope.addEventListener("change", () => search(true));
  window.addEventListener("popstate", () => {
    const params = new URLSearchParams(location.search);
    input.value = params.get("q") || "";
    scope.value = ["grammar", "all", "citations"].includes(params.get("scope")) ? params.get("scope") : "grammar";
    search(false);
  });
  search(false);
})();
