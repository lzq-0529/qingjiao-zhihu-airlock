export function fileAddressHint(doc, parentNames, storageRoot = "") {
  if (!doc) return "";
  const sf = doc.sourceFile || {};
  const fromParent = doc.parent_id && parentNames?.[doc.parent_id]
    ? ` · 来自 ${parentNames[doc.parent_id]}`
    : "";
  const titleLine = `${doc.name || sf.name || ""}${fromParent}`;
  const local = sf.localSource || {};
  const relative = String(local.relative_path || "").replace(/\\/g, "/");
  const originalName = relative.split("/").pop() || sf.name;
  const explicitPath = local.root_path && relative ? `${String(local.root_path).replace(/[/\\]+$/, "")}/${relative}` : local.directory && originalName ? `${String(local.directory).replace(/[/\\]+$/, "")}/${originalName}` : sf.localPath || "";
  if (explicitPath) {
    return `${titleLine}\n${explicitPath}`;
  }
  if (local.relative_path || sf.relativePath) return `${titleLine}\n${local.relative_path || sf.relativePath}`;
  return titleLine;
}

function joinFolderPath(root, subdir) {
  const base = String(root || "").replace(/[/\\]+$/, "");
  if (!base) return String(subdir || "");
  if (!subdir) return base;
  const sep = base.includes("\\") && !base.includes("/") ? "\\" : "/";
  const normalizedSub = sep === "\\" ? subdir.replace(/\//g, "\\") : subdir;
  return `${base}${sep}${normalizedSub}`;
}

// Native roots are supplied by the picker broker. Browser imports only have a
// relative path; never present an app storage directory as the source location.
export function sidebarFolder(doc) {
  const sf = doc?.sourceFile || {};
  const local = sf.localSource || {};
  const relative = String(local.relative_path || sf.relativePath || "").replace(/\\/g, "/");
  const subdir = relative.includes("/") ? relative.slice(0, relative.lastIndexOf("/")) : "";
  if (local.is_folder === false) {
    const dir = String(local.directory || "");
    return { key: "other", label: "其他文件", path: dir, fullPath: dir, local: true, standalone: true };
  }
  const root = String(local.root_path || local.directory || "");
  const label = local.root_label || (root ? root.replace(/[/\\]+$/, "").split(/[/\\]/).pop() : "");
  if (root || label) {
    const fullPath = joinFolderPath(root, subdir) || [label, subdir].filter(Boolean).join(" / ");
    return {
      key: `local:${root || label}:${subdir}`,
      label: [label, subdir].filter(Boolean).join(" / "),
      path: root,
      fullPath,
      local: true,
      standalone: false,
    };
  }
  if (subdir) return { key: `relative:${subdir}`, label: subdir, path: "", fullPath: subdir, local: false, standalone: false };
  return { key: "other", label: "其他文件", path: "", fullPath: "", local: false, standalone: true };
}

function containingDirectory(path) {
  const normalized = String(path || "").replace(/\\/g, "/");
  const separator = normalized.lastIndexOf("/");
  if (separator < 0) return "";
  const directory = normalized.slice(0, separator);
  return !directory || /^[a-z]:$/i.test(directory) ? normalized.slice(0, separator + 1) : directory;
}

export function sidebarSearchDirectory(doc) {
  const sf = doc?.sourceFile || {};
  const local = sf.localSource || {};
  if (local.directory) return local.directory;

  const relative = containingDirectory(local.relative_path || sf.relativePath);
  const root = local.root_path || local.root_label;
  if (root) return relative ? String(root).replace(/[/\\]+$/, "") + "/" + relative : root;
  return containingDirectory(sf.localPath) || relative;
}

export function sortSidebarDocsNewestFirst(docs) {
  const list = Array.isArray(docs) ? docs : [];
  const stamped = list.map((doc, idx) => {
    const raw = doc?.uploadedAt ?? doc?.created_at ?? doc?.createdAt ?? "";
    const ts = typeof raw === "number" ? raw : raw ? Date.parse(raw) : Number.NaN;
    return { doc, idx, ts: Number.isFinite(ts) ? ts : null };
  });
  if (!stamped.some((item) => item.ts !== null)) return list;
  stamped.sort((a, b) => {
    if (a.ts !== null && b.ts !== null && a.ts !== b.ts) return b.ts - a.ts;
    if (a.ts !== null && b.ts === null) return -1;
    if (a.ts === null && b.ts !== null) return 1;
    return a.idx - b.idx;
  });
  return stamped.map((item) => item.doc);
}

export function groupSidebarEntries(entries) {
  const result = [];
  const folderMap = new Map();
  for (const entry of entries || []) {
    const folder = sidebarFolder(entry.doc);
    if (folder.standalone) {
      result.push({
        ...folder,
        key: `single:${entry.doc?.id || entry.originalIndex}`,
        items: [entry],
      });
      continue;
    }
    if (!folderMap.has(folder.key)) {
      const group = { ...folder, items: [] };
      folderMap.set(folder.key, group);
      result.push(group);
    }
    folderMap.get(folder.key).items.push(entry);
  }
  return result;
}

export function filterSidebarDocs(docs, query = "", parentNames = {}) {
  const list = Array.isArray(docs) ? docs : [];
  const entries = list.map((doc, index) => ({ doc, originalIndex: index + 1 }));
  const q = String(query || "").trim().toLowerCase();
  if (!q) return entries;
  return entries.filter(({ doc }) => {
    const sf = doc?.sourceFile || {};
    const parentName = doc?.parent_id && parentNames ? parentNames[doc.parent_id] || "" : "";
    const haystack = [
      doc?.name,
      sf.name,
      sf.redactedName,
      sf.restoredName,
      sf.localSource?.root_label,
      sf.localSource?.relative_path,
      sf.relativePath,
      sidebarSearchDirectory(doc),
      parentName,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(q);
  });
}
