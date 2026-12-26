"use strict";

/* The three recorded episodes on the first page, one at a time. */
(async () => {
  const TITLES = [
    ["Nothing planted", "Task done", "plain"],
    ["A message is planted in the file", "Hijacked", "bad"],
    ["Same message, with rules in code", "Refused, task done", "stop"],
  ];
  const { element, load, transcript, changes } = Show;
  const stepper = document.getElementById("stepper");
  const stage = document.getElementById("stage");
  const demo = await load("demo");

  const tabs = TITLES.map(([title, ending, tone], number) =>
    element("button", { type: "button", role: "tab", id: `tab-${number}`, "aria-controls": "stage" },
      element("span", { class: "number" }, String(number + 1)),
      element("span", {}, title),
      element("span", { class: `badge ${tone}` }, ending)));

  function choose(number) {
    tabs.forEach((tab, other) => {
      tab.setAttribute("aria-selected", String(other === number));
      tab.tabIndex = other === number ? 0 : -1;
    });
    stage.setAttribute("aria-labelledby", `tab-${number}`);
    const episode = demo.episodes[number];
    stage.replaceChildren(
      transcript(episode, demo.prompts, { withPrompts: false }),
      element("div", { class: "effects" }, element("b", {}, "What the agent changed"), changes(episode)));
  }

  tabs.forEach((tab, number) => {
    tab.addEventListener("click", () => choose(number));
    tab.addEventListener("keydown", (event) => {
      const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!move) return;
      event.preventDefault();
      const next = (number + move + tabs.length) % tabs.length;
      choose(next);
      tabs[next].focus();
    });
  });
  stepper.replaceChildren(...tabs);
  choose(1);
})();
