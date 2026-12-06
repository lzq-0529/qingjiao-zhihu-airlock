import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import translateUi from "../i18n/babel-translate.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const GLOBAL_I18N_DIR = resolve(HERE, "../i18n");
const IS_GLOBAL = (process.env.VITE_EDITION || "").trim().toLowerCase() === "global";

function globalEditionPack() {
  const overrides = new Map([
    [resolve(HERE, "src/app/site.js"), resolve(GLOBAL_I18N_DIR, "site-global.js")],
    [
      resolve(HERE, "src/features/workbench/sample-document.js"),
      resolve(GLOBAL_I18N_DIR, "sample-document-en.js"),
    ],
  ]);
  return {
    name: "qingjiao-global-edition-pack",
    enforce: "pre",
    async resolveId(source, importer, options) {
      if (!importer || source.startsWith("\0")) return null;
      const resolved = await this.resolve(source, importer, { ...options, skipSelf: true });
      if (!resolved) return null;
      const replacement = overrides.get(resolved.id);
      return replacement ? { id: replacement } : null;
    },
    transformIndexHtml(html) {
      return html
        .replace('<html lang="zh-CN">', '<html lang="en">')
        .replace("<title>青椒智能脱敏</title>", "<title>QingJiao Redact</title>")
        .replace("正在进入工作台…", "Opening workspace…");
    },
  };
}

export default defineConfig({
  plugins: IS_GLOBAL
    ? [globalEditionPack(), react({ babel: { plugins: [translateUi] } })]
    : [react()],
  base: "./",
  optimizeDeps: {
    include: ["react", "react-dom", "react-router-dom", "lucide-react", "pdfjs-dist", "react-markdown", "remark-gfm"],
  },
  server: {
    host: process.env.VITE_HOST || "127.0.0.1",
    port: Number(process.env.VITE_PORT) || 5173,
    strictPort: Boolean(process.env.VITE_PORT),
    proxy: {
      "/api": {
        target: process.env.VITE_API_TARGET || "http://127.0.0.1:8765",
        changeOrigin: true,
        timeout: 0,
        proxyTimeout: 0,
      },
    },
  },
  build: {
    outDir: process.env.VITE_OUT_DIR || "dist",
    emptyOutDir: true,
  },
});
