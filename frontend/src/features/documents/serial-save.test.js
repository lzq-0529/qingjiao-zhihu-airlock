import test from "node:test";
import assert from "node:assert/strict";
import { createSerialRunner } from "./serial-save.js";

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

test("a burst of saves for one document sends one request at a time and ends on the newest state", async () => {
  const runner = createSerialRunner();
  let state = 0;
  const sent = [];
  const inFlight = [];
  const save = () =>
    runner.run("doc-1", () => {
      sent.push(state);
      const request = deferred();
      inFlight.push(request);
      return request.promise;
    });

  for (let value = 1; value <= 20; value += 1) {
    state = value;
    save();
  }
  assert.deepEqual(sent, [1]);

  inFlight[0].resolve();
  await settle();
  assert.deepEqual(sent, [1, 20]);

  inFlight[1].resolve();
  await settle();
  assert.deepEqual(sent, [1, 20]);
});

test("a failed save does not block the next one", async () => {
  const runner = createSerialRunner();
  const sent = [];
  const first = deferred();
  runner.run("doc-1", () => {
    sent.push("first");
    return first.promise;
  });
  runner.run("doc-1", () => {
    sent.push("second");
    return Promise.resolve();
  });
  first.reject(new Error("500"));
  await settle();
  assert.deepEqual(sent, ["first", "second"]);

  runner.run("doc-1", () => {
    throw new Error("sync failure");
  });
  runner.run("doc-1", () => {
    sent.push("third");
  });
  await settle();
  assert.deepEqual(sent, ["first", "second", "third"]);
});

test("idle waits for the save in flight and the one queued behind it", async () => {
  const runner = createSerialRunner();
  const first = deferred();
  const second = deferred();
  runner.run("doc-1", () => first.promise);
  runner.run("doc-1", () => second.promise);
  let idle = false;
  runner.idle("doc-1").then(() => { idle = true; });
  first.resolve();
  await settle();
  assert.equal(idle, false);
  second.resolve();
  await settle();
  assert.equal(idle, true);
  await runner.idle("doc-2");
});

test("different documents save independently", () => {
  const runner = createSerialRunner();
  const sent = [];
  runner.run("doc-1", () => {
    sent.push("doc-1");
    return new Promise(() => {});
  });
  runner.run("doc-2", () => {
    sent.push("doc-2");
    return new Promise(() => {});
  });
  assert.deepEqual(sent, ["doc-1", "doc-2"]);
});
