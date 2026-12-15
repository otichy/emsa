"use strict";
(() => {
  const nav = document.querySelector(".section-nav");
  if (nav && window.matchMedia("(max-width: 700px)").matches) nav.open = false;
  document.querySelectorAll(".print-button").forEach(button => {
    button.addEventListener("click", () => window.print());
  });
  const normalize = value => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase("cs");
  const filter = document.getElementById("catalogue-filter");
  if (filter) {
    const items = [...document.querySelectorAll(".catalogue>li")];
    const data = items.map(item => normalize(item.textContent));
    const status = document.getElementById("catalogue-count");
    const update = () => {
      const words = normalize(filter.value).trim().split(/\s+/).filter(Boolean);
      let count = 0;
      items.forEach((item, i) => {
        item.hidden = !words.every(word => data[i].includes(word));
        if (!item.hidden) count++;
      });
      status.textContent = `Zobrazeno ${count} z ${items.length} záznamů.`;
    };
    filter.addEventListener("input", update);
    update();
  }
})();
