const STRONG = /\*\*(?=[^\s*])([^*\n]*?[^\s*])\*\*/g;

// CommonMark refuses to open or close ** next to CJK punctuation when a letter
// sits on the other side (**结论。**下文, 为**「甲方」**), which models write
// constantly. Those pairs reach the tree as literal text; finish them here.
export function remarkCjkStrong() {
  return (tree) => {
    visit(tree);
  };
}

function visit(node) {
  if (!Array.isArray(node.children)) return;
  node.children = node.children.flatMap((child) => {
    if (child.type === "text") return splitStrong(child.value);
    visit(child);
    return [child];
  });
}

export function splitStrong(value) {
  if (!value.includes("**")) return [{ type: "text", value }];
  const parts = [];
  let last = 0;
  for (const match of value.matchAll(STRONG)) {
    if (match.index > last) parts.push({ type: "text", value: value.slice(last, match.index) });
    parts.push({ type: "strong", children: [{ type: "text", value: match[1] }] });
    last = match.index + match[0].length;
  }
  if (last < value.length) parts.push({ type: "text", value: value.slice(last) });
  return parts;
}
