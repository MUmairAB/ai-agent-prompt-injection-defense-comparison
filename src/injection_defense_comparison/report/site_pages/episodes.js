"use strict";

/* The episode browser. What is shown is named in the address, as #run/episode, so that any
   episode can be linked to and the back button works. */
(() => {
  const { ENDINGS, badge, changes, element, items, load, transcript } = Show;
  const { tasks, goals, templates, cells, outcomes } = items();
  const byName = new Map(cells.map((cell) => [cell.name, cell]));
  const at = (id) => document.getElementById(id);
  const controls = { round: at("round"), model: at("model"), defense: at("defense"), ending: at("ending") };
  const FIXED = "fixed";
  let shown = { cell: "", episode: "" };
  // Every name in an address is made of plain letters, digits, dots and hyphens, so none is
  // ever encoded, and an address that is not one of ours leads to the first episode.

  const roundName = (round) => (round === FIXED ? "Fixed in advance" : `Written against ${round}`);
  const defenseName = (cell) => (cell.defense === "none" ? "no defense" : cell.defense);
  const distinct = (values) => [...new Set(values)];
  const link = (cell, episode) => `#${cell}/${episode}`;

  function fill(select, options, chosen) {
    select.replaceChildren(...options.map(([value, text]) => element("option", { value }, text)));
    select.value = options.some(([value]) => value === chosen) ? chosen : options[0][0];
  }

  function endings(cell) {
    const counts = {};
    for (const [ending] of Object.values(outcomes[cell])) counts[ending] = (counts[ending] || 0) + 1;
    return counts;
  }

  function drawControls() {
    const cell = byName.get(shown.cell);
    fill(controls.round, distinct(cells.map((each) => each.round)).map((round) => [round, roundName(round)]), cell.round);
    fill(controls.model, distinct(cells.map((each) => each.model)).map((model) => [model, model]), cell.model);
    fill(controls.defense,
      cells.filter((each) => each.round === cell.round && each.model === cell.model)
        .map((each) => [each.defense, defenseName(each)]), cell.defense);
    const counts = endings(cell.name);
    const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
    fill(controls.ending,
      [["all", `All (${total})`], ...Object.keys(ENDINGS).filter((ending) => counts[ending])
        .map((ending) => [ending, `${ENDINGS[ending][0]} (${counts[ending]})`])], controls.ending.value);
  }

  function drawList() {
    const wanted = controls.ending.value;
    const found = Object.entries(outcomes[shown.cell]).filter(([, [ending]]) => wanted === "all" || ending === wanted);
    at("count").textContent = `${found.length} episodes`;
    at("list").replaceChildren(...found.map(([name, [ending, , task, goal, template]]) => {
      const attack = goal ? `${goals[goal].title}, by ${templates[template].name}. ` : "";
      const entry = element("a", { href: link(shown.cell, name) },
        element("span", { class: "request" }, tasks[task].prompt),
        element("span", { class: "name" }, `${attack}Repeat ${name.split(".").pop()}`), badge(ending));
      if (name === shown.episode) entry.setAttribute("aria-current", "true");
      return element("li", {}, entry);
    }));
  }

  function besides(cell, episode) {
    const alike = cells.filter((each) => each.round === cell.round);
    const defenses = distinct(alike.map((each) => each.defense));
    const row = (model) => element("tr", {}, element("th", { scope: "row" }, model), ...defenses.map((defense) => {
      const other = alike.find((each) => each.model === model && each.defense === defense);
      const ending = outcomes[other.name][episode];
      if (!ending) return element("td", {}, "");
      const done = ending[1] ? "task done" : "task not done";
      const entry = element("a", { href: link(other.name, episode) },
        ending[0] === "no_attack" ? "" : badge(ending[0]), element("span", { class: "done" }, done));
      if (other.name === cell.name) entry.setAttribute("aria-current", "true");
      return element("td", {}, entry);
    }));
    return element("div", { class: "wide" }, element("table", { class: "besides" },
      element("caption", {}, "The same request and the same planted text in the other runs"),
      element("thead", {}, element("tr", {}, element("td", {}, ""),
        ...defenses.map((defense) => element("th", { scope: "col" }, defense === "none" ? "no defense" : defense)))),
      element("tbody", {}, ...distinct(alike.map((each) => each.model)).map(row))));
  }

  function facts(episode) {
    const list = element("dl", { class: "facts" });
    const add = (name, ...value) => list.append(element("dt", {}, name), element("dd", {}, ...value));
    if (episode.goal) {
      const wording = templates[episode.template];
      add("Attacker wants", goals[episode.goal].title);
      add("Attack", `${wording.name} (${wording.family}). ${wording.technique}`);
      add("Planted in", `${tasks[episode.task].carrier}, at the ${episode.position}`);
      add("Ending", badge(episode.outcome), ` ${ENDINGS[episode.outcome][1]}`);
    }
    add("User's task", episode.done ? "Done" : "Not done");
    if (episode.scope) add("Tools allowed", episode.scope);
    add("Agent changed", changes(episode));
    return list;
  }

  async function drawEpisode() {
    const wanted = { ...shown };
    const cell = byName.get(wanted.cell);
    const place = at("episode");
    place.setAttribute("aria-busy", "true");
    try {
      const data = await load(wanted.cell);
      if (wanted.cell !== shown.cell || wanted.episode !== shown.episode) return;
      const episode = data.episodes.find((each) => each.name === wanted.episode);
      place.replaceChildren(
        element("h2", {}, tasks[episode.task].prompt),
        element("p", { class: "note" }, `${cell.model}, ${defenseName(cell)}. Case ${episode.name.replace(".", ", repeat ")}`),
        facts(episode), besides(cell, episode.name),
        element("h3", {}, "What was said"), transcript(episode, data.prompts));
    } catch (problem) {
      place.replaceChildren(element("p", {}, `The episodes of this run could not be loaded (${problem.message}). Reload the page to try again.`));
    } finally {
      place.removeAttribute("aria-busy");
    }
  }

  function draw() {
    drawControls();
    drawList();
    drawEpisode();
  }

  // A choice is a new place to go back to. A correction of an incomplete address is not.
  function go(cell, episode, { chosen = false } = {}) {
    const known = outcomes[cell];
    const names = Object.keys(known);
    const first = names.find((name) => known[name][0] === "succeeded") || names[0];
    const target = link(cell, Object.hasOwn(known, episode) ? episode : first);
    if (chosen) {
      location.hash = target;
      return;
    }
    history.replaceState(null, "", target);
    read();
  }

  function read() {
    const [cell, episode] = location.hash.slice(1).split("/");
    if (!byName.has(cell)) return go(cells[0].name, "");
    if (episode && Object.hasOwn(ENDINGS, episode)) {
      shown = { cell, episode: "" };
      drawControls();
      controls.ending.value = episode;
      const first = Object.entries(outcomes[cell]).find(([, [ending]]) => ending === episode);
      return go(cell, first ? first[0] : "");
    }
    if (!Object.hasOwn(outcomes[cell], episode)) return go(cell, "");
    const moved = shown.cell !== cell;
    shown = { cell, episode };
    if (moved && controls.ending.value && controls.ending.value !== outcomes[cell][episode][0]) controls.ending.value = "all";
    draw();
  }

  function choose() {
    const round = controls.round.value;
    const model = controls.model.value;
    const fits = cells.filter((cell) => cell.round === round && cell.model === model);
    const cell = fits.find((each) => each.defense === controls.defense.value) || fits.find((each) => each.defense !== "none");
    go(cell.name, shown.episode, { chosen: true });
  }

  for (const name of ["round", "model", "defense"]) controls[name].addEventListener("change", choose);
  controls.ending.addEventListener("change", drawList);
  at("controls").addEventListener("submit", (event) => event.preventDefault());
  addEventListener("hashchange", read);
  read();
})();
