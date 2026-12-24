/* DiscordiaBot : interactions « Fluid Functionalism » en JS vanilla.
   - Survol fluide : une seule surface par conteneur [data-fluid-hover], qui glisse
     (transform) entre les éléments cliquables ; s'éteint dans le vide ; fondu à
     l'entrée du pointeur (pas de glissement depuis l'ancienne position).
   - Spotlight : variables --mx/--my sur .spotlight (effet Aceternity).
   - Compteurs [data-ticker] (effet Magic UI « number ticker »).
   - Thème clair/sombre mémorisé.
*/
(() => {
  "use strict";
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const coarse = matchMedia("(pointer: coarse)").matches;

  /* --- Thème ------------------------------------------------------------- */
  const root = document.documentElement;
  const stored = (() => { try { return (localStorage.getItem("discordiabot-theme") || localStorage.getItem("rbot-theme")); } catch { return null; } })();
  root.dataset.theme = stored || (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
  window.discordiabotToggleTheme = () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("discordiabot-theme", root.dataset.theme); } catch {}
  };

  /* --- Survol fluide ------------------------------------------------------ */
  const ITEM_SELECTOR = "a[href], button:not(.fluid-skip), [data-hover-item], tr[data-href], label.check";

  function setupFluidHover(container) {
    if (coarse || container.dataset.fluidReady) return;
    container.dataset.fluidReady = "1";
    const hl = document.createElement("div");
    hl.className = "fluid-highlight";
    hl.setAttribute("aria-hidden", "true");
    container.prepend(hl);
    const SEAM = 4;
    let current = null;
    let visible = false;
    let frame = 0;

    const itemFrom = (target) => {
      const el = target.closest(ITEM_SELECTOR);
      if (!el || !container.contains(el)) return null;
      // Remonter à l'enfant direct (ligne) quand l'élément est dans une ligne de tableau
      const row = el.closest("tr");
      const item = row && container.contains(row) ? row : el;
      if (item.matches(".active, [aria-current='page'], [aria-selected='true'], [disabled]")) return "skip";
      return item;
    };

    const place = (el, slide) => {
      // offsetTop/offsetLeft ignorent les transforms ; on remonte jusqu'au conteneur
      let x = 0, y = 0, n = el;
      while (n && n !== container) { x += n.offsetLeft; y += n.offsetTop; n = n.offsetParent; if (n && !container.contains(n)) break; }
      if (n !== container) { const a = el.getBoundingClientRect(), b = container.getBoundingClientRect(); x = a.left - b.left; y = a.top - b.top; }
      hl.classList.toggle("no-slide", !slide);
      hl.style.width = Math.round(el.offsetWidth) + "px";
      hl.style.height = Math.round(el.offsetHeight) + "px";
      hl.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
      const r = getComputedStyle(el.tagName === "TR" ? el.firstElementChild || el : el).borderRadius;
      if (r && r !== "0px") hl.style.borderRadius = r;
    };

    const show = (el) => {
      if (el === current && visible) return;
      const slide = visible && !reduced;
      current = el;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        place(el, slide);
        if (!visible) { hl.getBoundingClientRect(); }
        hl.style.opacity = "1";
        visible = true;
      });
    };
    const hide = () => {
      cancelAnimationFrame(frame);
      hl.style.opacity = "0";
      visible = false;
      current = null;
    };

    container.addEventListener("pointermove", (e) => {
      const el = itemFrom(e.target);
      if (el === "skip") return hide();
      if (el) return show(el);
      // Seam de 4px : on garde l'élément allumé s'il est tout proche
      if (current) {
        const r = current.getBoundingClientRect();
        if (e.clientX >= r.left - SEAM && e.clientX <= r.right + SEAM && e.clientY >= r.top - SEAM && e.clientY <= r.bottom + SEAM) return;
      }
      hide();
    });
    container.addEventListener("pointerleave", hide);
    // Clavier : même rendu que la souris
    container.addEventListener("focusin", (e) => {
      const el = itemFrom(e.target);
      if (el && el !== "skip" && e.target.matches(":focus-visible")) show(el);
    });
    container.addEventListener("focusout", (e) => { if (!container.contains(e.relatedTarget)) hide(); });
  }

  /* Bouton qui ouvre un onglet : <button data-goto-tab="nouveau"> */
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-goto-tab]");
    if (!b) return;
    const t = document.querySelector(`[data-tab="${CSS.escape(b.dataset.gotoTab)}"]`);
    if (t) { e.preventDefault(); t.click(); t.scrollIntoView({ block: "nearest" }); }
  });

  /* Lignes de tableau cliquables : <tr data-href="..."> */
  document.addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-href]");
    if (tr && !e.target.closest("a, button, input, select, textarea, label")) location.href = tr.dataset.href;
  });

  /* Le menu défile jusqu'à la page ouverte quand elle est plus bas que l'écran */
  const here = document.querySelector(".sidebar nav a.active");
  if (here) {
    const bar = here.closest(".sidebar"), low = here.getBoundingClientRect().bottom - bar.getBoundingClientRect().bottom + 60;
    if (low > 0) bar.scrollTop += low;
  }

  /* Téléphone : le menu s'ouvre et se referme avec un bouton (Échap le referme) */
  const burger = document.querySelector("[data-menu]");
  if (burger) {
    const bar = burger.closest(".sidebar");
    const show = (open) => { bar.classList.toggle("open", open); burger.setAttribute("aria-expanded", String(open)); };
    burger.addEventListener("click", () => show(!bar.classList.contains("open")));
    bar.addEventListener("keydown", (e) => { if (e.key === "Escape" && bar.classList.contains("open")) { show(false); burger.focus(); } });
  }

  /* --- Compteurs animés -------------------------------------------------------- */
  function setupTicker(el) {
    const target = parseFloat(String(el.dataset.ticker).replace(",", "."));
    if (!isFinite(target)) return;
    const decimals = (String(el.dataset.ticker).split(/[.,]/)[1] || "").length;
    const fmt = (v) => v.toLocaleString(document.documentElement.lang || "fr", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    if (reduced) { el.textContent = fmt(target); return; }
    const start = performance.now(), dur = 900;
    const ease = (t) => 1 - Math.pow(1 - t, 4);
    const step = (now) => {
      const t = Math.min(1, (now - start) / dur);
      el.textContent = fmt(target * ease(t));
      if (t < 1) requestAnimationFrame(step);
    };
    el.textContent = fmt(0);
    requestAnimationFrame(step);
  }

  /* --- Onglets ---------------------------------------------------------------
     <div class="tabs" data-tabs="niveaux">
       <button type="button" class="tab" data-tab="reglages"><span class="lbl">Réglages</span></button> …
     </div>
     <section data-tab-panel="reglages">…</section>
     L'onglet actif est mémorisé dans l'URL (#reglages) ; #id d'un bloc ouvre l'onglet qui le contient ; un indicateur glisse (ressort moderate). */
  function setupTabs(bar) {
    if (bar.dataset.tabsReady) return;
    bar.dataset.tabsReady = "1";
    const tabs = [...bar.querySelectorAll("[data-tab]")];
    if (!tabs.length) return;
    const ind = document.createElement("span");
    ind.className = "tab-indicator"; ind.setAttribute("aria-hidden", "true");
    bar.prepend(ind);
    bar.setAttribute("role", "tablist");
    const panels = (id) => document.querySelectorAll(`[data-tab-panel="${CSS.escape(id)}"]`);
    let first = true;
    const select = (id, push) => {
      tabs.forEach((t) => {
        const on = t.dataset.tab === id;
        t.classList.toggle("active", on);
        t.setAttribute("role", "tab");
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        panels(t.dataset.tab).forEach((p) => { p.hidden = !on; p.setAttribute("role", "tabpanel"); });
        if (on) {
          if (first || reduced) ind.style.transition = "none";
          ind.style.width = t.offsetWidth + "px";
          ind.style.transform = `translateX(${t.offsetLeft}px)`;
          if (first || reduced) { ind.getBoundingClientRect(); ind.style.transition = ""; }
        }
      });
      first = false;
      if (push) history.replaceState(null, "", "#" + id);
    };
    tabs.forEach((t) => {
      t.addEventListener("click", () => select(t.dataset.tab, true));
      t.addEventListener("keydown", (e) => {
        const i = tabs.indexOf(t);
        const next = e.key === "ArrowRight" ? tabs[(i + 1) % tabs.length] : e.key === "ArrowLeft" ? tabs[(i - 1 + tabs.length) % tabs.length] : null;
        if (next) { e.preventDefault(); next.focus(); select(next.dataset.tab, true); }
      });
    });
    /* L'adresse peut viser un onglet (#membres) ou un bloc placé dans un onglet (#ligue) : l'onglet s'ouvre,
       les blocs repliés qui le contiennent aussi, puis la page défile jusqu'à lui. */
    const open = (hash) => {
      let id = hash;
      try { id = decodeURIComponent(hash); } catch (e) { /* adresse mal codée : gardée telle quelle */ }
      if (tabs.some((t) => t.dataset.tab === id)) { select(id, false); return true; }
      const el = id && document.getElementById(id);
      if (!el) return false;
      for (let p = el.closest("[data-tab-panel]"); p; p = p.parentElement.closest("[data-tab-panel]")) {
        if (!tabs.some((t) => t.dataset.tab === p.dataset.tabPanel)) continue;
        select(p.dataset.tabPanel, false);
        for (let d = el.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
        requestAnimationFrame(() => el.scrollIntoView({ block: "start" }));
        return true;
      }
      return false;
    };
    addEventListener("hashchange", () => open(location.hash.slice(1)));
    if (!open(location.hash.slice(1))) select(bar.dataset.default || tabs[0].dataset.tab, false);
    addEventListener("resize", () => { const a = bar.querySelector(".tab.active"); if (a) { ind.style.width = a.offsetWidth + "px"; ind.style.transform = `translateX(${a.offsetLeft}px)`; } });
  }

  function init(scope = document) {
    scope.querySelectorAll("[data-tabs]").forEach(setupTabs);
    scope.querySelectorAll("[data-chip-field]").forEach(setupChips);
    scope.querySelectorAll("[data-fluid-hover]").forEach(setupFluidHover);
    // Survol fluide par défaut sur les tableaux dont les lignes contiennent des liens
    // (la surface est placée dans le conteneur du tableau, jamais dans <tbody>)
    scope.querySelectorAll("table").forEach((table) => {
      const box = table.closest(".table-wrap") || table.parentElement;
      if (box && !box.hasAttribute("data-fluid-hover") && table.querySelector("tbody tr[data-href], tbody tr a[href], tbody tr button")) {
        box.setAttribute("data-fluid-hover", "");
        setupFluidHover(box);
      }
    });
    // taste-skill : un seul compteur animé par page, dans le héros ; les autres affichent leur valeur.
    const tickers = [...scope.querySelectorAll("[data-ticker]")];
    const heroTicker = tickers.find((el) => el.closest(".hero"));
    tickers.forEach((el) => {
      if (el === heroTicker) setupTicker(el);
      else if (!el.textContent.trim()) el.textContent = Number(el.dataset.ticker).toLocaleString(document.documentElement.lang || "fr");
    });
  }

  /* --- Listes de puces ---------------------------------------------------------
     [data-chip-field] : liste d'ids, de domaines ou de textes, un champ caché par puce (macro ui.id_chips).
     Un module ajoute son propre type : (window.discordiabotChips ||= {}).word = (saisie, champ) => [{ value, label, extra }] ;
     ``extra`` est du HTML déjà échappé, ``key`` sert à repérer les doublons. */
  const escHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const chipKinds = (window.discordiabotChips = Object.assign({
    id: (raw, field) => raw.split(/[\s,;]+/).filter((x) => /^\d+$/.test(x)).map((id) => ({ value: id, label: (field.dataset.prefix || "") + id })),
    domain: (raw) => raw.split(/[\s,;]+/).filter(Boolean)
      .map((d) => d.toLowerCase().replace(/^[a-z]+:\/\//, "").replace(/^www\./, "").replace(/\/$/, "")).map((d) => ({ value: d, label: d })),
    text: (raw) => [{ value: raw, label: raw }],
  }, window.discordiabotChips));
  function setupChips(field) {
    if (field.dataset.chipsReady) return;
    field.dataset.chipsReady = "1";
    const box = field.querySelector(".chips"), input = field.querySelector("[data-chip-input]"), remove = escHtml(field.dataset.removeLabel || "");
    const keyOf = (value) => value.split("|")[0].toLowerCase();
    const put = ({ value, label, extra }) => {
      if ([...box.querySelectorAll("input")].some((i) => keyOf(i.value) === keyOf(value))) return;
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.innerHTML = `${escHtml(label)}${extra || ""}<input type="hidden" name="${escHtml(field.dataset.name)}" value="${escHtml(value)}"><button type="button" aria-label="${remove}" title="${remove}">×</button>`;
      box.appendChild(chip);
    };
    const add = () => {
      const raw = input ? input.value.trim() : "";
      if (!raw) return;
      if (input.tagName === "SELECT") put({ value: raw, label: input.selectedOptions[0].dataset.label || input.selectedOptions[0].textContent });
      else (chipKinds[field.dataset.kind] || chipKinds.text)(raw, field).forEach(put);
      input.value = "";
    };
    field.addEventListener("click", (e) => {
      const rm = e.target.closest(".chip button"), preset = e.target.closest("[data-chip-preset]");
      if (rm) { rm.parentElement.remove(); input?.focus(); }
      else if (preset) JSON.parse(preset.dataset.chipPreset).forEach((d) => put({ value: d, label: d }));
      else if (e.target.closest("[data-chip-add]")) { add(); input?.focus(); }
    });
    if (input && input.tagName === "INPUT") input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
    /* Choix fait mais « Ajouter » oublié : la valeur part quand même avec le formulaire. */
    field.closest("form")?.addEventListener("submit", add);
  }

  /* --- Image absente : l'initiale prend sa place --------------------------- */
  function useInitial(img) {
    const ph = document.createElement("span");
    ph.className = `ph ${img.className}`.trim();
    ph.setAttribute("aria-hidden", "true");
    ph.textContent = img.dataset.initial;
    img.replaceWith(ph);
  }
  document.addEventListener("error", (e) => {
    if (e.target instanceof HTMLImageElement && e.target.dataset.initial) useInitial(e.target);
  }, true);
  document.querySelectorAll("img[data-initial]").forEach((img) => {
    if (img.complete && !img.naturalWidth && img.currentSrc) useInitial(img);
  });

  /* --- Recherche rapide (Ctrl+K / Cmd+K / bouton) ---------------------------- */
  const searchDlg = document.getElementById("discordiabot-search");
  if (searchDlg) {
    const inp = document.getElementById("discordiabot-search-input");
    const list = document.getElementById("discordiabot-search-list");
    const empty = document.getElementById("discordiabot-search-empty");
    const kbd = document.querySelector(".nav-search kbd");
    if (kbd && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) kbd.textContent = "⌘K";
    const norm = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    let index = null, loading = null, active = 0;

    const loadIndex = () => {
      if (index) return Promise.resolve(index);
      if (!loading) {
        loading = fetch("/search.json", { credentials: "same-origin" })
          .then((r) => (r.ok ? r.json() : []))
          .then((data) => { index = Array.isArray(data) ? data : []; return index; })
          .catch(() => []);
      }
      return loading;
    };

    const makeIcon = (item) => {
      const span = document.createElement("span");
      span.className = "ico";
      span.setAttribute("aria-hidden", "true");
      if (item.path) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("class", "i");
        svg.setAttribute("viewBox", "0 0 24 24");
        const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
        p.setAttribute("d", item.path);
        svg.appendChild(p);
        span.appendChild(svg);
      } else {
        span.textContent = item.emoji || "•";
      }
      return span;
    };

    const setActive = (idx) => {
      const links = [...list.querySelectorAll("a")];
      if (!links.length) { active = 0; return; }
      active = (idx + links.length) % links.length;
      links.forEach((a, i) => a.setAttribute("aria-selected", i === active ? "true" : "false"));
      links[active].scrollIntoView({ block: "nearest" });
    };

    const renderResults = (query) => {
      if (!index) return;
      const terms = norm(query).trim().split(/\s+/).filter(Boolean);
      let hits;
      if (!terms.length) {
        hits = index.slice(0, 14);
      } else {
        const scored = [];
        for (const it of index) {
          const titleN = norm(it.title);
          const hay = titleN + " " + norm(it.hint) + " " + norm(it.keywords);
          if (!terms.every((t) => hay.includes(t))) continue;
          const score = terms.every((t) => titleN.includes(t)) ? (titleN.startsWith(terms[0]) ? 0 : 1) : 2;
          scored.push([score, it]);
        }
        scored.sort((a, b) => a[0] - b[0]);
        hits = scored.slice(0, 16).map((s) => s[1]);
      }
      list.textContent = "";
      empty.hidden = hits.length > 0;
      hits.forEach((it, i) => {
        const li = document.createElement("li");
        const a = document.createElement("a");
        a.href = it.url;
        a.setAttribute("role", "option");
        a.setAttribute("aria-selected", i === 0 ? "true" : "false");
        a.appendChild(makeIcon(it));
        const t = document.createElement("span");
        t.className = "sr-title";
        t.textContent = it.title;
        a.appendChild(t);
        if (it.hint) {
          const h = document.createElement("span");
          h.className = "sr-hint";
          h.textContent = it.hint;
          a.appendChild(h);
        }
        a.addEventListener("click", () => searchDlg.close());
        li.appendChild(a);
        list.appendChild(li);
      });
      active = 0;
    };

    const openSearch = async () => {
      if (searchDlg.open) return;
      searchDlg.showModal();
      inp.value = "";
      await loadIndex();
      renderResults("");
      inp.focus();
    };

    document.addEventListener("click", (e) => {
      if (e.target.closest("[data-search-open]")) openSearch();
      else if (e.target.closest("[data-search-close]")) searchDlg.close();
    });
    searchDlg.addEventListener("click", (e) => { if (e.target === searchDlg) searchDlg.close(); });
    inp.addEventListener("input", () => renderResults(inp.value));
    inp.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); setActive(active + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setActive(active - 1); }
      else if (e.key === "Enter") {
        const cur = list.querySelectorAll("a")[active];
        if (cur) { e.preventDefault(); searchDlg.close(); location.href = cur.getAttribute("href"); }
      }
    });
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (searchDlg.open) searchDlg.close(); else openSearch();
      } else if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const el = document.activeElement;
        if (el && (el.matches("input, textarea, select") || el.isContentEditable)) return;
        e.preventDefault();
        openSearch();
      }
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => init());
  else init();
  window.discordiabotFluidInit = init;
})();
