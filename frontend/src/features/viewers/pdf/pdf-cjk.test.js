import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {fileURLToPath} from "node:url";
import {getDocument} from "pdfjs-dist/legacy/build/pdf.mjs";
import {pdfResourceOptions} from "./pdf-options.js";

test("PDF with a predefined Chinese CMap retains its text for rendering and highlights", async () => {
  const data = new Uint8Array(await readFile(new URL("./fixtures/cjk-cmap.pdf", import.meta.url)));
  const task = getDocument({data, ...pdfResourceOptions(fileURLToPath(new URL("../../../../public/pdfjs/", import.meta.url)))});
  try {
    const pdf = await task.promise;
    const page = await pdf.getPage(1);
    const text = (await page.getTextContent()).items.map(item => item.str).join("");
    assert.ok(text.includes("张三"));
    assert.ok(text.includes("北京测试科技有限公司"));
    assert.ok((await page.getOperatorList()).fnArray.length > 0);
  } finally {await task.destroy();}
});
