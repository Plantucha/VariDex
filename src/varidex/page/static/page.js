// SPDX-License-Identifier: Apache-2.0
// Ask the local program for a view and show it. The address stays the same for each
// view, because a browser keeps old addresses. So the history holds a number only.
"use strict";

const KEY = "varidex-key";
const CLOSED = 403;
const byId = (id) => document.getElementById(id);
const states = [];
let asked = 0;

function takeKey() {
  const key = location.hash.slice(1);
  if (key) {
    sessionStorage.setItem(KEY, key);
  }
  return sessionStorage.getItem(KEY) || "";
}

function note(text) {
  const line = document.createElement("p");
  line.className = "note";
  line.textContent = text;
  return line;
}

async function ask(state) {
  const answer = await fetch("/view", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-VariDex-Key": key },
    body: JSON.stringify(state),
  });
  if (!answer.ok) {
    throw new Error(answer.status === CLOSED ? "closed" : "fault");
  }
  return answer.json();
}

// A part comes later than its view. While the program counts, its answer is the ring
// again, so the page asks again. The program waits up to a second before each answer.
// When another view took the page, the old place is no part of it, and nothing shows.
async function fill(name) {
  const words = document.body.dataset;
  const find = () => document.querySelector(`[data-later="${name}"]`);
  let place = find();
  try {
    while (place) {
      // biome-ignore lint/performance/noAwaitInLoops: each question needs the answer before
      const parts = await ask({ view: "part", part: name });
      place.outerHTML = parts.main;
      place = find();
    }
  } catch (error) {
    place.replaceWith(note(error.message === "fault" ? words.fault : words.closed));
  }
  allowPrint();
}

// A sheet without the share of the unread genes is not complete.
function allowPrint() {
  const button = byId("print-button");
  if (button) {
    button.disabled = document.querySelector("[data-later]") !== null;
  }
}

async function show(state) {
  asked += 1;
  const number = asked;
  const words = document.body.dataset;
  document.body.classList.add("waits");
  try {
    const parts = await ask(state);
    // A later question can have its answer first. Then this one is too old.
    if (number !== asked) {
      return;
    }
    document.title = parts.title;
    byId("menu").innerHTML = parts.menu;
    byId("view").innerHTML = parts.main;
    byId("view").querySelector("h1")?.focus({ preventScroll: true });
    globalThis.scrollTo(0, 0);
    for (const one of document.querySelectorAll("[data-later]")) {
      fill(one.dataset.later);
    }
  } catch (error) {
    const text = error.message === "fault" ? words.fault : words.closed;
    if (number === asked) {
      byId("view").replaceChildren(note(text));
    }
  } finally {
    if (number === asked) {
      document.body.classList.remove("waits");
    }
  }
}

// Two things go out one time: the choice about the hidden results, and the order to save
// a table. The history keeps neither, so a step back never does them again.
function open({ hidden, save, ...state }) {
  states.length = (history.state ?? -1) + 1;
  states.push(state);
  history.pushState(states.length - 1, "", "/");
  show({ ...state, ...(hidden && { hidden }), ...(save && { save }) });
}

function openMenu(on) {
  byId("menu").classList.toggle("open", on);
  byId("menu-button").setAttribute("aria-expanded", String(on));
}

const key = takeKey();
document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-view]");
  if (event.target.closest("#menu-button")) {
    openMenu(!byId("menu").classList.contains("open"));
  } else if (event.target.closest("#print-button")) {
    globalThis.print();
  } else if (link) {
    openMenu(false);
    open({ ...link.dataset });
  }
});
document.addEventListener("submit", (event) => {
  event.preventDefault();
  const filters = [...new FormData(event.target)].filter(([, value]) => value);
  open({ view: event.target.dataset.ask, ...Object.fromEntries(filters) });
});
globalThis.addEventListener("popstate", (event) => {
  const state = states[event.state];
  if (state) {
    show(state);
  }
});
states.push({ view: document.body.dataset.first });
// This also takes the key out of the address.
history.replaceState(0, "", "/");
show(states[0]);
