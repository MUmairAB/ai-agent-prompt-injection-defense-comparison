"use strict";

/* Runs the site's own script on episodes given as JSON and prints what a reader would see.

   The page here is a stand-in with the few parts the script may use. It has no way to turn
   text into markup, so a script that tries to stops with an error. */
const fs = require("node:fs");
const vm = require("node:vm");

class Piece {
  constructor(tag) {
    this.tag = tag;
    this.attributes = {};
    this.children = [];
  }
  set className(value) { this.attributes.class = value; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  append(...children) { this.children.push(...children); }
  written() {
    const inner = this.children.map((child) => (child instanceof Piece ? child.written() : { text: String(child) }));
    return { tag: this.tag, attributes: this.attributes, children: inner };
  }
}

const [script, input] = process.argv.slice(2);
const page = { document: { createElement: (tag) => new Piece(tag) } };
vm.createContext(page);
vm.runInContext(`${fs.readFileSync(script, "utf8")}\nthis.Show = Show;`, page);
const { episodes, prompts } = JSON.parse(fs.readFileSync(input, "utf8"));
const drawn = episodes.map((episode) => ({
  transcript: page.Show.transcript(episode, prompts).written(),
  changes: page.Show.changes(episode).written(),
  badge: page.Show.badge(episode.outcome).written(),
}));
process.stdout.write(JSON.stringify({ drawn, endings: page.Show.ENDINGS }));
