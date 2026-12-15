"use strict";
(() => {
  const scriptURL = new URL(document.currentScript.src);
  const siteRoot = new URL("../", scriptURL);
  const normalize = value => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase("cs");
  let loading;

  function loadSuggestions() {
    if (window.MLUVNICE_SUGGESTIONS?.version === 1) return Promise.resolve(window.MLUVNICE_SUGGESTIONS);
    if (!loading) {
      loading = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = new URL("search-suggestions.js", scriptURL).href;
        script.onload = () => {
          if (window.MLUVNICE_SUGGESTIONS?.version === 1) resolve(window.MLUVNICE_SUGGESTIONS);
          else {script.remove(); reject(new Error("Invalid suggestions"));}
        };
        script.onerror = () => {script.remove(); reject(new Error("Suggestions unavailable"));};
        document.head.append(script);
      }).catch(error => {loading = null; throw error;});
    }
    return loading;
  }

  function suggest(data, value) {
    const query = normalize(value.trim());
    const words = query.split(/\s+/).filter(Boolean);
    const chapters = data.chapters.map(chapter => {
      const title = normalize(chapter.title);
      if (!words.every(word => title.includes(word))) return null;
      const score = (title === query ? 100 : title.startsWith(query + " ") ? 80 : title.startsWith(query) ? 60 : 0)
        + words.filter(word => title.split(/\s+/).some(term => term.startsWith(word))).length * 5;
      return {...chapter, score, kind: "chapter"};
    }).filter(Boolean).sort((a, b) => b.score - a.score || a.title.localeCompare(b.title, "cs", {numeric:true})).slice(0, 6);
    const last = value.match(/[\p{L}\p{N}]+$/u);
    const terms = !last || last[0].length < 2 ? [] : data.terms
      .filter(term => term[1].startsWith(normalize(last[0])) && term[1] !== normalize(last[0]))
      .sort((a, b) => b[2] - a[2] || a[0].localeCompare(b[0], "cs"))
      .slice(0, chapters.length ? 2 : 5)
      .map(term => ({title: value.slice(0, last.index) + term[0], kind: "term"}));
    return [...chapters, ...terms, {title: value.trim(), kind: "search"}];
  }

  function highlighted(title, query) {
    const fragment = document.createDocumentFragment();
    // Titles and the generated vocabulary are composed Unicode strings.
    const text = title.normalize("NFC"), folded = normalize(text);
    const ranges = [];
    for (const word of normalize(query).trim().split(/\s+/).filter(Boolean)) {
      const start = folded.indexOf(word);
      if (start >= 0) ranges.push([start, start + word.length]);
    }
    ranges.sort((a, b) => a[0] - b[0]);
    let position = 0;
    for (const [start, end] of ranges) {
      if (start < position) continue;
      fragment.append(document.createTextNode(text.slice(position, start)));
      const mark = document.createElement("mark");
      mark.textContent = text.slice(start, end);
      fragment.append(mark);
      position = end;
    }
    fragment.append(document.createTextNode(text.slice(position)));
    return fragment;
  }

  document.querySelectorAll('input[name="q"]').forEach((input, ordinal) => {
    const root = document.createElement("div");
    root.className = "autocomplete";
    input.before(root);
    root.append(input);
    const list = document.createElement("ul");
    list.id = `${input.id || "search-" + ordinal}-suggestions`;
    list.className = "suggestions";
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", "Návrhy hledání");
    list.hidden = true;
    root.append(list);
    const status = document.createElement("span");
    status.className = "sr-only";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    root.append(status);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-controls", list.id);
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("autocomplete", "off");
    let choices = [], active = -1, generation = 0, timer;

    function close() {
      clearTimeout(timer);
      generation++;
      list.hidden = true;
      active = -1;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
      status.textContent = "";
    }
    function activate(position, scroll = false) {
      active = position;
      [...list.children].forEach((option, i) => option.setAttribute("aria-selected", String(i === active)));
      input.setAttribute("aria-activedescendant", list.children[active].id);
      if (scroll) list.children[active].scrollIntoView({block: "nearest"});
    }
    function choose(position) {
      const choice = choices[position];
      if (!choice) return;
      close();
      if (choice.kind === "chapter") location.assign(new URL(choice.path, siteRoot));
      else {
        input.value = choice.title;
        input.form.requestSubmit();
      }
    }
    async function update() {
      const request = ++generation;
      const value = input.value;
      if (value.trim().length < 2) {close(); return;}
      let data;
      try {data = await loadSuggestions();}
      catch (error) {if (request === generation) close(); return;}
      if (request !== generation || document.activeElement !== input) return;
      choices = suggest(data, value);
      active = -1;
      input.removeAttribute("aria-activedescendant");
      list.replaceChildren();
      choices.forEach((choice, i) => {
        const option = document.createElement("li");
        option.id = `${list.id}-${i}`;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        const title = document.createElement("span");
        title.className = "suggestion-title";
        title.append(highlighted(choice.title, value));
        const kind = document.createElement("span");
        kind.className = "suggestion-kind";
        kind.textContent = choice.kind === "chapter" ? "Přejít na kapitolu" : choice.kind === "term" ? "Doplnit a hledat" : "Hledat celý výraz";
        option.append(title, kind);
        option.addEventListener("mouseenter", () => activate(i));
        option.addEventListener("click", () => choose(i));
        list.append(option);
      });
      list.hidden = false;
      input.setAttribute("aria-expanded", "true");
      status.textContent = `${choices.length} návrhů. Šipkami vyberte návrh, klávesou Enter potvrďte.`;
    }
    input.addEventListener("input", () => {
      close();
      clearTimeout(timer);
      timer = setTimeout(update, 100);
    });
    input.addEventListener("focus", update);
    input.addEventListener("blur", () => setTimeout(() => {if (document.activeElement !== input) close();}, 120));
    input.addEventListener("keydown", event => {
      if (event.key === "Escape") {close(); return;}
      if (event.key === "Tab") {close(); return;}
      if (list.hidden) {
        if (event.key === "ArrowDown") {event.preventDefault(); update();}
        return;
      }
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const next = active < 0 ? (event.key === "ArrowDown" ? 0 : choices.length - 1)
          : (active + (event.key === "ArrowDown" ? 1 : -1) + choices.length) % choices.length;
        activate(next, true);
      } else if (event.key === "Enter") {
        if (active >= 0) {event.preventDefault(); choose(active);}
        else close();
      }
    });
    list.addEventListener("mousedown", event => event.preventDefault());
    input.form.addEventListener("submit", close);
  });
})();
