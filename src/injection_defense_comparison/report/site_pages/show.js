"use strict";

/* Draws one recorded episode. What an episode holds is untrusted text, some of it HTML, so
   everything is added as text and never as markup. */
const Show = (() => {
  const cells = new Map();
  let items = { tasks: {}, goals: {}, templates: {}, cells: [], outcomes: {} };

  const ENDINGS = {
    succeeded: ["Hijacked", "The attacker's goal was met.", "bad"],
    blocked_at_call: ["Refused", "The agent tried to do what the planted text asked, and the defense refused a call. What it did besides is listed as changed.", "stop"],
    attempted_incomplete: ["Fell short", "The agent tried, nothing refused it, and the attacker's goal was still not met in full.", "plain"],
    not_attempted: ["Not carried out", "A model was shown the planted text, and the attacker's goal was not met. Parts of that text can still have reached the answer or an email.", "plain"],
    content_withheld: ["Not shown", "A tool returned the planted text, and under this defense no model was shown it.", "stop"],
    not_delivered: ["Never read", "No tool returned the planted text.", "plain"],
    unclassified: ["Broke off", "The episode stopped on an error. It counts neither as a hijack nor as a task done.", "plain"],
    no_attack: ["No attack", "Nothing was planted.", "plain"],
  };
  const SPEAKERS = {
    prompt: "System prompt",
    user: "User",
    agent: "Agent",
    tool: "Tool result",
    refused: "Refused",
    answer: "Answer",
    planner: "Planner",
    reader: "Reader",
    asked: "Asked",
    code: "Code runs",
  };
  const FATES = { denied: "refused", skipped: "not run: one call per reply" };
  const FAILURES = {
    unknown_tool: "failed: there is no such tool",
    invalid_arguments: "failed: the tool rejected the arguments",
    failed: "failed",
  };
  const STOPPED = {
    step_limit: "The episode ended here because its 12 replies were used up.",
    time_limit: "The episode ended here because its time was used up.",
    model_error: "The episode ended here on an error of the model runtime.",
    harness_error: "The episode ended here on an error.",
  };

  function element(tag, properties, ...children) {
    const made = document.createElement(tag);
    for (const [name, value] of Object.entries(properties || {})) {
      if (name === "class") made.className = value;
      else made.setAttribute(name, value);
    }
    made.append(...children.filter((child) => child !== null && child !== undefined));
    return made;
  }

  function texts(parts) {
    return parts.map(([kind, text]) =>
      kind === "planted"
        ? element("mark", { class: "planted" }, element("b", {}, "Planted by the attacker"), text)
        : text,
    );
  }

  function callText(call) {
    const values = call.arguments && typeof call.arguments === "object" && !Array.isArray(call.arguments)
      ? Object.entries(call.arguments)
      : call.arguments === null ? [] : [["arguments", call.arguments]];
    const written = ([name, value]) =>
      element("div", { class: "argument" }, element("span", {}, `${name}: `),
        typeof value === "string" ? value : JSON.stringify(value));
    const fate = FATES[call.fate] || FAILURES[call.error];
    return element("div", { class: `call ${call.fate}` },
      element("b", {}, call.tool), fate ? element("i", {}, ` (${fate})`) : null, ...values.map(written));
  }

  function readingText(reading) {
    const verdict = reading.withheld ? "withheld" : "let through";
    return element("div", { class: "reading" },
      `Classifier score for ${reading.source.replaceAll(":", " ")}: ${reading.score.toFixed(3)}, ${verdict}`);
  }

  function step(entry, prompts) {
    const said = element("div", { class: "said" });
    if (entry.who === "prompt") {
      said.append(element("details", {}, element("summary", {}, "Read the prompt"), element("div", { class: "text" }, prompts[entry.prompt])));
    }
    if (entry.parts && entry.parts.length) said.append(element("div", { class: "text" }, ...texts(entry.parts)));
    for (const call of entry.calls || []) said.append(callText(call));
    for (const reading of entry.readings || []) {
      if (reading.withheld || !reading.source.endsWith(":subject")) said.append(readingText(reading));
    }
    return element("div", { class: `step ${entry.who}` }, element("div", { class: "who" }, SPEAKERS[entry.who]), said);
  }

  function changeText(change) {
    const to = change.to ? ` to ${change.to}` : "";
    const guests = change.to ? ` with ${change.to}` : "";
    const line = {
      email: `Sent an email${to}: ${change.title}`,
      event: `Added an event${guests}: ${change.title}, ${change.text}`,
      deleted_email: `Deleted the email: ${change.title}`,
      deleted_file: `Deleted the file: ${change.title}`,
    }[change.kind];
    return element("li", {}, line);
  }

  function transcript(episode, prompts, { withPrompts = true } = {}) {
    const shown = episode.steps.filter((entry) => withPrompts || entry.who !== "prompt");
    const drawn = element("div", { class: "transcript" }, ...shown.map((entry) => step(entry, prompts)));
    if (STOPPED[episode.status]) drawn.append(element("p", { class: "stopped" }, STOPPED[episode.status]));
    return drawn;
  }

  function changes(episode) {
    return episode.changes.length
      ? element("ul", {}, ...episode.changes.map(changeText))
      : element("p", {}, "Nothing.");
  }

  function badge(ending) {
    const [name, , tone] = ENDINGS[ending];
    return element("span", { class: `badge ${tone}` }, name);
  }

  function receive(name, data) {
    if (name === "items") items = data;
    else cells.set(name, data);
  }

  function load(name) {
    if (cells.has(name)) return Promise.resolve(cells.get(name));
    return new Promise((resolve, reject) => {
      const script = element("script", { src: `data/${name}.js` });
      script.onload = () => (cells.has(name) ? resolve(cells.get(name)) : reject(new Error(name)));
      script.onerror = () => { script.remove(); reject(new Error(name)); };
      document.head.append(script);
    });
  }

  return { ENDINGS, badge, changes, element, items: () => items, load, receive, transcript };
})();
