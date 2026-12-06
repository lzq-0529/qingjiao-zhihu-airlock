import { useEffect, useRef, useState } from "react";
import { request } from "../../app/api.js";
import { isSpreadsheetFile, mergeSheetForDocument, missingSheetViews, requestSheetOnce, sheetPreviewUrl } from "./sheet-loading.js";

export function useExcelSheetLoader(doc, enabled, patchDocument) {
  const pending = useRef(new Map());
  const controllers = useRef(new Set());
  const mounted = useRef(false);
  const patch = useRef(patchDocument);
  patch.current = patchDocument;
  const [errors, setErrors] = useState({});
  const file = doc?.sourceFile;
  const sheetIndex = Math.max(0, doc?.excelView?.sheetIndex || 0);
  const active = enabled && isSpreadsheetFile(file);
  const views = active ? missingSheetViews(file, sheetIndex) : [];
  const viewKey = views.join(",");
  const sourceEpoch = doc?.sourceEpoch || 0;
  const key = `${doc?.id}:${sourceEpoch}:${sheetIndex}:${viewKey}`;
  const error = views.length ? errors[key] : "";

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      for (const controller of controllers.current) controller.abort();
    };
  }, []);

  useEffect(() => {
    if (!active || !viewKey || error) return;
    const docId = doc.id;
    // Keep requests alive on sheet/document switches. Their result is merged
    // into the owning document, never whichever document happens to be active.
    requestSheetOnce(pending.current, key, async () => {
      const controller = new AbortController();
      controllers.current.add(controller);
      const timeout = setTimeout(() => controller.abort(), 60000);
      try {
        const full = await request(sheetPreviewUrl(docId, sheetIndex, views), { signal: controller.signal });
        const bytes = full?.sourceFile;
        if (views.some((view) => !Array.isArray(bytes?.[view]?.sheets?.[0]?.rows))) {
          throw new Error("工作表数据未完整返回，请重试");
        }
        return bytes;
      } catch (failure) {
        if (controller.signal.aborted) throw new Error("加载超时，请重试");
        throw failure;
      } finally {
        clearTimeout(timeout);
        controllers.current.delete(controller);
      }
    }, (bytes) => {
      if (!mounted.current) return;
      patch.current(docId, (current) => mergeSheetForDocument(current, bytes, sheetIndex, sourceEpoch), { persist: false });
    }).catch((failure) => {
      if (mounted.current) setErrors((previous) => ({ ...previous, [key]: failure?.message || "网络连接失败，请重试" }));
    });
  }, [active, doc?.id, sheetIndex, viewKey, key, error]);

  return {
    pending: active && views.length > 0 && !error,
    error,
    retry: () => setErrors((previous) => {
      const next = { ...previous };
      delete next[key];
      return next;
    }),
  };
}
