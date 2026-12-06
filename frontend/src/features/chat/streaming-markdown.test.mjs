import { splitStreamingMarkdown } from "./streaming-markdown.js";

function assert(cond, msg) {
  if (!cond) throw new Error(msg);
}

const table = splitStreamingMarkdown("| 字段 | 处数 |\n|");
assert(!table.ready && table.tail.includes("| 字段"), `table ${JSON.stringify(table)}`);

const split = splitStreamingMarkdown("## 结论\n\n正文完了。\n\n| 字段 |");
assert(split.ready.includes("结论") && split.tail.startsWith("|"), `split ${JSON.stringify(split)}`);

const fence = splitStreamingMarkdown("```js\nconst x =");
assert(!fence.ready && fence.tail.startsWith("```"), `fence ${JSON.stringify(fence)}`);

const stable = splitStreamingMarkdown("一段完整的话。");
assert(stable.ready === "一段完整的话。" && !stable.tail, `stable ${JSON.stringify(stable)}`);

console.log("splitter ok");
