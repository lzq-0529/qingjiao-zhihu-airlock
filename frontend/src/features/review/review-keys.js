// Keyboard review: which key means what, and where the cursor goes next.
// Kept free of React so it can be unit tested.

export const REVIEW_SHORTCUT_GROUPS = [
  {
    title: "浏览识别结果",
    items: [
      { keys: ["J", "↓"], label: "下一项" },
      { keys: ["K", "↑"], label: "上一项" },
      { keys: ["/"], label: "搜索识别结果" },
    ],
  },
  {
    title: "修改",
    items: [
      { keys: ["X"], label: "取消脱敏当前项（全部出现处）" },
      { keys: ["Shift + X"], label: "只取消当前这一处" },
      { keys: ["N"], label: "把原文里选中的文字标为敏感信息" },
      { keys: ["E"], label: "修改当前项的类型" },
      { keys: ["Z", "⌘/Ctrl + Z"], label: "撤销上一步" },
      { keys: ["Shift + Z", "⌘/Ctrl + Shift + Z"], label: "重做上一步" },
    ],
  },
  {
    title: "其他",
    items: [{ keys: ["?"], label: "打开这份说明" }],
  },
];

const TYPING_ROLES = new Set(["textbox", "combobox", "listbox", "searchbox", "spinbutton"]);

export function isTypingTarget(target) {
  if (!target || typeof target !== "object") return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (target.isContentEditable) return true;
  const role = target.getAttribute?.("role");
  return Boolean(role && TYPING_ROLES.has(role));
}

function insideDialog(target) {
  if (target?.closest?.("dialog[open]")) return true;
  if (
    target?.closest?.(
      '[role="dialog"], [aria-modal="true"], .confirm-overlay, .modal-backdrop, .admin-overlay'
    )
  ) {
    return true;
  }
  const doc = target?.ownerDocument || (typeof document !== "undefined" ? document : null);
  if (doc && typeof doc.querySelector === "function") {
    if (
      doc.querySelector(
        'dialog[open], [role="dialog"][aria-modal="true"], .confirm-overlay, .modal-backdrop, .admin-overlay'
      )
    ) {
      return true;
    }
  }
  return false;
}

/**
 * Map a keydown event to a review action, or null when the key is not ours.
 * `arrows` says whether the arrow keys may navigate (they only should while focus is in
 * the result panel, so they keep scrolling everywhere else).
 */
export function reviewKeyAction(event, { arrows = false } = {}) {
  if (!event || event.isComposing || event.defaultPrevented) return null;
  if (isTypingTarget(event.target) || insideDialog(event.target)) return null;

  const key = String(event.key || "");
  const lower = key.toLowerCase();
  const command = event.ctrlKey || event.metaKey;

  if (command && event.shiftKey && !event.altKey && lower === "z") return "redo";
  if (command && !event.shiftKey && !event.altKey && lower === "y") return "redo";
  if (command && !event.shiftKey && !event.altKey && lower === "z") return "undo";
  if (command || event.altKey) return null;

  if (key === "?") return "help";
  if (event.shiftKey) {
    if (lower === "x") return "exclude-one";
    if (lower === "z") return "redo";
    return null;
  }

  switch (lower) {
    case "j":
      return "next";
    case "k":
      return "prev";
    case "x":
      return "exclude";
    case "n":
      return "mark";
    case "e":
      return "edit";
    case "u":
    case "z":
      return "undo";
    case "/":
      return "search";
    case "arrowdown":
      return arrows ? "next" : null;
    case "arrowup":
      return arrows ? "prev" : null;
    default:
      return null;
  }
}

/** Move one step through the visible group keys without wrapping. */
export function stepGroupKey(keys, currentKey, direction) {
  if (!keys.length) return "";
  const index = keys.indexOf(currentKey);
  if (index < 0) return direction > 0 ? keys[0] : keys[keys.length - 1];
  const next = Math.min(keys.length - 1, Math.max(0, index + (direction > 0 ? 1 : -1)));
  return keys[next];
}

/**
 * After the current group has been removed: the next group after it that is not marked done,
 * else the next group of any kind, else the last open one before it.
 * entries: [{ key, confirmed }] in display order; `confirmed` is optional.
 */
export function pickNextGroupKey(entries, currentKey) {
  if (!entries.length) return "";
  const index = entries.findIndex((entry) => entry.key === currentKey);
  const after = index < 0 ? entries : entries.slice(index + 1);
  const nextPending = after.find((entry) => !entry.confirmed);
  if (nextPending) return nextPending.key;
  if (after.length) return after[0].key;
  const before = index < 0 ? [] : entries.slice(0, index);
  for (let i = before.length - 1; i >= 0; i -= 1) {
    if (!before[i].confirmed) return before[i].key;
  }
  return before.length ? before[before.length - 1].key : "";
}
