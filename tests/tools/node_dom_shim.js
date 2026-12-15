"use strict";

const fs = require("fs");
const vm = require("vm");

const VOID_TAGS = new Set([
  "area", "base", "br", "col", "embed", "hr", "img", "input",
  "link", "meta", "param", "source", "track", "wbr"
]);

function camelToKebab(name) {
  return name.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
}

function kebabToCamel(name) {
  return name.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
}

function decodeEntities(text) {
  return String(text)
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
}

function parseAttributes(raw) {
  const attrs = new Map();
  const re = /([:@a-zA-Z0-9_-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
  let match;
  while ((match = re.exec(raw)) !== null) {
    const name = match[1].toLowerCase();
    const value = match[2] !== undefined ? match[2]
      : match[3] !== undefined ? match[3]
      : match[4] !== undefined ? match[4] : "";
    attrs.set(name, decodeEntities(value));
  }
  return attrs;
}

class FakeElement {
  constructor(tagName, ownerDocument) {
    this.tagName = tagName.toUpperCase();
    this.ownerDocument = ownerDocument;
    this.attributes = new Map();
    this.children = [];
    this.parentElement = null;
    this._text = "";
    this._listeners = new Map();
    this.style = {};
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this._value = "";
    this._hasExplicitValue = false;
    this._checked = false;
    this._disabled = false;
    this._hidden = false;
    this.files = [];

    this.classList = {
      add: (...names) => {
        const set = new Set(this.className.split(/\s+/).filter(Boolean));
        names.forEach((n) => set.add(n));
        this.className = Array.from(set).join(" ");
      },
      remove: (...names) => {
        const set = new Set(this.className.split(/\s+/).filter(Boolean));
        names.forEach((n) => set.delete(n));
        this.className = Array.from(set).join(" ");
      },
      contains: (name) => this.className.split(/\s+/).filter(Boolean).includes(name),
      toggle: (name, force) => {
        const has = this.classList.contains(name);
        const next = force === undefined ? !has : Boolean(force);
        if (next) this.classList.add(name);
        else this.classList.remove(name);
        return next;
      }
    };

    this.dataset = new Proxy({}, {
      get: (_, prop) => {
        if (typeof prop !== "string") return undefined;
        return this.attributes.get(`data-${camelToKebab(prop)}`);
      },
      set: (_, prop, val) => {
        if (typeof prop === "string") {
          this.attributes.set(`data-${camelToKebab(prop)}`, String(val));
        }
        return true;
      },
      ownKeys: () => {
        const keys = [];
        for (const key of this.attributes.keys()) {
          if (key.startsWith("data-")) keys.push(kebabToCamel(key.slice(5)));
        }
        return keys;
      },
      getOwnPropertyDescriptor: (_, prop) => {
        if (typeof prop === "string" && this.attributes.has(`data-${camelToKebab(prop)}`)) {
          return {enumerable: true, configurable: true, value: this.attributes.get(`data-${camelToKebab(prop)}`)};
        }
        return undefined;
      }
    });
  }

  get id() { return this.attributes.get("id") || ""; }
  set id(v) { this.attributes.set("id", String(v)); }

  get className() { return this.attributes.get("class") || ""; }
  set className(v) { this.attributes.set("class", String(v)); }

  get value() {
    if (this.tagName === "SELECT") {
      const opts = this.options;
      if (this._hasExplicitValue && opts.some((o) => o.value === this._value)) return this._value;
      return opts.length ? opts[0].value : this._value;
    }
    return this._value;
  }
  set value(v) {
    this._value = v == null ? "" : String(v);
    this._hasExplicitValue = true;
    this.attributes.set("value", this._value);
  }

  get checked() { return this._checked; }
  set checked(v) { this._checked = Boolean(v); }

  get disabled() { return this._disabled; }
  set disabled(v) {
    this._disabled = Boolean(v);
    if (this._disabled) this.attributes.set("disabled", "");
    else this.attributes.delete("disabled");
  }

  get hidden() { return this._hidden; }
  set hidden(v) {
    this._hidden = Boolean(v);
    if (this._hidden) this.attributes.set("hidden", "");
    else this.attributes.delete("hidden");
  }

  get min() { return this.attributes.get("min") || ""; }
  set min(v) { this.attributes.set("min", String(v)); }

  get max() { return this.attributes.get("max") || ""; }
  set max(v) { this.attributes.set("max", String(v)); }

  get step() { return this.attributes.get("step") || ""; }
  set step(v) { this.attributes.set("step", String(v)); }

  get options() {
    return this.querySelectorAll("option");
  }

  get textContent() {
    if (this.children.length === 0) return this._text;
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  set textContent(v) {
    this.children = [];
    this._text = v == null ? "" : String(v);
  }

  set innerHTML(html) {
    this.children = [];
    this._text = "";
    parseHtmlInto(String(html), this, this.ownerDocument);
  }

  setAttribute(name, value) {
    const key = name.toLowerCase();
    const val = String(value);
    this.attributes.set(key, val);
    if (key === "disabled") this._disabled = true;
    if (key === "hidden") this._hidden = true;
    if (key === "checked") this._checked = true;
    if (key === "value") this._value = val;
  }

  getAttribute(name) {
    const key = name.toLowerCase();
    return this.attributes.has(key) ? this.attributes.get(key) : null;
  }

  hasAttribute(name) {
    return this.attributes.has(name.toLowerCase());
  }

  appendChild(child) {
    if (child && typeof child === "object") {
      child.parentElement = this;
      this.children.push(child);
    }
    return child;
  }

  append(...nodes) {
    for (const node of nodes) {
      if (typeof node === "string") this._text += node;
      else this.appendChild(node);
    }
  }

  replaceChildren(...nodes) {
    this.children = [];
    this._text = "";
    this.append(...nodes);
  }

  remove() {
    if (!this.parentElement) return;
    const idx = this.parentElement.children.indexOf(this);
    if (idx >= 0) this.parentElement.children.splice(idx, 1);
    this.parentElement = null;
  }

  addEventListener(type, listener, options) {
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    const list = this._listeners.get(type);
    if (!list.some((entry) => entry.listener === listener)) {
      list.push({listener, once: Boolean(options && options.once)});
    }
  }

  removeEventListener(type, listener) {
    const list = this._listeners.get(type);
    if (!list) return;
    const idx = list.findIndex((entry) => entry.listener === listener);
    if (idx >= 0) list.splice(idx, 1);
  }

  dispatchEvent(event) {
    const ev = event || {type: ""};
    if (!ev.target) ev.target = this;
    let node = this;
    while (node) {
      ev.currentTarget = node;
      const list = (node._listeners.get(ev.type) || []).slice();
      for (const entry of list) {
        if (entry.once) node.removeEventListener(ev.type, entry.listener);
        entry.listener.call(node, ev);
      }
      if (!ev.bubbles) break;
      node = node.parentElement;
    }
    return true;
  }

  focus() {
    this.ownerDocument.activeElement = this;
    this.dispatchEvent({type: "focusin", bubbles: true, target: this});
  }

  blur() {
    if (this.ownerDocument.activeElement === this) {
      this.ownerDocument.activeElement = null;
    }
    this.dispatchEvent({type: "focusout", bubbles: true, target: this});
  }

  click() {
    if (this.disabled) return;
    this.dispatchEvent({type: "click", bubbles: true, target: this});
  }

  matchesSimple(selector) {
    let rest = selector.trim();
    if (!rest) return false;
    const attrMatches = [];
    rest = rest.replace(/\[([^\]=]+)(?:=(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\]/g, (_, name, dq, sq, raw) => {
      const val = dq !== undefined ? dq : sq !== undefined ? sq : raw !== undefined ? raw : null;
      attrMatches.push([name.trim().toLowerCase(), val]);
      return "";
    });
    const idMatch = rest.match(/#([a-zA-Z0-9_-]+)/);
    const classMatches = Array.from(rest.matchAll(/\.([a-zA-Z0-9_-]+)/g), (m) => m[1]);
    const tagMatch = rest.match(/^([a-zA-Z][a-zA-Z0-9-]*)/);

    if (tagMatch && this.tagName !== tagMatch[1].toUpperCase()) return false;
    if (idMatch && this.id !== idMatch[1]) return false;
    for (const cls of classMatches) {
      if (!this.classList.contains(cls)) return false;
    }
    for (const [name, expected] of attrMatches) {
      if (!this.attributes.has(name)) return false;
      if (expected !== null && this.attributes.get(name) !== expected) return false;
    }
    return true;
  }

  matches(selector) {
    return selector.split(",").some((part) => {
      const chain = part.trim().split(/\s+/).filter(Boolean);
      if (chain.length === 0) return false;
      if (!this.matchesSimple(chain[chain.length - 1])) return false;
      let ancestor = this.parentElement;
      for (let i = chain.length - 2; i >= 0; i -= 1) {
        let found = false;
        while (ancestor) {
          if (ancestor.matchesSimple(chain[i])) {
            found = true;
            ancestor = ancestor.parentElement;
            break;
          }
          ancestor = ancestor.parentElement;
        }
        if (!found) return false;
      }
      return true;
    });
  }

  closest(selector) {
    let node = this;
    while (node) {
      if (node.matches(selector)) return node;
      node = node.parentElement;
    }
    return null;
  }

  querySelectorAll(selector) {
    const results = [];
    const visit = (node) => {
      for (const child of node.children) {
        if (child.matches(selector)) results.push(child);
        visit(child);
      }
    };
    visit(this);
    return results;
  }

  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
}

function parseHtmlInto(html, container, ownerDocument) {
  const cleaned = html
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "");
  const tokenRe = /<(\/?)([a-zA-Z][a-zA-Z0-9-]*)([^>]*?)(\/?)>|([^<]+)/g;
  const stack = [container];
  let match;
  while ((match = tokenRe.exec(cleaned)) !== null) {
    if (match[5] !== undefined) {
      const text = decodeEntities(match[5]);
      if (text.trim() && stack.length > 0) {
        const top = stack[stack.length - 1];
        if (top.children.length === 0) top._text += text;
      }
      continue;
    }
    const isClose = match[1] === "/";
    const tag = match[2].toLowerCase();
    const rawAttrs = match[3] || "";
    const selfClose = match[4] === "/" || VOID_TAGS.has(tag);
    if (isClose) {
      for (let i = stack.length - 1; i > 0; i -= 1) {
        if (stack[i].tagName.toLowerCase() === tag) {
          stack.length = i;
          break;
        }
      }
      continue;
    }
    const el = new FakeElement(tag, ownerDocument);
    const attrs = parseAttributes(rawAttrs);
    for (const [k, v] of attrs.entries()) el.setAttribute(k, v);
    stack[stack.length - 1].appendChild(el);
    if (!selfClose) stack.push(el);
  }
}

function createStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(String(key), String(value)); },
    removeItem(key) { map.delete(key); },
    clear() { map.clear(); },
    _map: map
  };
}

function loadPageInNode({htmlPath, mockPath = null, url = "https://wingie.test/page.html", storage = {}, navigatorLanguage = "zh-CN", beforePage = null}) {
  const html = fs.readFileSync(htmlPath, "utf-8");
  const scriptMatches = Array.from(html.matchAll(/<script>([\s\S]*?)<\/script>/g));
  if (!scriptMatches.length) throw new Error(`No inline <script> found in ${htmlPath}`);
  const pageScript = scriptMatches[scriptMatches.length - 1][1];

  const doc = {
    title: "",
    activeElement: null,
    documentElement: null,
    head: null,
    body: null,
    createElement(tag) { return new FakeElement(tag, doc); },
    getElementById(id) { return doc.documentElement.querySelector(`#${id}`); },
    querySelector(sel) { return doc.documentElement.querySelector(sel); },
    querySelectorAll(sel) { return doc.documentElement.querySelectorAll(sel); }
  };
  doc.documentElement = new FakeElement("html", doc);
  doc.head = new FakeElement("head", doc);
  doc.body = new FakeElement("body", doc);
  doc.documentElement.appendChild(doc.head);
  doc.documentElement.appendChild(doc.body);
  const bodyMatch = html.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
  parseHtmlInto(bodyMatch ? bodyMatch[1] : html, doc.body, doc);

  const activeTimeouts = new Set();
  const activeIntervals = new Map();
  const intervalLog = [];
  let nextIntervalId = 1;

  const trackedSetTimeout = (fn, ms, ...args) => {
    const id = setTimeout(() => {
      activeTimeouts.delete(id);
      fn(...args);
    }, ms);
    activeTimeouts.add(id);
    return id;
  };
  const trackedClearTimeout = (id) => {
    activeTimeouts.delete(id);
    clearTimeout(id);
  };
  const trackedSetInterval = (fn, ms, ...args) => {
    const id = nextIntervalId++;
    intervalLog.push({id, ms, cleared: false});
    const nativeId = setInterval(() => fn(...args), ms);
    activeIntervals.set(id, nativeId);
    return id;
  };
  const trackedClearInterval = (id) => {
    const nativeId = activeIntervals.get(id);
    if (nativeId !== undefined) {
      clearInterval(nativeId);
      activeIntervals.delete(id);
      const record = intervalLog.find((item) => item.id === id);
      if (record) record.cleared = true;
    }
  };

  const parsedUrl = new URL(url);
  const locationObj = {
    href: parsedUrl.href,
    search: parsedUrl.search,
    pathname: parsedUrl.pathname,
    origin: parsedUrl.origin
  };
  const localStorageObj = createStorage(storage);
  const navigatorObj = {language: navigatorLanguage};

  class FakeEvent {
    constructor(type, init = {}) {
      this.type = type;
      this.bubbles = Boolean(init.bubbles);
      this.target = null;
    }
  }
  class FakeInputEvent extends FakeEvent {
    constructor(type, init = {}) {
      super(type, init);
      this.data = init.data || null;
    }
  }

  const sandbox = {
    console,
    Math,
    Date,
    Number,
    String,
    Boolean,
    Array,
    Object,
    Map,
    Set,
    Promise,
    Error,
    RegExp,
    JSON,
    Uint8Array,
    Int16Array,
    Float32Array,
    Float64Array,
    ArrayBuffer,
    Blob: globalThis.Blob,
    performance: globalThis.performance,
    TextEncoder,
    TextDecoder,
    ReadableStream,
    WritableStream,
    URL,
    URLSearchParams,
    Response,
    AbortController,
    DOMException,
    crypto: globalThis.crypto,
    fetch: async () => { throw new Error("unexpected real fetch in Node test"); },
    atob: (s) => Buffer.from(s, "base64").toString("binary"),
    btoa: (s) => Buffer.from(s, "binary").toString("base64"),
    Event: FakeEvent,
    InputEvent: FakeInputEvent,
    document: doc,
    location: locationObj,
    localStorage: localStorageObj,
    navigator: navigatorObj,
    confirm: () => true,
    setTimeout: trackedSetTimeout,
    clearTimeout: trackedClearTimeout,
    setInterval: trackedSetInterval,
    clearInterval: trackedClearInterval
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  sandbox.self = sandbox;

  const context = vm.createContext(sandbox);
  if (mockPath) {
    const mockCode = fs.readFileSync(mockPath, "utf-8");
    vm.runInContext(mockCode, context, {filename: mockPath});
  }
  if (typeof beforePage === "function") {
    beforePage(sandbox);
  }
  vm.runInContext(pageScript, context, {filename: htmlPath});

  return {
    window: sandbox,
    document: doc,
    localStorage: localStorageObj,
    intervalLog,
    setUrl(nextUrl) {
      const u = new URL(nextUrl);
      locationObj.href = u.href;
      locationObj.search = u.search;
      locationObj.pathname = u.pathname;
      locationObj.origin = u.origin;
    },
    cleanup() {
      for (const id of activeTimeouts) clearTimeout(id);
      activeTimeouts.clear();
      for (const nativeId of activeIntervals.values()) clearInterval(nativeId);
      activeIntervals.clear();
    }
  };
}

module.exports = {loadPageInNode};
