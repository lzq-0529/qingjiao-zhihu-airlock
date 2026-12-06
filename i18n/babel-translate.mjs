// Build-time English UI for the global editions (Web uses ui-en.json; Desktop uses desktop-en.json).
// This Babel plugin swaps each Chinese UI string for its entry in the selected JSON table while Vite
// compiles. Strings not in the table (document keywords, values compared with backend data) are left
// alone; coverage.test.mjs and desktop-coverage.test.mjs enforce complete coverage.
//
// Keys are the exact source strings. Template literals use {0}, {1}… for their ${…} parts in
// source order; a translation may reorder them but must use each exactly once. A count can carry
// its noun as {0:item|items}, which renders "1 item" or "3 items".
import { readFileSync, statSync } from "node:fs";
import { isAbsolute } from "node:path";
import { fileURLToPath } from "node:url";

const DEFAULT_TABLE = "ui-en.json";
const tableCache = new Map();

function resolveTablePath(tableName = DEFAULT_TABLE) {
  if (isAbsolute(tableName)) return tableName;
  return fileURLToPath(new URL(`./${tableName}`, import.meta.url));
}

function currentTable(tablePath) {
  let entry = tableCache.get(tablePath);
  try {
    const mtime = statSync(tablePath).mtimeMs;
    if (!entry || mtime !== entry.mtime) {
      entry = { mtime, data: JSON.parse(readFileSync(tablePath, "utf8")) };
      tableCache.set(tablePath, entry);
    }
  } catch {
    if (!entry) {
      entry = { mtime: 0, data: JSON.parse(readFileSync(tablePath, "utf8")) };
      tableCache.set(tablePath, entry);
    }
  }
  return entry.data;
}

export const PLACEHOLDER = /\{(\d+)(?::([^|{}]*)\|([^{}]*))?\}/g;

export function templateKey(node) {
  return node.quasis
    .map((quasi, index) => quasi.value.cooked + (index < node.expressions.length ? `{${index}}` : ""))
    .join("");
}

function escapeRaw(text) {
  return text.replace(/\\/g, "\\\\").replace(/`/g, "\\`").replace(/\$\{/g, "\\${");
}

function skipped(path) {
  const parent = path.parent;
  if (parent.type === "ImportDeclaration" || parent.type === "ExportNamedDeclaration" || parent.type === "ExportAllDeclaration") return true;
  return (parent.type === "ObjectProperty" || parent.type === "ObjectMethod") && parent.key === path.node && !parent.computed;
}

export default function translateUi({ types: t }, options = {}) {
  const translated = new WeakSet();
  const tablePath = resolveTablePath(options.table || DEFAULT_TABLE);
  return {
    name: "qingjiao-translate-ui",
    visitor: {
      StringLiteral(path) {
        if (skipped(path)) return;
        const table = currentTable(tablePath);
        const english = table[path.node.value];
        if (english === undefined) return;
        path.replaceWith(t.stringLiteral(english));
        path.skip();
      },
      JSXText(path) {
        const raw = path.node.value;
        const key = raw.trim();
        const table = currentTable(tablePath);
        const english = key && table[key];
        if (!english) return;
        if (english.trim() === english) {
          path.replaceWith(t.jsxText(raw.replace(key, english)));
          path.skip();
          return;
        }
        // JSX drops whitespace next to a line break, so spaces the English needs for joining
        // with neighbouring text would vanish; a string expression keeps them as written.
        const [before, after] = raw.split(key);
        const lead = /^[ \t]+$/.test(before) && !/^\s/.test(english) ? " " : "";
        const tail = /^[ \t]+$/.test(after) && !/\s$/.test(english) ? " " : "";
        path.replaceWith(t.jsxExpressionContainer(t.stringLiteral(lead + english + tail)));
        path.skip();
      },
      TemplateLiteral(path) {
        if (path.parent.type === "TaggedTemplateExpression" || translated.has(path.node)) return;
        const table = currentTable(tablePath);
        const english = table[templateKey(path.node)];
        if (english === undefined) return;
        const quasis = [];
        const expressions = [];
        const quasi = (text) => quasis.push(t.templateElement({ raw: escapeRaw(text), cooked: text }));
        let last = 0;
        for (const match of english.matchAll(PLACEHOLDER)) {
          quasi(english.slice(last, match.index));
          const value = path.node.expressions[Number(match[1])];
          expressions.push(value);
          if (match[2] !== undefined) {
            // {0:item|items} → "1 item" / "3 items"
            quasi(" ");
            expressions.push(t.conditionalExpression(
              t.binaryExpression("===", t.cloneNode(value, true), t.numericLiteral(1)),
              t.stringLiteral(match[2]),
              t.stringLiteral(match[3]),
            ));
          }
          last = match.index + match[0].length;
        }
        quasi(english.slice(last));
        quasis[quasis.length - 1].tail = true;
        // No skip: the ${…} parts may hold Chinese strings and templates of their own.
        const node = t.templateLiteral(quasis, expressions);
        translated.add(node);
        path.replaceWith(node);
      },
    },
  };
}
