import React from "react";

function tone(id, mark) {
  const value = `${id || ""} ${mark || ""}`.toLowerCase();
  if (value.includes("deepseek") || mark === "D") return "deepseek";
  if (value.includes("glm") || mark === "Z") return "glm";
  if (value.includes("qwen")) return "qwen";
  if (value.includes("hy")) return "hy";
  return "mimo";
}

export function ModelMark({ id, mark }) {
  const kind = tone(id, mark);
  const label = mark || (kind === "deepseek" ? "D" : kind === "glm" ? "Z" : kind === "qwen" ? "Q" : kind === "hy" ? "H" : "mi");
  return (
    <span className={`model-mark ${kind}`} aria-hidden="true">
      {label}
    </span>
  );
}
