import assert from "node:assert/strict";
import test from "node:test";
import { pageUrl } from "./visibility.js";

test("page urls keep campaign tags and drop everything else", () => {
  assert.equal(
    pageUrl("/register", "?utm_source=chatgpt.com&utm_medium=ai&token=secret&next=/redact"),
    "/register?utm_source=chatgpt.com&utm_medium=ai"
  );
  assert.equal(pageUrl("/redact", ""), "/redact");
});
