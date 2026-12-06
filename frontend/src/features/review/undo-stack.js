// Bounded per-document undo history for review actions. Entries are snapshots of the
// (immutable) redaction map, so pushing one is cheap.

export const UNDO_LIMIT = 30;

export function createUndoStack(limit = UNDO_LIMIT) {
  const entries = [];
  const redoEntries = [];
  return {
    push(entry, options = {}) {
      entries.push(entry);
      if (entries.length > limit) entries.shift();
      if (!options?.preserveRedo) redoEntries.length = 0;
    },
    pop() {
      return entries.pop();
    },
    peek() {
      return entries[entries.length - 1];
    },
    pushRedo(entry) {
      redoEntries.push(entry);
      if (redoEntries.length > limit) redoEntries.shift();
    },
    popRedo() {
      return redoEntries.pop();
    },
    peekRedo() {
      return redoEntries[redoEntries.length - 1];
    },
    clear() {
      entries.length = 0;
      redoEntries.length = 0;
    },
    get size() {
      return entries.length;
    },
    get redoSize() {
      return redoEntries.length;
    },
  };
}

export class UndoHistory {
  constructor(limit = UNDO_LIMIT) {
    this.limit = limit;
    this.stacks = new Map();
  }

  stackFor(docId) {
    let stack = this.stacks.get(docId);
    if (!stack) {
      stack = createUndoStack(this.limit);
      this.stacks.set(docId, stack);
    }
    return stack;
  }

  push(docId, entry, options = {}) {
    this.stackFor(docId).push(entry, options);
  }

  pop(docId) {
    return this.stacks.get(docId)?.pop();
  }

  peek(docId) {
    return this.stacks.get(docId)?.peek();
  }

  pushRedo(docId, entry) {
    this.stackFor(docId).pushRedo(entry);
  }

  popRedo(docId) {
    return this.stacks.get(docId)?.popRedo();
  }

  peekRedo(docId) {
    return this.stacks.get(docId)?.peekRedo();
  }

  clear(docId) {
    this.stacks.get(docId)?.clear();
  }

  drop(docId) {
    this.stacks.delete(docId);
  }
}
