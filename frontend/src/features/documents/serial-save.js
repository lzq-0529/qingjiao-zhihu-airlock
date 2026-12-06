// One save per document at a time. A save requested while another is in flight
// waits for it and then runs once with the newest state, so bursts of autosaves
// neither reorder nor pile up behind the server's single database writer.
export function createSerialRunner() {
  const running = new Set();
  const queued = new Map();
  const waiters = new Map();

  function run(key, task) {
    if (running.has(key)) {
      queued.set(key, task);
      return;
    }
    running.add(key);
    let pending;
    try {
      pending = Promise.resolve(task());
    } catch {
      pending = Promise.resolve();
    }
    pending
      .catch(() => {})
      .finally(() => {
        running.delete(key);
        const next = queued.get(key);
        if (next) {
          queued.delete(key);
          run(key, next);
          return;
        }
        for (const resolve of waiters.get(key) || []) resolve();
        waiters.delete(key);
      });
  }

  /** Resolves once nothing is saving or queued for this key. */
  function idle(key) {
    if (!running.has(key)) return Promise.resolve();
    return new Promise((resolve) => {
      waiters.set(key, [...(waiters.get(key) || []), resolve]);
    });
  }

  return { run, idle };
}
