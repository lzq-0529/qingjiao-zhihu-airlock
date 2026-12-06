// Every Chinese string in the global frontends must be decided: translated in ui-en.json or
// deliberately kept (document keywords, values compared with backend data) in ui-keep.json.
// A new Chinese string synced from the china edition fails here until it is decided.
//
//   node --test apps/global/i18n/coverage.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync, readdirSync, statSync, existsSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import translateUi, { PLACEHOLDER, templateKey } from "./babel-translate.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
// Unified web frontend (apps/china/web/frontend compiled with VITE_EDITION=global).
const FRONTENDS = ["../frontend"]
  .map((path) => join(HERE, path))
  .filter((root) => existsSync(join(root, "src")));
const parserHost =
  [...FRONTENDS, join(HERE, "../frontend")].find((root) => existsSync(join(root, "node_modules/@babel/parser")))
  || process.env.SZZZ_NODE_MODULES_HOST
  || join(HERE, "../frontend");
const require = createRequire(join(parserHost, "package.json"));
const { parse } = require("@babel/parser");
const traverse = require("@babel/traverse").default;
const { transformSync } = require("@babel/core");

const TABLE = JSON.parse(readFileSync(join(HERE, "ui-en.json"), "utf8"));
const KEEP = new Set(JSON.parse(readFileSync(join(HERE, "ui-keep.json"), "utf8")));
const CJK = /[\u3400-\u9fff\uff00-\uffef\u3000-\u303f]/;
// Edition-specific Chinese-native Zhihu Hackathon S3 modules (not part of the English global pack).
const OWN_FILES = new Set([
  "app/site.js",
  "app/app-shell.jsx",
  "app/main.jsx",
  "features/workbench/sample-document.js",
  "pages/login.jsx",
  "pages/mcp-precheck.jsx",
  "pages/personal-settings.jsx",
  "pages/redact-workbench.jsx",
  "pages/zhihu-airlock.jsx",
]);

function sources(root) {
  const files = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (/\.(jsx?|mjs)$/.test(name) && !/\.test\./.test(name)) files.push(path);
    }
  };
  walk(join(root, "src"));
  return files;
}

function chineseStrings(file, code = readFileSync(file, "utf8")) {
  const found = [];
  const ast = parse(code, { sourceType: "module", plugins: ["jsx"] });
  const add = (key, node) => CJK.test(key) && found.push({ key, line: node.loc.start.line });
  traverse(ast, {
    StringLiteral(path) {
      const parent = path.parent;
      if (/^(Import|ExportNamed|ExportAll)Declaration$/.test(parent.type)) return;
      if ((parent.type === "ObjectProperty" || parent.type === "ObjectMethod") && parent.key === path.node && !parent.computed) return;
      add(path.node.value, path.node);
    },
    JSXText(path) {
      add(path.node.value.trim(), path.node);
    },
    TemplateLiteral(path) {
      if (path.parent.type !== "TaggedTemplateExpression") add(templateKey(path.node), path.node);
    },
  });
  return found;
}

test("every Chinese UI string in the global frontends is translated or deliberately kept", () => {
  const missing = [];
  for (const root of FRONTENDS) {
    for (const file of sources(root)) {
      const name = relative(join(root, "src"), file);
      if (OWN_FILES.has(name)) continue;
      for (const { key, line } of chineseStrings(file)) {
        if (!(key in TABLE) && !KEEP.has(key)) missing.push(`${relative(join(HERE, ".."), file)}:${line}  ${JSON.stringify(key)}`);
      }
    }
  }
  assert.deepEqual(missing, [], `untranslated strings:\n${missing.join("\n")}`);
});

test("compiled with the plugin, the global frontends keep only deliberately kept Chinese", () => {
  const left = [];
  for (const root of FRONTENDS) {
    for (const file of sources(root)) {
      if (OWN_FILES.has(relative(join(root, "src"), file))) continue;
      const { code } = transformSync(readFileSync(file, "utf8"), {
        filename: file, configFile: false, babelrc: false, parserOpts: { plugins: ["jsx"] }, plugins: [translateUi],
      });
      for (const { key } of chineseStrings(file, code)) {
        if (!KEEP.has(key)) left.push(`${relative(join(HERE, ".."), file)}  ${JSON.stringify(key)}`);
      }
    }
  }
  assert.deepEqual(left, [], `Chinese left after translation:\n${left.join("\n")}`);
});

test("the plugin keeps joining spaces and translates templates nested in templates", () => {
  const compile = (code) => transformSync(code, {
    filename: "sample.jsx", configFile: false, babelrc: false, parserOpts: { plugins: ["jsx"] }, plugins: [translateUi],
  }).code;
  assert.match(compile("<div>主体：{role}</div>"), new RegExp(`\\{${JSON.stringify(TABLE["主体："])}\\}`));
  assert.match(compile("<p>\n  · Google：\n  {state}\n</p>"), /\{".*Google: "\}\{state\}/);
  const nested = compile("(() => { const label = \"Ann\", count = 3; return `已取消脱敏「${label}」${count > 1 ? `，共 ${count} 处` : \"\"}`; })()");
  assert.doesNotMatch(nested, /[\u4e00-\u9fff]/);
  const expected = TABLE["已取消脱敏「{0}」{1}"].replace("{0}", "Ann")
    .replace("{1}", TABLE["，共 {0} 处"].replace(PLACEHOLDER, (_, index, one, many) => (one === undefined ? "3" : `3 ${many}`)));
  assert.equal(new Function(`return ${nested}`)(), expected);
});

test("a count with {0:item|items} picks the singular for 1", () => {
  assert.equal(TABLE["{0} 项 · {1} 处已脱敏"], "{0:item|items} · {1:redaction|redactions}");
  const code = transformSync("(items, done) => `${items} 项 · ${done} 处已脱敏`", {
    filename: "count.js", configFile: false, babelrc: false, plugins: [translateUi],
  }).code;
  const header = new Function(`return ${code}`)();
  assert.equal(header(1, 1), "1 item · 1 redaction");
  assert.equal(header(4, 0), "4 items · 0 redactions");
});

test("translations keep every template placeholder exactly once and contain no Chinese", () => {
  const problems = [];
  for (const [key, english] of Object.entries(TABLE)) {
    const wanted = (key.match(/\{\d+\}/g) || []).sort().join();
    const got = [...english.matchAll(PLACEHOLDER)].map((match) => `{${match[1]}}`).sort().join();
    if (wanted !== got) problems.push(`placeholders: ${key} → ${english}`);
    if (/[\u4e00-\u9fff]/.test(english)) problems.push(`still Chinese: ${key} → ${english}`);
  }
  assert.deepEqual(problems, []);
});

test("the product name is QingJiao Redact", () => {
  const wrong = Object.values(TABLE).filter((english) => /qing\s?jiao/i.test(english) && !/QingJiao Redact/.test(english));
  assert.deepEqual(wrong, []);
});
