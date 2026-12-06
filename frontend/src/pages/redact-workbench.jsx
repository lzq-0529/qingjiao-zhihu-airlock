import { locateWordSelection } from "../features/viewers/office/word-selection.js";
import { Check, ChevronDown, ChevronLeft, ChevronRight, Download, FileText, Highlighter, Loader2, MessageCircle, Paperclip, Pause, Pencil, Play, Plus, Redo2, RefreshCw, RotateCcw, ScanSearch, Search, ShieldCheck, SlidersHorizontal, TableProperties, Trash2, TriangleAlert, Undo2, Upload, X } from "lucide-react";
import { DEFAULT_ENTITY_TYPES, ENTITY_LABELS, ENTITY_TYPE_GROUPS, ENTITY_TYPE_GROUP_BY_ID, ENTITY_TYPE_STORAGE_KEY, EXTRA_RULE_STORAGE_KEY, LOGO_REGION_STORAGE_KEY, QRCODE_REGION_STORAGE_KEY, REGION_SECTION_KEY, RETIRED_ENTITY_TYPES, RETIRED_EXTRA_RULES, SEAL_REGION_STORAGE_KEY, SIGNATURE_REGION_STORAGE_KEY, SELECTABLE_ENTITY_TYPES, MANUAL_TYPES, SUPPORTED_RESTORE_SUFFIXES, SUPPORTED_UPLOAD_SUFFIXES, appendCustomTypeTermsShared, buildCatalogTypes, buildTypeOptions, createCustomTypeShared, createDocument, deleteCustomTypeShared, fetchBlacklistShared, fetchCustomTypesShared, fetchPreferencesShared, fetchRegexCatalogShared, fetchWhitelistShared, isSupportedUpload, loadCachedBlacklist, loadCachedCustomCategories, loadCachedCustomTypes, loadCachedRegexCatalog, loadCachedWhitelist, loadCachedWorkspaces, loadEntityTypes, loadExtraRuleIds, loadLogoRegionEnabled, loadPanelPrefs, loadQrcodeRegionEnabled, loadSealRegionEnabled, loadSignatureRegionEnabled, makeDocId, makeDraftDocument, makeScratchDocId, saveCachedBlacklist, saveCachedCustomTypes, saveCachedWhitelist, saveCachedWorkspaces, savePanelPref, uniqueScratchName, updateCachedBlacklist, updateCachedWhitelist, updateCustomTypeExamplesShared, userScopedKey } from "../features/workbench/workbench-config";
import { disableConflictingEntries, mergeSavedEntries, removeConflictingEntries } from "../features/workbench/redaction-list-model";
import { EntityTypePickerMenu, selectedTypeCount, subtypeToken } from "../shared/entity-type-picker";
import { Modal, ShortcutsDialog, useConfirm, useToast } from "../shared/ui";
import { REDACTION_MODE_OPTIONS, loadRedactionMode, normalizeRedactionMode, redactionModeLabel, redactionModeOption, renderedItems, saveRedactionMode } from "../features/review/redaction-mode";
import { PreviewSummary, SidebarFileList, fileAddressHint } from "../features/workbench/sidebar-file-list";
import { QueueSummary, fileQueueStatus, isChatOnlyUpload, summarizeQueue } from "../features/documents/file-queue";
import { REVIEW_SHORTCUT_GROUPS, pickNextGroupKey, reviewKeyAction, stepGroupKey } from "../features/review/review-keys";
import { RedactProgress } from "../shared/progress";
import { TypedDocumentView } from "../features/viewers/typed-document-view";
import { OFFICE_FOCUS_EVENT } from "../features/viewers/office/office-navigation-target.js";
import { UndoHistory } from "../features/review/undo-stack";
import { applyScrollMetrics, readScrollMetrics, resolveScroller, usePaneScrollSync } from "../shared/scroll-sync";
import { autoApplySealDetections, dedupNestedStampRegions, filterRegionsForResults, isAutomaticLogoRegion, isAutomaticQrcodeRegion, isAutomaticSealRegion, isAutomaticSignatureRegion, isAutomaticStampRegion, mapForEntitySelection, mapForPdfModeSelection, mapForSealSelection, setRegionRedaction } from "../features/review/region-selection";
import { base64ToFile, downloadBase64, downloadText, fileToBase64, isExcelFile, isImageFile, isPdfFile, isPlainTextFile, isPptFile, isWordFile, textDocumentExtension, textToBase64 } from "../shared/files";
import { buildManualItems, collectManualRanges, guessManualType, locatePickedTextInSource, locateTableVectorRanges, occurrenceRanges, rangesFromDomSelection, recommendManualTypes, redactedRangeToSource, togglePickedCell, togglePickedCellsBatch } from "../features/review/manual-selection";
import { describeUncovered, findUncovered } from "../features/review/coverage-check";
import { BlacklistList, RegionBucket, RemovedList, ResultBuckets, ResultViews, WhitelistList, regionBucketId } from "../features/review/result-list";
import { blacklistHits, compactWhitelistText, foldWhitelistText, matchesDictionaryValue, whitelistHits } from "../features/review/whitelist-hits";
import { SelectionToolbar } from "../features/review/selection-toolbar";
import { TypeMenu } from "../features/review/type-menu";
import { buildPreviewSummary } from "../features/documents/preview-summary";
import { compactText, describeGroup, describeSource, entityLabel, groupItems, groupKey, rebuildMap, redactWithItems, regionTextLabel } from "../features/review/item-groups";
import { sheetIndexForItem } from "../features/viewers/excel/excel-virtual";
import { cancelJob, compactJobProgressText, createJobMonitor, errorFromJob, followJob, isGatewayFailure, isTokenConflict, jobProgressView, recognitionFailureDecision, startJob } from "../features/jobs/job-client";
import { parseSpreadsheetSheets } from "../features/viewers/text/text-marks";
import { recognitionReviewPatch, reviewRevision } from "../features/review/review-state";
import { createPortal, flushSync } from "react-dom";
import { createWebSaveJournal } from "../features/documents/web-save-journal.js";
import { getActiveCacheUser } from "../features/workbench/workbench-config";
import { createSerialRunner } from "../features/documents/serial-save";
import { completedJobWorkspacePatch, jobWorkspaceSnapshot } from "../features/documents/job-workspace";
import { decodeTextBytes } from "../shared/text-encoding";
import { deleteJson, downloadEndpoint, getJson, putJson, uploadFile } from "../app/api";
import { documentBytesUrl, hasLoadedBlobs, mergeBlobs, mergeSheetBytes, pickBlobs } from "../features/documents/document-blobs";
import { isSpreadsheetFile } from "../features/documents/sheet-loading";
import { useExcelSheetLoader } from "../features/documents/use-excel-sheet-loader";
import { exportAuditMessage } from "../features/workbench/export-audit";
import { hasPdfItemLayout, pdfLayoutCoversItems } from "../features/viewers/pdf/pdf-item-layout";
import { invalidateDocumentList } from "../features/documents/document-library";
import { bestRestoreParent, buildAppliedRestoreMap, canAcceptRestorePayload, defaultRestoreSource, describeIncompleteRestore, isCompleteRestorePayload, isRestoredDoc, isScratchRestore, resolveRestoreSource, restoreDraftFields, restoreMapForOpenDoc, restoreTextWithMap, restoredDownloadFor, reuseSessionRestorePdfs, showRestoredContent } from "../features/review/restore-preview";
import { isPdfOcrInstallError, pdfEngineLabel, pdfModeLabel, previewFileKind, redactedVisualPdf, regionIdentity, sourceVisualPdf } from "../features/viewers/preview-kind";
import { normalizeDocument, postJson, recognitionBytesReady } from "../features/documents/document-payload";
import { officeHighlightsMissing, redactedOfficeBytes, sourceOfficeBytes, usesInlineExcelHighlights, usesInlineExcelPreview, usesInlineWordHighlights } from "../features/viewers/office/office-highlight";
import { pdfRegionPreviewIsCurrent } from "../features/viewers/pdf/pdf-render-state";
import { originalPdfSource, pdfSourceAvailable, redactedPdfSource, requestPdfBytes } from "../features/viewers/pdf/pdf-source";
import { redactedPreviewMatchesMap } from "../features/review/redacted-preview-consistency";
import { redactedPreviewText, requiresOriginalPdfPreview, usesLivePdfRedactionPreview } from "../features/viewers/pdf/pdf-preview-policy";
import { replacementLayoutKey } from "../features/review/span-contract";
import { runOptimisticDocumentDelete } from "../features/documents/document-deletion";
import { useAccountGate } from "../app/account-gate";
import { useEffect, useMemo, useRef, useState } from "react";
import { MAIN_MIN_WIDTH, SIDE_WIDTHS, loadSideWidths, saveSideWidths } from "../features/workbench/side-width";
import { SideResizer } from "../features/workbench/side-resizer";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useWorkbenchActivity } from "../features/workbench/workbench-activity";
import { prefetchOfficePreview, RetainedOfficePane, warmupOfficePreview } from "../features/viewers/office/office-preview";
import { workflowSteps } from "../features/workbench/workflow-steps";
import { DownloadPickerDialog } from "../features/workbench/download-picker.jsx";
import { defaultRedactSelection, defaultRestoreSelection, redactDownloadRows, restoreDownloadRows } from "../features/workbench/download-picker.js";

import { ColumnRulesDialog } from "../features/workbench/processing-options-dialog.jsx";
import { applyOutputPolicyToItems, processingOptionsFor as documentProcessingOptions, readOutputDefaults, outputDefaultsFor, resolveDocumentSelection, validateProcessingOptions, withDocumentSelectionOptions } from "../features/workbench/processing-options.js";

export function RedactWorkbench() {
  const navigate = useNavigate();
  const { requireAccount } = useAccountGate();
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  // Pages stay mounted; a ?doc= on another page's URL is not addressed to the workbench.
  const onRedactRoute = location.pathname.startsWith("/redact") || location.pathname === "/";
  const uploadRef = useRef(null);
  const restoreDocxRef = useRef(null);
  const sourceReviewRef = useRef(null);
  const sourceEditRef = useRef(null);
  const sourceTextRef = useRef(null);
  const pdfRefreshRef = useRef(new Map());
  const previewRevisionRef = useRef(new Map());
  const highlightBuildRef = useRef(new Set());
  const highlightAutoAttemptedRef = useRef(new Set());
  const lexiconSyncRef = useRef(null);
  const restorePdfLockRef = useRef("");
  const redactedRef = useRef(null);
  const resultListRef = useRef(null);
  const pendingResultRevealRef = useRef(null);
  const redactedPreviewRepairRef = useRef(new Set());
  const pdfRegionPreviewRepairRef = useRef(new Set());
  const recognizingRef = useRef(new Set());
  const recognitionRunsRef = useRef(new Map());
  const recognitionBaseRevisionRef = useRef(new Map());
  const activeIdRef = useRef("");
  const documentsRef = useRef([]);
  const selectionProjectionRef = useRef({
    timer: 0,
    running: false,
    pending: null,
  });
  const recognizeOptionsRef = useRef({
    enableRaner: true,
    enableOcr: true,
    entityTypes: DEFAULT_ENTITY_TYPES,
    extraRuleIds: [],
    pdfRedactionMode: loadRedactionMode(),
  });
  const entityTypeMenuRef = useRef(null);
  const entityTypeFloatingRef = useRef(null);
  const pdfModeMenuRef = useRef(null);
  const pdfModeFloatingRef = useRef(null);
  const persistTimersRef = useRef({});
  const persistLatestRef = useRef({});
  const [persistRunner] = useState(createSerialRunner);
  const [saveJournal] = useState(() => createWebSaveJournal({ userId: getActiveCacheUser(),
    get: getJson, put: putJson, remove: deleteJson }));
  const [recoveryError, setRecoveryError] = useState("");
  const [recoveryAttempt, setRecoveryAttempt] = useState(0);
  // File bytes a document still owes the server; saves normally strip bytes, so these ride along
  // until one save succeeds.
  const pendingUploadsRef = useRef({});
  const blobRequestsRef = useRef(new Map());
  const textReredactRef = useRef({ timer: 0, seq: 0, lastSent: "" });
  const scratchRestoreRef = useRef({ timers: new Map(), seq: 0, lastSent: new Map() });
  const restoreRequestRef = useRef({ seq: 0 });

  useEffect(() => {
    return () => {
      for (const timer of pdfRefreshRef.current.values()) window.clearTimeout(timer);
      window.clearTimeout(lexiconSyncRef.current);
      window.clearTimeout(textReredactRef.current.timer);
      scratchRestoreRef.current.timers.forEach((timer) => window.clearTimeout(timer));
      window.clearTimeout(selectionProjectionRef.current.timer);
      Object.values(persistTimersRef.current).forEach((timer) => window.clearTimeout(timer));
    };
  }, []);

  const [lexiconInfo, setLexiconInfo] = useState({ count: 0, path: "" });
  const cachedBoot = useMemo(() => loadCachedWorkspaces(), []);
  const cachedBootIdsRef = useRef(new Set(cachedBoot.items.map((doc) => doc.id)));
  const [documents, setDocuments] = useState(() =>
    cachedBoot.items.length
      ? cachedBoot.items
      : cachedBoot.hasCache
        ? [makeDraftDocument()]
        : []
  );
  const [activeId, setActiveId] = useState(() =>
    cachedBoot.activeId || (cachedBoot.hasCache ? "draft" : "")
  );
  const { reportActivity } = useWorkbenchActivity();
  const [hydrated, setHydrated] = useState(false);
  const [pendingDelete, setPendingDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const deleteCancelRef = useRef(null);

  useEffect(() => {
    if (!hydrated || Object.keys(persistLatestRef.current).length) return;
    saveCachedWorkspaces(documents, activeId);
  }, [hydrated, documents, activeId]);

  useEffect(() => {
    getJson("/api/lexicon")
      .then((data) => setLexiconInfo(data))
      .catch(() => {});
    fetchRegexCatalogShared(getJson)
      .then((data) => {
        const rules = data.rules || [];
        setRegexCatalog({ types: data.types || [], rules });
        // Extension rules folded into the built-in rules are no longer offered; forget stored ones.
        const known = new Set(rules.map((rule) => rule.id));
        setExtraRuleIds((current) => {
          const next = current.filter((id) => known.has(id));
          if (next.length !== current.length) {
            try {
              window.localStorage.setItem(
                userScopedKey(EXTRA_RULE_STORAGE_KEY) || EXTRA_RULE_STORAGE_KEY,
                JSON.stringify(next)
              );
            } catch {
              /* ignore */
            }
          }
          return next;
        });
      })
      .catch(() => {});
    refreshCustomTypes(false);
    refreshWhitelist(false);
    refreshBlacklist(false);
    refreshPersonalPreferences(false);
    window.addEventListener("szzz:redaction-config-changed", refreshRedactionConfig);
    window.addEventListener("szzz:personal-preferences-changed", refreshPersonalPreferences);
    return () => {
      window.removeEventListener("szzz:redaction-config-changed", refreshRedactionConfig);
      window.removeEventListener("szzz:personal-preferences-changed", refreshPersonalPreferences);
    };
  }, []);

  function refreshRedactionConfig(event) {
    if (event?.detail?.fromCache) {
      const cachedWl = loadCachedWhitelist();
      if (cachedWl.loaded) setWhitelistEntries(cachedWl.items);
      const cachedBl = loadCachedBlacklist();
      if (cachedBl.loaded) setBlacklistEntries(cachedBl.items);
      setCustomTypes(loadCachedCustomTypes());
      setCustomCategories(loadCachedCustomCategories());
      return;
    }
    refreshCustomTypes(true);
    refreshWhitelist(true);
    refreshBlacklist(true);
  }

  function refreshWhitelist(force = true) {
    fetchWhitelistShared(getJson, { force: Boolean(force) })
      .then((data) => setWhitelistEntries(data?.items || []))
      .catch(() => setWhitelistEntries([]));
  }

  function refreshBlacklist(force = true) {
    fetchBlacklistShared(getJson, { force: Boolean(force) })
      .then((data) => setBlacklistEntries(data?.items || []))
      .catch(() => setBlacklistEntries([]));
  }

  function refreshPersonalPreferences(force = true) {
    fetchPreferencesShared(getJson, { force: Boolean(force) })
      .then((data) => {
        if (!data || data._staleUser || !data.configured) return;
        const prefEntityTypes = (data.default_entity_types || []).filter(
          (type) => !RETIRED_ENTITY_TYPES.includes(type)
        );
        const prefExtraRules = (data.default_extra_rule_ids || []).filter(
          (id) => !RETIRED_EXTRA_RULES.includes(id)
        );
        try {
          const scopedTypes = userScopedKey(ENTITY_TYPE_STORAGE_KEY);
          if (scopedTypes) window.localStorage.setItem(scopedTypes, JSON.stringify(prefEntityTypes));
          const scopedRules = userScopedKey(EXTRA_RULE_STORAGE_KEY);
          if (scopedRules) window.localStorage.setItem(scopedRules, JSON.stringify(prefExtraRules));
          if (typeof data.seal_region_enabled === "boolean") {
            const scoped = userScopedKey(SEAL_REGION_STORAGE_KEY);
            if (scoped) window.localStorage.setItem(scoped, data.seal_region_enabled ? "1" : "0");
          }
          if (typeof data.signature_region_enabled === "boolean") {
            const scoped = userScopedKey(SIGNATURE_REGION_STORAGE_KEY);
            if (scoped) window.localStorage.setItem(scoped, data.signature_region_enabled ? "1" : "0");
          }
          if (typeof data.qrcode_region_enabled === "boolean") {
            const scoped = userScopedKey(QRCODE_REGION_STORAGE_KEY);
            if (scoped) window.localStorage.setItem(scoped, data.qrcode_region_enabled ? "1" : "0");
          }
          if (typeof data.logo_region_enabled === "boolean") {
            const scoped = userScopedKey(LOGO_REGION_STORAGE_KEY);
            if (scoped) window.localStorage.setItem(scoped, data.logo_region_enabled ? "1" : "0");
          }
        } catch {
          /* ignore */
        }
        const currentDoc = documentsRef.current.find((doc) => doc.id === activeIdRef.current);
        const docSettings = currentDoc?.sourceFile?.processingOptions || {};
        const hasDocEntityTypes = Array.isArray(docSettings.entity_types) || Boolean(currentDoc?.redactionMap && currentDoc?.entityTypes);
        if (!hasDocEntityTypes) {
          setEntityTypes(prefEntityTypes);
        }
        if (!Array.isArray(docSettings.extra_rule_ids)) {
          setExtraRuleIds(prefExtraRules);
        }
        if (typeof docSettings.seal_region_enabled !== "boolean" && typeof data.seal_region_enabled === "boolean") {
          setSealRegionEnabled(data.seal_region_enabled);
        }
        if (typeof docSettings.signature_region_enabled !== "boolean" && typeof data.signature_region_enabled === "boolean") {
          setSignatureRegionEnabled(data.signature_region_enabled);
        }
        if (typeof docSettings.qrcode_region_enabled !== "boolean" && typeof data.qrcode_region_enabled === "boolean") {
          setQrcodeRegionEnabled(data.qrcode_region_enabled);
        }
        if (typeof docSettings.logo_region_enabled !== "boolean" && typeof data.logo_region_enabled === "boolean") {
          setLogoRegionEnabled(data.logo_region_enabled);
        }
      })
      .catch(() => {});
  }

  function refreshCustomTypes(force = true) {
    fetchCustomTypesShared(getJson, { force: Boolean(force) })
      .then(([data, categoryPayload]) => {
        const items = data?.items || [];
        setCustomTypes(items);
        setCustomCategories(categoryPayload?.items || []);
        const validCodes = new Set(items.map((item) => item.code));
        const filterCustom = (list) =>
          Array.isArray(list)
            ? list.filter((type) => !String(type).startsWith("CUSTOM_") || validCodes.has(type))
            : list;
        setEntityTypes((current) => filterCustom(current));
        setUploadEntityTypes((current) => filterCustom(current));
      })
      .catch(() => {});
  }

  useEffect(() => {
    let cancelled = false;
    Promise.all([getJson("/api/documents/workspaces"), saveJournal.load()])
      .then(([data, recovery]) => {
        if (data.user_id !== getActiveCacheUser()) throw new Error("账号已切换，请刷新页面重新读取");
        const wanted = onRedactRoute ? searchParams.get("doc") : "";
        const existingById = new Map(documentsRef.current.map((doc) => [doc.id, doc]));
        blobRequestsRef.current.clear();
        const loaded = (data.items || [])
          .map((item) => {
            const doc = normalizeDocument(item);
            const prev = existingById.get(doc.id);
            if (prev?.sourceFile) {
              doc.sourceFile = mergeBlobs(doc.sourceFile, pickBlobs(prev.sourceFile));
            }
            return doc;
          })
          .filter((doc) => !isChatOnlyUpload(doc) || doc.id === wanted);
        if (cancelled) return;
        if (!saveJournal.localAvailable) toast({ id: "recovery-storage", tone: "warning",
          message: "此浏览器无法保存本机恢复副本。联网时修订会暂存到服务器，断网后请保持工作台开启直到保存完成。", duration: 8000 });
        for (const row of recovery) {
          const index = loaded.findIndex((doc) => doc.id === row.id);
          const disk = loaded[index];
          const recovered = recoverWorkspace(row, disk);
          if (index < 0) loaded.push(recovered);
          else loaded[index] = recovered;
        }
        const loadedIds = new Set(loaded.map((doc) => doc.id));
        // Only preserve files actively being uploaded in this session; cached boot items not on the server must be dropped.
        const inFlightLocal = documentsRef.current.filter(
          (doc) =>
            doc &&
            !doc.isDraft &&
            Boolean(doc.uploading) &&
            !loadedIds.has(doc.id) &&
            !cachedBootIdsRef.current.has(doc.id)
        );
        const merged = [...inFlightLocal, ...loaded];
        const next = merged.length ? merged : [makeDraftDocument()];
        const preferredId = wanted || activeIdRef.current;
        const nextActiveId = preferredId && next.some((doc) => doc.id === preferredId) ? preferredId : next[0].id;
        setDocuments(next);
        setActiveId(nextActiveId);
        setHydrated(true);
      })
      .catch((error) => {
        if (!cancelled) setRecoveryError(error.message || "无法读取待保存的修订");
      });
    return () => { cancelled = true; };
  }, [saveJournal, recoveryAttempt]);

  // Pages stay mounted, so a later /redact?doc= (e.g. from 问答) must select the file itself.
  const wantedDocId = onRedactRoute ? searchParams.get("doc") || "" : "";
  useEffect(() => {
    if (!hydrated || !wantedDocId) return undefined;
    if (wantedDocId === activeIdRef.current) {
      if (!searchParams.get("recognize")) {
        setSearchParams({}, { replace: true });
      }
      return undefined;
    }
    if (documentsRef.current.some((doc) => doc.id === wantedDocId)) {
      setActiveId(wantedDocId);
      if (!searchParams.get("recognize")) {
        setSearchParams({}, { replace: true });
      }
      return undefined;
    }
    let cancelled = false;
    getJson(`/api/documents/${wantedDocId}?blobs=0&views=none`)
      .then((full) => {
        if (cancelled || !full?.id) return;
        const doc = normalizeDocument(full);
        setDocuments((current) => [doc, ...current.filter((item) => item.id !== doc.id && !item.isDraft)]);
        setActiveId(doc.id);
        if (!searchParams.get("recognize")) {
          setSearchParams({}, { replace: true });
        }
      })
      .catch(() => {
        if (!cancelled) setSearchParams({}, { replace: true });
      });
    return () => {
      cancelled = true;
    };
  }, [hydrated, wantedDocId, searchParams, setSearchParams]);

  // The boot payload carries no file bytes. Fetch them for whichever document
  // is on screen, once per document.
  useEffect(() => {
    if (!hydrated || !activeId) return undefined;
    const doc = documentsRef.current.find((item) => item.id === activeId);
    if (!doc || doc.isDraft || doc.uploading || !persistableDocId(activeId)) return undefined;
    if (blobRequestsRef.current.has(activeId)) return undefined;
    if (hasLoadedBlobs(doc.sourceFile)) {
      // Uploads already hold their bytes; stored PDFs are read through their links.
      blobRequestsRef.current.set(activeId, true);
      return undefined;
    }
    const targetId = activeId;
    const sheetIndex = doc.excelView?.sheetIndex || 0;
    const blobRequest = Symbol(targetId);
    blobRequestsRef.current.set(targetId, blobRequest);
    patchDocument(targetId, { blobsPending: true }, { persist: false });
    getJson(documentBytesUrl(targetId, doc.sourceFile, { sheetIndex, grids: !isSpreadsheetFile(doc.sourceFile) }))
      .then((full) => {
        const bytes = pickBlobs(full?.sourceFile);
        patchDocument(
          targetId,
          (current) => blobRequestsRef.current.get(targetId) !== blobRequest ? null : ({
            blobsPending: false,
            sourceFile: mergeSheetBytes(current.sourceFile, bytes, sheetIndex),
          }),
          { persist: false }
        );
      })
      .catch(() => {
        if (blobRequestsRef.current.get(targetId) !== blobRequest) return;
        blobRequestsRef.current.delete(targetId);
        patchDocument(targetId, { blobsPending: false }, { persist: false });
      });
    return undefined;
  }, [hydrated, activeId]);

  const [processing, setProcessing] = useState(false);
  const [uploadBusy, setUploadBusy] = useState(null);
  const [recognizingIds, setRecognizingIds] = useState(() => new Set());
  const [docJobs, setDocJobs] = useState({});
  const [jobNotes, setJobNotes] = useState({});
  const docJobsRef = useRef({});
  const pendingPollRef = useRef(new Map());
  const pollingRef = useRef(new Map());
  const jobGenerationRef = useRef({});
  const pendingTypeRevertRef = useRef(null);
  const lastSaveErrorRef = useRef({});
  const [restoreBusy, setRestoreBusy] = useState(false);
  const [logs, setLogs] = useState(["工作台已就绪"]);
  // Enhanced recognition and scan parsing are no longer a per-user choice.
  const enableRaner = true;
  const enableOcr = true;
  const [entityTypes, setEntityTypes] = useState(loadEntityTypes);
  const [extraRuleIds, setExtraRuleIds] = useState(loadExtraRuleIds);
  const [regexCatalog, setRegexCatalog] = useState(loadCachedRegexCatalog);
  const [customTypes, setCustomTypes] = useState(loadCachedCustomTypes);
  const [customCategories, setCustomCategories] = useState(loadCachedCustomCategories);
  const [pdfRedactionMode, setPdfRedactionMode] = useState(loadRedactionMode);
  const [entityTypeOpen, setEntityTypeOpen] = useState(false);
  const [entityMenuAnchor, setEntityMenuAnchor] = useState(null);
  const [pdfModeOpen, setPdfModeOpen] = useState(false);
  const [pdfModeAnchor, setPdfModeAnchor] = useState(null);
  const [uploadMode, setUploadMode] = useState(null);
  const [pendingFiles, setPendingFiles] = useState([]);
  const [dropActive, setDropActive] = useState(false);
  const [uploadMoreTypes, setUploadMoreTypes] = useState(false);
  const [resultView, setResultView] = useState("all");
  const [searchText, setSearchText] = useState("");
  const [searchEditable, setSearchEditable] = useState(false);
  const [selectionTool, setSelectionTool] = useState(null);
  const [checkedRevisions, setCheckedRevisions] = useState({});
  const afterFixRef = useRef("");
  const exportNameChoiceRef = useRef({ redactNames: false, exportFilename: "" });
  const draftExportNamesRef = useRef({});
  const whitelistRef = useRef(null);
  const [whitelistEntries, setWhitelistEntries] = useState(() => {
    const cached = loadCachedWhitelist();
    return cached.loaded ? cached.items : null;
  });
  const [whitelistBusyId, setWhitelistBusyId] = useState("");
  const [blacklistEntries, setBlacklistEntries] = useState(() => {
    const cached = loadCachedBlacklist();
    return cached.loaded ? cached.items : null;
  });
  const [blacklistBusyId, setBlacklistBusyId] = useState("");
  const [manualType, setManualType] = useState("PERSON");
  const [excelPicks, setExcelPicks] = useState([]);
  const [, setEditingId] = useState(null);
  const askConfirm = useConfirm();
  const toast = useToast();
  const undoHistoryRef = useRef(new UndoHistory());
  const [, setHistoryTick] = useState(0);
  const undoReviewRef = useRef(null);
  const selectionProjectionEpochRef = useRef(0);
  const selectionProjectionMetaRef = useRef(new Map());
  const textUndoBurstRef = useRef({ docId: "", lastAt: 0 });
  const [uploadEntityTypes, setUploadEntityTypes] = useState(loadEntityTypes);
  const [uploadExtraRuleIds, setUploadExtraRuleIds] = useState(loadExtraRuleIds);
  const [uploadSealRegionEnabled, setUploadSealRegionEnabled] = useState(loadSealRegionEnabled);
  const [uploadSignatureRegionEnabled, setUploadSignatureRegionEnabled] = useState(loadSignatureRegionEnabled);
  const [uploadQrcodeRegionEnabled, setUploadQrcodeRegionEnabled] = useState(loadQrcodeRegionEnabled);
  const [uploadLogoRegionEnabled, setUploadLogoRegionEnabled] = useState(loadLogoRegionEnabled);
  const reviewKeyHandlerRef = useRef(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [processingOptionsOpen, setProcessingOptionsOpen] = useState(false);
  const [downloadPicker, setDownloadPicker] = useState(null);
  const [annotationMode, setAnnotationMode] = useState(false);
  const [regionEditing, setRegionEditing] = useState(false);
  const [manualRegionLabel, setManualRegionLabel] = useState("Logo/图形");
  const [pdfPicks, setPdfPicks] = useState([]);
  const [regionDetecting, setRegionDetecting] = useState(false);
  const [sealRegionEnabled, setSealRegionEnabled] = useState(loadSealRegionEnabled);
  const [signatureRegionEnabled, setSignatureRegionEnabled] = useState(loadSignatureRegionEnabled);
  const [qrcodeRegionEnabled, setQrcodeRegionEnabled] = useState(loadQrcodeRegionEnabled);
  const [logoRegionEnabled, setLogoRegionEnabled] = useState(loadLogoRegionEnabled);
  const [selectedRegionId, setSelectedRegionId] = useState("");
  const [previewFocusItem, setPreviewFocusItem] = useState(null);
  const [previewFocusRegion, setPreviewFocusRegion] = useState(null);
  const regionMatchReqRef = useRef({ id: "", promise: null });
  useEffect(() => {
    setAnnotationMode(false);
    setRegionEditing(false);
    setSelectedRegionId("");
    setPreviewFocusItem(null);
    setPreviewFocusRegion(null);
  }, [activeId]);
  useEffect(() => {
    if (!regionEditing) return undefined;
    function onKeyDown(event) {
      if (event.key === "Escape" && !selectionTool && !uploadMode) {
        setRegionEditing(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [regionEditing, selectionTool, uploadMode]);
  const [restoreState, setRestoreState] = useState({
    docxName: "",
    docxBase64: "",
    docxText: "",
    mapName: "",
    redactionMap: null,
    restoredName: "",
    restoredBase64: "",
    redactedText: "",
    restoredText: "",
  });
  const [leftOpen, setLeftOpen] = useState(() => loadPanelPrefs().left);
  const [rightOpen, setRightOpen] = useState(() => loadPanelPrefs().right);
  const [, setLeftMount] = useState(0);
  const [rightMount, setRightMount] = useState(0);
  const [sideWidths, setSideWidths] = useState(() => loadSideWidths());
  const workspaceRef = useRef(null);
  const [chatTick, setChatTick] = useState(0);
  const [chatKey, setChatKey] = useState("");
  const [chatBaseUrl, setChatBaseUrl] = useState("");
  const [chatModel, setChatModel] = useState("gpt-4.1-mini");
  const [chatWebSearch, setChatWebSearch] = useState(true);
  const [chatSaving, setChatSaving] = useState(false);

  function expandLeft() {
    if (!leftOpen) setLeftMount((n) => n + 1);
    setLeftOpen(true);
  }

  function expandRight() {
    if (!rightOpen) setRightMount((n) => n + 1);
    setRightOpen(true);
  }

  function toggleLeftByUser(open) {
    if (open) expandLeft();
    else setLeftOpen(false);
    savePanelPref("left", open);
  }

  function toggleRightByUser(open) {
    if (open) expandRight();
    else setRightOpen(false);
    savePanelPref("right", open);
  }

  function sideRoom(side) {
    const total = workspaceRef.current?.clientWidth || window.innerWidth;
    const otherOpen = side === "left" ? rightOpen : leftOpen;
    const other = otherOpen ? sideWidths[side === "left" ? "right" : "left"] : 0;
    const resizers = (leftOpen ? 12 : 0) + (rightOpen ? 12 : 0);
    return total - other - MAIN_MIN_WIDTH - resizers;
  }

  function resizeSide(side, width) {
    setSideWidths((current) => ({ ...current, [side]: width }));
  }

  function commitSideWidth(side, width) {
    saveSideWidths({ ...sideWidths, [side]: width });
  }

  const [collapsedTypes, setCollapsedTypes] = useState(() => new Set());
  function toggleTypeCollapsed(type) {
    setCollapsedTypes((current) => {
      const next = new Set(current);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  }
  function expandType(type) {
    setCollapsedTypes((current) => {
      if (!current.has(type)) return current;
      const next = new Set(current);
      next.delete(type);
      return next;
    });
  }

  // Set when a recognition finishes for the active document; the effect after resultCounts opens
  // the results panel once if that run left anything unconfirmed.
  const reviewRevealRef = useRef("");
  function requestReviewReveal(docId) {
    if (activeIdRef.current === docId) reviewRevealRef.current = docId;
  }

  useEffect(() => {
    setExcelPicks([]);
    setPdfPicks([]);
    pendingResultRevealRef.current = null;
  }, [activeId]);

  // Cell picks outlive the floating toolbar (for example after scrolling).
  // Keep their dismissal active until the user exits the selection itself.
  useEffect(() => {
    if (!excelPicks.length) return undefined;
    function onPointerDown(event) {
      const el = event.target instanceof Element ? event.target : event.target?.parentElement;
      if (el?.closest?.(".xlsx-cell-pickable") && el.closest("[data-entity-id], [data-region-id]")) {
        setExcelPicks([]);
        return;
      }
      if (el?.closest?.(".xlsx-cell-pickable, .xlsx-col-head, .xlsx-row-head, .selection-toolbar, .type-menu-list, .rr-add, .ui-dialog")) return;
      setExcelPicks([]);
    }
    function onKeyDown(event) {
      if (event.key === "Escape" && !document.querySelector("dialog.ui-dialog[open]")) {
        setExcelPicks([]);
      }
    }
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [excelPicks.length]);

  useEffect(() => {
    if (!entityTypeOpen && !pdfModeOpen) return undefined;
    function onPointerDown(event) {
      const targetEl = event?.target instanceof Element ? event.target : event?.target?.parentElement;
      if (targetEl?.closest?.(".ui-dialog, dialog, .output-rule-popover, .output-rule-menu")) return;
      if (
        !entityTypeMenuRef.current?.contains(event.target)
        && !entityTypeFloatingRef.current?.contains(event.target)
      ) {
        setEntityTypeOpen(false);
      }
      if (
        !pdfModeMenuRef.current?.contains(event.target)
        && !pdfModeFloatingRef.current?.contains(event.target)
      ) {
        setPdfModeOpen(false);
      }
    }
    function onReposition() {
      if (entityTypeOpen && entityTypeMenuRef.current) {
        const btn = entityTypeMenuRef.current.querySelector(".entity-type-btn") || entityTypeMenuRef.current;
        setEntityMenuAnchor(btn.getBoundingClientRect());
      }
      if (pdfModeOpen && pdfModeMenuRef.current) {
        const btn = pdfModeMenuRef.current.querySelector(".pdf-mode-trigger") || pdfModeMenuRef.current;
        setPdfModeAnchor(btn.getBoundingClientRect());
      }
    }
    function onKeyDown(event) {
      if (typeof document !== "undefined" && document.querySelector("dialog.ui-dialog[open]")) return;
      if (event.key === "Escape") {
        setEntityTypeOpen(false);
        setPdfModeOpen(false);
      }
    }
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("resize", onReposition);
    window.addEventListener("scroll", onReposition, true);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("resize", onReposition);
      window.removeEventListener("scroll", onReposition, true);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [entityTypeOpen, pdfModeOpen]);

  // Keyboard review. The workbench stays mounted behind the other pages, so the route is
  // checked first; typing targets and open dialogs are filtered inside reviewKeyAction.
  function handleReviewKey(event) {
    if (/^\/(chat|admin|ops|settings)/.test(location.pathname)) return;
    if (uploadMode || shortcutsOpen || downloadPicker || pendingDelete) return;
    const action = reviewKeyAction(event, { arrows: Boolean(event.target?.closest?.(".result-panel")) });
    if (!action) return;
    if (action === "help") {
      event.preventDefault();
      setShortcutsOpen(true);
      return;
    }
    if (!redactionMap) return;
    if (action === "search") {
      event.preventDefault();
      if (!rightOpen) expandRight();
      window.requestAnimationFrame(() => document.querySelector(".result-search")?.focus());
      return;
    }
    const flat = visibleByType.flatMap((bucket) => (collapsedTypes.has(bucket.type) ? [] : bucket.groups));
    if (action === "next" || action === "prev") {
      if (!flat.length) return;
      event.preventDefault();
      const keys = flat.map((group) => group.key);
      const key = stepGroupKey(keys, selectedKey, action === "prev" ? -1 : 1);
      const target = flat.find((group) => group.key === key);
      if (target) selectItem(target.item.id, { scroll: true, revealResult: true });
      return;
    }
    if (isRestorePreview) return;
    if (action === "undo") {
      event.preventDefault();
      undoReview();
      return;
    }
    if (action === "redo") {
      event.preventDefault();
      redoReview();
      return;
    }
    if (action === "mark") {
      if (selectionTool?.mode === "region-draft" || selectionTool?.mode === "region-existing") {
      event.preventDefault();
        void markRegionDraft(selectionTool, true);
      return;
    }
      const selection = window.getSelection();
      const tool = selectionTool || selectionToolFor(selection) || selectionToolFor(selection, "redacted");
      if (!tool) return;
      event.preventDefault();
      void markSelection(tool, true);
      return;
    }

    if (selectedRegionId && !selectedId) {
      const selectedRegion = mapRegions.find((r) => r.id === selectedRegionId);
      if (selectedRegion) {
        event.preventDefault();
        if (action === "edit") {
          document.querySelector(".rr-row.active .type-menu-trigger")?.click();
          return;
        }
        const sameGroup = mapRegions.filter((r) => regionGroupKey(r) === regionGroupKey(selectedRegion));
        setSelectionTool(null);
        setPdfPicks([]);
        if (action === "exclude-one" && sameGroup.length > 1) {
          removeRegion(selectedRegion.id);
          return;
        }
        if (action === "exclude" || action === "exclude-one") {
          removeRegions(sameGroup);
          return;
        }
      }
    }

    if (!flat.length) return;
    const current = flat.find((group) => group.key === selectedKey);
    const reveal = (group) => selectItem(group.item.id, { scroll: true, revealResult: true });

    if (!current) {
      event.preventDefault();
      const keys = flat.map((group) => group.key);
      const key = stepGroupKey(keys, selectedKey, 1);
      const target = flat.find((group) => group.key === key);
      if (target) reveal(target);
      return;
    }

    event.preventDefault();
    if (action === "edit") {
      document.querySelector(".rr-row.active .type-menu-trigger")?.click();
      return;
    }
    if (action === "exclude-one") {
      const item = current.items.find((candidate) => candidate.id === selectedId) || current.item;
      if (current.count > 1) removeOne(item, current);
      return;
    }
    const nextKey = pickNextGroupKey(flat.map((group) => ({ key: group.key })), current.key);
    const next = nextKey && nextKey !== current.key ? flat.find((group) => group.key === nextKey) : null;
    if (action === "exclude") void removeGroup(current, false, { nextId: next?.item.id });
    if (next) reveal(next);
  }
  reviewKeyHandlerRef.current = handleReviewKey;

  useEffect(() => {
    function onKeyDown(event) {
      reviewKeyHandlerRef.current?.(event);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (!uploadMode) return undefined;
    function onKeyDown(event) {
      if (event.key === "Escape") closeUploadDialog();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [uploadMode]);

  const activeDoc = documents.find((doc) => doc.id === activeId) || documents[0] || makeDraftDocument();
  activeIdRef.current = activeDoc.id;
  documentsRef.current = documents;
  recognizeOptionsRef.current = {
    enableRaner,
    enableOcr,
    entityTypes,
    extraRuleIds,
    pdfRedactionMode,
  };
  const activeJob = docJobs[activeDoc.id] || null;
  const activeJobPaused = activeJob?.status === "paused";
  const recognizeBusy = recognizingIds.has(activeDoc.id) && !activeJobPaused;
  const recognizeCount = recognizingIds.size;
  const sourceText = activeDoc.sourceText || "";
  const redactedText = activeDoc.redactedText || "";
  const redactionMap = activeDoc.redactionMap;
  const selectedId = activeDoc.selectedId;
  const sourceMode = activeDoc.sourceMode || "edit";
  const highlightReady = Boolean(redactionMap) && !recognizeBusy && !activeJobPaused;
  const showUploadOverlay = Boolean(uploadBusy) && (!activeDoc.id || activeDoc.isDraft || activeDoc.id === "draft");
  const sourceFile = activeDoc.sourceFile;
  const isRestorePreview = sourceFile?.type === "restore-preview";
  const parentNameMap = useMemo(
    () => Object.fromEntries(documents.filter((doc) => !doc.isDraft).map((doc) => [doc.id, doc.name])),
    [documents]
  );
  const activeFileAddressHint = fileAddressHint(activeDoc, parentNameMap) || sourceName;
  useEffect(() => {
    function clampSidesToViewport() {
      const total = workspaceRef.current?.clientWidth || window.innerWidth;
      if (!total) return;
      const rightShown = rightOpen;
      const resizers = (leftOpen ? 12 : 0) + (rightShown ? 12 : 0);
      const budget = Math.max(0, total - MAIN_MIN_WIDTH - resizers);
      setSideWidths((current) => {
        let nextLeft = current.left;
        let nextRight = current.right;
        const used = (leftOpen ? nextLeft : 0) + (rightShown ? nextRight : 0);
        if (used <= budget) return current;
        let overflow = used - budget;
        if (rightShown && nextRight > SIDE_WIDTHS.right.min) {
          const shrinkRight = Math.min(overflow, nextRight - SIDE_WIDTHS.right.min);
          nextRight = Math.round(nextRight - shrinkRight);
          overflow -= shrinkRight;
        }
        if (overflow > 0 && leftOpen && nextLeft > SIDE_WIDTHS.left.min) {
          const shrinkLeft = Math.min(overflow, nextLeft - SIDE_WIDTHS.left.min);
          nextLeft = Math.round(nextLeft - shrinkLeft);
        }
        if (nextLeft === current.left && nextRight === current.right) return current;
        return { left: nextLeft, right: nextRight };
      });
    }
    clampSidesToViewport();
    window.addEventListener("resize", clampSidesToViewport);
    return () => window.removeEventListener("resize", clampSidesToViewport);
  }, [leftOpen, rightOpen]);
  const scratchRestore = isScratchRestore(activeDoc);
  const paneView =
    activeDoc.paneView
    || (isRestorePreview
      ? scratchRestore && !sourceText.trim()
        ? "source"
        : "result"
      : "source");
  const viewingHighlight = (sourceMode === "review" || (isRestorePreview && !scratchRestore)) && highlightReady;
  const inlineExcelPreview = usesInlineExcelPreview(sourceFile);
  const inlineExcelHighlight = usesInlineExcelHighlights(sourceFile, viewingHighlight);
  const inlineWordHighlight = usesInlineWordHighlights(sourceFile, viewingHighlight, sourceText);
  const inlineInteractiveHighlight = inlineExcelHighlight || inlineWordHighlight;
  useEffect(() => { if (["docx","xlsx","pptx"].includes(sourceFile?.type)) warmupOfficePreview(); }, [sourceFile?.type]);
  const prefetchOffice = ["docx", "pptx"].includes(sourceFile?.type) || (sourceFile?.type === "xlsx" && !inlineExcelPreview);
  const prefetchSourceName = sourceFile?.previewName || sourceFile?.name;
  const prefetchRedactedName = sourceFile?.redactedName || sourceFile?.name;
  const prefetchSource = prefetchOffice ? sourceOfficeBytes(sourceFile, viewingHighlight) : "";
  const prefetchRedacted = prefetchOffice ? redactedOfficeBytes(sourceFile, viewingHighlight) : "";
  useEffect(() => {
    const opposite = paneView === "source"
      ? [[prefetchRedactedName, prefetchRedacted]]
      : [[prefetchSourceName, prefetchSource]];
    if (!opposite[0][1]) return undefined;
    const timer = setTimeout(() => prefetchOfficePreview(opposite), 1200);
    return () => clearTimeout(timer);
  }, [paneView, prefetchSourceName, prefetchRedactedName, prefetchSource, prefetchRedacted]);
  const autoRecognizeRef = useRef("");
  const jobMonitor = useMemo(() => createJobMonitor(postJson, getJson), []);
  const jobWatcherMounted = useRef(false);
  useEffect(() => {
    jobWatcherMounted.current = true;
    return () => { jobWatcherMounted.current = false; };
  }, []);
  const activeResumeRef = useRef(new Set());
  const [discoveryVersion, setDiscoveryVersion] = useState(0);
  const jobControlsInFlight = useRef(new Set());
  useEffect(() => {
    const reconnect = () => {
      activeResumeRef.current.clear();
      setDiscoveryVersion((v) => v + 1);
    };
    window.addEventListener("focus", reconnect);
    window.addEventListener("online", reconnect);
    return () => {
      window.removeEventListener("focus", reconnect);
      window.removeEventListener("online", reconnect);
    };
  }, []);
  useEffect(() => {
    if (!hydrated) return;
    const pending = documents.filter((doc) => doc?.id && !doc.isDraft && !doc.uploading
      && !isRestoredDoc(doc) && persistableDocId(doc.id)
      && !recognizingRef.current.has(doc.id) && !activeResumeRef.current.has(doc.id));
    pending.forEach((doc) => activeResumeRef.current.add(doc.id));
    if (!pending.length) return;
    void getJson("/api/jobs/active").then(({ items }) => {
      const byDocument = new Map(items.map((job) => [job.document_id, job]));
      const current = new Map(documentsRef.current.map((doc) => [doc.id, doc]));
      for (const doc of pending) {
        const job = byDocument.get(persistableDocId(doc.id));
        const latest = current.get(doc.id);
        if (jobWatcherMounted.current && job && latest && !recognizingRef.current.has(doc.id)
          && (latest.sourceEpoch || 0) === (doc.sourceEpoch || 0)) void observeExistingJob(latest, job);
      }
    }).catch(() => {
      for (const doc of pending) activeResumeRef.current.delete(doc.id);
    });
  }, [hydrated, discoveryVersion, documents]);
  useEffect(() => {
    const wanted = wantedDocId;
    if (!hydrated || searchParams.get("recognize") !== "1" || !wanted || activeDoc.id !== wanted) return;
    // The byte fetch starts in the same commit, so blobsPending is not set yet on the first pass.
    if (activeDoc.blobsPending || !recognitionBytesReady(sourceFile)) return;
    if (autoRecognizeRef.current === wanted || !canAutoRecognize(activeDoc)) return;
    autoRecognizeRef.current = wanted;
    void startRecognize(activeDoc);
  }, [hydrated, activeDoc.id, activeDoc.blobsPending, sourceFile?.originalBase64, sourceFile?.ocrPdfBase64, sourceFile?.blobUrls?.originalBase64, wantedDocId, searchParams]);
  useEffect(() => {
    if (!hydrated || activeDoc.blobsPending || !viewingHighlight || inlineInteractiveHighlight || !officeHighlightsMissing(sourceFile) || sourceFile?.previewPending || sourceFile?.previewRefreshError) return;
    const key = `${activeDoc.id}:${Number(redactionMap?.review_revision) || 0}`;
    if (highlightAutoAttemptedRef.current.has(key)) return;
    highlightAutoAttemptedRef.current.add(key);
    ensureOfficeHighlights(activeDoc, { activate: true, quiet: true });
  }, [
    hydrated,
    activeDoc.id,
    activeDoc.blobsPending,
    sourceMode,
    sourceFile?.type,
    sourceFile?.originalBase64,
    sourceFile?.highlightOriginalBase64,
    sourceFile?.highlightRedactedBase64,
    sourceFile?.highlightVersion,
    sourceFile?.previewPending,
    sourceFile?.previewRefreshError,
    redactionMap?.review_revision,
    inlineInteractiveHighlight,
  ]);
  const exported = activeDoc.exported || { redacted: false, map: false, report: false };
  const excelView = activeDoc.excelView || { zoom: 1, fit: true, scrollLeft: 0, scrollTop: 0, scrollRatioX: 0, scrollRatioY: 0, sheetIndex: 0 };
  const activeJobProgress = activeJob?.progressView || null;
  const jobRunning = ["queued", "running", "pausing", "paused", "cancelling"].includes(activeJob?.status);

  const excelLoadState = useExcelSheetLoader(
    activeDoc,
    hydrated && Boolean(activeId) && !activeDoc.isDraft && !activeDoc.uploading && persistableDocId(activeId),
    patchDocument,
  );

  useEffect(() => {
    const docId = activeId;
    const resume = pendingPollRef.current.get(docId);
    if (!docId || !resume || pollingRef.current.has(docId)) return undefined;
    void resume().catch((error) => {
      if (!error || error.detached) return;
      reportRecognitionFailure(docId, error);
      recognitionBaseRevisionRef.current.delete(docId);
      markRecognizing(docId, false);
    });
    return undefined;
  }, [activeId, docJobs]);
  const fileDocs = documents.filter((doc) => !doc.isDraft);
  const redactedDocs = fileDocs.filter((doc) => !isRestoredDoc(doc));
  const restoredDocs = fileDocs.filter((doc) => isRestoredDoc(doc));
  const redactQueue = summarizeQueue(redactedDocs, recognizingIds, docJobs);
  useEffect(() => {
    reportActivity(redactQueue);
  }, [redactQueue.uploading, redactQueue.recognizing, redactQueue.paused, redactQueue.review, redactQueue.done, redactQueue.pending, reportActivity]);

  function persistableWorkspace(doc) {
    const sourceFile = doc.sourceFile ? { ...doc.sourceFile } : undefined;
    if (sourceFile) {
      delete sourceFile.originalBase64;
      delete sourceFile.redactedBase64;
      delete sourceFile.restoredBase64;
      delete sourceFile.restoreInputBase64;
      delete sourceFile.previewBase64;
      delete sourceFile.ocrPdfBase64;
      delete sourceFile.previewPdf;
      delete sourceFile.redactedPreviewPdf;
      delete sourceFile.highlightOriginalBase64;
      delete sourceFile.highlightRedactedBase64;
      delete sourceFile.previewHtml;
      delete sourceFile.redactedPreviewHtml;
      delete sourceFile.workbook;
      delete sourceFile.redactedWorkbook;
      delete sourceFile.previewPending;
      delete sourceFile.previewRefreshError;
      delete sourceFile.blobUrls;
      delete sourceFile.storagePath;
    }
    const { excelView: _excelView, blobsPending: _blobsPending, paneView: _paneView, editingText: _editingText, recognitionError, ...rest } = doc;
    const workspace = { ...rest, sourceFile };
    if (!doc.redactionMap && recognitionError) workspace.recognitionError = recognitionError;
    return workspace;
  }

  const failedSaveIdsRef = useRef(new Set());
  const [saveFailures, setSaveFailures] = useState({});

  function recoverWorkspace(row, disk) {
    const recovered = normalizeDocument({ ...disk, ...row.workspace,
      sourceFile: { ...disk?.sourceFile, ...row.workspace.sourceFile } });
    const error = saveJournal.restore(row, recovered, disk);
    const owed = pickBlobs(row.workspace.sourceFile);
    if (Object.keys(owed).length) pendingUploadsRef.current[row.id] = owed;
    failedSaveIdsRef.current.add(row.id);
    persistLatestRef.current[row.id] = recovered;
    if (error) lastSaveErrorRef.current[row.id] = error;
    persistWorkspace(recovered, { immediate: true });
    return recovered;
  }

  async function adoptStoredWorkspace(id) {
    const pending = persistLatestRef.current[id];
    if (!pending || !(await askConfirm({ title: `核对「${pending.name || "未命名文件"}」的保存冲突`,
      message: "采用已保存版本会放弃此窗口中该文件的待保存修订。", confirmText: "采用已保存版本",
      cancelText: "保留本次修订", tone: "warning" }))) return;
    try {
      await persistRunner.idle(id);
      const disk = await getJson(documentBytesUrl(id, pending.sourceFile)).catch((error) => {
        if (error.status === 404) return null;
        throw error;
      });
      if (persistLatestRef.current[id] !== pending) return;
      await saveJournal.discard(id);
      delete persistLatestRef.current[id];
      delete pendingUploadsRef.current[id];
      failedSaveIdsRef.current.delete(id);
      delete lastSaveErrorRef.current[id];
      setSaveFailures((current) => { const next = { ...current }; delete next[id]; return next; });
      clearUndoHistory(id);
      blobRequestsRef.current.delete(id);
      toast({ id: `save-${id}`, dismiss: true });
      const [remaining] = await saveJournal.load(id);
      const selected = remaining ? recoverWorkspace(remaining, disk) : disk ? normalizeDocument(disk) : null;
      setDocuments((current) => selected ? current.map((doc) => doc.id === id ? selected : doc)
        : current.filter((doc) => doc.id !== id));
    } catch (error) { toast({ message: error.message || "无法读取已保存版本", tone: "warning" }); }
  }

  function persistWorkspace(doc, { immediate = false } = {}) {
    if (!doc?.id || doc.isDraft || doc.uploading || String(doc.id).startsWith("doc_") || String(doc.id).startsWith("uploading_")) return;
    persistLatestRef.current[doc.id] = doc;
    const workspace = persistableWorkspace(doc);
    const currentOwed = pendingUploadsRef.current[doc.id];
    if (currentOwed) workspace.sourceFile = { ...(workspace.sourceFile || {}), ...currentOwed };
    saveJournal.edit(doc, workspace);
    const flush = (stageOnly = false) =>
      persistRunner.run(doc.id, () => {
        const latest = persistLatestRef.current[doc.id];
        if (!latest) return undefined;
        if (!stageOnly) invalidateDocumentList();
        const owed = pendingUploadsRef.current[latest.id];
        const conflict = lastSaveErrorRef.current[latest.id];
        return (conflict?.status === 409 ? Promise.reject(conflict) : saveJournal.save(latest, stageOnly))
          .then((saved) => {
            if (stageOnly || !saved) return;
            if (latest !== persistLatestRef.current[latest.id]) return saved;
            delete persistLatestRef.current[latest.id];
            if (failedSaveIdsRef.current.delete(latest.id)) {
              setSaveFailures((current) => { const next = { ...current }; delete next[latest.id]; return next; });
              toast({ id: `save-${latest.id}`, dismiss: true });
            }
            delete lastSaveErrorRef.current[latest.id];
            if (pendingUploadsRef.current[latest.id] === owed) delete pendingUploadsRef.current[latest.id];
            return saved;
          })
          .catch((err) => {
            failedSaveIdsRef.current.add(latest.id);
            lastSaveErrorRef.current[latest.id] = err;
            const name = latest.name || latest.sourceFile?.name || "未命名文件";
            const message = String(err.message || "保存失败").replace(/[。．.]+$/, "");
            const retention = saveJournal.remote(latest.id) ? "服务器已暂存修订。"
              : saveJournal.durable(latest.id) ? "此浏览器已保留修订，其他设备尚未收到。"
              : "请保持此标签页开启。";
            setSaveFailures((current) => ({ ...current, [latest.id]: { name, message } }));
            toast({ id: `save-${latest.id}`, message: `「${name}」自动保存失败：${message}。${retention}保存完成前无法导出此文件。`,
              tone: "warning", duration: 0, actionLabel: err.status === 409 ? "核对冲突" : "重试保存",
              onAction: () => {
                if (err.status === 409) return adoptStoredWorkspace(latest.id);
                const pending = persistLatestRef.current[latest.id];
                if (pending) persistWorkspace(pending, { immediate: true });
              } });
            throw err;
          });
      });
    window.clearTimeout(persistTimersRef.current[doc.id]);
    delete persistTimersRef.current[doc.id];
    if (immediate) {
      flush();
      return;
    }
    flush(true);
    persistTimersRef.current[doc.id] = window.setTimeout(() => {
      delete persistTimersRef.current[doc.id];
      flush();
    }, 1500);
  }

  useEffect(() => {
    function onOnline() {
      const pendingIds = [...failedSaveIdsRef.current];
      for (const docId of pendingIds) {
        const latest = persistLatestRef.current[docId];
        if (latest) persistWorkspace(latest, { immediate: true });
      }
    }
    function beforeUnload(event) {
      if (Object.keys(persistLatestRef.current).some((id) => !saveJournal.durable(id))) {
        event.preventDefault();
        event.returnValue = "";
      }
    }
    window.addEventListener("beforeunload", beforeUnload);
    window.addEventListener("online", onOnline);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      window.removeEventListener("online", onOnline);
    };
  }, []);

  function patchDocument(docId, patchOrFn, options = {}) {
    setDocuments((current) =>
      current.map((doc) => {
        if (doc.id !== docId) return doc;
        const patch = typeof patchOrFn === "function" ? patchOrFn(doc) : patchOrFn;
        if (!patch || patch === doc) return doc;
        const next = { ...doc, ...patch };
        if (options.persist !== false) persistWorkspace(next, { immediate: options.immediate });
        return next;
      })
    );
  }

  function patchActive(patchOrFn, options) {
    patchDocument(activeDoc.id, patchOrFn, options);
  }

  function defaultSelectionFallbacks() {
    return {
      entityTypes: loadEntityTypes(),
      extraRuleIds: loadExtraRuleIds(),
      sealRegionEnabled: loadSealRegionEnabled(),
      signatureRegionEnabled: loadSignatureRegionEnabled(),
      qrcodeRegionEnabled: loadQrcodeRegionEnabled(),
      logoRegionEnabled: loadLogoRegionEnabled(),
    };
  }

  function docSelectionFor(doc) {
    return resolveDocumentSelection(doc, defaultSelectionFallbacks());
  }

  function syncActiveSelectionState(selection) {
    if (!selection) return;
    if (Array.isArray(selection.entityTypes)) setEntityTypes([...selection.entityTypes]);
    if (Array.isArray(selection.extraRuleIds)) setExtraRuleIds([...selection.extraRuleIds]);
    if (typeof selection.sealRegionEnabled === "boolean") setSealRegionEnabled(selection.sealRegionEnabled);
    if (typeof selection.signatureRegionEnabled === "boolean") setSignatureRegionEnabled(selection.signatureRegionEnabled);
    if (typeof selection.qrcodeRegionEnabled === "boolean") setQrcodeRegionEnabled(selection.qrcodeRegionEnabled);
    if (typeof selection.logoRegionEnabled === "boolean") setLogoRegionEnabled(selection.logoRegionEnabled);
  }

  function pushUndoSnapshot(docId, entry, options = {}) {
    if (!docId || !entry) return;
    undoHistoryRef.current.push(docId, entry, options);
    setHistoryTick((n) => n + 1);
  }

  function popUndoSnapshot(docId) {
    const popped = undoHistoryRef.current.pop(docId);
    setHistoryTick((n) => n + 1);
    return popped;
  }

  function clearUndoHistory(docId) {
    if (!docId) return;
    undoHistoryRef.current.clear(docId);
    setHistoryTick((n) => n + 1);
  }

  function dropUndoHistory(docId) {
    if (!docId) return;
    undoHistoryRef.current.drop(docId);
    setHistoryTick((n) => n + 1);
  }

  function captureUndoSnapshot(doc = activeDoc, label = "修改", extra = {}) {
    const targetDoc = doc || activeDoc;
    const settings = processingOptionsFor(targetDoc);
    const resolved = docSelectionFor(targetDoc);
    return {
      label,
      redactionMap: targetDoc?.redactionMap || null,
      redactedText: targetDoc?.redactedText || "",
      sourceText: targetDoc?.sourceText ?? "",
      sourceDirty: Boolean(targetDoc?.sourceDirty),
      selectedId: targetDoc?.selectedId ?? null,
      selectedRegionId: targetDoc?.id === activeIdRef.current ? selectedRegionId : "",
      entityTypes: [...resolved.entityTypes],
      processingOptions: withDocumentSelectionOptions(settings, resolved),
      processingOptionsDirty: Boolean(targetDoc?.processingOptionsDirty),
      redactionMode: normalizeRedactionMode(
        targetDoc?.sourceFile?.redactionMode
        || targetDoc?.redactionMap?.redaction_mode
        || pdfRedactionMode
      ),
      ...extra,
    };
  }

  function setSourceText(value) {
    const nextText = typeof value === "function" ? value(sourceText) : value;
    if (!isScratchRestore(activeDoc) && nextText !== sourceText) {
      const now = Date.now();
      const burst = textUndoBurstRef.current;
      if (burst.docId !== activeDoc.id || now - burst.lastAt > 1200) {
        pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, "修改原文"));
      }
      textUndoBurstRef.current = { docId: activeDoc.id, lastAt: now };
    }
    let extraPatch = {};
    if (isScratchRestore(activeDoc)) {
      if (!String(nextText || "").trim()) {
        extraPatch = {
          redactedText: "",
          redactionMap: null,
          recognitionError: "",
          sourceFile: {
            ...activeDoc.sourceFile,
            unmatchedCount: 0,
            unmatchedTokens: [],
          },
        };
      } else {
        const clientMap = collectClientRestoreMap(activeDoc);
        if (clientMap?.items?.length) {
          const optimisticRestored = restoreTextWithMap(nextText, clientMap);
          const optimisticMap = buildAppliedRestoreMap(nextText, clientMap);
          extraPatch = {
            redactedText: optimisticRestored,
            redactionMap: optimisticMap,
            recognitionError: "",
          };
        }
      }
    }
    const nextDoc = {
      ...activeDoc,
      ...extraPatch,
      sourceText: nextText,
      sourceDirty: true,
      hasRecognitionSnapshot: false,
    };
    setDocuments((current) => {
      const exists = current.some((doc) => doc.id === activeDoc.id);
      if (!exists) {
        queueMicrotask(() => setActiveId(nextDoc.id));
        return [nextDoc, ...current];
      }
      return current.map((doc) => {
        if (doc.id !== activeDoc.id) return doc;
        persistWorkspace(nextDoc);
        return nextDoc;
      });
    });
    if (isScratchRestore(nextDoc)) scheduleScratchRestore(nextDoc);
  }

  function setRedactedText(value) {
    patchActive((doc) => ({ redactedText: typeof value === "function" ? value(doc.redactedText) : value }));
  }

  function setRedactionMap(value) {
    patchActive((doc) => ({ redactionMap: typeof value === "function" ? value(doc.redactionMap) : value }));
  }

  function setSelectedId(value) {
    patchActive((doc) => ({ selectedId: typeof value === "function" ? value(doc.selectedId) : value }), { persist: false });
  }

  function setSourceMode(value) {
    patchActive((doc) => ({ sourceMode: typeof value === "function" ? value(doc.sourceMode) : value }), { persist: false });
  }

  function setSourceFile(value) {
    patchActive((doc) => {
      const nextFile = typeof value === "function" ? value(doc.sourceFile) : value;
      return {
        sourceFile: nextFile,
        name: nextFile?.name || doc.name,
        isDraft: nextFile ? false : doc.isDraft,
      };
    });
  }

  function setExported(value) {
    patchActive((doc) => ({ exported: typeof value === "function" ? value(doc.exported) : value }));
  }

  function setExcelView(value) {
    patchActive((doc) => {
      const next = typeof value === "function" ? value(doc.excelView) : value;
      return next === doc.excelView ? doc : { excelView: next };
    }, { persist: false });
  }

  const mapItems = redactionMap?.items || [];
  const mapRegions = useMemo(
    () => dedupNestedStampRegions(redactionMap?.regions || []),
    [redactionMap?.regions]
  );
  const regionUnconfirmed = mapRegions.filter((region) => !region.confirmed).length;
  const activePdfMode = normalizeRedactionMode(sourceFile?.redactionMode || redactionMap?.redaction_mode || pdfRedactionMode);
  // What the redacted pane shows for text, Word and Excel: the mask instead of the token.
  const shownMapItems = useMemo(() => renderedItems(mapItems, activePdfMode), [mapItems, activePdfMode]);
  const activeProcessingOptions = processingOptionsFor(activeDoc);
  useEffect(() => {
    const settings = processingOptionsFor(activeDoc);
    const resolved = docSelectionFor(activeDoc);
    syncActiveSelectionState(resolved);
    setEntityTypeOpen(false);
    setPdfModeOpen(false);
    setProcessingOptionsOpen(false);
    exportNameChoiceRef.current = { redactNames: settings.output_policy.redact_names, exportFilename: "" };
  }, [activeDoc.id, hydrated]);
  const allItems = mapItems;
  const groupedItems = useMemo(() => groupItems(allItems), [allItems]);
  const removedGroups = useMemo(() => groupItems(redactionMap?.exclusions || []), [redactionMap?.exclusions]);
  const removedRegions = redactionMap?.region_exclusions || [];
  const selectedItem = allItems.find((item) => item.id === selectedId);
  const selectedKey = selectedItem ? groupKey(selectedItem) : "";
  const typeOptions = useMemo(
    () => buildTypeOptions(regexCatalog.types, customTypes),
    [regexCatalog.types, customTypes]
  );
  const stats = redactionMap?.statistics || { total: 0 };
  const sourceName = sourceFile?.name || activeDoc.name || "未上传文本";

  const restoredDownload = restoredDownloadFor(activeDoc);
  const showRedactedPreview = showRestoredContent({ isRestorePreview, redactionMap });
  const previewKind = previewFileKind(sourceFile);
  const officePane = !isRestorePreview && !inlineWordHighlight && ["docx", "pptx"].includes(previewKind);
  const officeReviewRevision = Number(redactionMap?.review_revision) || 0;
  const officeResultStale = officePane && showRedactedPreview && Boolean(
    sourceFile?.previewPending || sourceFile?.previewRefreshError
    || (sourceFile?.renderedMapRevision != null && Number(sourceFile.renderedMapRevision) !== officeReviewRevision)
  );
  const readerKey = JSON.stringify([activeDoc.id, activeDoc.sourceVersion, activeDoc.sourceEpoch]);
  // A workspace reopened after an interrupted save can have an older artifact.
  useEffect(() => {
    if (paneView !== "result" || !officeResultStale || activeDoc.blobsPending
      || sourceFile?.previewPending || sourceFile?.previewRefreshError) return;
    scheduleRedactedPdfRefresh(redactionMap, sourceFile, activeDoc.id);
  }, [readerKey, paneView, officeResultStale, officeReviewRevision, activeDoc.blobsPending,
    sourceFile?.previewPending, sourceFile?.previewRefreshError]);
  const blobsLoading = Boolean(
    activeDoc.blobsPending
    || (!activeDoc.isDraft && !activeDoc.uploading && persistableDocId(activeDoc.id) && !hasLoadedBlobs(sourceFile))
  );
  // One document pane: the original (highlighted once recognised) or the result. A restore
  // opens on its result.
  function switchPaneView(view) {
    const currentScroller = resolveScroller(
      paneView === "source"
        ? sourceReviewRef.current || sourceEditRef.current || sourceTextRef.current
        : redactedRef.current
    );
    if (currentScroller && (currentScroller.scrollHeight || 0) > 0) {
      changeExcelScroll(readScrollMetrics(currentScroller));
    }
    setSelectionTool(null);
    setPdfPicks([]);
    patchActive({ paneView: view }, { persist: false });
    if (view === "result" && scratchRestore && String(sourceText || "").trim()) {
      void runScratchRestore(activeDoc, sourceText);
      return;
    }
    if (view === "result" && !isRestorePreview && previewKind === "text" && activeDoc.sourceDirty && canManualReredact(activeDoc)) {
      const nextDoc = { ...activeDoc, paneView: view, sourceMode: "review" };
      patchActive({ paneView: view, sourceMode: "review" }, { persist: false });
      void rerunRecognize(nextDoc);
      return;
    }
    if (view === "source" && !isRestorePreview && highlightReady && !viewingHighlight && !(previewKind === "text" && sourceMode === "edit")) {
      void openHighlightView();
    }
  }
  // 原件预览 is the highlighted original; a document left on the plain view switches over.
  useEffect(() => {
    if (paneView !== "source" || isRestorePreview || !highlightReady || viewingHighlight) return;
    if (scratchRestore || sourceFile?.scratch || (previewKind === "text" && sourceMode === "edit") || activeDoc.uploading || activeDoc.blobsPending) return;
    void openHighlightView();
  }, [activeDoc.id, paneView, highlightReady, viewingHighlight, isRestorePreview, activeDoc.blobsPending, sourceFile?.scratch, previewKind, sourceMode]);
  const originalPdfPreviewRequired = requiresOriginalPdfPreview({
    kind: previewKind,
    isRestorePreview,
    redactionMap,
  });
  const livePdfRedactionPreview = usesLivePdfRedactionPreview({
    kind: previewKind,
    isRestorePreview,
    redactionMap,
    sourceFile,
  });
  const pdfRegionPreviewCurrent = pdfRegionPreviewIsCurrent(
    sourceFile,
    redactionMap
  );
  useEffect(() => {
    if (
      !hydrated
      || activeDoc.blobsPending
      || recognizeBusy
      || isRestorePreview
      || previewKind !== "pdf"
      || !redactionMap
      || pdfRegionPreviewCurrent
      || sourceFile?.previewPending
      || sourceFile?.previewRefreshError
    ) {
      return;
    }
    const key = `${activeDoc.id}:${Number(redactionMap.review_revision) || 0}`;
    if (pdfRegionPreviewRepairRef.current.has(key)) return;
    pdfRegionPreviewRepairRef.current.add(key);
    scheduleRedactedPdfRefresh(redactionMap, sourceFile, activeDoc.id);
  }, [
    hydrated,
    activeDoc.id,
    activeDoc.blobsPending,
    recognizeBusy,
    isRestorePreview,
    previewKind,
    redactionMap,
    pdfRegionPreviewCurrent,
    sourceFile,
  ]);
  useEffect(() => {
    if (
      !hydrated
      || activeDoc.blobsPending
      || recognizeBusy
      || isRestorePreview
      || previewKind !== "pdf"
      || !redactionMap
      || !mapItems.length
      || pdfLayoutCoversItems(mapItems, redactionMap?.pdf_layout)
      || sourceFile?.previewPending
      || sourceFile?.previewRefreshError
    ) {
      return;
    }
    const key = `${activeDoc.id}:layout:${Number(redactionMap.review_revision) || 0}:${mapItems.length}`;
    if (pdfRegionPreviewRepairRef.current.has(key)) return;
    pdfRegionPreviewRepairRef.current.add(key);
    scheduleRedactedPdfRefresh(redactionMap, sourceFile, activeDoc.id);
  }, [
    hydrated,
    activeDoc.id,
    activeDoc.blobsPending,
    recognizeBusy,
    isRestorePreview,
    previewKind,
    redactionMap,
    mapItems,
    sourceFile,
  ]);
  useEffect(() => {
    if (
      !hydrated
      || activeDoc.blobsPending
      || recognizeBusy
      || isRestorePreview
      || previewKind !== "text"
      || !redactionMap
      || !sourceText
      || redactedPreviewMatchesMap(redactedText, shownMapItems)
    ) {
      return;
    }
    const key = [
      activeDoc.id,
      Number(redactionMap.review_revision) || 0,
      redactedText.length,
      activePdfMode,
      ...mapItems.map((item) => `${item.id}:${item.redacted_text}`),
    ].join("|");
    if (redactedPreviewRepairRef.current.has(key)) return;
    redactedPreviewRepairRef.current.add(key);
    let cancelled = false;
    void applyCachedRecognition(
      activeDoc,
      {
        entityTypes,
        extraRuleIds,
        sealRegionEnabled,
        signatureRegionEnabled,
        qrcodeRegionEnabled,
        logoRegionEnabled,
      },
      { quiet: true }
    ).then((reused) => {
      if (cancelled || reused) return;
      try {
        const repaired = redactWithItems(sourceText, mapItems, activePdfMode);
        patchDocument(
          activeDoc.id,
          { redactedText: repaired },
          { immediate: true }
        );
      } catch {
        // Invalid legacy offsets require an explicit recognition refresh.
      }
    });
    return () => {
      cancelled = true;
    };
  }, [
    hydrated,
    activeDoc.id,
    activeDoc.blobsPending,
    recognizeBusy,
    isRestorePreview,
    previewKind,
    sourceText,
    redactedText,
    redactionMap,
    mapItems,
    shownMapItems,
    activePdfMode,
    entityTypes,
    extraRuleIds,
    sealRegionEnabled,
    signatureRegionEnabled,
    qrcodeRegionEnabled,
    logoRegionEnabled,
  ]);
  usePaneScrollSync(
    [sourceTextRef, sourceEditRef, sourceReviewRef],
    [redactedRef],
    excelView,
    changeExcelScroll,
    `${activeDoc.id}:${paneView}:${previewKind}:${sourceMode}:${Number(showRedactedPreview)}:${Number(recognizeBusy)}:${sourceFile?.redactedName || ""}:${excelView.sheetIndex || 0}`
  );

  useEffect(() => {
    const file = sourceFile;
    if (!file?.needsRestorePdf || !file.restoreInputBase64 || !file.restoredBase64) return;
    const key = `${activeDoc.id}:${file.restoredName || file.name}`;
    if (restorePdfLockRef.current === key) return;
    restorePdfLockRef.current = key;
    setRestoreBusy(true);
    fillRestorePdfs(file.restoreInputName || file.name, file.restoreInputBase64, file.restoredName, file.restoredBase64, activeDoc.id).finally(() => {
      setRestoreBusy(false);
    });
  }, [activeDoc.id, sourceFile?.needsRestorePdf, sourceFile?.restoreInputBase64, sourceFile?.restoredBase64]);

  const previewSummary = useMemo(
    () => buildPreviewSummary(stats, entityLabel),
    [stats]
  );

  const docWhitelistHits = useMemo(
    () =>
      isRestorePreview
        ? []
        : whitelistHits(sourceText, whitelistEntries || [], mapItems, redactionMap?.exclusions || []),
    [sourceText, whitelistEntries, mapItems, redactionMap?.exclusions, isRestorePreview]
  );
  const docBlacklistHits = useMemo(
    () =>
      isRestorePreview
        ? []
        : blacklistHits(sourceText, blacklistEntries || [], mapItems, redactionMap?.exclusions || []),
    [sourceText, blacklistEntries, mapItems, redactionMap?.exclusions, isRestorePreview]
  );
  const previewSourceItems = useMemo(() => {
    const base =
      previewKind === "pdf" || isRestorePreview || activePdfMode === "placeholder"
        ? mapItems
        : shownMapItems;
    if (!previewFocusItem || base.some((item) => item.id === previewFocusItem.id)) {
      return base;
    }
    return [...base, previewFocusItem];
  }, [previewKind, isRestorePreview, activePdfMode, mapItems, shownMapItems, previewFocusItem]);
  const previewSourceRegions = useMemo(() => {
    if (!previewFocusRegion || mapRegions.some((r) => r.id === previewFocusRegion.id)) {
      return mapRegions;
    }
    return [...mapRegions, { ...previewFocusRegion, confirmed: false }];
  }, [mapRegions, previewFocusRegion]);
  const activeSelectionTool = useMemo(() => {
    if (!selectionTool) return null;
    if (selectionTool.mode === "region" || selectionTool.mode === "region-existing") {
      return selectionTool;
    }
    if (selectionTool.mode === "existing") {
      const item = mapItems.find((candidate) => candidate.id === selectionTool.itemId);
      const group =
        (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
        || groupedItems.find((candidate) => candidate.key === selectionTool.groupKey)
        || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], sources: [item.source], count: 1 } : null);
      if (!group) return selectionTool;
      const texts = group.originalTexts?.length ? group.originalTexts : [group.item.original_text];
      const currentType = selectionTool.type || group.item.entity_type;
      const blMatched = findMatchingBlacklistEntries(texts, currentType);
      const inBlacklist = Array.isArray(blacklistEntries)
        ? blMatched.length > 0
        : (group.sources || []).includes("blacklist") || group.item.source === "blacklist";
      const wlMatched = !inBlacklist ? findMatchingWhitelistEntries(texts, currentType) : [];
      const inWhitelist = !inBlacklist && wlMatched.length > 0;
      return {
        ...selectionTool,
        inBlacklist,
        inWhitelist,
        count: group.count || selectionTool.count || 1,
      };
    }
    if (selectionTool.text) {
      const currentType = selectionTool.type;
      const blMatched = findMatchingBlacklistEntries([selectionTool.text], currentType);
      const inBlacklist = blMatched.length > 0;
      const wlMatched = !inBlacklist ? findMatchingWhitelistEntries([selectionTool.text], currentType) : [];
      const inWhitelist = !inBlacklist && wlMatched.length > 0;
      return {
        ...selectionTool,
        inBlacklist,
        inWhitelist,
      };
    }
    return selectionTool;
  }, [selectionTool, mapItems, groupedItems, blacklistEntries, whitelistEntries]);

  const prevDictStateRef = useRef(null);
  useEffect(() => {
    if (!Array.isArray(blacklistEntries) || !Array.isArray(whitelistEntries)) return;
    const currBl = new Map();
    for (const entry of blacklistEntries) {
      if (entry && entry.enabled !== false && entry.value) {
        const key = compactWhitelistText(entry.value) || foldWhitelistText(entry.value);
        if (key) currBl.set(key, entry);
      }
    }
    const currWl = new Map();
    for (const entry of whitelistEntries) {
      if (entry && entry.enabled !== false && entry.value) {
        const key = compactWhitelistText(entry.value) || foldWhitelistText(entry.value);
        if (key) currWl.set(key, entry);
      }
    }
    if (!prevDictStateRef.current) {
      prevDictStateRef.current = { docId: activeDoc.id, bl: currBl, wl: currWl };
      return;
    }
    const prev = prevDictStateRef.current;
    prevDictStateRef.current = { docId: activeDoc.id, bl: currBl, wl: currWl };
    if (prev.docId !== activeDoc.id || !redactionMap || isRestorePreview || recognizeBusy) {
      return;
    }

    const addedBl = [];
    for (const [key, entry] of currBl.entries()) {
      if (!prev.bl.has(key)) addedBl.push(entry);
    }
    const removedBl = [];
    for (const [key, entry] of prev.bl.entries()) {
      if (!currBl.has(key)) removedBl.push(entry);
    }
    const addedWl = [];
    for (const [key, entry] of currWl.entries()) {
      if (!prev.wl.has(key)) addedWl.push(entry);
    }
    if (!addedBl.length && !removedBl.length && !addedWl.length) return;

    let nextItems = [...mapItems];
    let nextExclusions = [...(redactionMap.exclusions || [])];
    let changed = false;

    // 1. Newly enabled whitelist entries: unredact matching items unless explicitly overridden in this file
    if (addedWl.length) {
      const toExclude = nextItems.filter(
        (item) =>
          !item.whitelist_override &&
          addedWl.some((entry) => matchesDictionaryValue(item.original_text, entry.value))
      );
      if (toExclude.length) {
        const excludeIds = new Set(toExclude.map((item) => item.id));
        nextItems = nextItems.filter((item) => !excludeIds.has(item.id));
        nextExclusions = [
          ...nextExclusions,
          ...toExclude.map((item) => ({
            ...item,
            source: item.source === "blacklist" ? "manual" : item.source,
            blacklist_override: false,
          })),
        ];
        changed = true;
      }
    }

    // 2. Newly removed/disabled blacklist entries: unredact blacklist-forced items (unless already handled)
    if (removedBl.length) {
      const toUnredact = nextItems.filter(
        (item) =>
          item.source === "blacklist" &&
          removedBl.some((entry) => matchesDictionaryValue(item.original_text, entry.value))
      );
      if (toUnredact.length) {
        const unredactIds = new Set(toUnredact.map((item) => item.id));
        nextItems = nextItems.filter((item) => !unredactIds.has(item.id));
        nextExclusions = [
          ...nextExclusions,
          ...toUnredact.map((item) => ({ ...item, source: "manual", blacklist_override: false })),
        ];
        changed = true;
      }
      const cleanedExc = nextExclusions.map((item) =>
        item.source === "blacklist" &&
        removedBl.some((entry) => matchesDictionaryValue(item.original_text, entry.value))
          ? { ...item, source: "manual", blacklist_override: false }
          : item
      );
      if (cleanedExc.some((item, i) => item !== nextExclusions[i])) {
        nextExclusions = cleanedExc;
        changed = true;
      }
    }

    // 3. Newly enabled blacklist entries: restore non-overridden exclusions and add uncovered occurrences
    if (addedBl.length) {
      for (const entry of addedBl) {
        const entityType = entry.entity_type || "PERSON";
        const customSpec = customTypes.find((item) => item.code === entityType);
        const typeLabel = customSpec?.name || entityLabel(entityType);

        // Update existing matching items in nextItems
        nextItems = nextItems.map((item) => {
          if (matchesDictionaryValue(item.original_text, entry.value) && item.source !== "blacklist") {
            changed = true;
            return { ...item, source: "blacklist", confirmed: true };
          }
          return item;
        });

        // Restore non-overridden exclusions
        const restorable = nextExclusions.filter(
          (item) => !item.blacklist_override && matchesDictionaryValue(item.original_text, entry.value)
        );
        if (restorable.length) {
          const restorableIds = new Set(restorable.map((item) => item.id));
          nextExclusions = nextExclusions.filter((item) => !restorableIds.has(item.id));
          nextItems = [
            ...nextItems,
            ...restorable.map((item) => ({ ...item, source: "blacklist", confirmed: true })),
          ];
          changed = true;
        }

        // Add uncovered occurrences in sourceText
        if (sourceText) {
          const allOccupied = [...nextItems, ...nextExclusions.filter((item) => item.blacklist_override)];
          const ranges = occurrenceRanges(sourceText, entry.value, allOccupied);
          if (ranges.length) {
            const addedManual = buildManualItems(ranges, entityType, typeLabel, nextItems, {
              source: "blacklist",
              fieldName: customSpec?.name || "",
              customTypeId: customSpec?.id || "",
            });
            if (addedManual.length) {
              nextItems = [...nextItems, ...addedManual];
              changed = true;
            }
          }
        }
      }
    }

    if (changed) {
      updateMapItems(nextItems, nextExclusions, {}, { undoable: false });
    }
  }, [blacklistEntries, whitelistEntries, activeDoc.id]);

  const prevCustomTypesSigRef = useRef("");
  useEffect(() => {
    if (!Array.isArray(customTypes)) return;
    const sig = JSON.stringify(
      customTypes.map((t) => [t?.code, t?.name, t?.enabled !== false, t?.examples || []])
    );
    const nextKey = `${activeDoc.id}::${sig}`;
    const prev = prevCustomTypesSigRef.current;
    prevCustomTypesSigRef.current = nextKey;
    if (!prev || !prev.startsWith(`${activeDoc.id}::`) || prev === nextKey) {
      return;
    }
    if (!redactionMap || isRestorePreview || recognizeBusy) return;
    scheduleSelectionProjection(
      entityTypes,
      extraRuleIds,
      sealRegionEnabled,
      false,
      signatureRegionEnabled,
      qrcodeRegionEnabled,
      logoRegionEnabled,
      customTypes
    );
  }, [customTypes, activeDoc.id]);
  const resultCounts = useMemo(
    () => ({
      total: groupedItems.length,
      occurrences: groupedItems.reduce((sum, group) => sum + group.count, 0),
      removed: removedGroups.length + removedRegions.length,
      blacklist: docBlacklistHits.length,
      whitelist: docWhitelistHits.length,
    }),
    [groupedItems, removedGroups, removedRegions.length, docBlacklistHits, docWhitelistHits]
  );
  const checkPassed = Boolean(redactionMap) && checkedRevisions[activeDoc.id] === reviewRevision(redactionMap);

  useEffect(() => {
    const docId = reviewRevealRef.current;
    if (!docId) return;
    if (docId !== activeDoc.id) {
      reviewRevealRef.current = "";
      return;
    }
    if (!redactionMap) return;
    reviewRevealRef.current = "";
    if (resultCounts.total + mapRegions.length > 0) expandRight();
  }, [activeDoc.id, redactionMap, resultCounts, mapRegions.length]);

  const visibleGroups = useMemo(() => {
    return groupedItems.filter((group) => {
      if (!isRestorePreview && resultView !== "all") return false;

      const query = searchText.trim().toLowerCase();
      if (!query) return true;

      return [
        describeGroup(group),
        describeSource(group),
        group.item.original_text,
        group.item.redacted_text,
        entityLabel(group.item.entity_type),
        ...group.originalTexts,
      ]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(query));
    });
  }, [groupedItems, searchText, resultView, isRestorePreview]);

  const visibleRegions = useMemo(
    () => (!isRestorePreview && resultView === "all" ? filterRegionsForResults(mapRegions, { searchText }) : []),
    [mapRegions, searchText, resultView, isRestorePreview]
  );

  const visibleRemoved = useMemo(() => {
    const query = searchText.trim().toLowerCase();
    return removedGroups.filter(
      (group) =>
        !query
        || entityLabel(group.item.entity_type).toLowerCase().includes(query)
        || group.originalTexts.some((text) => String(text).toLowerCase().includes(query))
    );
  }, [removedGroups, searchText]);

  const visibleRemovedByType = useMemo(() => {
    const result = new Map();
    visibleRemoved.forEach((group) => {
      const type = group.item.entity_type;
      if (!result.has(type)) result.set(type, { type, label: entityLabel(type), groups: [] });
      result.get(type).groups.push(group);
    });
    return [...result.values()];
  }, [visibleRemoved]);

  const visibleRemovedRegions = useMemo(
    () => filterRegionsForResults(removedRegions, { searchText }),
    [removedRegions, searchText]
  );

  const visibleWhitelist = useMemo(() => {
    const query = searchText.trim().toLowerCase();
    return docWhitelistHits.filter((hit) => !query || String(hit.entry.value).toLowerCase().includes(query));
  }, [docWhitelistHits, searchText]);

  const visibleBlacklist = useMemo(() => {
    const query = searchText.trim().toLowerCase();
    return docBlacklistHits.filter(
      (hit) =>
        !query ||
        String(hit.entry.value).toLowerCase().includes(query) ||
        String(hit.entry.field_name || entityLabel(hit.entry.entity_type || "PERSON")).toLowerCase().includes(query)
    );
  }, [docBlacklistHits, searchText]);

  const visibleByType = useMemo(() => {
    const result = new Map();
    visibleGroups.forEach((group) => {
      const type = group.item.entity_type;
      if (!result.has(type)) result.set(type, { type, label: entityLabel(type), groups: [] });
      result.get(type).groups.push(group);
    });
    return [...result.values()];
  }, [visibleGroups]);

  useEffect(() => {
    const pending = pendingResultRevealRef.current;
    if (!pending || !rightOpen) return undefined;
    const frame = window.requestAnimationFrame(() => {
      if (pending.kind === "region") revealResultRegion(pending.id);
      else revealResultItem(pending.id);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [
    rightOpen,
    rightMount,
    selectedId,
    selectedRegionId,
    visibleGroups,
    visibleRegions,
    collapsedTypes,
  ]);

  function addLog(message) {
    setLogs((current) => [`${new Date().toLocaleTimeString()} ${message}`, ...current].slice(0, 6));
  }

  function resetExports() {
    setExported({ redacted: false, map: false, report: false });
  }

  function applyResult(payload, docId = activeDoc.id) {
    if (!selectionProjectionMetaRef.current.has(docId)) {
      clearUndoHistory(docId);
    }
    const serverPersisted = Boolean(payload?.document_id && payload.document_id === docId);
    patchDocument(docId, (doc) => ({ ...recognitionMapPatch(payload, doc), processingOptionsDirty: false }), { persist: !serverPersisted });
    if (payload.redaction_map) {
      scheduleLexiconSync(payload.redaction_map);
    }
    if (payload.lexicon) {
      setLexiconInfo(payload.lexicon);
    }
  }

  function recognitionMapPatch(payload, doc, baseRevision) {
    return recognitionReviewPatch(doc, payload, baseRevision);
  }

  function collectClientRestoreMap(doc = activeDoc) {
    const parent = doc?.parent_id ? documentsRef.current.find((item) => item.id === doc.parent_id) : null;
    const fallback = restoreSource();
    const primarySources = [
      restoreMapForOpenDoc(parent),
      fallback?.map,
      doc?.redactionMap,
    ].filter(
      (m) =>
        m
        && Array.isArray(m.items)
        && m.items.length > 0
        && m.restorable !== false
        && m.redaction_mode !== "black_box"
        && m.redaction_mode !== "asterisk"
    );
    const secondarySources = documentsRef.current
      .filter(
        (item) =>
          item
          && !isRestoredDoc(item)
          && item.redactionMap?.items?.length
          && item.redactionMap.restorable !== false
          && item.redactionMap?.redaction_mode !== "black_box"
          && item.redactionMap?.redaction_mode !== "asterisk"
      )
      .map((item) => item.redactionMap);
    const sources = [...primarySources, ...secondarySources];
    if (!sources.length) return null;
    const primaryTokenValues = new Map();
    for (const src of primarySources) {
      for (const item of src.items) {
        if (!item?.redacted_text || !item?.original_text) continue;
        if (!primaryTokenValues.has(item.redacted_text)) {
          primaryTokenValues.set(item.redacted_text, String(item.original_text).replace(/\s+/g, ""));
        }
      }
    }
    const seen = new Set();
    const mergedItems = [];
    for (const src of sources) {
      for (const item of src.items) {
        if (!item?.redacted_text || !item?.original_text) continue;
        const primaryNorm = primaryTokenValues.get(item.redacted_text);
        if (primaryNorm && String(item.original_text).replace(/\s+/g, "") !== primaryNorm) {
          continue;
        }
        const key = `${item.redacted_text}=>${item.original_text}`;
        if (seen.has(key)) continue;
        seen.add(key);
        mergedItems.push(item);
      }
    }
    if (!mergedItems.length) return null;
    return { ...(sources[0] || {}), items: mergedItems, redaction_mode: "placeholder" };
  }

  function currentRestoreMap(doc = activeDoc) {
    let map;
    if (isScratchRestore(doc)) {
      map = collectClientRestoreMap(doc);
      if (!map && (lexiconInfo?.count || 0) > 0) {
        return { items: doc?.redactionMap?.items || [], redaction_mode: "placeholder" };
      }
    } else {
      map = restoreMapForOpenDoc(doc);
    }
    if (map?.redaction_mode && map.redaction_mode !== "placeholder") return null;
    if (map?.restorable === false) return null;
    if (map?.regions?.some((region) => region.confirmed) && !(map?.items || []).length) return null;
    return map;
  }

  async function persistPastedText(text, doc) {
    const filename = `${String(doc?.name || "粘贴文本").replace(/\.[^.]+$/, "")}.txt`;
    const file = new File([text], filename, { type: "text/plain;charset=utf-8" });
    invalidateDocumentList();
    const uploaded = normalizeDocument(await uploadFile("/api/documents/upload", file));
    const resolved = docSelectionFor(doc);
    const inheritedOptions = withDocumentSelectionOptions(processingOptionsFor(doc), resolved);
    const next = createDocument({
      ...uploaded,
      isDraft: false,
      name: filename,
      entityTypes: [...resolved.entityTypes],
      sourceFile: {
        name: filename,
        type: "text",
        pdfMeta: null,
        ...(doc?.sourceFile?.redactionMode ? { redactionMode: doc.sourceFile.redactionMode } : {}),
        processingOptions: inheritedOptions,
        ...(doc?.sourceFile?.scratch ? { scratch: true } : {}),
      },
      sourceText: text,
      sourceMode: "edit",
    });
    setDocuments((current) => [...current.filter((item) => !item.isDraft && item.id !== doc?.id && item.id !== next.id), next]);
    setActiveId(next.id);
    return next;
  }

  function markRecognizing(docId, busy) {
    if (busy) recognizingRef.current.add(docId);
    else recognizingRef.current.delete(docId);
    setRecognizingIds(new Set(recognizingRef.current));
  }

  function rememberJob(docId, job) {
    const progressView = job?.status === "done"
      ? { percent: null, detail: "正在载入处理结果…" }
      : job?.progress ? jobProgressView(job.progress) : job?.progressView || null;
    const next = { ...docJobsRef.current, [docId]: { ...job, progressView } };
    docJobsRef.current = next;
    setDocJobs(next);
  }

  function forgetJob(docId) {
    if (!docJobsRef.current[docId]) return;
    const next = { ...docJobsRef.current };
    delete next[docId];
    docJobsRef.current = next;
    setDocJobs(next);
  }

  function setJobNote(docId, message) {
    setJobNotes((current) => {
      if (!message) {
        if (!current[docId]) return current;
        const next = { ...current };
        delete next[docId];
        return next;
      }
      return { ...current, [docId]: message };
    });
  }

  function reportRecognitionFailure(docId, error) {
    const doc = documentsRef.current.find((item) => item.id === docId);
    const decision = recognitionFailureDecision({ hasMap: Boolean(doc?.redactionMap), error });
    const message = error?.message || "任务失败";
    if (decision.ongoing) {
      if (doc?.recognitionError) patchDocument(docId, { recognitionError: "" }, { persist: false });
      setJobNote(docId, "脱敏任务仍在后台处理中");
      addLog(`${doc?.name || "文件"}：脱敏任务仍在后台处理中`);
      return;
    }
    addLog(`${doc?.name || "文件"}：${message}`);
    if (decision.revertType && pendingTypeRevertRef.current?.docId === docId) {
      const previous = pendingTypeRevertRef.current;
      pendingTypeRevertRef.current = null;
      patchDocument(
        docId,
        { redactionMap: previous.redactionMap, redactedText: previous.redactedText },
        { immediate: true }
      );
    }
    if (decision.stampError) {
      patchDocument(docId, { recognitionError: message });
      setJobNote(docId, "");
      return;
    }
    if (doc?.recognitionError) patchDocument(docId, { recognitionError: "" }, { persist: false });
    if (decision.toast) setJobNote(docId, message);
  }

  async function settleTypeChange(docId) {
    await persistRunner.idle(docId);
    const error = lastSaveErrorRef.current[docId];
    if (!error) return;
    const decision = recognitionFailureDecision({ hasMap: true, error });
    if (decision.revertType && pendingTypeRevertRef.current?.docId === docId) {
      const previous = pendingTypeRevertRef.current;
      pendingTypeRevertRef.current = null;
      patchDocument(
        docId,
        { redactionMap: previous.redactionMap, redactedText: previous.redactedText },
        { immediate: true }
      );
    }
    setJobNote(docId, error.message || "任务失败");
  }

  async function observeExistingJob(doc, existing) {
    const docId = doc.id;
    if (recognizingRef.current.has(docId)) return;
    const generation = (jobGenerationRef.current[docId] || 0) + 1;
    jobGenerationRef.current[docId] = generation;
    const runToken = Symbol(docId);
    recognitionRunsRef.current.set(docId, runToken);
    const before = jobWorkspaceSnapshot(doc);
    const jobId = existing.job_id, kind = existing.kind || "";
    const current = () => jobWatcherMounted.current && jobGenerationRef.current[docId] === generation
      && recognitionRunsRef.current.get(docId) === runToken
      && documentsRef.current.some((item) => item.id === docId);
    markRecognizing(docId, true);
    rememberJob(docId, { jobId, kind, status: existing.status, priority: existing.priority, progress: existing.progress });
    try {
      const result = await followJob({
        getJson, jobId, monitor: jobMonitor, includeResult: false, shouldContinue: current,
        onUpdate: (update) => {
          if (current()) rememberJob(docId, { jobId, kind, status: update.status, priority: update.priority, progress: update.progress });
        },
      });
      if (!current() || result.status === "detached") return;
      if (result.status !== "done") throw errorFromJob(result);
      await persistRunner.idle(docId);
      const saved = normalizeDocument(await getJson(`/api/documents/${encodeURIComponent(docId)}?blobs=false&views=none`));
      if (!current()) return;
      const latest = documentsRef.current.find((item) => item.id === docId);
      const patch = completedJobWorkspacePatch(latest, saved, before, kind);
      if (!patch) return;
      blobRequestsRef.current.delete(docId);
      patchDocument(docId, (value) => completedJobWorkspacePatch(value, saved, before, kind), { persist: false });
      // Only the selected file needs binary hydration now. Inactive files use
      // the same loader when selected; old result bytes have been invalidated.
      if (activeIdRef.current === docId && !hasLoadedBlobs(patch.sourceFile)) {
        const full = await getJson(documentBytesUrl(docId, patch.sourceFile, { grids: false }));
        if (!current()) return;
        patchDocument(docId, (value) =>
          (value.sourceEpoch || 0) !== before.sourceEpoch
          || reviewRevision(value.redactionMap) !== reviewRevision(saved.redactionMap) ? null : ({
            sourceFile: mergeBlobs(value.sourceFile, pickBlobs(full?.sourceFile)),
          }), { persist: false });
      }
      addLog(`${doc.name || "文件"}：后台任务已完成`);
    } catch (error) {
      if (current() && !error?.detached) reportRecognitionFailure(docId, error);
    } finally {
      if (current()) {
        forgetJob(docId);
        recognitionRunsRef.current.delete(docId);
        recognitionBaseRevisionRef.current.delete(docId);
        markRecognizing(docId, false);
      }
    }
  }

  async function runHeavyJob(docId, kind, payload, { onDone } = {}) {
    const documentId = payload?.document_id || persistableDocId(docId) || docId;
    const generation = (jobGenerationRef.current[docId] || 0) + 1;
    jobGenerationRef.current[docId] = generation;
    const started = await startJob({ postJson, kind, documentId, payload, priority: activeIdRef.current === docId ? "foreground" : "normal" });
    if (jobGenerationRef.current[docId] !== generation) return null;
    const jobId = started?.job_id;
    if (!jobId) throw new Error("任务没有返回编号");
    rememberJob(docId, {
      jobId,
      kind,
      status: started.status || "queued",
      progress: { message: "排队中" },
    });
    const run = async (applyOnDone = false) => {
      if (pollingRef.current.get(docId) === generation) return null;
      pollingRef.current.set(docId, generation);
      try {
        const snapshot = await followJob({
          getJson,
          jobId,
          monitor: jobMonitor,
          // Background files must settle too; selection only controls the pane.
          shouldContinue: () => jobWatcherMounted.current && jobGenerationRef.current[docId] === generation,
          onUpdate: (update) => {
            if (jobGenerationRef.current[docId] !== generation) return;
            rememberJob(docId, {
              jobId,
              kind,
              status: update?.status || "running",
              priority: update?.priority,
              progress: update?.progress || null,
            });
          },
        });
        if (!snapshot || snapshot.status === "detached" || jobGenerationRef.current[docId] !== generation) return null;
        if (snapshot.status === "done") {
          forgetJob(docId);
          pendingPollRef.current.delete(docId);
          const result = snapshot.result ?? {};
          if (applyOnDone && onDone) await onDone(result);
          if (applyOnDone) {
            recognitionBaseRevisionRef.current.delete(docId);
            markRecognizing(docId, false);
          }
          return result;
        }
        forgetJob(docId);
        pendingPollRef.current.delete(docId);
        if (applyOnDone) {
          recognitionBaseRevisionRef.current.delete(docId);
          markRecognizing(docId, false);
        }
        throw errorFromJob(snapshot);
      } finally {
        if (pollingRef.current.get(docId) === generation) pollingRef.current.delete(docId);
      }
    };
    pendingPollRef.current.set(docId, () => run(true));
    return run(false);
  }

  async function finishHeavy(docId, kind, payload, apply) {
    const result = await runHeavyJob(docId, kind, payload, { onDone: apply });
    if (result) await apply(result);
  }

  async function controlActiveJob(action) {
    const id = activeDoc.id;
    const job = docJobsRef.current[id];
    if (!job?.jobId || jobControlsInFlight.current.has(job.jobId)) return;
    jobControlsInFlight.current.add(job.jobId);
    try {
      const result = action === "cancel" ? await cancelJob(postJson, job.jobId)
        : await postJson(`/api/jobs/${encodeURIComponent(job.jobId)}/${action}`, {});
      if (docJobsRef.current[id]?.jobId !== job.jobId) return;
      jobMonitor.acceptControl(job.jobId, result);
      if (result.status === "cancelled") {
        const hadPreviousResult = Boolean(documentsRef.current.find((doc) => doc.id === id)?.redactionMap);
        jobGenerationRef.current[id] = (jobGenerationRef.current[id] || 0) + 1;
        forgetJob(id);
        pendingPollRef.current.delete(id);
        recognitionRunsRef.current.delete(id);
        recognitionBaseRevisionRef.current.delete(id);
        markRecognizing(id, false);
        const cancelMsg = hadPreviousResult ? "已取消重新脱敏，已恢复上次脱敏结果" : "这次任务已停止";
        setJobNote(id, cancelMsg);
        if (hadPreviousResult) addLog(cancelMsg);
        return;
      }
      rememberJob(id, { ...job, status: result.status, priority: result.priority, progress: result.progress });
    } catch (error) {
      if (docJobsRef.current[id]?.jobId === job.jobId) setJobNote(id, error.message || "任务失败");
    } finally {
      jobControlsInFlight.current.delete(job.jobId);
    }
  }

  const cancelActiveJob = () => controlActiveJob("cancel");

  function canAutoRecognize(doc) {
    if (!doc || doc.isDraft || doc.uploading || isRestoredDoc(doc) || doc.redactionMap) return false;
    const type = doc.sourceFile?.type;
    if (type === "image") return recognizeOptions().enable_ocr;
    return Boolean(hasPdfSource(doc.sourceFile, doc.id) || String(doc.sourceText || "").trim());
  }

  function recognizeOptions() {
    const options = recognizeOptionsRef.current;
    return {
      enable_raner: options.enableRaner,
      enable_ocr: options.enableOcr,
      placeholder_style: "typed_braces",
      profile: "default",
      entity_types: (options.entityTypes?.length ? options.entityTypes : DEFAULT_ENTITY_TYPES).filter(
        (type) => !RETIRED_ENTITY_TYPES.includes(type)
      ),
      extra_rule_ids: (options.extraRuleIds || []).filter((id) => !RETIRED_EXTRA_RULES.includes(id)),
      redaction_mode: normalizeRedactionMode(options.pdfRedactionMode),
    };
  }

  function recognitionRequestOptions(overrides = {}) {
    const selected = recognizeOptions();
    const selectedEntityTypes = (
      overrides.entity_types || selected.entity_types
    ).filter((type) => !RETIRED_ENTITY_TYPES.includes(type));
    const selectedExtraRuleIds = (
      overrides.extra_rule_ids || selected.extra_rule_ids
    ).filter((id) => !RETIRED_EXTRA_RULES.includes(id));
    return {
      ...selected,
      ...overrides,
      entity_types: selectedEntityTypes,
      extra_rule_ids: selectedExtraRuleIds,
      capture_recognition_snapshot: true,
      snapshot_entity_types: [
        ...new Set([
          ...catalogTypes().map((type) => type.id),
          ...selectedEntityTypes,
        ]),
      ],
      snapshot_extra_rule_ids: [
        ...new Set([
          ...catalogRules().map((rule) => rule.id),
          ...selectedExtraRuleIds,
        ]),
      ],
    };
  }

  function myOutputDefaults() {
    try { return readOutputDefaults(window.localStorage, userScopedKey("szzz.output-defaults.v1")); }
    catch { return null; }
  }

  function processingOptionsFor(doc) {
    return documentProcessingOptions(doc, myOutputDefaults());
  }

  function saveProcessingOptions(settings, message = "设置已保存，重新脱敏后生效", undoLabel = "") {
    if (recognizeBusy || activeDoc.uploading || isRestorePreview) return false;
    try { validateProcessingOptions(settings); }
    catch (error) { toast({ message: error.message, tone: "warning" }); return false; }
    if (undoLabel) {
      pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, undoLabel));
    }
    patchDocument(activeDoc.id, (doc) => ({ sourceFile: { ...doc.sourceFile, processingOptions: settings }, processingOptionsDirty: true }), { immediate: true });
    if (message) toast({ message, tone: "success" });
    return true;
  }

  function applyLiveOutputPolicy(nextSettings, undoLabel = "修改输出方式") {
    if (recognizeBusy || activeDoc.uploading || isRestorePreview) return false;
    try { validateProcessingOptions(nextSettings); }
    catch (error) { toast({ message: error.message, tone: "warning" }); return false; }
    if (!redactionMap) {
      return saveProcessingOptions(nextSettings, "", undoLabel);
    }
    const nextItems = applyOutputPolicyToItems(redactionMap.items || [], nextSettings.output_policy);
    let nextRedactedText = redactedText;
    try {
      nextRedactedText = redactWithItems(sourceText, renderedItems(nextItems, activePdfMode), activePdfMode);
    } catch {
      nextRedactedText = redactedText;
    }
    pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, undoLabel));
    const nextMap = {
      ...redactionMap,
      items: nextItems,
      output_policy: nextSettings.output_policy,
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
    };
    patchDocument(
      activeDoc.id,
      (doc) => ({
        sourceFile: { ...doc.sourceFile, processingOptions: nextSettings },
        processingOptionsDirty: false,
        redactionMap: nextMap,
        redactedText: nextRedactedText,
        exported: { redacted: false, map: false, report: false },
      }),
      { immediate: true }
    );
    scheduleRedactedPdfRefresh(nextMap);
    return true;
  }

  function changeOutputRule(type, rule) {
    const next = processingOptionsFor(activeDoc);
    if (rule) next.output_policy.types[type] = { ...rule };
    else delete next.output_policy.types[type];
    applyLiveOutputPolicy(next, `修改「${entityLabel(type)}」输出方式`);
  }

  function changeItemOutputRule(group, rule) {
    if (!group?.item) return;
    const next = processingOptionsFor(activeDoc);
    const items = { ...(next.output_policy.items || {}) };
    const key = group.item.redacted_text || group.originalTexts?.[0] || group.item.original_text || group.item.id;
    if (!key) return;
    if (rule) items[key] = { ...rule };
    else delete items[key];
    for (const candidate of group.items || []) {
      if (candidate.id && candidate.id !== key) delete items[candidate.id];
      if (candidate.original_text && candidate.original_text !== key) delete items[candidate.original_text];
    }
    if (Object.keys(items).length) next.output_policy.items = items;
    else delete next.output_policy.items;
    applyLiveOutputPolicy(next, `修改「${group.originalTexts?.[0] || key}」输出方式`);
  }

  function saveMyOutputDefaults() {
    try {
      const key = userScopedKey("szzz.output-defaults.v1");
      if (!key) throw new Error("请先登录，再保存我的默认方式");
      const defaults = outputDefaultsFor(processingOptionsFor(activeDoc), activePdfMode);
      window.localStorage.setItem(key, JSON.stringify(defaults));
      setPdfRedactionMode(activePdfMode);
      saveRedactionMode(activePdfMode);
      toast({ message: "已设为我的默认，新文件会使用这些输出方式", tone: "success" });
    } catch (error) { toast({ message: error.message || "无法保存默认方式", tone: "warning" }); }
  }

  function restoreOutputDefaults(factory = false) {
    const defaults = factory ? { types: {}, redaction_mode: "placeholder" } : myOutputDefaults();
    if (!defaults) { toast({ message: "尚未保存我的默认方式", tone: "warning" }); return; }
    const next = processingOptionsFor(activeDoc);
    next.output_policy.types = Object.fromEntries(Object.entries(defaults.types).map(([type, rule]) => [type, { ...rule }]));
    if (factory) delete next.output_policy.items;
    if (applyLiveOutputPolicy(next, factory ? "恢复初始默认输出方式" : "载入我的默认输出方式")) {
      toast({ message: factory ? "已恢复初始默认" : "已载入我的默认", tone: "success" });
      setActivePdfRedactionMode(defaults.redaction_mode, { undoable: false });
    }
  }

  function saveUploadStoragePref(storageKey, rawValue) {
    try {
      const scoped = userScopedKey(storageKey);
      if (scoped) window.localStorage.setItem(scoped, rawValue);
    } catch {
      /* ignore */
    }
  }

  function persistUploadEntityTypes(next) {
    setUploadEntityTypes(next);
    saveUploadStoragePref(ENTITY_TYPE_STORAGE_KEY, JSON.stringify(next));
  }

  function persistUploadExtraRuleIds(next) {
    setUploadExtraRuleIds(next);
    saveUploadStoragePref(EXTRA_RULE_STORAGE_KEY, JSON.stringify(next));
  }

  function persistUploadSealRegionEnabled(next) {
    setUploadSealRegionEnabled(next);
    saveUploadStoragePref(SEAL_REGION_STORAGE_KEY, next ? "1" : "0");
  }

  function persistUploadSignatureRegionEnabled(next) {
    setUploadSignatureRegionEnabled(next);
    saveUploadStoragePref(SIGNATURE_REGION_STORAGE_KEY, next ? "1" : "0");
  }

  function persistUploadQrcodeRegionEnabled(next) {
    setUploadQrcodeRegionEnabled(next);
    saveUploadStoragePref(QRCODE_REGION_STORAGE_KEY, next ? "1" : "0");
  }

  function persistUploadLogoRegionEnabled(next) {
    setUploadLogoRegionEnabled(next);
    saveUploadStoragePref(LOGO_REGION_STORAGE_KEY, next ? "1" : "0");
  }

  function toggleUploadEntityType(type) {
    const removing = uploadEntityTypes.includes(type);
    persistUploadEntityTypes(
      removing
        ? uploadEntityTypes.filter((item) => item !== type)
        : [...uploadEntityTypes, type]
    );
  }

  function toggleUploadAllEntityTypes() {
    const ids = catalogTypes().map((type) => type.id);
    const allOn =
      selectedTypeCount(uploadEntityTypes) === ids.length
      && uploadSealRegionEnabled
      && uploadSignatureRegionEnabled
      && uploadQrcodeRegionEnabled
      && uploadLogoRegionEnabled;
    const next = allOn ? [] : ids;
    persistUploadEntityTypes(next);
    persistUploadSealRegionEnabled(!allOn);
    persistUploadSignatureRegionEnabled(!allOn);
    persistUploadQrcodeRegionEnabled(!allOn);
    persistUploadLogoRegionEnabled(!allOn);
  }

  function toggleEntityType(type) {
    const removing = entityTypes.includes(type);
    const next = removing
      ? entityTypes.filter((item) => item !== type)
      : [...entityTypes, type];
    setEntityTypes(next);
    scheduleSelectionProjection(
      next,
      extraRuleIds,
      sealRegionEnabled,
      removing,
      signatureRegionEnabled,
      qrcodeRegionEnabled,
      logoRegionEnabled,
      customTypes,
      `${removing ? "取消" : "开启"}脱敏类型「${entityLabel(type)}」`
    );
  }

  function toggleSubtype(subtypeId) {
    const token = subtypeToken(subtypeId);
    const switchingOff = !entityTypes.includes(token);
    const next = switchingOff
      ? [...entityTypes, token]
      : entityTypes.filter((item) => item !== token);
    setEntityTypes(next);
    scheduleSelectionProjection(
      next,
      extraRuleIds,
      sealRegionEnabled,
      switchingOff,
      signatureRegionEnabled,
      qrcodeRegionEnabled,
      logoRegionEnabled,
      customTypes,
      "调整字段子类型"
    );
  }

  function toggleSealRegion() {
    const next = !sealRegionEnabled;
    setSealRegionEnabled(next);
    scheduleSelectionProjection(
      entityTypes,
      extraRuleIds,
      next,
      !next,
      signatureRegionEnabled,
      qrcodeRegionEnabled,
      logoRegionEnabled,
      customTypes,
      `${next ? "开启" : "关闭"}印章识别`
    );
  }

  function toggleSignatureRegion() {
    const next = !signatureRegionEnabled;
    setSignatureRegionEnabled(next);
    scheduleSelectionProjection(
      entityTypes,
      extraRuleIds,
      sealRegionEnabled,
      !next,
      next,
      qrcodeRegionEnabled,
      logoRegionEnabled,
      customTypes,
      `${next ? "开启" : "关闭"}手写签名识别`
    );
  }

  function toggleQrcodeRegion() {
    const next = !qrcodeRegionEnabled;
    setQrcodeRegionEnabled(next);
    scheduleSelectionProjection(
      entityTypes,
      extraRuleIds,
      sealRegionEnabled,
      !next,
      signatureRegionEnabled,
      next,
      logoRegionEnabled,
      customTypes,
      `${next ? "开启" : "关闭"}二维码识别`
    );
  }

  function toggleLogoRegion() {
    const next = !logoRegionEnabled;
    setLogoRegionEnabled(next);
    scheduleSelectionProjection(
      entityTypes,
      extraRuleIds,
      sealRegionEnabled,
      !next,
      signatureRegionEnabled,
      qrcodeRegionEnabled,
      next,
      customTypes,
      `${next ? "开启" : "关闭"}Logo识别`
    );
  }

  function catalogTypes() {
    return buildCatalogTypes(regexCatalog.types, customTypes, customCategories);
  }

  function catalogTypeGroups() {
    const types = catalogTypes();
    const customGroups = [];
    for (const type of types.filter((item) => String(item.group).startsWith("custom:"))) {
      if (!customGroups.some((item) => item[0] === type.group)) {
        customGroups.push([type.group, type.groupLabel || ENTITY_TYPE_GROUPS.custom]);
      }
    }
    return [
      ...customGroups,
      ...Object.entries(ENTITY_TYPE_GROUPS).filter(([id]) => id !== "custom" && id !== "extension"),
      ["extension", ENTITY_TYPE_GROUPS.extension],
    ]
      .map(([id, label]) => ({
        id,
        label,
        types: types.filter((type) => type.group === id),
      }))
      .filter((group) => group.types.length);
  }

  function catalogRules() {
    return (regexCatalog.rules || []).filter((rule) => !RETIRED_ENTITY_TYPES.includes(rule.entity_type));
  }

  function toggleAllEntityTypes() {
    const ids = catalogTypes().map((type) => type.id);
    const allOn =
      selectedTypeCount(entityTypes) === ids.length
      && sealRegionEnabled
      && signatureRegionEnabled
      && qrcodeRegionEnabled
      && logoRegionEnabled;
    const next = allOn ? [] : ids;
    setEntityTypes(next);
    setSealRegionEnabled(!allOn);
    setSignatureRegionEnabled(!allOn);
    setQrcodeRegionEnabled(!allOn);
    setLogoRegionEnabled(!allOn);
    scheduleSelectionProjection(
      next,
      extraRuleIds,
      !allOn,
      allOn,
      !allOn,
      !allOn,
      !allOn,
      customTypes,
      allOn ? "取消全选脱敏类型" : "全选脱敏类型"
    );
  }

  function toggleExtraRule(rule) {
    const selected = extraRuleIds.includes(rule.id);
    const nextRules = selected
      ? extraRuleIds.filter((item) => item !== rule.id)
      : [...extraRuleIds, rule.id];
    let nextTypes = entityTypes;
    setExtraRuleIds(nextRules);
    if (!selected && !RETIRED_ENTITY_TYPES.includes(rule.entity_type) && !entityTypes.includes(rule.entity_type)) {
      nextTypes = [...entityTypes, rule.entity_type];
      setEntityTypes(nextTypes);
    }
    scheduleSelectionProjection(
      nextTypes,
      nextRules,
      sealRegionEnabled,
      selected,
      signatureRegionEnabled,
      qrcodeRegionEnabled,
      logoRegionEnabled,
      customTypes,
      `${selected ? "关闭" : "开启"}扩展规则「${rule.label || rule.id}」`
    );
  }

  function canManualReredact(doc) {
    if (!doc || isRestoredDoc(doc)) return false;
    const type = doc.sourceFile?.type;
    if (type === "pdf" || type === "docx" || type === "xlsx" || type === "pptx") {
      return Boolean(hasPdfSource(doc.sourceFile, doc.id) || persistableDocId(doc.id));
    }
    if (type === "image") return Boolean(doc.sourceFile?.ocrPdfBase64 || doc.sourceFile?.blobUrls?.ocrPdfBase64 || persistableDocId(doc.id));
    return Boolean(String(doc.sourceText || "").trim());
  }

  function projectMapWithCustomTypes(
    baseMap,
    docSourceText,
    nextEntityTypes,
    nextExtraRuleIds,
    nextSealRegionEnabled,
    nextSignatureRegionEnabled,
    nextQrcodeRegionEnabled,
    nextLogoRegionEnabled,
    customSpecs = customTypes
  ) {
    const filtered = mapForEntitySelection(
      baseMap,
      nextEntityTypes,
      nextExtraRuleIds,
      nextSealRegionEnabled,
      nextSignatureRegionEnabled,
      nextQrcodeRegionEnabled,
      nextLogoRegionEnabled
    );
    const specs = Array.isArray(customSpecs) ? customSpecs : [];
    const selectedSet = new Set(nextEntityTypes || []);
    const specByCode = new Map(specs.filter((s) => s && s.code).map((s) => [s.code, s]));

    let nextItems = (filtered.items || []).filter((item) => {
      const etype = String(item?.entity_type || "");
      if (!etype.startsWith("CUSTOM_") || item.source === "blacklist") return true;
      const spec = specByCode.get(etype);
      if (!spec || spec.enabled === false || !selectedSet.has(etype)) return false;
      const examples = Array.isArray(spec.examples) ? spec.examples : [];
      return examples.some((ex) => matchesDictionaryValue(item.original_text, ex));
    }).map((item) => {
      const etype = String(item?.entity_type || "");
      const spec = specByCode.get(etype);
      if (spec && item.field_name !== spec.name) {
        return { ...item, field_name: spec.name, custom_type_id: spec.id || item.custom_type_id };
      }
      return item;
    });

    const nextExclusions = (filtered.exclusions || []).filter((item) => {
      const etype = String(item?.entity_type || "");
      if (!etype.startsWith("CUSTOM_") || item.source === "blacklist") return true;
      const spec = specByCode.get(etype);
      if (!spec || spec.enabled === false || !selectedSet.has(etype)) return false;
      const examples = Array.isArray(spec.examples) ? spec.examples : [];
      return examples.some((ex) => matchesDictionaryValue(item.original_text, ex));
    });

    if (docSourceText) {
      for (const spec of specs) {
        if (!spec || spec.enabled === false || !selectedSet.has(spec.code)) continue;
        const cleanLabel = String(spec.name || spec.code).replace(/[\s{}]+/g, "").slice(0, 40) || spec.code;
        const examples = [...(spec.examples || [])].sort((a, b) => String(b).length - String(a).length);
        for (const example of examples) {
          if (!example || findMatchingWhitelistEntries([example], spec.code).length > 0) continue;
          const hasDisplaceable = nextItems.some(
            (item) =>
              item.source !== "blacklist"
              && item.entity_type !== spec.code
              && matchesDictionaryValue(item.original_text, example)
          );
          if (hasDisplaceable) {
            const usedTokens = new Set(
              nextItems
                .filter((item) => !matchesDictionaryValue(item.original_text, example))
                .map((item) => item.redacted_text)
            );
            const existingCustom = nextItems.find(
              (item) => item.entity_type === spec.code && matchesDictionaryValue(item.original_text, example)
            );
            let targetToken = existingCustom?.redacted_text || "";
            if (!targetToken) {
              let idx = nextItems.filter(
                (item) => item.entity_type === spec.code && !matchesDictionaryValue(item.original_text, example)
              ).length;
              do {
                idx += 1;
                targetToken = `{{${cleanLabel}_${String(idx).padStart(4, "0")}}}`;
              } while (usedTokens.has(targetToken));
            }
            nextItems = nextItems.map((item) =>
              item.source !== "blacklist" && matchesDictionaryValue(item.original_text, example)
                ? {
                    ...item,
                    entity_type: spec.code,
                    redacted_text: targetToken,
                    field_name: spec.name,
                    custom_type_id: spec.id || "",
                  }
                : item
            );
          }
          const ranges = occurrenceRanges(docSourceText, example, [...nextItems, ...nextExclusions]);
          if (ranges.length) {
            const added = buildManualItems(ranges, spec.code, spec.name, nextItems, {
              source: "custom-example",
              fieldName: spec.name,
              customTypeId: spec.id || "",
              confirmed: false,
            });
            if (added.length) {
              nextItems = [...nextItems, ...added];
            }
          }
        }
      }
    }

    return rebuildMap(filtered, nextItems, nextExclusions);
  }

  function scheduleSelectionProjection(
    nextEntityTypes,
    nextExtraRuleIds,
    nextSealRegionEnabled,
    reductionOnly = false,
    nextSignatureRegionEnabled = signatureRegionEnabled,
    nextQrcodeRegionEnabled = qrcodeRegionEnabled,
    nextLogoRegionEnabled = logoRegionEnabled,
    nextCustomSpecs = customTypes,
    undoLabel = "调整脱敏设置"
  ) {
    if (uploadMode) return;
    const doc = documentsRef.current.find(
      (item) => item.id === activeIdRef.current
    );
    if (!doc || isRestoredDoc(doc)) return;
    if (undoLabel) {
      pushUndoSnapshot(doc.id, captureUndoSnapshot(doc, undoLabel));
    }
    const settings = processingOptionsFor(doc);
    const nextProcessingOptions = withDocumentSelectionOptions(settings, {
      entityTypes: nextEntityTypes,
      extraRuleIds: nextExtraRuleIds,
      sealRegionEnabled: nextSealRegionEnabled,
      signatureRegionEnabled: nextSignatureRegionEnabled,
      qrcodeRegionEnabled: nextQrcodeRegionEnabled,
      logoRegionEnabled: nextLogoRegionEnabled,
    });
    patchDocument(doc.id, (current) => ({
      entityTypes: [...nextEntityTypes],
      sourceFile: { ...current.sourceFile, processingOptions: nextProcessingOptions },
    }), { immediate: true });
    if (!doc.redactionMap || !canManualReredact(doc)) return;
    selectionProjectionEpochRef.current += 1;
    selectionProjectionRef.current.pending = {
      docId: doc.id,
      epoch: selectionProjectionEpochRef.current,
      entityTypes: nextEntityTypes,
      extraRuleIds: nextExtraRuleIds,
      sealRegionEnabled: nextSealRegionEnabled,
      signatureRegionEnabled: nextSignatureRegionEnabled,
      qrcodeRegionEnabled: nextQrcodeRegionEnabled,
      logoRegionEnabled: nextLogoRegionEnabled,
      reductionOnly,
    };
    const projectedMap = projectMapWithCustomTypes(
        doc.redactionMap,
      String(doc.sourceText || ""),
        nextEntityTypes,
        nextExtraRuleIds,
        nextSealRegionEnabled,
      nextSignatureRegionEnabled,
      nextQrcodeRegionEnabled,
      nextLogoRegionEnabled,
      nextCustomSpecs
      );
      try {
      const projectedText = redactWithItems(
          String(doc.sourceText || ""),
        projectedMap.items || [],
        doc.sourceFile?.redactionMode || projectedMap.redaction_mode
        );
        patchDocument(
          doc.id,
          {
          redactionMap: projectedMap,
          redactedText: projectedText,
          selectedId: projectedMap.items?.[0]?.id || null,
            exported: { redacted: false, map: false, report: false },
          },
          { immediate: true }
        );
      } catch {
        // The server will validate stale offsets and request one real recognition.
    }
    window.clearTimeout(selectionProjectionRef.current.timer);
    selectionProjectionRef.current.timer = window.setTimeout(
      drainSelectionProjection,
      300
    );
  }

  async function drainSelectionProjection() {
    const queue = selectionProjectionRef.current;
    if (queue.running || !queue.pending) return;
    const task = queue.pending;
    queue.pending = null;
    if (task.epoch !== undefined && task.epoch !== selectionProjectionEpochRef.current) return;
    const doc = documentsRef.current.find((item) => item.id === task.docId);
    if (!doc || recognizingRef.current.has(task.docId)) {
      if (doc) queue.pending = task;
      queue.timer = window.setTimeout(drainSelectionProjection, 300);
      return;
    }
    queue.running = true;
    try {
      await persistRunner.idle(doc.id).catch(() => {});
      if (task.epoch !== undefined && task.epoch !== selectionProjectionEpochRef.current) return;
      const latestDoc = documentsRef.current.find((item) => item.id === task.docId) || doc;
      const reused = await applyCachedRecognition(latestDoc, task, { quiet: true });
      if (task.epoch !== undefined && task.epoch !== selectionProjectionEpochRef.current) return;
      if (!reused) {
        await runRecognize(latestDoc, {
          label: "识别配置已变化，正在更新一次识别快照",
          force: true,
          selection: task,
        });
      }
    } finally {
      queue.running = false;
      if (queue.pending) {
        queue.timer = window.setTimeout(drainSelectionProjection, 0);
      }
    }
  }

  async function applyReprojectPayload(doc, payload, selection, { quiet, baseRevision, isPageDocument } = {}) {
    if (!payload) return;
    if (selection?.epoch !== undefined && selection.epoch !== selectionProjectionEpochRef.current) return;
    patchDocument(
      doc.id,
      (current) => {
        const mapPatch = recognitionMapPatch(payload, current, baseRevision);
        const keptCurrent = mapPatch.redactionMap === current?.redactionMap && payload?.redaction_map && mapPatch.redactionMap !== payload.redaction_map;
        return {
          sourceText: payload.source_text ?? current.sourceText,
          redactedText: keptCurrent ? current.redactedText : (payload.redacted_text ?? ""),
          ...mapPatch,
          sourceMode: "review",
          recognitionError: "",
          exported: { redacted: false, map: false, report: false },
        };
      },
      { immediate: true }
    );
    if (payload.redaction_map) {
      scheduleLexiconSync(payload.redaction_map);
      scheduleRedactedPdfRefresh(
        payload.redaction_map,
        doc.sourceFile,
        doc.id
      );
      const wantSeal = selection.sealRegionEnabled ?? sealRegionEnabled;
      const wantSig = selection.signatureRegionEnabled ?? signatureRegionEnabled;
      const wantQr = selection.qrcodeRegionEnabled ?? qrcodeRegionEnabled;
      const wantLogo = selection.logoRegionEnabled ?? logoRegionEnabled;
      const hasAutomaticSeal = (payload.redaction_map.regions || []).some(
        (region) =>
          (region.confirmed || region.redaction_disabled)
          && isAutomaticStampRegion(region)
      );
      const hasAutomaticSig = (payload.redaction_map.regions || []).some(
        (region) =>
          (region.confirmed || region.redaction_disabled)
          && isAutomaticSignatureRegion(region)
      );
      const hasAutomaticQr = (payload.redaction_map.regions || []).some(
        (region) =>
          (region.confirmed || region.redaction_disabled)
          && isAutomaticQrcodeRegion(region)
      );
      const hasAutomaticLogo = (payload.redaction_map.regions || []).some(
        (region) =>
          (region.confirmed || region.redaction_disabled)
          && isAutomaticLogoRegion(region)
      );
      if (
        isPageDocument
        && (
          (wantSeal && !hasAutomaticSeal)
          || (wantSig && !hasAutomaticSig)
          || (wantQr && !hasAutomaticQr)
          || (wantLogo && !hasAutomaticLogo)
        )
      ) {
        await detectSealRegions({
          targetMap: payload.redaction_map,
          targetFile: doc.sourceFile,
          targetDocId: doc.id,
          includeSeals: wantSeal,
          includeSignatures: wantSig,
          includeQrcodes: wantQr,
          includeLogos: wantLogo,
        });
      }
    }
    if (!quiet) requestReviewReveal(doc.id);
    if (!quiet) addLog(`已使用首次识别结果重新生成：${doc.name}`);
  }

  async function applyCachedRecognition(doc, selection = {}, { quiet = false, resetReview = false } = {}) {
    const documentId = persistableDocId(doc?.id);
    if (!documentId) return false;
    if (!doc?.redactionMap && !doc?.hasRecognitionSnapshot) return false;
    const docSelection = docSelectionFor(doc);
    const baseRevision = reviewRevision(doc?.redactionMap);
    const options = recognitionRequestOptions({
      entity_types: selection.entityTypes || docSelection.entityTypes,
      extra_rule_ids: selection.extraRuleIds || docSelection.extraRuleIds,
    });
    const isPageDocument = ["pdf", "image", "docx", "pptx"].includes(doc.sourceFile?.type);
    const selectedMode = normalizeRedactionMode(
      doc.sourceFile?.redactionMode || doc.redactionMap?.redaction_mode || options.redaction_mode
    );
    let payload;
    try {
      payload = await runHeavyJob(doc.id, "reproject", {
        document_id: documentId,
        source_text: doc.sourceText || "",
        entity_types: options.entity_types,
        extra_rule_ids: options.extra_rule_ids,
        enable_raner: options.enable_raner,
        enable_ocr: options.enable_ocr,
        redaction_mode: selectedMode,
        seal_region_enabled:
          selection.sealRegionEnabled ?? docSelection.sealRegionEnabled,
        signature_region_enabled:
          selection.signatureRegionEnabled ?? docSelection.signatureRegionEnabled,
        qrcode_region_enabled:
          selection.qrcodeRegionEnabled ?? docSelection.qrcodeRegionEnabled,
        logo_region_enabled:
          selection.logoRegionEnabled ?? docSelection.logoRegionEnabled,
        allow_existing_map_reduction: Boolean(selection.reductionOnly),
        reset_review: Boolean(resetReview),
      }, {
        onDone: async (result) => {
          if (pendingTypeRevertRef.current?.docId === doc.id) pendingTypeRevertRef.current = null;
          await applyReprojectPayload(doc, result, selection, { quiet, baseRevision, isPageDocument, selectedMode });
        },
      });
      if (!payload) return true;
      if (pendingTypeRevertRef.current?.docId === doc.id) pendingTypeRevertRef.current = null;
      await applyReprojectPayload(doc, payload, selection, { quiet, baseRevision, isPageDocument, selectedMode });
    } catch (error) {
      if (error?.detached) return true;
      if (resetReview && isTokenConflict(error)) return false;
      if (error?.status === 409 && !isTokenConflict(error) && !isGatewayFailure(error)) return false;
      if (/重新识别一次|please recognize again/i.test(String(error?.message || ""))) return false;
      reportRecognitionFailure(doc.id, error);
      return true;
    }
    return true;
  }

  async function runRecognize(
    doc,
    { label, force = false, selection = null, resetReview = false } = {}
  ) {
    if (!doc || recognizingRef.current.has(doc.id)) return;
    if (!force && !canAutoRecognize(doc)) return;
    const runToken = Symbol(doc.id);
    recognitionRunsRef.current.set(doc.id, runToken);
    if (selection) {
      selectionProjectionMetaRef.current.set(doc.id, { runToken, epoch: selection.epoch });
    } else {
      selectionProjectionMetaRef.current.delete(doc.id);
    }
    markRecognizing(doc.id, true);
    recognitionBaseRevisionRef.current.set(doc.id, reviewRevision(doc.redactionMap));
    patchDocument(doc.id, { recognitionError: "" }, { persist: false });
    addLog(`${label}：${doc.name}`);
    try {
      const latestDoc = documentsRef.current.find((item) => item.id === doc.id) || doc;
      const file = latestDoc.sourceFile;
      const latestSourceText = latestDoc.sourceText ?? doc.sourceText;
      const docSelection = docSelectionFor(latestDoc);
      const requestOptions = recognitionRequestOptions({
        ...processingOptionsFor(latestDoc),
        entity_types: docSelection.entityTypes,
        extra_rule_ids: docSelection.extraRuleIds,
        seal_region_enabled: docSelection.sealRegionEnabled,
        signature_region_enabled: docSelection.signatureRegionEnabled,
        qrcode_region_enabled: docSelection.qrcodeRegionEnabled,
        logo_region_enabled: docSelection.logoRegionEnabled,
        redaction_mode: normalizeRedactionMode(file?.redactionMode || latestDoc.redactionMap?.redaction_mode || recognizeOptions().redaction_mode),
        ...(selection
          ? {
              entity_types: selection.entityTypes,
              extra_rule_ids: selection.extraRuleIds,
              seal_region_enabled: selection.sealRegionEnabled,
              signature_region_enabled: selection.signatureRegionEnabled,
              qrcode_region_enabled: selection.qrcodeRegionEnabled,
              logo_region_enabled: selection.logoRegionEnabled,
            }
          : {}),
        ...(resetReview ? { reset_review: true } : {}),
      });
      if (!latestDoc.sourceFile?.processingOptions?.entity_types) {
        const persistedSelection = withDocumentSelectionOptions(processingOptionsFor(latestDoc), {
          entityTypes: requestOptions.entity_types,
          extraRuleIds: requestOptions.extra_rule_ids,
          sealRegionEnabled: requestOptions.seal_region_enabled ?? docSelection.sealRegionEnabled,
          signatureRegionEnabled: requestOptions.signature_region_enabled ?? docSelection.signatureRegionEnabled,
          qrcodeRegionEnabled: requestOptions.qrcode_region_enabled ?? docSelection.qrcodeRegionEnabled,
          logoRegionEnabled: requestOptions.logo_region_enabled ?? docSelection.logoRegionEnabled,
        });
        patchDocument(doc.id, (current) => ({
          entityTypes: [...requestOptions.entity_types],
          sourceFile: { ...current.sourceFile, processingOptions: persistedSelection },
        }), { persist: false });
      }
      if (file?.type === "pdf") await recognizePdf(doc.id, file, requestOptions);
      else if (file?.type === "docx" || file?.type === "pptx") {
        await recognizeDocx(doc.id, file, requestOptions);
      }
      else if (file?.type === "image") {
        if (!requestOptions.enable_ocr) throw new Error("图片脱敏需要开启 OCR，生成的脱敏稿为 PDF。");
        const pdfFile = {
          ...file,
          type: "pdf",
          name: file.name.replace(/\.[^.]+$/, ".pdf"),
          originalBase64: file.ocrPdfBase64 || "",
          blobUrls: file.blobUrls?.ocrPdfBase64
            ? { ...file.blobUrls, originalBase64: file.blobUrls.ocrPdfBase64 }
            : file.blobUrls,
        };
        await recognizePdf(doc.id, pdfFile, requestOptions, "redact-image");
      }
      else if (file?.type === "xlsx") await recognizeXlsx(doc.id, file, requestOptions);
      else await recognizeText(doc.id, file, latestSourceText || doc.sourceText, { recognitionOptions: requestOptions });
    } catch (error) {
      if (!error?.detached && recognitionRunsRef.current.get(doc.id) === runToken) reportRecognitionFailure(doc.id, error);
    } finally {
      const job = docJobsRef.current[doc.id];
      const stillRunning = job && job.status !== "done" && job.status !== "failed" && job.status !== "cancelled";
      if (!stillRunning && recognitionRunsRef.current.get(doc.id) === runToken) {
        recognitionRunsRef.current.delete(doc.id);
        if (selectionProjectionMetaRef.current.get(doc.id)?.runToken === runToken) {
          selectionProjectionMetaRef.current.delete(doc.id);
        }
        recognitionBaseRevisionRef.current.delete(doc.id);
        markRecognizing(doc.id, false);
      }
    }
  }

  async function startRecognize(doc) {
    await runRecognize(doc, { label: "正在自动脱敏" });
  }

  async function rerunRecognize(doc) {
    const pausedJob = typeof docJobsRef !== "undefined" && docJobsRef.current?.[doc.id]?.status === "paused"
      ? docJobsRef.current[doc.id]
      : null;
    if (!canManualReredact(doc) || (recognizingRef.current.has(doc.id) && !pausedJob)) return;
    if (
      doc.redactionMap
      && !doc.sourceDirty
      && !(await askConfirm({
        title: "确定重新脱敏？",
        message: "重新脱敏将清空当前的脱敏结果和手动调整，并按当前设置重新生成。",
        confirmText: "重新脱敏",
        cancelText: "取消",
        tone: "warning",
      }))
    ) {
      return;
    }
    if (pausedJob?.jobId) {
      try {
        await cancelJob(postJson, pausedJob.jobId);
      } catch {
        // Proceed even if already cleaned up.
      }
      jobGenerationRef.current[doc.id] = (jobGenerationRef.current[doc.id] || 0) + 1;
      forgetJob(doc.id);
      pendingPollRef.current.delete(doc.id);
      recognitionRunsRef.current.delete(doc.id);
      recognitionBaseRevisionRef.current.delete(doc.id);
      markRecognizing(doc.id, false);
    }
    // Invalidate previews from the previous review before any asynchronous work.
    // A late preview response carries its old map as well as rendered bytes.
    window.clearTimeout(pdfRefreshRef.current.get(doc.id));
    pdfRefreshRef.current.delete(doc.id);
    previewRevisionRef.current.set(doc.id, (previewRevisionRef.current.get(doc.id) || 0) + 1);
    let target = doc;
    const hadConflict = Boolean(
      typeof lastSaveErrorRef !== "undefined" && lastSaveErrorRef.current?.[target.id]?.status === 409
    );
    if (doc.isDraft || !persistableDocId(doc.id)) {
      try {
        target = await persistPastedText(doc.sourceText, doc);
      } catch (error) {
        addLog(`保存后再脱敏失败：${error.message}`);
        return;
      }
    } else if (!hadConflict && (persistTimersRef.current[target.id] || target.sourceFile?.scratch)) {
      persistWorkspace(target, { immediate: true });
    } else if (persistTimersRef.current[target.id]) {
      window.clearTimeout(persistTimersRef.current[target.id]);
      delete persistTimersRef.current[target.id];
    }
    // A save may already be running after its debounce timer was removed.
    await persistRunner.idle(target.id).catch(() => {});
    if (persistTimersRef.current[target.id]) {
      window.clearTimeout(persistTimersRef.current[target.id]);
      delete persistTimersRef.current[target.id];
    }
    if (typeof persistLatestRef !== "undefined" && persistLatestRef.current) delete persistLatestRef.current[target.id];
    if (typeof failedSaveIdsRef !== "undefined" && failedSaveIdsRef.current) failedSaveIdsRef.current.delete(target.id);
    if (typeof lastSaveErrorRef !== "undefined" && lastSaveErrorRef.current) delete lastSaveErrorRef.current[target.id];
    if (typeof setSaveFailures === "function") {
      setSaveFailures((current) => {
        if (!current?.[target.id]) return current;
        const next = { ...current };
        delete next[target.id];
        return next;
      });
    }
    if (typeof toast === "function") toast({ id: `save-${target.id}`, dismiss: true });
    if (typeof saveJournal !== "undefined" && saveJournal) {
      if (typeof saveJournal.discard === "function") {
        try { await saveJournal.discard(target.id); } catch { /* ignore */ }
      } else if (typeof saveJournal.forget === "function") {
        saveJournal.forget(target.id);
      }
    }
    if (typeof clearUndoHistory === "function") clearUndoHistory(target.id);
    else undoHistoryRef.current.clear(target.id);
    setSelectionTool(null);
    setRegionEditing(false);
    setPdfPicks([]);
    setExcelPicks([]);
    // Explicit restart always detects from the source again; incremental type
    // changes can still reuse snapshots and preserve human review decisions.
    await runRecognize(target, { label: doc.redactionMap ? "正在重新脱敏" : "正在脱敏", force: true, resetReview: true });
  }

  function persistableDocId(docId) {
    if (!docId || docId === "draft" || String(docId).startsWith("doc_")) return "";
    return docId;
  }

  // A saved PDF is read from the server's stored copy instead of being uploaded again.
  function storedPdfOr(file, docId, bytes) {
    return requestPdfBytes(file, Boolean(persistableDocId(docId)), bytes);
  }

  function hasPdfSource(file, docId) {
    return pdfSourceAvailable(file, Boolean(persistableDocId(docId)));
  }

  function canLiveReredact(doc) {
    if (!doc || isRestoredDoc(doc)) return false;
    const type = doc.sourceFile?.type;
    return !type || type === "text";
  }

  function scheduleTextReredact(doc) {
    if (!canLiveReredact(doc)) return;
    const text = String(doc.sourceText || "");
    if (!text.trim()) return;
    window.clearTimeout(textReredactRef.current.timer);
    const seq = ++textReredactRef.current.seq;
    textReredactRef.current.timer = window.setTimeout(() => {
      void rerunTextRecognize(doc, text, seq);
    }, 700);
  }

  async function rerunTextRecognize(doc, text, seq) {
    if (textReredactRef.current.lastSent === `${doc.id}:${text}`) return;
    textReredactRef.current.lastSent = `${doc.id}:${text}`;
    markRecognizing(doc.id, true);
    try {
      await recognizeText(doc.id, doc.sourceFile, text, { keepSourceMode: true, quiet: true });
      if (textReredactRef.current.seq === seq) addLog("已按原文修改重新识别");
    } catch (error) {
      addLog(`重新识别失败：${error.message}`);
    } finally {
      if (textReredactRef.current.seq === seq) markRecognizing(doc.id, false);
    }
  }

  async function recognizeText(docId, file, text, options = {}) {
    const recognition = options.recognitionOptions || recognitionRequestOptions();
    const applyLoaded = async (payload) => {
      const projMeta = selectionProjectionMetaRef.current.get(docId);
      if (projMeta && projMeta.epoch !== undefined && projMeta.epoch !== selectionProjectionEpochRef.current) return;
      const baseRevision = recognitionBaseRevisionRef.current.get(docId);
      const patch = {
        redactedText: payload.redacted_text || "",
        recognitionError: "",
        sourceDirty: false,
        exported: { redacted: false, map: false, report: false },
      };
      if (!options.keepSourceMode) patch.sourceMode = "review";
      const serverPersisted = Boolean(payload?.document_id && payload.document_id === docId);
      patchDocument(docId, (doc) => ({ ...patch, ...recognitionMapPatch(payload, doc, baseRevision) }), { persist: !serverPersisted, immediate: !serverPersisted });
      applyResult(payload, docId);
      if (!options.quiet) requestReviewReveal(docId);
      if (!options.quiet) logRecognition(payload);
    };
    const payload = await runHeavyJob(docId, "redact-text", {
      ...recognition,
      redaction_mode: normalizeRedactionMode(file?.redactionMode || recognition.redaction_mode),
      text,
      source_file: file?.name || "pasted-text",
      document_id: persistableDocId(docId),
      existing_map: documentsRef.current.find(doc => doc.id === docId)?.redactionMap || {},
    }, { onDone: applyLoaded });
    if (payload) await applyLoaded(payload);
  }

  async function recognizePdf(
    docId,
    file,
    requestOptions = recognitionRequestOptions(),
    jobKind = "redact-pdf"
  ) {
    if (!hasPdfSource(file, docId)) {
      addLog("请先上传 PDF 文件");
      return;
    }

    try {
      const options = requestOptions;
      const selectedPdfMode = normalizeRedactionMode(
        file.redactionMode || options.redaction_mode
      );
      const docSeal = options.seal_region_enabled ?? sealRegionEnabled;
      const docSig = options.signature_region_enabled ?? signatureRegionEnabled;
      const docQr = options.qrcode_region_enabled ?? qrcodeRegionEnabled;
      const docLogo = options.logo_region_enabled ?? logoRegionEnabled;
      const existingMap = mapForSealSelection(
        documentsRef.current.find((doc) => doc.id === docId)?.redactionMap || {},
        docSeal,
        docSig,
        docQr,
        docLogo
      );
      await finishHeavy(docId, jobKind, {
        ...options,
        filename: file.name,
        file_base64: storedPdfOr(file, docId, file.originalBase64),
        redaction_mode: selectedPdfMode,
        seal_region_enabled: docSeal,
        signature_region_enabled: docSig,
        qrcode_region_enabled: docQr,
        logo_region_enabled: docLogo,
        document_id: docId,
        existing_map: existingMap,
      }, async (payload) => {
      const projMeta = selectionProjectionMetaRef.current.get(docId);
      if (projMeta && projMeta.epoch !== undefined && projMeta.epoch !== selectionProjectionEpochRef.current) return;
      const baseRevision = recognitionBaseRevisionRef.current.get(docId);
      const serverPersisted = Boolean(payload?.document_id && payload.document_id === docId);
      patchDocument(
        docId,
        (doc) => ({
          sourceFile: {
            ...doc.sourceFile,
            redactionMode: selectedPdfMode,
            pdfMeta: payload.pdf_meta || null,
            redactedName: payload.filename || `${String(file.name || "document").replace(/\.pdf$/i, "")}_脱敏.pdf`,
            redactedBase64: payload.file_base64 || "",
            redactedPreviewPdf: payload.redacted_preview_pdf_base64 || payload.file_base64 || "",
            redactedPreviewPdfError: payload.redacted_preview_pdf_error || "",
            previewRefreshError: payload.redacted_preview_pdf_error || "",
            renderedMapRevision:
              payload.rendered_map_revision
              ?? payload.redaction_map?.review_revision
              ?? 0,
          },
          sourceText: payload.source_text || "",
          redactedText: payload.redacted_text || "",
          ...recognitionMapPatch(payload, doc, baseRevision),
          sourceMode: "review",
          recognitionError: "",
          exported: { redacted: false, map: false, report: false },
        }),
        { persist: !serverPersisted, immediate: !serverPersisted }
      );
      applyResult(payload, docId);
      requestReviewReveal(docId);
      logRecognition(payload, `已识别 PDF：${file.name}`, payload.pdf_meta);
      if (
        (docSeal || docSig || docQr || docLogo)
        && payload.redaction_map
      ) {
        await detectSealRegions({
          targetMap: payload.redaction_map,
          targetFile: file,
          targetDocId: docId,
          includeSeals: docSeal,
          includeSignatures: docSig,
          includeQrcodes: docQr,
          includeLogos: docLogo,
        });
      }
      if (payload.redacted_preview_pdf_error) {
        addLog(`PDF 原件改字未完成：${payload.redacted_preview_pdf_error}`);
      } else if (payload.file_base64) {
        const missed = payload.pdf_apply?.missed?.length || 0;
        const modeAction = {
          black_box: "执行不可还原涂黑",
          asterisk: "写入星号遮罩",
          placeholder: "写入可还原占位符",
        }[selectedPdfMode] || "写入可还原占位符";
        addLog(
          missed
            ? `已在原 PDF 页面${modeAction}，另有 ${missed} 处未定位到版面`
            : `已在原 PDF 页面${modeAction}`
        );
      }
      });
    } catch (error) {
      if (isPdfOcrInstallError(error)) {
        navigate("/settings");
        void askConfirm({
          title: "需要先安装本机 OCR",
          message: error.message,
          confirmText: "知道了",
          cancelText: null,
        });
      }
      throw error;
    }
  }

  async function recognizeDocx(
    docId,
    file,
    requestOptions = recognitionRequestOptions()
  ) {
    if (!file?.originalBase64 && !persistableDocId(docId)) {
      addLog("请先上传 Word 文件");
      return;
    }

    try {
      const options = requestOptions;
      await finishHeavy(docId, file.type === "pptx" ? "redact-pptx" : "redact-docx", {
        ...options,
        redaction_mode: normalizeRedactionMode(file.redactionMode || options.redaction_mode),
        filename: file.name,
        file_base64: file.originalBase64 || "",
        document_id: docId,
        existing_map: documentsRef.current.find(doc => doc.id === docId)?.redactionMap || {},
      }, async (payload) => {
      const projMeta = selectionProjectionMetaRef.current.get(docId);
      if (projMeta && projMeta.epoch !== undefined && projMeta.epoch !== selectionProjectionEpochRef.current) return;
      const baseRevision = recognitionBaseRevisionRef.current.get(docId);
      const serverPersisted = Boolean(payload?.document_id && payload.document_id === docId);
      patchDocument(
        docId,
        (doc) => ({
          sourceFile: {
            ...doc.sourceFile,
            previewPdf: "",
            previewPdfError: "",
            redactedName: payload.filename,
            redactedBase64: payload.file_base64,
            highlightOriginalBase64: payload.highlight_original_base64 || "",
            highlightRedactedBase64: payload.highlight_redacted_base64 || "",
            highlightVersion: payload.highlight_version || "",
            redactedPreviewPdf: "",
            redactedPreviewPdfError: "",
            renderedMapRevision: Number(payload.redaction_map?.review_revision) || 0,
          },
          sourceText: payload.source_text ?? "",
          redactedText: payload.redacted_text ?? "",
          ...recognitionMapPatch(payload, doc, baseRevision),
          sourceMode: "review",
          recognitionError: "",
          exported: { redacted: false, map: false, report: false },
        }),
        { persist: !serverPersisted, immediate: !serverPersisted }
      );
      applyResult(payload, docId);
      requestReviewReveal(docId);
      logRecognition(payload, `已识别 Word：${file.name}`);
      const docSeal = options.seal_region_enabled ?? sealRegionEnabled;
      const docSig = options.signature_region_enabled ?? signatureRegionEnabled;
      const docQr = options.qrcode_region_enabled ?? qrcodeRegionEnabled;
      const docLogo = options.logo_region_enabled ?? logoRegionEnabled;
      if (
        (docSeal || docSig || docQr || docLogo)
        && payload.redaction_map
      ) {
        await detectSealRegions({
          targetMap: payload.redaction_map,
          targetFile: file,
          targetDocId: docId,
          includeSeals: docSeal,
          includeSignatures: docSig,
          includeQrcodes: docQr,
          includeLogos: docLogo,
        });
      }
      });
    } catch (error) {
      throw error;
    }
  }

  async function recognizeXlsx(
    docId,
    file,
    requestOptions = recognitionRequestOptions()
  ) {
    if (!file?.originalBase64 && !persistableDocId(docId)) {
      addLog("请先上传 Excel 文件");
      return;
    }

    try {
      const options = requestOptions;
      await finishHeavy(docId, "redact-xlsx", {
        ...options,
        redaction_mode: normalizeRedactionMode(file.redactionMode || options.redaction_mode),
        filename: file.name,
        file_base64: file.originalBase64 || "",
        document_id: docId,
        existing_map: documentsRef.current.find(doc => doc.id === docId)?.redactionMap || {},
      }, async (payload) => {
      const projMeta = selectionProjectionMetaRef.current.get(docId);
      if (projMeta && projMeta.epoch !== undefined && projMeta.epoch !== selectionProjectionEpochRef.current) return;
      const baseRevision = recognitionBaseRevisionRef.current.get(docId);
      const serverPersisted = Boolean(payload?.document_id && payload.document_id === docId);
      patchDocument(
        docId,
        (doc) => ({
          sourceFile: {
            ...doc.sourceFile,
            previewBase64: payload.preview_file_base64 || doc.sourceFile?.previewBase64 || doc.sourceFile?.originalBase64,
            previewHtml: payload.preview_html || doc.sourceFile?.previewHtml || "",
            previewPdf: payload.preview_pdf_base64 || doc.sourceFile?.previewPdf || "",
            previewPdfError: payload.preview_pdf_error || "",
            workbook: payload.workbook || doc.sourceFile?.workbook || null,
            redactedName: payload.filename,
            redactedBase64: payload.file_base64,
            highlightOriginalBase64: payload.highlight_original_base64 || "",
            highlightRedactedBase64: payload.highlight_redacted_base64 || "",
            highlightVersion: payload.highlight_version || "",
            redactedPreviewHtml: payload.redacted_preview_html || "",
            redactedPreviewPdf: payload.redacted_preview_pdf_base64 || "",
            redactedPreviewPdfError: payload.redacted_preview_pdf_error || "",
            redactedWorkbook: payload.redacted_workbook || null,
          },
          sourceText: payload.source_text ?? "",
          redactedText: payload.redacted_text ?? "",
          ...recognitionMapPatch(payload, doc, baseRevision),
          sourceMode: "review",
          recognitionError: "",
          exported: { redacted: false, map: false, report: false },
          excelView: { zoom: 1, fit: true, scrollLeft: 0, scrollTop: 0, scrollRatioX: 0, scrollRatioY: 0, sheetIndex: 0 },
        }),
        { persist: !serverPersisted, immediate: !serverPersisted }
      );
      applyResult(payload, docId);
      requestReviewReveal(docId);
      logRecognition(payload, `已识别 Excel：${file.name}`);
      });
    } catch (error) {
      throw error;
    }
  }

  async function ingestFile(file, selectedPdfMode = loadRedactionMode(), selectedSelection = null) {
    // Upload already parses the file. Re-reading it here doubled large Office work.
    invalidateDocumentList();
    const doc = normalizeDocument(await uploadFile("/api/documents/upload", file));
    const relativePath = String(file?.webkitRelativePath || "").trim();
    const sel = selectedSelection || defaultSelectionFallbacks();
    const initialOptions = withDocumentSelectionOptions(processingOptionsFor(doc), sel);
    doc.entityTypes = [...sel.entityTypes];
    if (doc.sourceFile) {
      doc.sourceFile = {
        ...doc.sourceFile,
        ...(relativePath ? { relativePath } : {}),
        redactionMode: normalizeRedactionMode(selectedPdfMode),
        processingOptions: initialOptions,
      };
    }
    addLog(`已上传：${file.name}`);
    return doc;
  }

  function addPendingFiles(fileList, mode = uploadMode || "redact") {
    const incoming = [...(fileList || [])];
    if (!incoming.length) return;
    incoming
      .filter((file) => !isSupportedUpload(file.name, mode))
      .forEach((file) => addLog(`已跳过不支持的文件：${file.name}`));
    const supported = incoming.filter((file) => isSupportedUpload(file.name, mode));
    if (!supported.length) return;
    setPendingFiles((current) => {
      const next = [...current];
      supported.forEach((file) => {
        const exists = next.some(
          (item) => item.name === file.name && item.size === file.size && item.lastModified === file.lastModified
        );
        if (!exists) next.push(file);
      });
      return next;
    });
  }

  function openUploadDialog(mode) {
    setPendingFiles([]);
    setDropActive(false);
    setUploadMoreTypes(false);
    if (mode !== "restore") {
      setPdfRedactionMode(loadRedactionMode());
      setUploadEntityTypes(loadEntityTypes());
      setUploadExtraRuleIds(loadExtraRuleIds());
      setUploadSealRegionEnabled(loadSealRegionEnabled());
      setUploadSignatureRegionEnabled(loadSignatureRegionEnabled());
      setUploadQrcodeRegionEnabled(loadQrcodeRegionEnabled());
      setUploadLogoRegionEnabled(loadLogoRegionEnabled());
    }
    setUploadMode(mode);
  }

  function closeUploadDialog() {
    setUploadMode(null);
    setPendingFiles([]);
    setDropActive(false);
    setUploadMoreTypes(false);
    if (uploadRef.current) uploadRef.current.value = "";
  }

  function restoreSource(fileName = "") {
    return defaultRestoreSource(activeDoc, redactedDocs, fileName);
  }

  async function createScratchRedact() {
    closeUploadDialog();
    const name = uniqueScratchName("可编辑原文.txt", documents);
    const defaults = defaultSelectionFallbacks();
    const doc = createDocument({
      id: makeScratchDocId(),
      name,
      isDraft: false,
      kind: "source",
      sourceText: "",
      redactedText: "",
      redactionMap: null,
      sourceMode: "edit",
      paneView: "source",
      entityTypes: [...defaults.entityTypes],
      sourceFile: {
        name,
        type: "text",
        pdfMeta: null,
        scratch: true,
        processingOptions: withDocumentSelectionOptions(processingOptionsFor({}), defaults),
      },
    });
    try {
      await putJson(`/api/documents/${doc.id}`, { workspace: persistableWorkspace(doc) });
    } catch (error) {
      toast({ message: error.message, tone: "warning" });
      return;
    }
    invalidateDocumentList();
    setDocuments((current) => [...current.filter((item) => !item.isDraft), doc]);
    setActiveId(doc.id);
    setEditingId(null);
    setSelectionTool(null);
    queueMicrotask(() => sourceTextRef.current?.focus());
    addLog("已新建可编辑原文，直接在文本框里写入或修改。");
  }

  async function createScratchRestore() {
    closeUploadDialog();
    const name = uniqueScratchName("可编辑脱敏稿.txt", documents);
    const stem = name.replace(/\.txt$/i, "");
    const source = restoreSource();
    const doc = createDocument({
      id: makeScratchDocId(),
      name,
      isDraft: false,
      kind: "restored",
      parent_id: persistableDocId(source?.doc?.id) || null,
      sourceText: "",
      redactedText: "",
      redactionMap: null,
      sourceMode: "edit",
      paneView: "source",
      sourceFile: {
        name,
        restoredName: `${stem}_还原.txt`,
        type: "restore-preview",
        scratch: true,
      },
    });
    try {
      await putJson(`/api/documents/${doc.id}`, { workspace: persistableWorkspace(doc) });
    } catch (error) {
      toast({ message: error.message, tone: "warning" });
      return;
    }
    invalidateDocumentList();
    setDocuments((current) => [...current.filter((item) => !item.isDraft), doc]);
    setActiveId(doc.id);
    setEditingId(null);
    setSelectionTool(null);
    queueMicrotask(() => sourceTextRef.current?.focus());
    addLog("已新建可编辑脱敏稿。写入或粘贴带占位符的文字，会按账号里的全部脱敏记录自动还原。");
  }

  function confirmUploadDialog() {
    if (!pendingFiles.length) return;
    if (uploadMode === "restore") {
      const files = pendingFiles;
      closeUploadDialog();
      void handleRestoreFiles(files);
      return;
    }
    if (!uploadEntityTypes.length) return;
    const files = pendingFiles;
    const selectedPdfMode = normalizeRedactionMode(pdfRedactionMode);
    const uploadSelection = {
      entityTypes: [...uploadEntityTypes],
      extraRuleIds: [...uploadExtraRuleIds],
      sealRegionEnabled: uploadSealRegionEnabled,
      signatureRegionEnabled: uploadSignatureRegionEnabled,
      qrcodeRegionEnabled: uploadQrcodeRegionEnabled,
      logoRegionEnabled: uploadLogoRegionEnabled,
    };
    saveRedactionMode(selectedPdfMode);
    closeUploadDialog();
    void handleFilesUpload(files, selectedPdfMode, uploadSelection);
  }

  async function handleFilesUpload(
    fileList,
    selectedPdfMode = loadRedactionMode(),
    selectedSelection = null
  ) {
    const files = [...(fileList || [])];
    if (!files.length) return;

    const supported = files.filter((file) => isSupportedUpload(file.name, "redact"));
    files
      .filter((file) => !isSupportedUpload(file.name, "redact"))
      .forEach((file) => addLog(`已跳过不支持的文件：${file.name}`));

    if (!supported.length) {
      addLog("没有可识别的文件。支持 TXT、MD、Word、Excel、PPT、PDF 和常见图片");
      if (uploadRef.current) uploadRef.current.value = "";
      return;
    }

    const preserveActive = Boolean(
      activeDoc.id
      && !activeDoc.isDraft
      && activeDoc.id !== "draft"
      && !activeDoc.uploading
      && !isRestoredDoc(activeDoc)
    );
    if (!preserveActive) setProcessing(true);
    if (supported.length > 1) expandLeft();
    const batchId = Date.now();
    const stubs = supported.map((file, index) =>
      createDocument({
        id: `uploading_${batchId}_${index}`,
        name: file.name,
        isDraft: false,
        uploading: true,
        uploadedAt: batchId + index,
        sourceFile: { name: file.name, type: "upload" },
      })
    );
    setDocuments((current) => [...stubs, ...current.filter((item) => !item.isDraft)]);
    const created = [];
    try {
      for (const [index, file] of supported.entries()) {
        const stubId = stubs[index].id;
        setUploadBusy({
          name: file.name,
          index: index + 1,
          total: supported.length,
        });
        try {
          const doc = await ingestFile(file, selectedPdfMode, selectedSelection);
          created.push(doc);
          setDocuments((current) => [...current.filter((item) => !item.isDraft && item.id !== stubId && item.id !== doc.id), doc]);
          if (!preserveActive && created.length === 1) {
            setActiveId(doc.id);
            setEditingId(null);
          }
          void startRecognize(doc);
          if (preserveActive) addLog(`已加入新文件：${file.name}，当前文件继续处理`);
        } catch (error) {
          setDocuments((current) => current.filter((item) => item.id !== stubId));
          const msg = error?.message || "上传失败";
          addLog(`文件处理失败：${file.name}：${msg}`);
          toast({ message: `${file.name}：${msg}`, tone: "warning", duration: 3500 });
          if (/试用期间|注册后|during the trial|sign up|after registering/i.test(msg)) {
            requireAccount("upload");
          }
        }
      }

      if (created.length > 1) {
        addLog(`已加入 ${created.length} 个文件，脱敏会在后台同时进行`);
      }
    } finally {
      setUploadBusy(null);
      setProcessing(false);
      if (uploadRef.current) uploadRef.current.value = "";
    }
  }

  function selectDocument(id) {
    const nextDoc = documents.find((doc) => doc.id === id);
    if (nextDoc?.uploading) return;
    if (id === activeDoc.id) return;
    if (activeDoc && !activeDoc.isDraft && persistableDocId(activeDoc.id) && persistTimersRef.current[activeDoc.id]) {
      persistWorkspace(persistLatestRef.current[activeDoc.id] || activeDoc, { immediate: true });
    }
    if (activeDoc && isScratchRestore(activeDoc) && scratchRestoreRef.current.timers.has(activeDoc.id)) {
      void runScratchRestore(activeDoc, activeDoc.sourceText || "");
    }
    if (
      !isRestorePreview
      && nextDoc?.sourceFile?.type !== "restore-preview"
      && nextDoc?.redactionMap
      && activeDoc.paneView
      && !nextDoc.paneView
    ) {
      patchDocument(id, { paneView: activeDoc.paneView }, { persist: false });
    }
    setActiveId(id);
    if (searchParams.has("doc") || searchParams.has("recognize")) {
      setSearchParams({}, { replace: true });
    }
    setEditingId(null);
    setSelectionTool(null);
    setResultView("all");
    setSearchText("");
  }

  function removeDocument(event, doc) {
    event.stopPropagation();
    if (!doc?.id) return;
    setPendingDelete({ id: doc.id, name: doc.name || "未命名文件" });
  }

  function cancelPendingDelete() {
    if (deleting) return;
    setPendingDelete(null);
  }

  async function confirmPendingDelete() {
    const target = pendingDelete;
    if (!target?.id || deleting) return;
    setDeleting(true);
    const persisted = target.id !== "draft" && !String(target.id).startsWith("doc_") && !String(target.id).startsWith("uploading_");
    const removedDoc = documents.find((doc) => doc.id === target.id);
    const pending = persistLatestRef.current[target.id];
    const owed = pendingUploadsRef.current[target.id];
    const removedIndex = documents.findIndex((doc) => doc.id === target.id);
    const wasActive = target.id === activeDoc.id;
    try {
      await runOptimisticDocumentDelete({
        removeImmediately() {
          jobGenerationRef.current[target.id] = (jobGenerationRef.current[target.id] || 0) + 1;
          pendingPollRef.current.delete(target.id);
          recognitionRunsRef.current.delete(target.id);
          activeResumeRef.current.delete(target.id);
          forgetJob(target.id);
          markRecognizing(target.id, false);
          window.clearTimeout(persistTimersRef.current[target.id]);
          delete persistTimersRef.current[target.id];
          delete persistLatestRef.current[target.id];
          delete pendingUploadsRef.current[target.id];
          dropUndoHistory(target.id);
          blobRequestsRef.current.delete(target.id);
          redactedPreviewRepairRef.current.delete(target.id);
          pdfRegionPreviewRepairRef.current.delete(target.id);
          recognitionBaseRevisionRef.current.delete(target.id);
          window.clearTimeout(pdfRefreshRef.current.get(target.id));
          pdfRefreshRef.current.delete(target.id);
          previewRevisionRef.current.delete(target.id);
          if (selectionProjectionRef.current.pending?.docId === target.id) {
            selectionProjectionRef.current.pending = null;
          }
          const remaining = documents.filter((doc) => doc.id !== target.id);
          const pendingTimer = scratchRestoreRef.current.timers.get(target.id);
          if (pendingTimer) {
            window.clearTimeout(pendingTimer);
            scratchRestoreRef.current.timers.delete(target.id);
          }
          scratchRestoreRef.current.lastSent.delete(target.id);
          const nextDocs = remaining.length ? remaining : [makeDraftDocument()];
          setDocuments(nextDocs);
          if (searchParams.get("doc") === target.id) {
            setSearchParams({}, { replace: true });
          }
          if (wasActive) {
            const next = remaining.find((doc) => !doc.isDraft) || nextDocs[0];
            setActiveId(next?.id || "draft");
            setEditingId(null);
          }
          setPendingDelete(null);
          setDeleting(false);
        },
        async requestDelete() {
          if (!persisted) return { ok: true };
          try {
            await persistRunner.idle(target.id);
            invalidateDocumentList();
            return await deleteJson(`/api/documents/${target.id}`);
          } catch (error) {
            if (error?.status === 404) return { ok: true };
            throw error;
          }
        },
        restoreOnFailure() {
          if (owed) pendingUploadsRef.current[target.id] = owed;
          if (pending) persistWorkspace(pending, { immediate: true });
          if (!removedDoc) return;
          setDocuments((current) => {
            if (current.some((doc) => doc.id === removedDoc.id)) return current;
            const next = current.filter((doc) => doc.id !== "draft");
            next.splice(
              Math.min(Math.max(removedIndex, 0), next.length),
              0,
              removedDoc
            );
            return next;
          });
          if (wasActive) setActiveId(removedDoc.id);
        },
      });
      await saveJournal.forgetDeleted(target.id);
      failedSaveIdsRef.current.delete(target.id);
      delete lastSaveErrorRef.current[target.id];
      setSaveFailures((current) => { const next = { ...current }; delete next[target.id]; return next; });
      toast({ id: `save-${target.id}`, dismiss: true });
      addLog(persisted ? `已彻底删除：${target.name}` : `已清除：${target.name}`);
    } catch (error) {
      addLog(`删除失败：${error.message}`);
    } finally {
      setDeleting(false);
    }
  }

  // Returns whether the change was applied.
  function updateMapItems(nextItems, exclusions = redactionMap?.exclusions || [], mapPatch = {}, options = {}) {
    if (!redactionMap) return false;
    const sorted = applyOutputPolicyToItems(
      [...nextItems].sort((left, right) => left.start - right.start),
      activeProcessingOptions.output_policy
    );
    const previewChanged = replacementLayoutKey(mapItems) !== replacementLayoutKey(sorted);
    let rendered;
    try { rendered = redactWithItems(sourceText, renderedItems(sorted, activePdfMode), activePdfMode); } catch (error) { addLog(error.message); return false; }
    const presentTypes = new Set(sorted.map((item) => item.entity_type));
    const requestedLocks = mapPatch.locked_types ?? redactionMap.locked_types ?? [];
    const nextMap = {
      ...rebuildMap(redactionMap, sorted),
      exclusions,
      ...mapPatch,
      locked_types: requestedLocks.filter((type) => presentTypes.has(type)),
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
    };
    if (options.undoable !== false) {
      pushUndoSnapshot(
        activeDoc.id,
        captureUndoSnapshot(activeDoc, options.undoLabel || "修改识别结果", {
          onUndo: options.onUndo,
          onRedo: options.onRedo,
        })
      );
    }
    patchActive(
      {
        redactionMap: nextMap,
        redactedText: rendered,
        recognitionError: "",
        ...(options.selectedId !== undefined ? { selectedId: options.selectedId } : {}),
      },
      { immediate: true }
    );
    if (previewChanged) {
      resetExports();
      scheduleRedactedPdfRefresh(nextMap);
    }
    scheduleLexiconSync(nextMap);
    return true;
  }

  function applyHistorySnapshot(docId, entry) {
    if (selectionProjectionRef.current.pending?.docId === docId) {
      selectionProjectionRef.current.pending = null;
    }
    window.clearTimeout(selectionProjectionRef.current.timer);
    selectionProjectionEpochRef.current += 1;
    const restoredMap = entry.redactionMap
      ? {
          ...entry.redactionMap,
          review_revision: Math.max(0, Number(redactionMap?.review_revision) || 0) + 1,
        }
      : null;
    const nextMode = entry.redactionMode
      || restoredMap?.redaction_mode
      || activeDoc?.sourceFile?.redactionMode;
    const nextProcessingOptions = entry.processingOptions
      ? processingOptionsFor({ sourceFile: { processingOptions: entry.processingOptions } })
      : null;
    const nextEntityTypes = Array.isArray(entry.entityTypes)
      ? [...entry.entityTypes]
      : nextProcessingOptions?.entity_types;
    const nextSourceFile = {
      ...(activeDoc.sourceFile || {}),
      ...(nextProcessingOptions ? { processingOptions: nextProcessingOptions } : {}),
      ...(nextMode ? { redactionMode: nextMode } : {}),
    };
    patchActive(
      {
        redactionMap: restoredMap,
        redactedText: entry.redactedText ?? "",
        ...(entry.sourceText !== undefined ? { sourceText: entry.sourceText } : {}),
        ...(entry.sourceDirty !== undefined ? { sourceDirty: Boolean(entry.sourceDirty) } : {}),
        ...(entry.selectedId !== undefined ? { selectedId: entry.selectedId } : {}),
        ...(Array.isArray(nextEntityTypes) ? { entityTypes: [...nextEntityTypes] } : {}),
        ...(entry.processingOptionsDirty !== undefined ? { processingOptionsDirty: Boolean(entry.processingOptionsDirty) } : {}),
        sourceFile: nextSourceFile,
      },
      { immediate: true }
    );
    if (nextProcessingOptions) {
      syncActiveSelectionState(
        resolveDocumentSelection(
          { sourceFile: { processingOptions: nextProcessingOptions }, entityTypes: nextEntityTypes },
          defaultSelectionFallbacks()
        )
      );
    } else if (Array.isArray(nextEntityTypes)) {
      setEntityTypes([...nextEntityTypes]);
    }
    setSelectedRegionId(entry.selectedRegionId || "");
    resetExports();
    if (restoredMap) {
      scheduleRedactedPdfRefresh(restoredMap, nextSourceFile);
      scheduleLexiconSync(restoredMap);
    }
    setEditingId(null);
  }

  // Undo one review step. `expected` pins the toast's Undo button to the step it was
  // shown for: if the user has done something else since, it explains instead of
  // silently undoing the wrong thing.
  function undoReview(expected) {
    const docId = activeDoc.id;
    const top = undoHistoryRef.current.peek(docId);
    if (!top) {
      toast({ message: "没有可撤销的操作" });
      return;
    }
    if (expected && top !== expected) {
      toast({ message: "这一步之后又有新的修改，请按 Z 从最近一步开始逐步撤销" });
      return;
    }
    undoHistoryRef.current.pop(docId);
    undoHistoryRef.current.pushRedo(
      docId,
      captureUndoSnapshot(activeDoc, top.label, {
        onUndo: top.onUndo,
        onRedo: top.onRedo,
      })
    );
    setHistoryTick((n) => n + 1);
    applyHistorySnapshot(docId, top);
    top.onUndo?.();
    addLog(`已撤销：${top.label}`);
    toast({ message: `已撤销：${top.label}`, tone: "success", duration: 2500 });
  }
  undoReviewRef.current = undoReview;

  function redoReview() {
    const docId = activeDoc.id;
    const next = undoHistoryRef.current.popRedo(docId);
    if (!next) {
      toast({ message: "没有可重做的操作" });
      return;
    }
    undoHistoryRef.current.push(
      docId,
      captureUndoSnapshot(activeDoc, next.label, {
        onUndo: next.onUndo,
        onRedo: next.onRedo,
      }),
      { preserveRedo: true }
    );
    setHistoryTick((n) => n + 1);
    applyHistorySnapshot(docId, next);
    next.onRedo?.();
    addLog(`已重做：${next.label}`);
    toast({ message: `已重做：${next.label}`, tone: "success", duration: 2500 });
  }

  function setActivePdfRedactionMode(mode, { undoable = true } = {}) {
    if (!REDACTION_MODE_OPTIONS.some((option) => option.value === mode)) return;
    const currentMode = normalizeRedactionMode(sourceFile?.redactionMode || redactionMap?.redaction_mode || pdfRedactionMode);
    if (undoable && mode !== currentMode) {
      pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, `切换脱敏方式：${redactionModeLabel(mode)}`));
    }
    const nextMap = mapForPdfModeSelection(redactionMap, mode);
    let nextRedactedText = redactedText;
    if (nextMap) {
      try {
        nextRedactedText = redactWithItems(sourceText, renderedItems(nextMap.items || [], mode), mode);
      } catch {
        nextRedactedText = redactedText;
      }
    }
    patchActive(
      (doc) => ({
        paneView: nextMap && !isRestorePreview ? "result" : doc.paneView,
        sourceFile: { ...doc.sourceFile, redactionMode: mode },
        redactionMap: nextMap,
        redactedText: nextRedactedText,
        exported: { redacted: false, map: false, report: false },
      }),
      { immediate: true }
    );
    if (nextMap) scheduleRedactedPdfRefresh(nextMap, { ...sourceFile, redactionMode: mode });
    addLog(`脱敏方式已切换为${redactionModeLabel(mode)}`);
  }

  function regionGroupKey(region) {
    if (!region) return "Logo/图形";
    const text = regionTextLabel(region.recognized_text) || String(region.recognized_text || "").trim();
    if (text) return text;
    return region.source === "manual-region" ? "人工框选" : "印章/签章";
  }

  function regionBoxIou(a = [], b = []) {
    if (a.length !== 4 || b.length !== 4) return 0;
    const ix0 = Math.max(a[0], b[0]);
    const iy0 = Math.max(a[1], b[1]);
    const ix1 = Math.min(a[2], b[2]);
    const iy1 = Math.min(a[3], b[3]);
    if (ix1 <= ix0 || iy1 <= iy0) return 0;
    const inter = (ix1 - ix0) * (iy1 - iy0);
    const areaA = (a[2] - a[0]) * (a[3] - a[1]);
    const areaB = (b[2] - b[0]) * (b[3] - b[1]);
    return inter / Math.max(areaA + areaB - inter, 1e-6);
  }

  function regionBoxesOverlap(a = [], b = []) {
    if (a.length !== 4 || b.length !== 4) return false;
    if (regionBoxIou(a, b) > 0.25) return true;
    const ix0 = Math.max(a[0], b[0]);
    const iy0 = Math.max(a[1], b[1]);
    const ix1 = Math.min(a[2], b[2]);
    const iy1 = Math.min(a[3], b[3]);
    if (ix1 <= ix0 || iy1 <= iy0) return false;
    const inter = (ix1 - ix0) * (iy1 - iy0);
    const areaA = Math.max(0, (a[2] - a[0]) * (a[3] - a[1]));
    const areaB = Math.max(0, (b[2] - b[0]) * (b[3] - b[1]));
    const minArea = Math.min(areaA, areaB);
    return minArea > 0 && inter / minArea > 0.55;
  }

  function addManualRegions(regionList, { recognizedText = "", logMessage = "" } = {}) {
    if (!redactionMap) {
      addLog("请先完成识别，再框选页面区域");
      return;
    }
    const rawValid = (Array.isArray(regionList) ? regionList : []).filter(
      (r) => r && Array.isArray(r.bbox) && r.bbox.length === 4 && Number(r.page) >= 1
    );
    const dedupedValid = [];
    for (const cand of rawValid) {
      const cPage = Number(cand.page);
      const cBox = cand.bbox.map(Number);
      const alreadyConfirmed = mapRegions.some(
        (cur) =>
          cur.confirmed !== false
          && Number(cur.page) === cPage
          && regionBoxesOverlap(cur.bbox || [], cBox)
      );
      if (alreadyConfirmed) continue;
      const dupInBatch = dedupedValid.some(
        (prev) => Number(prev.page) === cPage && regionBoxesOverlap(prev.bbox || [], cBox)
      );
      if (!dupInBatch) {
        dedupedValid.push({ ...cand, page: cPage, bbox: cBox });
      }
    }
    if (!dedupedValid.length) return;
    const label = recognizedText || manualRegionLabel || "人工框选";
    const stamp = Date.now();
    const items = dedupedValid.map((region, idx) => ({
      id: `REGION_${stamp}_${idx}_${Math.random().toString(36).slice(2, 7)}`,
      page: Number(region.page),
      bbox: region.bbox.map(Number),
      coordinate_space: region.coordinate_space || "normalized",
      entity_type: "SEAL",
      source: "manual-region",
      confidence: Number.isFinite(Number(region.confidence)) ? Number(region.confidence) : 1,
      confirmed: true,
      action: "black_box",
      recognized_text: label,
    }));
    const retainedExisting = mapRegions.filter(
      (cur) =>
        cur.confirmed !== false
        || !items.some(
          (added) =>
            Number(added.page) === Number(cur.page)
            && regionBoxesOverlap(cur.bbox || [], added.bbox || [])
        )
    );
    const nextRegions = [...retainedExisting, ...items];
    const nextMap = {
      ...redactionMap,
      regions: nextRegions,
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
      statistics: {
        ...(redactionMap.statistics || {}),
        region_total: nextRegions.filter((r) => r.confirmed).length,
      },
    };
    pushUndoSnapshot(
      activeDoc.id,
      captureUndoSnapshot(
        activeDoc,
        items.length > 1 ? `脱敏全部 ${items.length} 处「${label}」` : `添加第 ${items[0].page} 页「${label}」区域`
      )
    );
    selectRegion(items[0].id, { revealResult: true, keepToolbar: false });
    patchActive(
      {
        redactionMap: nextMap,
        exported: { redacted: false, map: false, report: false },
      },
      { immediate: true }
    );
    scheduleRedactedPdfRefresh(nextMap, sourceFile);
    const message =
      logMessage
      || (items.length > 1
        ? `已脱敏全部 ${items.length} 处「${label}」`
        : `已添加第 ${items[0].page} 页不可逆涂黑区域`);
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({ message, actionLabel: "撤销", onAction: () => undoReviewRef.current?.(entry) });
  }

  function addManualRegion(region, options = {}) {
    if (!region) return;
    addManualRegions([region], options);
  }

  async function fetchSimilarRegionCandidates({ page, bbox, label }) {
    if (!redactionMap || !Array.isArray(bbox) || bbox.length !== 4 || !page) return [];
    const imagePdf =
      sourceFile?.type === "image"
      && Boolean(sourceFile.ocrPdfBase64 || sourceFile.blobUrls?.ocrPdfBase64);
    const isOfficeDoc = sourceFile?.type === "docx" || sourceFile?.type === "pptx";
    const fileBase64 = imagePdf
      ? sourceFile.ocrPdfBase64
      : isOfficeDoc && persistableDocId(activeDoc.id)
        ? ""
        : sourceFile?.originalBase64;
    const payload = await postJson("/api/match-pdf-region", {
      file_base64: imagePdf ? (fileBase64 || "") : storedPdfOr(sourceFile, activeDoc.id, fileBase64 || ""),
      document_id: persistableDocId(activeDoc.id),
      page,
      bbox,
      label: label || "Logo/图形",
    });
    const existing = mapRegions;
    return (payload.regions || [])
      .filter(
        (cand) =>
          !existing.some(
            (cur) =>
              cur.confirmed !== false
              && Number(cur.page) === Number(cand.page)
              && regionBoxesOverlap(cur.bbox || [], cand.bbox || [])
          )
      )
      .map((cand) => ({
        page: Number(cand.page),
        bbox: (cand.bbox || []).map(Number),
        coordinate_space: cand.coordinate_space || "normalized",
        confidence: cand.confidence,
      }));
  }

  function handleRegionDraft(region) {
    if (!redactionMap || isRestorePreview || !region) return;
    if (region.x === undefined || region.y === undefined) {
      addManualRegion(region);
      return;
    }
    const label = manualRegionLabel || "Logo/图形";
    const primaryTarget = {
      page: Number(region.page),
      bbox: (region.bbox || []).map(Number),
      coordinate_space: region.coordinate_space || "normalized",
    };
    const requestId = `region-draft-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setPdfPicks([
      {
        start: 0,
        end: 0,
        page: primaryTarget.page,
        bbox: primaryTarget.bbox,
        coordinate_space: primaryTarget.coordinate_space,
        isRegionDraft: true,
        originalText: label,
      },
    ]);
    setSelectionTool({
      mode: "region-draft",
      requestId,
      page: primaryTarget.page,
      bbox: primaryTarget.bbox,
      coordinate_space: primaryTarget.coordinate_space,
      regionLabel: label,
      count: 1,
      matchedRegions: [primaryTarget],
      matchingBusy: true,
      x: region.x,
      y: region.y,
    });
    const matchPromise = (async () => {
      try {
        const candidates = await fetchSimilarRegionCandidates({
          page: primaryTarget.page,
          bbox: primaryTarget.bbox,
          label,
        });
        const extras = candidates.filter(
          (cand) =>
            !(
              Number(cand.page) === Number(primaryTarget.page)
              && regionBoxesOverlap(cand.bbox || [], primaryTarget.bbox || [])
            )
        );
        const matchedRegions = [primaryTarget, ...extras];
        if (regionMatchReqRef.current?.id === requestId) {
          setPdfPicks(
            matchedRegions.map((item, idx) => ({
              start: 0,
              end: 0,
              page: item.page,
              bbox: item.bbox,
              coordinate_space: item.coordinate_space || "normalized",
              isRegionDraft: true,
              originalText: idx === 0 ? label : `${label} #${idx + 1}`,
            }))
          );
          setSelectionTool((current) =>
            current && current.requestId === requestId
              ? {
                  ...current,
                  matchedRegions,
                  count: matchedRegions.length,
                  matchingBusy: false,
                }
              : current
          );
        }
        return matchedRegions;
      } catch {
        if (regionMatchReqRef.current?.id === requestId) {
          setSelectionTool((current) =>
            current && current.requestId === requestId
              ? { ...current, matchingBusy: false }
              : current
          );
        }
        return [primaryTarget];
      }
    })();
    regionMatchReqRef.current = { id: requestId, promise: matchPromise };
  }

  function updateRegionLabel(regionId, nextLabel, { applyGroup = true } = {}) {
    if (!redactionMap || !regionId || !nextLabel) return;
    setManualRegionLabel(nextLabel);
    const targetRegion = mapRegions.find((r) => r.id === regionId);
    const targetKey = targetRegion ? regionGroupKey(targetRegion) : "";
    const nextRegions = mapRegions.map((region) =>
      region.id === regionId || (applyGroup && targetKey && regionGroupKey(region) === targetKey)
        ? { ...region, recognized_text: nextLabel }
        : region
    );
    pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, `修改区域类型：${nextLabel}`));
    const nextMap = {
      ...redactionMap,
      regions: nextRegions,
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
    };
    patchActive({ redactionMap: nextMap }, { immediate: true });
    scheduleRedactedPdfRefresh(nextMap, sourceFile);
  }

  async function markRegionDraft(tool, everywhere = true) {
    if (!redactionMap || !tool) return;
    const label = tool.regionLabel || manualRegionLabel || "Logo/图形";
    if (tool.mode === "region-existing") {
      setSelectionTool(null);
      setPdfPicks([]);
      const additions = everywhere && Array.isArray(tool.similarAdditions) ? tool.similarAdditions : [];
      if (additions.length > 0) {
        addManualRegions(additions, {
          recognizedText: label,
          logMessage: `已脱敏全部 ${(tool.count || 1) + additions.length} 处「${label}」`,
        });
        return;
      }
      if (tool.confirmed === false) {
        if (everywhere && Array.isArray(tool.groupRegionIds) && tool.groupRegionIds.length > 1) {
          pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, `脱敏全部「${label}」`));
          const idSet = new Set(tool.groupRegionIds);
          const nextRegions = mapRegions.map((r) => (idSet.has(r.id) ? { ...r, confirmed: true } : r));
          const nextMap = {
            ...redactionMap,
            regions: nextRegions,
            review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
            statistics: {
              ...(redactionMap.statistics || {}),
              region_total: nextRegions.filter((r) => r.confirmed).length,
            },
          };
          patchActive(
            { redactionMap: nextMap, exported: { redacted: false, map: false, report: false } },
            { immediate: true }
          );
          scheduleRedactedPdfRefresh(nextMap, sourceFile);
          addLog(`已脱敏全部 ${tool.groupRegionIds.length} 处「${label}」`);
        } else if (tool.regionId) {
          setRegionConfirmed(tool.regionId, true);
        }
      }
      return;
    }

    const primaryTarget = {
      page: tool.page,
      bbox: tool.bbox,
      coordinate_space: tool.coordinate_space || "normalized",
    };
    let targets = [primaryTarget];
    if (everywhere) {
      if (Array.isArray(tool.matchedRegions) && tool.matchedRegions.length > 1) {
        targets = tool.matchedRegions;
      } else if (
        tool.matchingBusy
        && tool.requestId
        && regionMatchReqRef.current?.id === tool.requestId
        && regionMatchReqRef.current?.promise
      ) {
        const resolved = await regionMatchReqRef.current.promise;
        if (Array.isArray(resolved) && resolved.length > 0) {
          targets = resolved;
        }
      }
    }
    regionMatchReqRef.current = { id: "", promise: null };
    setSelectionTool(null);
    setPdfPicks([]);
    addManualRegions(targets, { recognizedText: label });
  }

  async function recognizeRegionDraftText(tool) {
    if (!redactionMap || !tool?.bbox || !tool?.page) return;
    const imagePdf =
      sourceFile?.type === "image"
      && Boolean(sourceFile.ocrPdfBase64 || sourceFile.blobUrls?.ocrPdfBase64);
    const isOfficeDoc = sourceFile?.type === "docx" || sourceFile?.type === "pptx";
    const fileBase64 = imagePdf
      ? sourceFile.ocrPdfBase64
      : isOfficeDoc && persistableDocId(activeDoc.id)
        ? ""
        : sourceFile?.originalBase64;
    setSelectionTool((current) => (current ? { ...current, ocrBusy: true } : current));
    try {
      const payload = await postJson("/api/pdf-text-at-region", {
        file_base64: imagePdf ? (fileBase64 || "") : storedPdfOr(sourceFile, activeDoc.id, fileBase64 || ""),
        page: tool.page,
        bbox: tool.bbox,
        coordinate_space: "normalized",
        source_text: sourceText,
        pdf_meta: sourceFile?.pdfMeta || {},
        document_id: persistableDocId(activeDoc.id),
      });
      const ranges = (payload.ranges || [])
        .map((range) => ({
          start: range.start,
          end: range.end,
          originalText: String(range.original_text || "").trim(),
          page: range.page || tool.page,
          bbox: range.bbox || tool.bbox,
          ...(Array.isArray(range.bboxes) && range.bboxes.length ? { bboxes: range.bboxes } : {}),
          coordinate_space: range.coordinate_space || "normalized",
        }))
        .filter((range) => range.originalText && !mapItems.some((item) => item.start < range.end && range.start < item.end));
      if (ranges.length > 0) {
        const primary = ranges[0];
        const rec = recommendForSelection(primary.originalText, primary);
        const inBlacklist = findMatchingBlacklistEntries([primary.originalText]).length > 0;
        const inWhitelist = !inBlacklist && findMatchingWhitelistEntries([primary.originalText]).length > 0;
        setPdfPicks([primary]);
        setSelectionTool({
          range: primary,
          ranges,
          text: primary.originalText,
          count: ranges.length,
          type: rec.primary,
          recommendedTypes: rec.recommended,
          inBlacklist,
          inWhitelist,
          x: tool.x,
          y: tool.y,
        });
        return;
      }
      setSelectionTool(null);
      setPdfPicks([]);
      addManualRegion(
        { page: tool.page, bbox: tool.bbox, coordinate_space: "normalized" },
        { recognizedText: "不明文字" }
      );
    } catch (error) {
      setSelectionTool((current) => (current ? { ...current, ocrBusy: false } : current));
      addLog(`识别框内文字失败：${error.message}`);
    }
  }

  async function detectSealRegions({
    targetMap = redactionMap,
    targetFile = sourceFile,
    targetDocId = activeDoc.id,
    includeSeals = sealRegionEnabled,
    includeSignatures = signatureRegionEnabled,
    includeQrcodes = qrcodeRegionEnabled,
    includeLogos = logoRegionEnabled,
  } = {}) {
    if (!targetMap || regionDetecting) return targetMap;
    const imagePdf = targetFile?.type === "image" && Boolean(targetFile.ocrPdfBase64 || targetFile.blobUrls?.ocrPdfBase64);
    const isOfficeDoc = targetFile?.type === "docx" || targetFile?.type === "pptx";
    const fileBase64 = imagePdf
      ? targetFile.ocrPdfBase64
      : isOfficeDoc && persistableDocId(targetDocId)
        ? ""
        : targetFile?.originalBase64;
    if (!fileBase64 && !hasPdfSource(targetFile, targetDocId) && !(isOfficeDoc && persistableDocId(targetDocId))) {
      addLog("当前文件没有可用于印章检测的 PDF 页面");
      return targetMap;
    }
    const original = documentsRef.current.find((doc) => doc.id === targetDocId);
    setRegionDetecting(true);
    try {
      const payload = await postJson("/api/detect-pdf-regions", {
        file_base64: imagePdf ? (fileBase64 || "") : storedPdfOr(targetFile, targetDocId, fileBase64),
        document_id: persistableDocId(targetDocId),
        include_seals: includeSeals,
        include_signatures: includeSignatures,
        include_qrcodes: includeQrcodes,
        include_logos: includeLogos,
      });
      let nextMap = null;
      let automaticallyApplied = 0;
      // Detection can finish after manual edits or reimport. Commit only its region
      // delta against the document that exists now, then render that exact map.
      flushSync(() => patchDocument(targetDocId, (doc) => {
        if (!doc.redactionMap || !original || doc.sourceVersion !== original.sourceVersion
          || (doc.sourceEpoch || 0) !== (original.sourceEpoch || 0)) return null;
        const current = doc.redactionMap;
        const options = doc.sourceFile?.processingOptions || {};
        const regions = current.regions || [];
        const known = new Set([...regions, ...(current.region_exclusions || [])].map(regionIdentity));
        const additions = (payload.regions || []).filter((region) => {
          const key = regionIdentity(region);
          if (known.has(key)
            || (!(options.seal_region_enabled ?? includeSeals) && isAutomaticStampRegion(region))
            || (!(options.signature_region_enabled ?? includeSignatures) && isAutomaticSignatureRegion(region))
            || (!(options.qrcode_region_enabled ?? includeQrcodes) && isAutomaticQrcodeRegion(region))
            || (!(options.logo_region_enabled ?? includeLogos) && isAutomaticLogoRegion(region))) return false;
          known.add(key);
          return true;
        });
        const unapplied = regions.filter((region) =>
          isAutomaticSealRegion(region) && !region.confirmed && !region.redaction_disabled);
        automaticallyApplied = additions.length + unapplied.length;
        nextMap = current;
        if (!automaticallyApplied) return null;
        const nextRegions = autoApplySealDetections([...regions, ...additions]);
        nextMap = {
          ...current, source_binary_digest: payload.source_binary_digest || current.source_binary_digest,
          regions: nextRegions, review_revision: reviewRevision(current) + 1,
          statistics: { ...(current.statistics || {}), region_total: nextRegions.length },
        };
        return { redactionMap: nextMap, exported: { redacted: false, map: false, report: false } };
      }, { immediate: true }));
      if (!nextMap) return;
      if (automaticallyApplied) scheduleRedactedPdfRefresh(nextMap, targetFile, targetDocId);
      requestReviewReveal(targetDocId);
      addLog(
        automaticallyApplied
          ? `已自动脱敏 ${automaticallyApplied} 个印章；误识别可在识别结果中移除`
          : "没有发现新的印章，可使用人工框选"
      );
      return nextMap;
    } catch (error) {
      addLog(`印章识别失败：${error.message}`);
      return targetMap;
    } finally {
      setRegionDetecting(false);
    }
  }

  function setRegionConfirmed(regionId, confirmed, groupRegions = null) {
    if (!redactionMap) return;
    const targets =
      Array.isArray(groupRegions) && groupRegions.length > 1
        ? groupRegions.map((r) => r.id)
        : [regionId];
    let nextMap = redactionMap;
    for (const id of targets) {
      nextMap = setRegionRedaction(nextMap, id, confirmed);
    }
    if (nextMap === redactionMap) return;
    pushUndoSnapshot(
      activeDoc.id,
      captureUndoSnapshot(activeDoc, confirmed ? "确认印章脱敏" : "取消印章脱敏")
    );
    patchActive(
      {
        redactionMap: nextMap,
        exported: { redacted: false, map: false, report: false },
      },
      { immediate: true }
    );
    scheduleRedactedPdfRefresh(nextMap, sourceFile);
    addLog(
      confirmed
        ? "已确认印章脱敏"
        : "已取消该印章脱敏，可随时重新确认"
    );
  }

  function removeRegion(regionId) {
    if (!redactionMap) return;
    const removed = mapRegions.find((region) => region.id === regionId);
    if (!removed) return;
    removeRegions([removed]);
  }

  function removeRegions(regionsToRemove) {
    if (!redactionMap || !regionsToRemove?.length) return;
    const removeIds = new Set(regionsToRemove.map((region) => region.id));
    const removedList = mapRegions.filter((region) => removeIds.has(region.id));
    if (!removedList.length) return;
    const nextRegions = mapRegions.filter((region) => !removeIds.has(region.id));
    const nextMap = {
      ...redactionMap,
      regions: nextRegions,
      region_exclusions: [...(redactionMap.region_exclusions || []), ...removedList],
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
      statistics: {
        ...(redactionMap.statistics || {}),
        region_total: nextRegions.filter((region) => region.confirmed).length,
      },
    };
    pushUndoSnapshot(
      activeDoc.id,
      captureUndoSnapshot(
        activeDoc,
        removedList.length > 1 ? "全部取消「印章/签章」" : "移除页面涂黑区域"
      )
    );
    setSelectedRegionId("");
    patchActive({ redactionMap: nextMap }, { immediate: true });
    scheduleRedactedPdfRefresh(nextMap);
    const message =
      removedList.length > 1
        ? `已取消全部「印章/签章」，共 ${removedList.length} 处`
        : "已移除页面涂黑区域";
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({ message, actionLabel: "撤销", onAction: () => undoReviewRef.current?.(entry) });
  }

  function restoreRegions(regionsToRestore) {
    if (!redactionMap || !regionsToRestore?.length) return;
    const restoreIds = new Set(regionsToRestore.map((region) => region.id));
    const exclusions = redactionMap.region_exclusions || [];
    const restoring = exclusions
      .filter((region) => restoreIds.has(region.id))
      .map((region) => ({ ...region, confirmed: true }));
    if (!restoring.length) return;
    const nextRegions = [...mapRegions, ...restoring];
    const nextExclusions = exclusions.filter((region) => !restoreIds.has(region.id));
    const nextMap = {
      ...redactionMap,
      regions: nextRegions,
      region_exclusions: nextExclusions,
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
      statistics: {
        ...(redactionMap.statistics || {}),
        region_total: nextRegions.filter((region) => region.confirmed).length,
      },
    };
    pushUndoSnapshot(
      activeDoc.id,
      captureUndoSnapshot(
        activeDoc,
        restoring.length > 1 ? "恢复全部「印章/签章」" : "恢复「印章/签章」"
      )
    );
    setSelectedRegionId(restoring[0].id);
    patchActive({ redactionMap: nextMap }, { immediate: true });
    scheduleRedactedPdfRefresh(nextMap);
    const message =
      restoring.length > 1
        ? `已恢复全部「印章/签章」，共 ${restoring.length} 处`
        : "已恢复脱敏：印章/签章";
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({ message, actionLabel: "撤销", onAction: () => undoReviewRef.current?.(entry) });
  }

  function updateRegionBBox(regionId, bbox) {
    if (!redactionMap || !Array.isArray(bbox) || bbox.length !== 4) return;
    pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, "调整页面框选范围"));
    const nextRegions = mapRegions.map((region) =>
      region.id === regionId
        ? {
            ...region,
            bbox: bbox.map(Number),
            coordinate_space: "normalized",
          }
        : region
    );
    const nextMap = {
      ...redactionMap,
      regions: nextRegions,
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
    };
    patchActive({ redactionMap: nextMap }, { immediate: true });
    scheduleRedactedPdfRefresh(nextMap, sourceFile);
    addLog("已调整页面框选范围");
  }

  function updateItemLayoutBBox(itemId, page, bbox) {
    if (!redactionMap || !itemId || !Array.isArray(bbox) || bbox.length !== 4) return;
    pushUndoSnapshot(activeDoc.id, captureUndoSnapshot(activeDoc, "调整字段高亮范围"));
    const key = String(itemId);
    const previous = Array.isArray(redactionMap.pdf_layout?.[key])
      ? redactionMap.pdf_layout[key]
      : [];
    let replaced = false;
    const nextEntries = previous.map((entry) => {
      if (Number(entry?.page) !== Number(page)) return entry;
      replaced = true;
      return {
        ...entry,
        page: Number(page),
        bbox: bbox.map(Number),
        coordinate_space: "normalized",
      };
    });
    if (!replaced) {
      nextEntries.push({
        page: Number(page),
        bbox: bbox.map(Number),
        coordinate_space: "normalized",
      });
    }
    const nextMap = {
      ...redactionMap,
      pdf_layout: {
        ...(redactionMap.pdf_layout || {}),
        [key]: nextEntries,
      },
      review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
    };
    patchActive({ redactionMap: nextMap }, { immediate: true });
    scheduleRedactedPdfRefresh(nextMap);
    addLog("已调整字段高亮范围");
  }

  function scheduleLexiconSync(nextMap) {
    window.clearTimeout(lexiconSyncRef.current);
    lexiconSyncRef.current = window.setTimeout(() => {
      postJson("/api/lexicon-sync", { redaction_map: nextMap })
        .then((status) => setLexiconInfo(status))
        .catch(() => {});
    }, 400);
  }

  function scheduleRedactedPdfRefresh(
    nextMap,
    fileOverride = null,
    docIdOverride = null
  ) {
    const docId = docIdOverride || activeDoc.id;
    const file = fileOverride || sourceFile;
    const targetDocText = documentsRef.current.find((d) => d.id === docId)?.sourceText || "";
    if (file?.inlineTextOnly || (file?.type === "docx" && targetDocText.length > 500_000)) return;
    const imagePdf = file?.type === "image" && Boolean(file.ocrPdfBase64 || file.blobUrls?.ocrPdfBase64 || persistableDocId(docId));
    const exportType = imagePdf ? "pdf" : file?.type;
    const sourceBase64 = imagePdf ? file.ocrPdfBase64 : file?.originalBase64;
    if (!(sourceBase64 || hasPdfSource(file, docId) || persistableDocId(docId)) || !["xlsx", "docx", "pptx", "pdf"].includes(exportType)) return;
    const revision = (previewRevisionRef.current.get(docId) || 0) + 1;
    previewRevisionRef.current.set(docId, revision);
    // Keep the interactive preview visible while the downloadable artifact
    // is regenerated in the background.
    patchDocument(
      docId,
      doc => ({
        sourceFile: {
          ...doc.sourceFile,
          previewPending: true,
          previewRefreshError: "",
        },
      }),
      { persist: false }
    );
    window.clearTimeout(pdfRefreshRef.current.get(docId));
    pdfRefreshRef.current.set(docId, window.setTimeout(() => {pdfRefreshRef.current.delete(docId);refreshRedactedPdf(nextMap, docId, file, revision);}, 350));
  }

  async function ensureOfficeHighlights(doc, { activate = true, quiet = false } = {}) {
    if (!doc?.redactionMap || !officeHighlightsMissing(doc.sourceFile)) {
      if (activate && doc?.id) patchDocument(doc.id, { sourceMode: "review" }, { persist: false });
      return true;
    }
    const docId = doc.id;
    if (highlightBuildRef.current.has(docId)) return false;
    highlightBuildRef.current.add(docId);
    const revision = (previewRevisionRef.current.get(docId) || 0) + 1;
    previewRevisionRef.current.set(docId, revision);
    patchDocument(
      docId,
      current => ({
        sourceFile: {
          ...current.sourceFile,
          previewPending: true,
          previewRefreshError: "",
        },
      }),
      { persist: false }
    );
    if (!quiet) addLog(`正在补生成高亮稿：${doc.name}`);
    try {
      const ok = await refreshRedactedPdf(
        doc.redactionMap,
        docId,
        doc.sourceFile,
        revision,
        { activateHighlight: activate, requireHighlights: true }
      );
      if (ok && !quiet) addLog(`高亮稿已生成并保存：${doc.name}`);
      return ok;
    } finally {
      highlightBuildRef.current.delete(docId);
    }
  }

  async function openHighlightView() {
    setAnnotationMode(false);
    if (!highlightReady) return;
    if (
      previewKind === "pdf"
      && mapItems.length
      && !pdfLayoutCoversItems(mapItems, redactionMap?.pdf_layout)
    ) {
      setSourceMode("review");
      scheduleRedactedPdfRefresh(redactionMap, sourceFile, activeDoc.id);
      return;
    }
    if (
      usesInlineExcelHighlights(sourceFile, true)
      || usesInlineWordHighlights(sourceFile, true, sourceText)
    ) {
      setSourceMode("review");
      return;
    }
    if (!officeHighlightsMissing(sourceFile)) {
      setSourceMode("review");
      return;
    }
    await ensureOfficeHighlights(activeDoc, { activate: true, quiet: true });
  }

  async function refreshRedactedPdf(nextMap, docId, file, revision, options = {}) {
    try {
      const imagePdf = file.type === "image" && Boolean(file.ocrPdfBase64 || file.blobUrls?.ocrPdfBase64);
      const exportType = imagePdf ? "pdf" : file.type;
      const body = {
        filename: imagePdf ? file.name.replace(/\.[^.]+$/, ".pdf") : file.name,
        file_base64: imagePdf ? (file.ocrPdfBase64 || "") : storedPdfOr(file, docId, file.originalBase64),
        redaction_map: nextMap,
        source_text: documentsRef.current.find(doc => doc.id === docId)?.sourceText,
        enable_ocr: recognizeOptions().enable_ocr, pdf_meta: file.pdfMeta || null, preview: true,
        redaction_mode: file.redactionMode || nextMap.redaction_mode || "placeholder",
        document_id: persistableDocId(docId),
      };
      const applyPreview = async (payload) => {
        if (previewRevisionRef.current.get(docId) !== revision) return;
        if (options.requireHighlights && (!payload.highlight_original_base64 || !payload.highlight_redacted_base64)) {
          throw new Error("服务端没有返回完整的原稿与脱敏稿高亮文件");
        }
        patchDocument(docId, doc => ({
          sourceMode: options.activateHighlight ? "review" : doc.sourceMode,
          sourceFile: {...doc.sourceFile,
            previewPending: false, previewRefreshError: "", redactedName: payload.filename,
            redactedBase64: payload.file_base64,
            highlightOriginalBase64: payload.highlight_original_base64 || "",
            highlightRedactedBase64: payload.highlight_redacted_base64 || "",
            highlightVersion: payload.highlight_version || "",
            redactedPreviewPdf: exportType === "pdf" ? payload.file_base64 : "",
            redactedPreviewPdfError: "",
            redactedWorkbook: payload.redacted_workbook || null,
            renderedMapRevision:
              payload.rendered_map_revision
                ?? (Number(nextMap?.review_revision) || 0),
          },
          redactionMap: payload.redaction_map || doc.redactionMap,
          redactedText: payload.redacted_text ?? doc.redactedText,
        }), { persist: false });
      };
      if (exportType === "pdf") {
        let applied = false;
        await finishHeavy(docId, "export-redacted-pdf", body, async (payload) => {
          applied = true;
          await applyPreview(payload);
        });
        return applied;
      }
      await applyPreview(await postJson(`/api/export-redacted-${exportType}`, body));
      return true;
    } catch (error) {
      if (previewRevisionRef.current.get(docId) !== revision) return;
      patchDocument(docId, doc => ({
        sourceFile: {
          ...doc.sourceFile,
          previewPending: false,
          previewRefreshError: error.message,
          redactedPreviewPdf: "",
          redactedPreviewPdfError: error.message,
        },
      }), { persist: false });
      addLog(`脱敏预览刷新失败：${error.message}`);
      return false;
    }
  }

  function updateItem(item, patch, undoLabel) {
    if (!item || !redactionMap) return;
    const key = groupKey(item);
    updateMapItems(
      mapItems.map((candidate) => (groupKey(candidate) === key ? { ...candidate, ...patch } : candidate)),
      undefined,
      {},
      { undoLabel }
    );
  }

  function findMatchingWhitelistEntries(texts, entityType = null) {
    const list = (Array.isArray(texts) ? texts : [texts]).filter(Boolean);
    if (!list.length) return [];
    const wlMatches = (whitelistEntries || []).filter(
      (entry) => entry && entry.enabled !== false && list.some((t) => matchesDictionaryValue(t, entry.value))
    );
    if (!wlMatches.length || !entityType) return wlMatches;
    const exactType = wlMatches.filter((entry) => (entry.entity_type || "ORGANIZATION") === entityType);
    if (exactType.length > 0) return exactType;
    const oppMatches = (blacklistEntries || []).filter(
      (entry) => entry && entry.enabled !== false && list.some((t) => matchesDictionaryValue(t, entry.value))
    );
    return oppMatches.length === 0 ? wlMatches : [];
  }

  function findMatchingBlacklistEntries(texts, entityType = null) {
    const list = (Array.isArray(texts) ? texts : [texts]).filter(Boolean);
    if (!list.length) return [];
    const blMatches = (blacklistEntries || []).filter(
      (entry) => entry && entry.enabled !== false && list.some((t) => matchesDictionaryValue(t, entry.value))
    );
    if (!blMatches.length || !entityType) return blMatches;
    const exactType = blMatches.filter((entry) => (entry.entity_type || "PERSON") === entityType);
    if (exactType.length > 0) return exactType;
    const oppMatches = (whitelistEntries || []).filter(
      (entry) => entry && entry.enabled !== false && list.some((t) => matchesDictionaryValue(t, entry.value))
    );
    return oppMatches.length === 0 ? blMatches : [];
  }

  function isGroupInBlacklist(group) {
    if (!group?.item) return false;
    const texts = group.originalTexts?.length ? group.originalTexts : [group.item.original_text];
    if (Array.isArray(blacklistEntries)) {
      return findMatchingBlacklistEntries(texts, group.item.entity_type).length > 0;
    }
    return (group.sources || []).includes("blacklist") || group.item.source === "blacklist";
  }

  function isGroupInWhitelist(group) {
    if (!group?.item) return false;
    const texts = group.originalTexts?.length ? group.originalTexts : [group.item.original_text];
    return findMatchingWhitelistEntries(texts, group.item.entity_type).length > 0;
  }

  async function removeGroup(group, addToWhitelist = false, options = {}) {
    if (!group?.item) return;

    const label = group.originalTexts?.[0] || group.item.original_text;
    const wasInBlacklist = isGroupInBlacklist(group);
    if (addToWhitelist && wasInBlacklist) {
      const msg = `「${label}」已在黑名单中，不能直接加入白名单；如需修改请先移出黑名单或在黑名单列表中操作`;
      addLog(msg);
      toast({ message: msg, tone: "warning" });
      return;
    }
    const wasInWhitelist = !wasInBlacklist && isGroupInWhitelist(group);
    let whitelisted = [];
    if (addToWhitelist) {
      try {
        const saved = await postJson("/api/redaction-config/whitelist", {
          values: group.originalTexts,
          entity_type: group.item.entity_type || "ORGANIZATION",
          reject_conflict: true,
        });
        const addedItems = saved.items || [];
        whitelisted = addedItems.map((entry) => entry.id).filter(Boolean);
        const nextWl = updateCachedWhitelist(
          (current) => mergeSavedEntries(current || [], addedItems),
          whitelistEntries
        );
        setWhitelistEntries(nextWl);
        whitelistRef.current = null;
        window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      } catch (error) {
        addLog(`加入白名单失败：${error.message}`);
        toast({ message: error.message || "加入白名单失败", tone: "warning" });
        return;
      }
    }
    const nextItems = mapItems.filter((item) => groupKey(item) !== group.key);
    const removedGroupItems = mapItems
      .filter((item) => groupKey(item) === group.key)
      .map((item) =>
        wasInBlacklist && !addToWhitelist
          ? { ...item, source: "blacklist", blacklist_override: true }
          : { ...item, whitelist_override: false }
      );
    const nextSelectedId = options.nextId ?? (nextItems[0]?.id || null);
    updateMapItems(
      nextItems,
      [...(redactionMap.exclusions || []), ...removedGroupItems],
      {},
      {
        selectedId: nextSelectedId,
        undoLabel: `取消脱敏「${label}」`,
        onUndo: whitelisted.length
          ? () => {
              const idSet = new Set(whitelisted);
              const nextWl = updateCachedWhitelist(
                (current) => (current || []).filter((item) => !idSet.has(item.id)),
                whitelistEntries
              );
              setWhitelistEntries(nextWl);
              postJson("/api/redaction-config/whitelist/bulk", { ids: whitelisted, action: "delete" })
                .then(() => {
                  whitelistRef.current = null;
                  window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
                })
                .catch((error) => addLog(`移出白名单失败：${error.message}`));
            }
          : undefined,
      }
    );
    setEditingId(null);
    const message = addToWhitelist
      ? `已取消脱敏「${label}」并加入白名单，以后的文件也不再脱敏它`
      : wasInBlacklist
        ? `已在本文件取消脱敏「${label}」（全局黑名单仍生效，其他文件不受影响）`
        : wasInWhitelist
          ? `已恢复「${label}」的白名单跳过状态`
      : `已取消脱敏「${label}」${group.count > 1 ? `，共 ${group.count} 处` : ""}`;
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({
      message,
      tone: addToWhitelist ? "whitelist" : undefined,
      actionLabel: "撤销",
      onAction: () => undoReviewRef.current?.(entry),
    });
  }

  function removeOne(item, group) {
    if (!redactionMap || !item) return;
    const rest = group?.items.filter((candidate) => candidate.id !== item.id) || [];
    if (!rest.length && group) {
      void removeGroup(group);
      return;
    }
    const wasInBlacklist = isGroupInBlacklist(group);
    const nextItems = mapItems.filter((candidate) => candidate.id !== item.id);
    const nextLayout = { ...(redactionMap.pdf_layout || {}) };
    delete nextLayout[String(item.id)];
    const nextSelectedId = rest[0]?.id || nextItems[0]?.id || null;
    updateMapItems(
      nextItems,
      [
        ...(redactionMap.exclusions || []),
        wasInBlacklist ? { ...item, source: "blacklist", blacklist_override: true } : item,
      ],
      { pdf_layout: nextLayout },
      {
        selectedId: nextSelectedId,
        undoLabel: `取消一处「${item.original_text}」`,
      }
    );
    const message = `已取消这一处「${item.original_text}」，其余 ${rest.length} 处仍脱敏`;
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({
      message,
      actionLabel: "撤销",
      onAction: () => undoReviewRef.current?.(entry),
    });
  }

  async function removeFromWhitelist(entry) {
    setWhitelistBusyId(entry.id);
    try {
      await deleteJson(`/api/redaction-config/whitelist/${encodeURIComponent(entry.id)}`);
    } catch (error) {
      addLog(`移出白名单失败：${error.message}`);
      setWhitelistBusyId("");
      return;
    }
    setWhitelistBusyId("");
    const nextWl = updateCachedWhitelist(
      (current) => (current || []).filter((item) => item.id !== entry.id),
      whitelistEntries
    );
    setWhitelistEntries(nextWl);
    whitelistRef.current = null;
    window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
    const excluded = removedGroups.filter((group) =>
      group.originalTexts.some((text) => matchesDictionaryValue(text, entry.value))
    );
    let restored = false;
    if (excluded.length) {
      restoreGroups(excluded);
      restored = true;
    }
    const currentItemsAfterRestore = excluded.length
      ? [...mapItems, ...excluded.flatMap((g) => g.items)]
      : mapItems;
    const ranges = occurrenceRanges(sourceText, entry.value, currentItemsAfterRestore);
    if (ranges.length) {
      const added = await addManualRanges(ranges, entry.entity_type || "ORGANIZATION", {
        source: "manual",
        silentToast: true,
      });
      restored = restored || added;
    }
    const message = restored
      ? `已移出白名单，并恢复了这份文件里的「${entry.value}」`
      : `已移出白名单：「${entry.value}」`;
    addLog(message);
    toast({ message, tone: "whitelist" });
  }

  async function toggleWhitelistEntryFileRedaction(entry, shouldRedact) {
    if (!entry?.value || !redactionMap) return;
    if (shouldRedact) {
      const excluded = removedGroups.filter((group) =>
        group.originalTexts.some((text) => matchesDictionaryValue(text, entry.value))
      );
      const baseItems = excluded.length
        ? [...mapItems, ...excluded.flatMap((g) => g.items)]
        : mapItems;
      const ranges = occurrenceRanges(sourceText, entry.value, baseItems);
      if (excluded.length && !ranges.length) {
        restoreGroups(excluded, "", { whitelist_override: true });
        return;
      }
      if (excluded.length) {
        restoreGroups(excluded, "", { whitelist_override: true });
      }
      if (ranges.length) {
        const added = await addManualRanges(ranges, entry.entity_type || "ORGANIZATION", {
          source: "manual",
          whitelistOverride: true,
          silentToast: true,
        });
        if (added) {
          const message = `已在本文件脱敏「${entry.value}」（全局白名单仍保留，其他文件继续跳过）`;
          addLog(message);
          const undoEntry = undoHistoryRef.current.peek(activeDoc.id);
          toast({
            message,
            actionLabel: undoEntry ? "撤销" : undefined,
            onAction: undoEntry ? () => undoReviewRef.current?.(undoEntry) : undefined,
          });
        }
      }
      return;
    }
    const matchingItems = mapItems.filter((item) => matchesDictionaryValue(item.original_text, entry.value));
    if (!matchingItems.length) return;
    const matchingIds = new Set(matchingItems.map((item) => item.id));
    const nextItems = mapItems.filter((item) => !matchingIds.has(item.id));
    const removedItems = matchingItems.map((item) => ({ ...item, whitelist_override: false }));
    updateMapItems(
      nextItems,
      [...(redactionMap.exclusions || []), ...removedItems],
      {},
      { selectedId: nextItems[0]?.id || null, undoLabel: `恢复白名单跳过「${entry.value}」` }
    );
    const message = `已恢复「${entry.value}」的白名单跳过状态`;
    addLog(message);
    const undoEntry = undoHistoryRef.current.peek(activeDoc.id);
    toast({
      message,
      actionLabel: undoEntry ? "撤销" : undefined,
      onAction: undoEntry ? () => undoReviewRef.current?.(undoEntry) : undefined,
    });
  }

  async function toggleBlacklistEntryFileRedaction(entry, shouldRedact) {
    if (!entry?.value || !redactionMap) return;
    if (!shouldRedact) {
      const matchingItems = mapItems.filter((item) => matchesDictionaryValue(item.original_text, entry.value));
      if (!matchingItems.length) return;
      const matchingIds = new Set(matchingItems.map((item) => item.id));
      const nextItems = mapItems.filter((item) => !matchingIds.has(item.id));
      const removedItems = matchingItems.map((item) => ({
        ...item,
        source: "blacklist",
        blacklist_override: true,
      }));
      updateMapItems(
        nextItems,
        [...(redactionMap.exclusions || []), ...removedItems],
        {},
        { selectedId: nextItems[0]?.id || null, undoLabel: `仅本文件取消「${entry.value}」` }
      );
      const message = `已在本文件取消脱敏「${entry.value}」（全局黑名单仍生效，其他文件不受影响）`;
      addLog(message);
      const undoEntry = undoHistoryRef.current.peek(activeDoc.id);
      toast({
        message,
        actionLabel: undoEntry ? "撤销" : undefined,
        onAction: undoEntry ? () => undoReviewRef.current?.(undoEntry) : undefined,
      });
      return;
    }
    const excluded = removedGroups.filter((group) =>
      group.originalTexts.some((text) => matchesDictionaryValue(text, entry.value))
    );
    if (excluded.length) {
      restoreGroups(excluded);
    }
    const baseItems = excluded.length
      ? [...mapItems, ...excluded.flatMap((g) => g.items)]
      : mapItems;
    const ranges = occurrenceRanges(sourceText, entry.value, baseItems);
    if (ranges.length) {
      const added = await addManualRanges(ranges, entry.entity_type || "PERSON", {
        source: "blacklist",
        silentToast: true,
      });
      if (added && !excluded.length) {
        const message = `已恢复脱敏：「${entry.value}」`;
        addLog(message);
        const undoEntry = undoHistoryRef.current.peek(activeDoc.id);
        toast({
          message,
          tone: "blacklist",
          actionLabel: undoEntry ? "撤销" : undefined,
          onAction: undoEntry ? () => undoReviewRef.current?.(undoEntry) : undefined,
        });
      }
    }
  }

  async function removeFromBlacklist(entry) {
    setBlacklistBusyId(entry.id);
    try {
      await deleteJson(`/api/redaction-config/blacklist/${encodeURIComponent(entry.id)}`);
    } catch (error) {
      addLog(`移出黑名单失败：${error.message}`);
      setBlacklistBusyId("");
      return;
    }
    setBlacklistBusyId("");
    const nextBl = updateCachedBlacklist(
      (current) => (current || []).filter((item) => item.id !== entry.id),
      blacklistEntries
    );
    setBlacklistEntries(nextBl);
    window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
    if (redactionMap) {
      const matchingItems = mapItems.filter((item) => matchesDictionaryValue(item.original_text, entry.value));
      const matchingIds = new Set(matchingItems.map((item) => item.id));
      const cleanedExclusions = (redactionMap.exclusions || []).map((item) =>
        matchesDictionaryValue(item.original_text, entry.value)
          ? { ...item, source: item.source === "blacklist" ? "manual" : item.source, blacklist_override: false }
          : item
      );
      if (matchingItems.length) {
        const nextItems = mapItems.filter((item) => !matchingIds.has(item.id));
        const movedToExclusions = matchingItems.map((item) => ({
          ...item,
          source: "manual",
          blacklist_override: false,
        }));
        updateMapItems(
          nextItems,
          [...cleanedExclusions, ...movedToExclusions],
          {},
          { selectedId: nextItems[0]?.id || null, undoLabel: `移出黑名单「${entry.value}」` }
        );
      } else if (cleanedExclusions.some((item, i) => item !== (redactionMap.exclusions || [])[i])) {
        updateMapItems(mapItems, cleanedExclusions, {}, { undoable: false });
      }
    }
    const message = `已移出黑名单：「${entry.value}」`;
    addLog(message);
    toast({ message, tone: "blacklist" });
  }

  async function addGroupToBlacklist(group) {
    if (!group?.item) return;
    const values = group.originalTexts?.length ? group.originalTexts : [group.item.original_text];
    const label = values[0] || group.item.original_text;
    if (isGroupInWhitelist(group)) {
      const msg = `「${label}」已在白名单中，不能直接加入黑名单；如需修改请先移出白名单或在白名单列表中操作`;
      addLog(msg);
      toast({ message: msg, tone: "warning" });
      return;
    }
    const entityType = group.item.entity_type || "PERSON";
    try {
      const saved = await postJson("/api/redaction-config/blacklist", {
        values,
        entity_type: entityType,
        reject_conflict: true,
      });
      const addedItems = saved.items || [];
      const addedIds = addedItems.map((entry) => entry.id).filter(Boolean);
      const nextBl = updateCachedBlacklist(
        (current) => mergeSavedEntries(current || [], addedItems),
        blacklistEntries
      );
      setBlacklistEntries(nextBl);
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      updateItem(group.item, { source: "blacklist", confirmed: true }, `加入黑名单：${label}`);
      const message = `已将「${label}」加入黑名单，后续所有文件遇到该词均强制脱敏`;
      addLog(message);
      toast({
        message,
        tone: "blacklist",
        actionLabel: addedIds.length ? "撤销" : undefined,
        onAction: addedIds.length
          ? () => {
              const idSet = new Set(addedIds);
              const revertedBl = updateCachedBlacklist(
                (current) => (current || []).filter((item) => !idSet.has(item.id)),
                blacklistEntries
              );
              setBlacklistEntries(revertedBl);
              postJson("/api/redaction-config/blacklist/bulk", { ids: addedIds, action: "delete" })
                .then(() => {
                  window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
                  addLog(`已撤销加入黑名单：「${label}」`);
                })
                .catch((error) => addLog(`移出黑名单失败：${error.message}`));
            }
          : undefined,
      });
    } catch (error) {
      addLog(`加入黑名单失败：${error.message}`);
      toast({ message: error.message || "加入黑名单失败", tone: "warning" });
    }
  }

  async function removeGroupFromBlacklist(group) {
    if (!group?.item) return;
    const texts = group.originalTexts?.length ? group.originalTexts : [group.item.original_text];
    const matchedEntries = findMatchingBlacklistEntries(texts);
    const ids = matchedEntries.map((entry) => entry.id).filter(Boolean);
    if (ids.length) {
      try {
        await postJson("/api/redaction-config/blacklist/bulk", { ids, action: "delete" });
        const idSet = new Set(ids);
        const nextBl = updateCachedBlacklist(
          (current) => (current || []).filter((item) => !idSet.has(item.id)),
          blacklistEntries
        );
        setBlacklistEntries(nextBl);
        window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      } catch (error) {
        addLog(`移出黑名单失败：${error.message}`);
        return;
      }
    }
    const nextItems = mapItems.filter((item) => groupKey(item) !== group.key);
    const removedItems = mapItems
      .filter((item) => groupKey(item) === group.key)
      .map((item) => ({ ...item, source: "manual", blacklist_override: false }));
    const cleanedExclusions = (redactionMap.exclusions || []).map((item) =>
      texts.some((t) => matchesDictionaryValue(item.original_text, t))
        ? { ...item, source: item.source === "blacklist" ? "manual" : item.source, blacklist_override: false }
        : item
    );
    const label = texts[0] || group.item.original_text;
    updateMapItems(
      nextItems,
      [...cleanedExclusions, ...removedItems],
      {},
      { selectedId: nextItems[0]?.id || null, undoLabel: `移出黑名单「${label}」` }
    );
    const message = `已将「${label}」移出黑名单，并已取消本文件脱敏`;
    addLog(message);
    toast({ message, tone: "blacklist" });
  }

  async function removeGroupFromWhitelist(group) {
    if (!group?.item) return;
    const texts = group.originalTexts?.length ? group.originalTexts : [group.item.original_text];
    const matchedEntries = findMatchingWhitelistEntries(texts);
    const ids = matchedEntries.map((entry) => entry.id).filter(Boolean);
    if (ids.length) {
      try {
        await postJson("/api/redaction-config/whitelist/bulk", { ids, action: "delete" });
        const idSet = new Set(ids);
        const nextWl = updateCachedWhitelist(
          (current) => (current || []).filter((item) => !idSet.has(item.id)),
          whitelistEntries
        );
        setWhitelistEntries(nextWl);
        whitelistRef.current = null;
        window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      } catch (error) {
        addLog(`移出白名单失败：${error.message}`);
        return;
      }
    }
    const label = texts[0] || group.item.original_text;
    const message = `已将「${label}」移出白名单，保持本文件脱敏`;
    addLog(message);
    toast({ message, tone: "whitelist" });
  }

  async function convertWhitelistEntryToBlacklist(entry) {
    if (!entry?.value) return;
    setWhitelistBusyId(entry.id);
    const entityType = entry.entity_type || "PERSON";
    try {
      const saved = await postJson("/api/redaction-config/blacklist", {
        values: [entry.value],
        entity_type: entityType,
        note: entry.note || "",
        remove_conflict: true,
      });
      setWhitelistBusyId("");
      const addedItems = saved.items || [];
      const nextBl = updateCachedBlacklist(
        (current) => mergeSavedEntries(current || [], addedItems),
        blacklistEntries
      );
      setBlacklistEntries(nextBl);
      const nextWl = updateCachedWhitelist(
        (current) =>
          removeConflictingEntries(current || [], [{ value: entry.value }]).filter(
            (item) => item.id !== entry.id
          ),
        whitelistEntries
      );
      setWhitelistEntries(nextWl);
      whitelistRef.current = null;
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      const excluded = removedGroups.filter((group) =>
        group.originalTexts.some((text) => matchesDictionaryValue(text, entry.value))
      );
      const baseItems = excluded.length
        ? [...mapItems, ...excluded.flatMap((g) => g.items)]
        : mapItems;
      const ranges = occurrenceRanges(sourceText, entry.value, baseItems);
      if (excluded.length && !ranges.length) {
        restoreGroups(excluded, "", {
          source: "blacklist",
          confirmed: true,
          blacklist_override: false,
          whitelist_override: false,
        });
      } else {
        if (excluded.length) {
          restoreGroups(excluded, "", {
            source: "blacklist",
            confirmed: true,
            blacklist_override: false,
            whitelist_override: false,
          });
        }
        if (ranges.length) {
          await addManualRanges(ranges, entityType, { source: "blacklist", silentToast: true });
        } else {
          const updatedItems = baseItems.map((item) =>
            matchesDictionaryValue(item.original_text, entry.value)
              ? { ...item, source: "blacklist", confirmed: true, blacklist_override: false, whitelist_override: false }
              : item
          );
          if (updatedItems.some((item, i) => item !== baseItems[i])) {
            const restoredIds = new Set(excluded.flatMap((g) => g.items || []).map((it) => it.id));
            const nextExclusions = (redactionMap?.exclusions || []).filter((it) => !restoredIds.has(it.id));
            updateMapItems(updatedItems, nextExclusions, {}, { undoable: false });
          }
        }
      }
      const message = `已将「${entry.value}」转为黑名单，并已在当前文件脱敏`;
      addLog(message);
      toast({ message, tone: "blacklist" });
    } catch (error) {
      setWhitelistBusyId("");
      addLog(`转为黑名单失败：${error.message}`);
      toast({ message: `转为黑名单失败：${error.message}`, tone: "warning" });
    }
  }

  async function convertBlacklistEntryToWhitelist(entry) {
    if (!entry?.value) return;
    setBlacklistBusyId(entry.id);
    const entityType = entry.entity_type || "ORGANIZATION";
    try {
      const saved = await postJson("/api/redaction-config/whitelist", {
        values: [entry.value],
        entity_type: entityType,
        note: entry.note || "",
        remove_conflict: true,
      });
      setBlacklistBusyId("");
      const addedItems = saved.items || [];
      const nextWl = updateCachedWhitelist(
        (current) => mergeSavedEntries(current || [], addedItems),
        whitelistEntries
      );
      setWhitelistEntries(nextWl);
      const nextBl = updateCachedBlacklist(
        (current) =>
          removeConflictingEntries(current || [], [{ value: entry.value }]).filter(
            (item) => item.id !== entry.id
          ),
        blacklistEntries
      );
      setBlacklistEntries(nextBl);
      whitelistRef.current = null;
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      if (redactionMap) {
        const matchingItems = mapItems.filter((item) => matchesDictionaryValue(item.original_text, entry.value));
        const matchingIds = new Set(matchingItems.map((item) => item.id));
        const cleanedExclusions = (redactionMap.exclusions || []).map((item) =>
          matchesDictionaryValue(item.original_text, entry.value)
            ? { ...item, source: item.source === "blacklist" ? "manual" : item.source, blacklist_override: false }
            : item
        );
        if (matchingItems.length) {
          const nextItems = mapItems.filter((item) => !matchingIds.has(item.id));
          const removedItems = matchingItems.map((item) => ({
            ...item,
            source: item.source === "blacklist" ? "manual" : item.source,
            blacklist_override: false,
            whitelist_override: false,
          }));
          updateMapItems(
            nextItems,
            [...cleanedExclusions, ...removedItems],
            {},
            { selectedId: nextItems[0]?.id || null, undoLabel: `转白名单「${entry.value}」` }
          );
        }
      }
      const message = `已将「${entry.value}」转为白名单，并已取消本文件脱敏`;
      addLog(message);
      toast({ message, tone: "whitelist" });
    } catch (error) {
      setBlacklistBusyId("");
      addLog(`转为白名单失败：${error.message}`);
      toast({ message: `转为白名单失败：${error.message}`, tone: "warning" });
    }
  }

  async function createCustomTypeInline(name, exampleOrList = "") {
    try {
      const isObj =
        exampleOrList
        && typeof exampleOrList === "object"
        && !Array.isArray(exampleOrList);
      const examples = Array.isArray(exampleOrList)
        ? exampleOrList
        : Array.isArray(exampleOrList?.examples)
          ? exampleOrList.examples
          : [];
      const exampleText = typeof exampleOrList === "string" ? exampleOrList : "";
      const definition = isObj ? String(exampleOrList.definition || "").trim() : "";
      const result = await createCustomTypeShared({
        postJson,
        name,
        definition,
        exampleText,
        examples,
        customTypes,
      });
      if (!result) return null;
      if (result.isNew) {
        setCustomTypes(result.nextCustomTypes);
        if (uploadMode === "redact") {
          const nextUpload = uploadEntityTypes.includes(result.code)
            ? uploadEntityTypes
            : [...uploadEntityTypes, result.code];
          persistUploadEntityTypes(nextUpload);
        } else {
          const nextTypes = entityTypes.includes(result.code)
            ? entityTypes
            : [...entityTypes, result.code];
          setEntityTypes(nextTypes);
          const projectionArgs = [
            nextTypes,
            extraRuleIds,
            sealRegionEnabled,
            true,
            signatureRegionEnabled,
            qrcodeRegionEnabled,
            logoRegionEnabled,
            result.nextCustomTypes,
            `启用自定义字段「${result.created.name}」`,
          ];
          queueMicrotask(() => scheduleSelectionProjection(...projectionArgs));
        }
        window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
        addLog(`已创建自定义脱敏类型「${result.created.name}」`);
      } else if (examples.length || exampleText) {
        const appended = await appendCustomTypeTermsShared({
          putJson,
          typeCode: result.code,
          terms: [...examples, ...(exampleText ? [exampleText] : [])],
          customTypes: result.nextCustomTypes,
        });
        if (appended?.added?.length) {
          setCustomTypes(appended.nextCustomTypes);
          if (entityTypes.includes(result.code)) {
            scheduleSelectionProjection(
              entityTypes,
              extraRuleIds,
              sealRegionEnabled,
              true,
              signatureRegionEnabled,
              qrcodeRegionEnabled,
              logoRegionEnabled,
              appended.nextCustomTypes
            );
          }
          window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
        }
      }
      return result.code;
    } catch (error) {
      addLog(`创建自定义类型失败：${error.message}`);
      toast({ message: `创建自定义类型失败：${error.message}` });
      return null;
    }
  }

  async function updateCustomTypeExamplesInline(typeOrId, examplesOrPatch = []) {
    try {
      const isPatch =
        examplesOrPatch
        && typeof examplesOrPatch === "object"
        && !Array.isArray(examplesOrPatch);
      const result = await updateCustomTypeExamplesShared({
        putJson,
        typeOrId,
        examples: Array.isArray(examplesOrPatch)
          ? examplesOrPatch
          : examplesOrPatch?.examples,
        name: isPatch ? examplesOrPatch.name : undefined,
        definition: isPatch ? examplesOrPatch.definition : undefined,
        customTypes,
      });
      if (!result) return false;
      setCustomTypes(result.nextCustomTypes);
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      if (entityTypes.includes(result.updated.code)) {
        scheduleSelectionProjection(
          entityTypes,
          extraRuleIds,
          sealRegionEnabled,
          true,
          signatureRegionEnabled,
          qrcodeRegionEnabled,
          logoRegionEnabled,
          result.nextCustomTypes
        );
      }
      addLog(`已更新「${result.updated.name}」词条（共 ${(result.updated.examples || []).length} 条）`);
      return true;
    } catch (error) {
      addLog(`更新自定义词条失败：${error.message}`);
      toast({ message: `更新自定义词条失败：${error.message}`, tone: "warning" });
      return false;
    }
  }

  async function deleteCustomTypeInline(type) {
    try {
      const result = await deleteCustomTypeShared({
        deleteJson,
        typeOrId: type?.customId || type?.id,
        customTypes,
      });
      if (!result) return false;
      setCustomTypes(result.nextCustomTypes);
      const nextTypes = entityTypes.filter((id) => id !== result.deleted.code);
      setEntityTypes(nextTypes);
      if (uploadEntityTypes.includes(result.deleted.code)) {
        persistUploadEntityTypes(uploadEntityTypes.filter((id) => id !== result.deleted.code));
      }
      scheduleSelectionProjection(
        nextTypes,
        extraRuleIds,
        sealRegionEnabled,
        true,
        signatureRegionEnabled,
        qrcodeRegionEnabled,
        logoRegionEnabled,
        result.nextCustomTypes,
        ""
      );
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      addLog(`已删除自定义字段「${result.deleted.name}」`);
      return true;
    } catch (error) {
      addLog(`删除自定义字段失败：${error.message}`);
      toast({ message: `删除自定义字段失败：${error.message}`, tone: "warning" });
      return false;
    }
  }

  function autoDepositCustomTypeTerms(typeCode, rawTerms) {
    if (!String(typeCode || "").startsWith("CUSTOM_")) return;
    void appendCustomTypeTermsShared({
      putJson,
      typeCode,
      terms: rawTerms,
      customTypes,
    })
      .then((res) => {
        if (res?.added?.length) {
          setCustomTypes(res.nextCustomTypes);
          window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
        }
      })
      .catch(() => {});
  }

  function removeBucket(bucket) {
    if (!redactionMap || !bucket?.groups?.length) return;
    const removingKeys = new Set(bucket.groups.map((group) => group.key));
    const removedItems = mapItems.filter((item) => removingKeys.has(groupKey(item)));
    if (!removedItems.length) return;
    const nextItems = mapItems.filter((item) => !removingKeys.has(groupKey(item)));
    const nextSelectedId = nextItems[0]?.id || null;
    updateMapItems(
      nextItems,
      [...(redactionMap.exclusions || []), ...removedItems],
      {},
      {
        selectedId: nextSelectedId,
        undoLabel: `全部取消「${bucket.label}」`,
      }
    );
    setEditingId(null);
    const message = `已取消全部「${bucket.label}」，共 ${removedItems.length} 处`;
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({ message, actionLabel: "撤销", onAction: () => undoReviewRef.current?.(entry) });
  }

  function restoreGroup(group) {
    restoreGroups([group]);
  }

  function restoreBucket(bucket) {
    if (!bucket?.groups?.length) return;
    restoreGroups(bucket.groups, bucket.label);
  }

  function restoreGroups(groups, bucketLabel = "", itemPatch = {}) {
    const items = groups.flatMap((group) => group?.items || []);
    if (!redactionMap || !items.length) return;
    const label = bucketLabel || groups[0].originalTexts[0];
    const restoring = items.filter(
      (item) => !mapItems.some((current) => current.start < item.end && item.start < current.end)
    );
    if (!restoring.length) {
      addLog(`「${label}」所在位置已有其他结果，无法恢复`);
      return;
    }
    const restoredIds = new Set(restoring.map((item) => item.id));
    // confirmed marks a user decision, which re-recognition keeps.
    updateMapItems(
      [...mapItems, ...restoring.map((item) => ({ ...item, confirmed: true, ...itemPatch }))],
      (redactionMap.exclusions || []).filter((item) => !restoredIds.has(item.id)),
      {},
      { selectedId: restoring[0].id, undoLabel: `恢复「${label}」` }
    );
    const message = bucketLabel
      ? `已恢复全部「${bucketLabel}」，共 ${restoring.length} 处`
      : `已恢复脱敏：${label}`;
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({ message, actionLabel: "撤销", onAction: () => undoReviewRef.current?.(entry) });
  }

  function changeGroupType(group, type) {
    if (!group?.item) return;
    const latestDoc = documentsRef.current.find((doc) => doc.id === activeIdRef.current) || activeDoc;
    const currentMap = latestDoc?.redactionMap || redactionMap;
    const currentItems = currentMap?.items || mapItems;
    const customSpec =
      customTypes.find((item) => item.code === type)
      || (loadCachedCustomTypes() || []).find((item) => item?.code === type);
    const nextLabel = customSpec?.name || entityLabel(type);
    const cleanTypeLabel = String(nextLabel || type).replace(/[\s{}]+/g, "").slice(0, 40);
    const groupTextSet = new Set(
      (group.originalTexts?.length ? group.originalTexts : [group.item.original_text])
        .map((t) => compactText(t))
        .filter(Boolean)
    );
    const isTargetItem = (candidate) =>
      groupKey(candidate) === group.key || groupTextSet.has(compactText(candidate.original_text));
    const alreadyConverted =
      currentItems.some(isTargetItem)
      && currentItems.filter(isTargetItem).every((item) => item.entity_type === type && item.confirmed);
    if (group.item.entity_type === type && alreadyConverted) return;

    const existingForType = currentItems.filter(
      (item) => item.entity_type === type && !isTargetItem(item)
    );
    const usedTokens = new Set(
      currentItems.filter((item) => !isTargetItem(item)).map((item) => item.redacted_text)
    );
    let idx = existingForType.length;
    let nextToken = "";
    const existingSameVal = currentItems.find(
      (item) => item.entity_type === type && isTargetItem(item) && item.redacted_text
    );
    if (existingSameVal?.redacted_text && !usedTokens.has(existingSameVal.redacted_text)) {
      nextToken = existingSameVal.redacted_text;
    } else {
      do {
        idx += 1;
        nextToken = `{{${cleanTypeLabel}_${String(idx).padStart(4, "0")}}}`;
      } while (usedTokens.has(nextToken));
    }
    const patch = {
      entity_type: type,
      redacted_text: nextToken,
      confirmed: true,
      field_name: customSpec ? customSpec.name : "",
      custom_type_id: customSpec ? customSpec.id : "",
    };
    pendingTypeRevertRef.current = {
      docId: latestDoc.id,
      redactionMap: currentMap,
      redactedText: latestDoc.redactedText,
    };
    const applied = updateMapItems(
      currentItems.map((candidate) => (isTargetItem(candidate) ? { ...candidate, ...patch } : candidate)),
      currentMap?.exclusions || [],
      {},
      { undoLabel: `修改类型：${group.originalTexts[0]}` }
    );
    if (!applied) {
      pendingTypeRevertRef.current = null;
      return;
    }
    void settleTypeChange(latestDoc.id);
    expandType(type);
    if (customSpec) {
      autoDepositCustomTypeTerms(type, group.originalTexts || [group.item.original_text]);
    }
    addLog(`已把「${group.originalTexts[0]}」改为${nextLabel}`);
  }

  async function addManualEntity() {
    if (!redactionMap) {
      addLog("请先识别一次，再手动添加字段");
      return;
    }
    if (!viewingHighlight && previewKind !== "xlsx" && !(previewKind === "pdf" && pdfPicks.length)) {
      if (!highlightReady) {
        addLog("请等脱敏完成后再添加字段");
        return;
      }
      setSourceMode("review");
      addLog("请在原件预览里选中要脱敏的文字后再添加");
      return;
    }

    let ranges = collectManualRanges({
      textarea: document.querySelector(".doc-pane textarea"),
      excelRoot: sourceReviewRef.current,
      sourceText,
      selection: window.getSelection(),
      pickedCells: previewKind === "pdf" ? pdfPicks : excelPicks,
    });
    if (previewKind === "xlsx" && ranges.length) {
      const seen = new Set(ranges.map((r) => `${r.start}:${r.end}`));
      const uniqueTexts = [...new Set(ranges.map((r) => String(r.originalText || "").trim()).filter(Boolean))];
      for (const text of uniqueTexts) {
        for (const match of occurrenceRanges(sourceText, text, mapItems)) {
          const key = `${match.start}:${match.end}`;
          if (!seen.has(key)) {
            seen.add(key);
            ranges.push(match);
          }
        }
      }
    }
    if (!(await addManualRanges(ranges, manualType))) {
      addLog(
        previewKind === "xlsx"
          ? "请先点选未脱敏的单元格，或拖选单元格里的文字"
          : previewKind === "pdf"
            ? "请先在页面上框选字段，或打开原文选中文字"
            : "请先在原文中选中需要脱敏的文字"
      );
    }
  }

  function recommendForSelection(text, range = null, fallbackType = manualType) {
    const rec = recommendManualTypes(text, {
      sourceText,
      range,
      blacklistEntries: blacklistEntries || [],
      whitelistEntries: whitelistEntries || [],
      customTypes: customTypes || [],
      fallback: fallbackType || manualType,
    });
    if (fallbackType && !rec.recommended.includes(fallbackType)) {
      return {
        ...rec,
        recommended: [rec.recommended[0], fallbackType, ...rec.recommended.slice(1)]
          .filter(Boolean)
          .slice(0, 3),
      };
    }
    return rec;
  }

  // The toolbar offered for a text selection in the source or the redacted preview, or null.
  // In the redacted preview only text between placeholders can be picked; when its exact
  // source position cannot be confirmed, the toolbar still marks every occurrence.
  function selectionToolFor(selection, pane = "source") {
    if (!redactionMap || isRestorePreview || !selection || selection.isCollapsed) return null;
    const root = pane === "source" ? sourceReviewRef.current : redactedRef.current;
    if (!root || (pane === "source" && !viewingHighlight)) return null;
    const shown = rangesFromDomSelection(
      root,
      pane === "source" || previewKind === "xlsx" ? sourceText : redactedText,
      selection
    );
    if (shown.length !== 1) return null;
    const text = shown[0].originalText.trim();
    if (!text || text.length > 200 || shown[0].originalText !== text) return null;
    if (pane !== "source" && !occurrenceRanges(sourceText, text, []).length) return null;
    const range =
      pane === "source"
        ? shown[0]
        : shown[0].inSourceSpace
          ? shown[0]
          : previewKind === "xlsx"
            ? shown[0].start >= 0 && shown[0].end > shown[0].start
              ? shown[0]
              : null
            : redactedRangeToSource(sourceText, shownMapItems, shown[0]);
    const matched = occurrenceRanges(sourceText, text, mapItems);
    const rect = selection.getRangeAt(0).getBoundingClientRect();
    return manualTextTool(text, range, matched, rect.left + rect.width / 2, rect.bottom, range || matched[0]);
  }

  function manualTextTool(text, range, matched, x, y, tableAnchor = range) {
    const rec = recommendForSelection(text, range || matched[0] || null);
    const inBlacklist = findMatchingBlacklistEntries([text], rec.primary).length > 0;
    const inWhitelist = !inBlacklist && findMatchingWhitelistEntries([text], rec.primary).length > 0;
    const tableVector = tableAnchor
      ? locateTableVectorRanges(sourceText, tableAnchor, sourceFile?.workbook)
      : null;
    return {
      range,
      ranges: matched,
      text,
      count: matched.length,
      type: rec.primary,
      recommendedTypes: rec.recommended,
      inBlacklist,
      inWhitelist,
      tableVector,
      x, y,
    };
  }

  async function handlePagePickText(pick) {
    if (!redactionMap || isRestorePreview || !pick) return;
    if (pick.kind === "office-text") {
      const shown = pick.mode === "redacted" ? redactedText : sourceText;
      const match = locateWordSelection(sourceText, shown, shownMapItems, pick);
      setSelectionTool(match ? manualTextTool(match.text, match.range, match.ranges, pick.x, pick.y) : null);
      if (pick.reason === "too-long") toast({ message: "一次最多选择 200 个字符，请缩小选区。" });
      else if (pick.text && !match) toast({ message: "无法定位到可标记的原文。请避开已脱敏字段，或连同相邻文字一起选取。" });
      return;
    }
    if (pick.text) {
      const located = locatePickedTextInSource(sourceText, pick.text, mapItems, {
        page: pick.page,
        bbox: pick.bbox,
        bboxes: pick.bboxes,
        coordinate_space: "normalized",
      });
      if (located.ranges.length > 0 && located.primary) {
        const rec = recommendForSelection(located.text, located.primary);
        const inBlacklist = findMatchingBlacklistEntries([located.text], rec.primary).length > 0;
        const inWhitelist = !inBlacklist && findMatchingWhitelistEntries([located.text], rec.primary).length > 0;
        const tableVector = locateTableVectorRanges(sourceText, located.primary, sourceFile?.workbook);
        setPdfPicks([located.primary]);
        setSelectionTool({
          range: located.primary,
          ranges: located.ranges,
          text: located.text,
          count: located.ranges.length,
          type: rec.primary,
          recommendedTypes: rec.recommended,
          inBlacklist,
          inWhitelist,
          tableVector,
          x: pick.x,
          y: pick.y,
        });
        return;
      }
    }
    if (previewKind !== "pdf" && previewKind !== "docx" && previewKind !== "pptx" && sourceFile?.type !== "image") return;
    const imagePdf = sourceFile?.type === "image" && Boolean(sourceFile.ocrPdfBase64 || sourceFile.blobUrls?.ocrPdfBase64);
    const isOfficeDoc = previewKind === "docx" || previewKind === "pptx";
    const fileBase64 = imagePdf
      ? sourceFile.ocrPdfBase64
      : isOfficeDoc && persistableDocId(activeDoc.id)
        ? ""
        : sourceFile?.originalBase64;
    try {
      const payload = await postJson("/api/pdf-text-at-region", {
        file_base64: imagePdf ? (fileBase64 || "") : storedPdfOr(sourceFile, activeDoc.id, fileBase64 || ""),
        page: pick.page,
        bbox: pick.rawBBox || pick.bbox,
        start_point: pick.startPoint,
        end_point: pick.endPoint,
        coordinate_space: "normalized",
        source_text: sourceText,
        pdf_meta: sourceFile?.pdfMeta || {},
        document_id: persistableDocId(activeDoc.id),
      });
      const allRanges = (payload.ranges || [])
        .map((range) => ({
          start: range.start,
          end: range.end,
          originalText: String(range.original_text || "").trim(),
          page: range.page || pick.page,
          bbox: range.bbox || pick.bbox,
          ...(Array.isArray(range.bboxes) && range.bboxes.length
            ? { bboxes: range.bboxes }
            : Array.isArray(pick.bboxes) && pick.bboxes.length
              ? { bboxes: pick.bboxes }
              : {}),
          coordinate_space: range.coordinate_space || "normalized",
        }))
        .filter((range) => range.originalText);
      const uncoveredRanges = allRanges.filter(
        (range) => !mapItems.some((item) => item.start <= range.start && range.end <= item.end)
      );
      const ranges = uncoveredRanges.length ? uncoveredRanges : allRanges;
      if (!ranges.length) {
        addLog("请先在页面上框选字段，或打开原文选中文字");
        return;
      }
      const primary = ranges[0];
      const rec = recommendForSelection(primary.originalText, primary);
      const inBlacklist = findMatchingBlacklistEntries([primary.originalText], rec.primary).length > 0;
      const inWhitelist = !inBlacklist && findMatchingWhitelistEntries([primary.originalText], rec.primary).length > 0;
      const tableVector = locateTableVectorRanges(sourceText, primary, sourceFile?.workbook);
      setPdfPicks([primary]);
      setSelectionTool({
        range: primary,
        ranges,
        text: primary.originalText,
        count: ranges.length,
        type: rec.primary,
        recommendedTypes: rec.recommended,
        inBlacklist,
        inWhitelist,
        tableVector,
        x: pick.x,
        y: pick.y,
      });
    } catch (error) {
      addLog(`手动字段添加失败：${error.message}`);
    }
  }

  function handleExcelToggleCell(cellOrBatch) {
    if (!cellOrBatch) return;
    if (cellOrBatch.clearSelection) {
      setExcelPicks([]);
      setSelectionTool(null);
      return;
    }
    if (cellOrBatch.batch && Array.isArray(cellOrBatch.cells)) {
      const nextPicks = togglePickedCellsBatch(excelPicks, cellOrBatch.cells, cellOrBatch);
      setExcelPicks(nextPicks);
      if (!cellOrBatch.cells.some((cell) => nextPicks.some((picked) => picked.start === cell.start && picked.end === cell.end))) {
        setSelectionTool(null);
        return;
      }
      if (cellOrBatch.rect && cellOrBatch.cells.length > 0) {
        const sampleText = cellOrBatch.headerCell?.originalText || cellOrBatch.cells[0]?.originalText || "";
        const rec = recommendForSelection(sampleText, cellOrBatch.cells[0], manualType);
        const allCells = cellOrBatch.allCells || cellOrBatch.cells;
        const existingInVectorCount = mapItems.filter((item) =>
          allCells.some((c) => item.start < c.end && c.start < item.end)
        ).length;
        setSelectionTool({
          mode: "table-vector",
          vectorLabel: cellOrBatch.label || (cellOrBatch.kind === "row" ? "整行" : "整列"),
          ranges: cellOrBatch.cells,
          allColumnRanges: cellOrBatch.kind === "column" ? allCells : null,
          existingInVectorCount,
          text: sampleText,
          type: rec.primary,
          recommendedTypes: rec.recommended,
          x: cellOrBatch.rect.left + cellOrBatch.rect.width / 2,
          y: cellOrBatch.rect.bottom,
        });
      }
      return;
    }
    if (!(cellOrBatch.end > cellOrBatch.start)) return;
    const nextPicks = togglePickedCell(excelPicks, cellOrBatch, cellOrBatch);
    setExcelPicks(nextPicks);
    if (!nextPicks.some((picked) => picked.start === cellOrBatch.start && picked.end === cellOrBatch.end)) {
      setSelectionTool(null);
      return;
    }
    const cellText = String(cellOrBatch.originalText || cellOrBatch.text || "").trim();
    if (cellOrBatch.rect && cellText && cellOrBatch.end > cellOrBatch.start) {
      const matched = occurrenceRanges(sourceText, cellText, mapItems);
      const primaryRange = { start: cellOrBatch.start, end: cellOrBatch.end, originalText: cellText };
      const rec = recommendForSelection(cellText, primaryRange, manualType);
      const inBlacklist = findMatchingBlacklistEntries([cellText], rec.primary).length > 0;
      const inWhitelist = !inBlacklist && findMatchingWhitelistEntries([cellText], rec.primary).length > 0;
      const tableVector = locateTableVectorRanges(sourceText, primaryRange, sourceFile?.workbook);
      setSelectionTool({
        range: primaryRange,
        ranges: matched.length ? matched : [primaryRange],
        text: cellText,
        count: matched.length || 1,
        type: rec.primary,
        recommendedTypes: rec.recommended,
        inBlacklist,
        inWhitelist,
        tableVector,
        x: cellOrBatch.rect.left + cellOrBatch.rect.width / 2,
        y: cellOrBatch.rect.bottom,
      });
    }
  }

  async function markTableVectorRanges(ranges, type, vectorLabel = "整列") {
    setSelectionTool(null);
    window.getSelection()?.removeAllRanges();
    if (!Array.isArray(ranges) || !ranges.length) return;
    const effectiveType = type || manualType;
    setManualType(effectiveType);
    await addManualRanges(ranges, effectiveType, { source: "manual" });
    addLog(`已按「${entityLabel(effectiveType)}」批量脱敏${vectorLabel}（${ranges.length} 个单元格）`);
  }

  function removeTableVectorRanges(ranges, vectorLabel = "整列") {
    setSelectionTool(null);
    if (!redactionMap || !Array.isArray(ranges) || !ranges.length) return;
    const removedItems = mapItems.filter((item) =>
      ranges.some((r) => item.start < r.end && r.start < item.end)
    );
    if (!removedItems.length) return;
    const removedIds = new Set(removedItems.map((item) => item.id));
    const nextItems = mapItems.filter((item) => !removedIds.has(item.id));
    updateMapItems(
      nextItems,
      [...(redactionMap.exclusions || []), ...removedItems],
      {},
      { selectedId: nextItems[0]?.id || null, undoLabel: `取消${vectorLabel}脱敏` }
    );
    setExcelPicks([]);
    const message = `已取消${vectorLabel}内的 ${removedItems.length} 处脱敏`;
    addLog(message);
    const entry = undoHistoryRef.current.peek(activeDoc.id);
    toast({
      message,
      actionLabel: entry ? "撤销" : undefined,
      onAction: entry ? () => undoReviewRef.current?.(entry) : undefined,
    });
  }

  async function markSelection(tool, everywhere, { blacklist = false, removeWhitelist = false } = {}) {
    setSelectionTool(null);
    window.getSelection()?.removeAllRanges();
    if (blacklist && tool.text && findMatchingWhitelistEntries([tool.text], tool.type).length > 0) {
      const msg = `「${tool.text}」已在白名单中，不能直接加入黑名单；如需修改请先移出白名单或在白名单列表中操作`;
      addLog(msg);
      toast({ message: msg, tone: "warning" });
      return;
    }
    const ranges =
      everywhere || blacklist || removeWhitelist || !tool.range
        ? tool.ranges?.length
          ? tool.ranges
          : occurrenceRanges(sourceText, tool.text, mapItems)
        : [tool.range];
    setManualType(tool.type);
    const isBlSource = Boolean(blacklist || tool.inBlacklist);
    const customToast = Boolean(blacklist || removeWhitelist || tool.inWhitelist || tool.inBlacklist);
    const added = await addManualRanges(ranges, tool.type, {
      source: isBlSource ? "blacklist" : "manual",
      whitelistOverride: Boolean(tool.inWhitelist && !removeWhitelist),
      silentToast: customToast,
    });
    if (!added && !blacklist && !removeWhitelist) {
      addLog(`「${tool.text}」已经在脱敏结果里了`);
      return;
    }
    if (removeWhitelist && tool.text) {
      const matchedWl = findMatchingWhitelistEntries([tool.text]);
      const wlIds = matchedWl.map((entry) => entry.id).filter(Boolean);
      if (wlIds.length) {
        const idSet = new Set(wlIds);
        const nextWl = updateCachedWhitelist(
          (current) => (current || []).filter((item) => !idSet.has(item.id)),
          whitelistEntries
        );
        setWhitelistEntries(nextWl);
        try {
          await postJson("/api/redaction-config/whitelist/bulk", { ids: wlIds, action: "delete" });
          whitelistRef.current = null;
          window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
        } catch (error) {
          addLog(`移出白名单失败：${error.message}`);
        }
      }
      const message = `已将「${tool.text}」移出白名单，并已在本文件脱敏`;
      addLog(message);
      const entry = undoHistoryRef.current.peek(activeDoc.id);
      toast({
        message,
        tone: "whitelist",
        actionLabel: entry ? "撤销" : undefined,
        onAction: entry ? () => undoReviewRef.current?.(entry) : undefined,
      });
      return;
    }
    if (blacklist && tool.text) {
      try {
        const saved = await postJson("/api/redaction-config/blacklist", {
          values: [tool.text],
          entity_type: tool.type,
          reject_conflict: true,
        });
        const addedItems = saved.items || [];
        const addedIds = addedItems.map((entry) => entry.id).filter(Boolean);
        const nextBl = updateCachedBlacklist(
          (current) => mergeSavedEntries(current || [], addedItems),
          blacklistEntries
        );
        setBlacklistEntries(nextBl);
        window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
        if (!added && redactionMap) {
          const updated = mapItems.map((item) =>
            matchesDictionaryValue(item.original_text, tool.text)
              ? { ...item, source: "blacklist", confirmed: true, entity_type: tool.type }
              : item
          );
          if (updated.some((item, i) => item !== mapItems[i])) {
            updateMapItems(updated, redactionMap.exclusions, {}, { undoLabel: `加入黑名单：${tool.text}` });
          }
        }
        const message = `已脱敏「${tool.text}」并加入黑名单，后续所有文件遇到该词均强制脱敏`;
        addLog(message);
        const entry = undoHistoryRef.current.peek(activeDoc.id);
        toast({
          message,
          tone: "blacklist",
          actionLabel: "撤销",
          onAction: () => {
            if (addedIds.length) {
              const idSet = new Set(addedIds);
              const revertedBl = updateCachedBlacklist(
                (current) => (current || []).filter((item) => !idSet.has(item.id)),
                blacklistEntries
              );
              setBlacklistEntries(revertedBl);
              postJson("/api/redaction-config/blacklist/bulk", { ids: addedIds, action: "delete" })
                .then(() =>
                  window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }))
                )
                .catch(() => {});
            }
            if (entry) undoReviewRef.current?.(entry);
          },
        });
      } catch (error) {
        addLog(`加入黑名单失败：${error.message}`);
        toast({ message: error.message || "加入黑名单失败", tone: "warning" });
      }
      return;
    }
    if (tool.inBlacklist && added) {
      const message = `已恢复本文件脱敏：「${tool.text}」`;
      addLog(message);
      const entry = undoHistoryRef.current.peek(activeDoc.id);
      toast({
        message,
        tone: "blacklist",
        actionLabel: entry ? "撤销" : undefined,
        onAction: entry ? () => undoReviewRef.current?.(entry) : undefined,
      });
      return;
    }
    if (tool.inWhitelist && added) {
      const message = `已在本文件脱敏「${tool.text}」（全局白名单仍保留，其他文件继续跳过）`;
      addLog(message);
      const entry = undoHistoryRef.current.peek(activeDoc.id);
      toast({
        message,
        actionLabel: entry ? "撤销" : undefined,
        onAction: entry ? () => undoReviewRef.current?.(entry) : undefined,
      });
    }
  }

  // Adds manual fields for the given source ranges; false when nothing was new.
  async function addManualRanges(ranges, type, options = {}) {
    const customSpec = customTypes.find((item) => item.code === type);
    const optimistic = buildManualItems(ranges, type, customSpec?.name || entityLabel(type), mapItems, {
      source: options?.source || "manual",
      fieldName: customSpec?.name || "",
      customTypeId: customSpec?.id || "",
      whitelistOverride: Boolean(options?.whitelistOverride),
      exclusions: redactionMap?.exclusions || [],
    });
    if (!optimistic.length) return false;
    const targetDocId = activeDoc.id;
    const prevMap = redactionMap;
    const prevRedactedText = redactedText;
    const prevSelectedId = selectedId;
    const retained = mapItems.filter(item => !optimistic.some(next => next.start < item.end && item.start < next.end));
    const buildLayoutPatch = (itemsList) => {
      const patch = {};
      for (const item of itemsList) {
        const pick = ranges.find(
          (range) =>
            range.start === item.start &&
            range.end === item.end &&
            (Array.isArray(range.bboxes) || Array.isArray(range.bbox))
        );
        if (pick && Number.isFinite(pick.page)) {
          const boxes =
            Array.isArray(pick.bboxes) && pick.bboxes.length
              ? pick.bboxes
              : Array.isArray(pick.bbox)
                ? [pick.bbox]
                : [];
          if (boxes.length) {
            patch[item.id] = boxes.map((bbox) => ({
              page: pick.page,
              bbox,
              coordinate_space: pick.coordinate_space || "normalized",
            }));
          }
        }
      }
      return patch;
    };
    const exclusions = (redactionMap?.exclusions || []).filter(
      (item) => !optimistic.some((next) => next.start < item.end && item.start < next.end)
    );
    const texts = [...new Set(optimistic.map((item) => item.original_text))];
    const summary = texts.length === 1
      ? `「${texts[0]}」${optimistic.length > 1 ? ` ${optimistic.length} 处` : ""}`
      : `${optimistic.length} 处`;

    // Apply immediately so the user sees the new highlight and result row in 0ms.
    updateMapItems([...retained, ...optimistic], exclusions, {
      pdf_layout: {
        ...(redactionMap?.pdf_layout || {}),
        ...buildLayoutPatch(optimistic),
      },
    }, { selectedId: optimistic[0].id, undoLabel: `标记${summary}` });
    setExcelPicks([]);
    setPdfPicks([]);
    if (customSpec && texts.length) {
      autoDepositCustomTypeTerms(type, texts);
    }
    if (!options?.silentToast) {
    addLog(`已标记${summary}`);
    const entry = undoHistoryRef.current.peek(targetDocId);
    toast({ message: `已标记${summary}`, actionLabel: "撤销", onAction: () => undoReviewRef.current?.(entry) });
    }

    try {
      const allocated = await postJson("/api/manual-fields", {
        text: sourceText,
        items: optimistic,
        document_id: persistableDocId(targetDocId),
      });
      const serverItems = allocated?.items || [];
      const tokenChanged =
        serverItems.length === optimistic.length &&
        serverItems.some(
          (srv, i) =>
            srv.redacted_text !== optimistic[i].redacted_text ||
            srv.field_name !== optimistic[i].field_name ||
            srv.custom_type_id !== optimistic[i].custom_type_id
        );
      if (tokenChanged && activeIdRef.current === targetDocId) {
        updateMapItems([...retained, ...serverItems], exclusions, {
          pdf_layout: {
            ...(prevMap?.pdf_layout || {}),
            ...buildLayoutPatch(serverItems),
          },
        }, { selectedId: serverItems[0].id, undoable: false });
      }
    } catch (error) {
      popUndoSnapshot(targetDocId);
      patchDocument(
        targetDocId,
        { redactionMap: prevMap, redactedText: prevRedactedText, selectedId: prevSelectedId },
        { immediate: true }
      );
      addLog(`手动字段添加失败：${error.message}`);
    }
    return true;
  }

  // Rows for the "脱敏下载" list: every redacted document, plus the open unsaved one (the sample).
  function redactPickRows() {
    const docs = activeDoc.isDraft && activeDoc.redactionMap ? [activeDoc, ...redactedDocs] : redactedDocs;
    return redactDownloadRows(docs, {
      activeId: activeDoc.id,
      isBusy: (doc) => recognizingIds.has(doc.id) && docJobs[doc.id]?.status !== "paused",
      statusOf: (doc) => fileQueueStatus(doc, recognizingIds, docJobs),
    });
  }

  function restorePickRows() {
    return restoreDownloadRows(restoredDocs, {
      downloadOf: restoredDownloadFor,
      parentNames: Object.fromEntries(fileDocs.map((doc) => [doc.id, doc.name])),
    });
  }

  function draftExportName(doc, redactNames) {
    const name = doc.sourceFile?.name || doc.name || "未命名.txt";
    const extension = /\.[a-z0-9]{1,10}$/i.exec(name)?.[0] || ".txt";
    const suffix = { black_box: "涂黑", asterisk: "星号脱敏" }[normalizeRedactionMode(doc.sourceFile?.redactionMode || doc.redactionMap?.redaction_mode)] || "脱敏";
    let base = name.replace(/\.[^.]+$/, "") || "文档";
    if (redactNames) {
      if (!draftExportNamesRef.current[doc.id]) draftExportNamesRef.current[doc.id] = "文档_" + Array.from(window.crypto.getRandomValues(new Uint8Array(8)), (byte) => byte.toString(16).padStart(2, "0")).join("");
      base = draftExportNamesRef.current[doc.id];
    }
    return `${base}_${suffix}${extension}`;
  }

  async function flushExportSaves(ids) {
    for (const id of ids) {
      const pending = persistLatestRef.current[id];
      if (pending) persistWorkspace(pending, { immediate: true });
    }
    await Promise.all(ids.map((id) => persistRunner.idle(id)));
    const failed = ids.filter((id) => failedSaveIdsRef.current.has(id));
    if (failed.length) {
      const names = failed.map((id) => persistLatestRef.current[id]?.name || id);
      throw new Error(`「${names.join("、")}」尚未保存，请处理保存问题后再导出。`);
    }
    if (ids.some((id) => persistLatestRef.current[id]) || await saveJournal.pending(ids)) {
      throw new Error("文件尚未保存，请处理本浏览器中的待保存修订后再导出。");
    }
    // A new offline edit in another tab can arrive while the HTTP response is in flight.
    return async () => {
      if (await saveJournal.pending(ids)) throw new Error("下载期间文件有新的待保存修订，请保存后重新下载。");
    };
  }

  async function previewExportNames(ids, redactNames) {
    const selected = ids.map((id) => documentsRef.current.find((doc) => doc.id === id) || (activeDoc.id === id ? activeDoc : null));
    if (selected.some((doc) => !doc)) throw new Error("文件已变化，请重新选择下载文件");
    const saved = selected.filter((doc) => persistableDocId(doc.id));
    await flushExportSaves(saved.map((doc) => doc.id));
    const data = saved.length ? await getJson(`/api/documents/export-names?include=redacted&ids=${encodeURIComponent(saved.map((doc) => doc.id).join(","))}&redact_names=${redactNames ? "true" : "false"}`) : { items: [], archive_name: "脱敏文件.zip" };
    const items = ids.map((id) => {
      const doc = selected.find((item) => item.id === id);
      if (!persistableDocId(id)) return { document_id: id, redacted: draftExportName(doc, redactNames) };
      const item = data.items?.find((item) => item.document_id === id);
      if (!item || typeof item.redacted !== "string" || !item.redacted) throw new Error("无法确认导出文件名，请重试");
      return item;
    });
    return { ...data, items };
  }

  async function downloadRedactedPlan(plan, rows) {
    const singleName = plan.exportNames?.items?.find((item) => item.document_id === plan.row?.id)?.redacted || "脱敏文件";
    exportNameChoiceRef.current = { redactNames: Boolean(plan.redactNames), exportFilename: singleName };
    if (plan.type === "current") {
      return requireAccount("download", () => exportRedacted({ ...exportNameChoiceRef.current, fromPicker: true }));
    }
    const ids = plan.type === "single" ? [plan.row.id] : plan.ids;
    const reviewing = rows.filter((row) => ids.includes(row.id) && row.reviewing).length;
    if (
      reviewing
      && !(await askConfirm({
        title: "还有建议没处理",
        message: `选中的稿件里有 ${reviewing} 份还有印章等建议没处理，这些位置不会被涂掉。`,
        confirmText: "仍然下载",
        cancelText: "先去处理",
        tone: "warning",
      }))
    ) {
      return false;
    }
    return requireAccount(plan.type === "single" ? "download" : "archive", async () => {
      setProcessing(true);
      try {
        const checkBeforeDownload = await flushExportSaves(ids);
        await downloadEndpoint(
          `/api/documents/archive?include=redacted${plan.type === "single" ? "&single=true" : ""}&ids=${encodeURIComponent(ids.join(","))}&redact_names=${plan.redactNames ? "true" : "false"}`,
          plan.type === "single" ? singleName : plan.exportNames?.archive_name || "脱敏文件.zip", checkBeforeDownload
        );
        addLog(plan.type === "single" ? `已下载脱敏稿：${plan.row.name}` : `已打包下载 ${ids.length} 份脱敏稿`);
      } catch (error) {
        addLog(`脱敏下载失败：${error.message}`);
        throw error;
      } finally {
        setProcessing(false);
      }
    });
  }

  async function sendToChat(options) {
    const docId = persistableDocId(activeDoc.id);
    if (!docId) return;
    if (options?.checked !== true) {
      const verdict = await preflightCheck("chat");
      if (verdict !== "go") return;
    }
    // Chat reads the document from the server, so the latest results must be saved first.
    await persistRunner.idle(docId);
    const query = new URLSearchParams({ doc: docId, name: activeDoc.name || "" });
    navigate(`/chat?${query.toString()}`);
  }

  // Resume an export or chat hand-off once the gaps marked by preflightCheck are rendered.
  useEffect(() => {
    const action = afterFixRef.current;
    if (!action) return;
    afterFixRef.current = "";
    setCheckedRevisions((current) => ({ ...current, [activeDoc.id]: reviewRevision(redactionMap) }));
    if (action === "chat") void sendToChat({ checked: true });
    else void exportRedacted({ checked: true });
  }, [redactionMap]);

  function downloadRestoredPlan(plan) {
    return requireAccount("restore", async () => {
      if (plan.type === "current") {
        await downloadRestoredDocx();
        return;
      }
      setProcessing(true);
      try {
        const checkBeforeDownload = await flushExportSaves(plan.type === "single" ? [plan.row.id] : plan.ids);
        if (plan.type === "single") {
          const file = plan.row.download;
          if (file.endpoint) await downloadEndpoint(file.endpoint, file.name, checkBeforeDownload);
          else downloadBase64(file.name, file.base64);
          addLog(`已下载还原稿：${plan.row.name}`);
        } else {
          await downloadEndpoint(
            `/api/documents/archive?include=restored&ids=${encodeURIComponent(plan.ids.join(","))}`,
            "还原文件.zip", checkBeforeDownload
          );
          addLog(`已打包下载 ${plan.ids.length} 份还原稿`);
        }
      } catch (error) {
        addLog(`还原下载失败：${error.message}`);
        throw error;
      } finally {
        setProcessing(false);
      }
    });
  }

  // Before anything leaves the workbench: look for text that should be covered but is not.
  // "go" to continue, "stop" to stay, "fixed" when the gaps were marked (the caller resumes
  // from afterFixRef once the new map is rendered).
  async function preflightCheck(action) {
    if (isRestorePreview || !redactionMap) return "go";
    if (!whitelistRef.current) {
      whitelistRef.current = getJson("/api/redaction-config/whitelist")
        .then((data) => (data.items || []).filter((entry) => entry.enabled !== false).map((entry) => entry.value))
        .catch(() => []);
    }
    const found = findUncovered(sourceText, {
      items: mapItems,
      exclusions: redactionMap.exclusions || [],
      enabledTypes: activeDoc.entityTypes?.length ? activeDoc.entityTypes : entityTypes,
      whitelist: await whitelistRef.current,
    });
    if (!found.length) {
      setCheckedRevisions((current) => ({ ...current, [activeDoc.id]: reviewRevision(redactionMap) }));
      return "go";
    }
    // Whole sentences per action, so each reads naturally once translated.
    const words = action === "chat"
      ? { title: `发送前检查：有 ${found.length} 处可能没盖住`, fix: "补上后发送", go: "直接发送", stop: "先不发送" }
      : { title: `导出前检查：有 ${found.length} 处可能没盖住`, fix: "补上后导出", go: "直接导出", stop: "先不导出" };
    const answer = await askConfirm({
      title: words.title,
      message: "这些内容和已脱敏的文字相同，或者是你勾选了的号码格式。",
      details: describeUncovered(found, entityLabel),
      confirmText: words.fix,
      altText: words.go,
      cancelText: words.stop,
      tone: "warning",
    });
    if (answer === "alt") return "go";
    if (!answer) return "stop";
    const byType = new Map();
    for (const hit of found) {
      byType.set(hit.entity_type, [...(byType.get(hit.entity_type) || []), { start: hit.start, end: hit.end, originalText: hit.original_text }]);
    }
    let added = [];
    for (const [type, ranges] of byType) added = added.concat(buildManualItems(ranges, type, entityLabel(type), [...mapItems, ...added]));
    try {
      added = (await postJson("/api/manual-fields", { text: sourceText, items: added, document_id: persistableDocId(activeDoc.id) })).items;
    } catch (error) {
      addLog(`补标失败：${error.message}`);
      return "stop";
    }
    if (!updateMapItems([...mapItems, ...added], redactionMap.exclusions || [], {}, { undoLabel: `补上 ${added.length} 处` })) {
      return "stop";
    }
    afterFixRef.current = action;
    addLog(action === "chat" ? `发送前检查：已补上 ${added.length} 处` : `导出前检查：已补上 ${added.length} 处`);
    return "fixed";
  }

  async function exportRedacted(options) {
    const targetDocId = activeDoc.id;
    const filenameChoice = { ...exportNameChoiceRef.current, ...options };
    if (options?.checked !== true) {
      const verdict = await preflightCheck("export");
      if (verdict !== "go") return verdict === "fixed";
    }
    const fileName = sourceFile?.name || activeDoc?.name || "";
    const effectiveType =
      sourceFile?.type && sourceFile.type !== "text"
        ? sourceFile.type
        : isWordFile(fileName)
          ? "docx"
          : isExcelFile(fileName)
            ? "xlsx"
            : isPptFile(fileName)
              ? "pptx"
              : isPdfFile(fileName)
                ? "pdf"
                : isImageFile(fileName)
                  ? "image"
                  : sourceFile?.type || "text";
    const hasSavedDoc = Boolean(persistableDocId(targetDocId));
    if (hasSavedDoc) {
      setProcessing(true);
      try {
        const checkBeforeDownload = await flushExportSaves([targetDocId]);
        await downloadEndpoint(`/api/documents/archive?include=redacted&single=true&ids=${encodeURIComponent(targetDocId)}&redact_names=${filenameChoice.redactNames ? "true" : "false"}`, filenameChoice.exportFilename || "脱敏文件", checkBeforeDownload);
        patchDocument(targetDocId, (doc) => ({ exported: { ...(doc.exported || {}), redacted: true } }));
        addLog("已按当前预览导出脱敏文件");
      } catch (error) {
        addLog(`脱敏下载失败：${error.message}`);
        if (options?.fromPicker) throw error;
        toast({ message: error.message, tone: "error" });
      }
      finally { setProcessing(false); }
      return;
    }
    const imagePdf = effectiveType === "image" && Boolean(sourceFile?.ocrPdfBase64 || sourceFile?.blobUrls?.ocrPdfBase64 || hasSavedDoc);
    if (effectiveType === "pdf" || imagePdf) {
      const pdfBase64 = imagePdf ? sourceFile?.ocrPdfBase64 : sourceFile?.originalBase64;
      const pdfName = imagePdf ? fileName.replace(/\.[^.]+$/, ".pdf") : fileName;
      if (!(pdfBase64 || hasPdfSource(sourceFile, targetDocId) || hasSavedDoc) || !redactionMap) {
        addLog("请先打开原 PDF 并完成识别，才能按原件页面导出脱敏 PDF");
        return;
      }
      const selectedPdfMode = activePdfMode;
      const dlId = typeof window !== "undefined" ? window.__szzzDesktopDownloadStart?.(pdfName, "正在生成 PDF 脱敏稿…") : "";
      try {
        await finishHeavy(targetDocId, "export-redacted-pdf", {
          filename: pdfName,
          file_base64: imagePdf ? (pdfBase64 || "") : storedPdfOr(sourceFile, targetDocId, pdfBase64),
          redaction_map: redactionMap,
          source_text: sourceText,
          enable_ocr: recognizeOptions().enable_ocr,
          pdf_meta: sourceFile?.pdfMeta || null,
          redaction_mode: selectedPdfMode,
          document_id: persistableDocId(targetDocId),
        }, async (payload) => {
          patchDocument(targetDocId, (doc) => ({
            sourceFile: {
              ...doc.sourceFile,
              redactedName: payload.filename,
              redactedBase64: payload.file_base64,
              redactedPreviewPdf: payload.file_base64,
              redactedPreviewPdfError: "",
              redactionMode: selectedPdfMode,
            },
            redactionMap: payload.redaction_map || doc.redactionMap,
            exported: { ...(doc.exported || {}), redacted: true },
          }));
          downloadBase64(payload.filename, payload.file_base64);
          const missed = payload.pdf_apply?.missed?.length || 0;
          addLog(
            missed
              ? `已导出 PDF 脱敏稿，另有 ${missed} 处未定位到版面`
              : `已按原件页面导出${pdfModeLabel(selectedPdfMode)}稿`
          );
        });
      } catch (error) {
        if (error?.detached) return;
        if (dlId && typeof window !== "undefined") window.__szzzDesktopDownloadFail?.(dlId, error);
        addLog(`导出 PDF 失败：${error.message}`);
        setJobNote(targetDocId, error.message || "任务失败");
      }
      return;
    }

    if (["docx", "pptx"].includes(effectiveType)) {
      if (!(sourceFile?.originalBase64 || hasSavedDoc) || !redactionMap) {
        addLog("当前这篇还没有脱敏结果，请先识别");
        return;
      }
      const docId = persistableDocId(targetDocId);
      const currentRevision = Number(redactionMap?.review_revision) || 0;
      const canReuseCurrentExport =
        !sourceFile?.previewPending
        && !sourceFile?.previewRefreshError
        && normalizeRedactionMode(sourceFile?.redactionMode || redactionMap?.redaction_mode) === activePdfMode
        && (sourceFile?.renderedMapRevision === undefined || Number(sourceFile.renderedMapRevision) === currentRevision)
        && Boolean(sourceFile?.redactedBase64 || (docId && sourceFile?.redactedName));
      if (canReuseCurrentExport) {
        const exportName = sourceFile.redactedName || fileName;
        if (sourceFile?.redactedBase64) {
          downloadBase64(exportName, sourceFile.redactedBase64);
          patchDocument(targetDocId, (doc) => ({ exported: { ...(doc.exported || {}), redacted: true } }));
          addLog(`已按当前字段列表导出${effectiveType === "pptx" ? " PPT" : " Word"} 脱敏稿`);
          return;
        }
        if (docId) {
          setProcessing(true);
          try {
            await downloadEndpoint(
              `/api/documents/archive?include=redacted&single=true&ids=${encodeURIComponent(docId)}`,
              exportName
            );
            patchDocument(targetDocId, (doc) => ({ exported: { ...(doc.exported || {}), redacted: true } }));
            addLog(`已按当前字段列表导出${effectiveType === "pptx" ? " PPT" : " Word"} 脱敏稿`);
          } catch (error) {
            addLog(`导出 Word 失败：${error.message}`);
          } finally {
            setProcessing(false);
          }
          return;
        }
      }
      setProcessing(true);
      const dlId = typeof window !== "undefined" ? window.__szzzDesktopDownloadStart?.(fileName, "正在生成脱敏文件…") : "";
      try {
        const payload = await postJson(`/api/export-redacted-${effectiveType}`, {
          filename: fileName,
          file_base64: sourceFile?.originalBase64 || "",
          redaction_map: redactionMap,
          redaction_mode: activePdfMode,
          document_id: docId,
        });
        patchDocument(targetDocId, (doc) => {
          const current = doc.sourceFile || {};
          return {
            sourceFile: {
          ...current,
          redactedName: payload.filename,
          redactedBase64: payload.file_base64,
          highlightOriginalBase64:
            current.highlightOriginalBase64
            || (!current.blobUrls?.officeSourcePdf ? payload.highlight_original_base64 || "" : ""),
          highlightRedactedBase64:
            current.highlightRedactedBase64
            || (!current.blobUrls?.officeRedactedPdf ? payload.highlight_redacted_base64 || "" : ""),
          highlightVersion: payload.highlight_version || current.highlightVersion || "",
          renderedMapRevision: currentRevision,
            },
            redactionMap: payload.redaction_map || doc.redactionMap,
            redactedText: payload.redacted_text || doc.redactedText,
            exported: { ...(doc.exported || {}), redacted: true },
          };
        });
        downloadBase64(payload.filename, payload.file_base64);
        addLog(`已按当前字段列表导出${effectiveType === "pptx" ? " PPT" : " Word"} 脱敏稿`);
        const auditMessage = exportAuditMessage(payload.export_audit);
        if (auditMessage) addLog(auditMessage);
      } catch (error) {
        if (dlId && typeof window !== "undefined") window.__szzzDesktopDownloadFail?.(dlId, error);
        addLog(`导出 Word 失败：${error.message}`);
      } finally {
        setProcessing(false);
      }
      return;
    }

    if (effectiveType === "xlsx") {
      if (!(sourceFile?.originalBase64 || hasSavedDoc) || !redactionMap) {
        addLog("当前这篇还没有脱敏结果，请先识别");
        return;
      }
      setProcessing(true);
      const dlId = typeof window !== "undefined" ? window.__szzzDesktopDownloadStart?.(fileName, "正在生成 Excel 脱敏稿…") : "";
      try {
        const payload = await postJson("/api/export-redacted-xlsx", {
          filename: fileName,
          file_base64: sourceFile?.originalBase64 || "",
          redaction_map: redactionMap,
          redaction_mode: activePdfMode,
          document_id: persistableDocId(targetDocId),
        });
        patchDocument(targetDocId, (doc) => {
          const current = doc.sourceFile || {};
          return {
            sourceFile: {
          ...current,
          redactedName: payload.filename,
          redactedBase64: payload.file_base64,
          highlightOriginalBase64: payload.highlight_original_base64 || current.highlightOriginalBase64 || "",
          highlightRedactedBase64: payload.highlight_redacted_base64 || current.highlightRedactedBase64 || "",
          highlightVersion: payload.highlight_version || current.highlightVersion || "",
            },
            redactionMap: payload.redaction_map || doc.redactionMap,
            redactedText: payload.redacted_text || doc.redactedText,
            exported: { ...(doc.exported || {}), redacted: true },
          };
        });
        downloadBase64(payload.filename, payload.file_base64);
        addLog("已按当前字段列表导出 Excel 脱敏稿");
        const auditMessage = exportAuditMessage(payload.export_audit);
        if (auditMessage) addLog(auditMessage);
      } catch (error) {
        if (dlId && typeof window !== "undefined") window.__szzzDesktopDownloadFail?.(dlId, error);
        addLog(`导出 Excel 失败：${error.message}`);
      } finally {
        setProcessing(false);
      }
      return;
    }

    const ext = textDocumentExtension(fileName);
    const base = fileName.replace(/\.[^.]+$/, "") || "szzz redact desk";
    const textName = { black_box: `${base}_涂黑.${ext}`, asterisk: `${base}_星号脱敏.${ext}` }[activePdfMode] || `${base}_脱敏.${ext}`;
    downloadText(filenameChoice.exportFilename || (filenameChoice.redactNames ? draftExportName(activeDoc, true) : textName), redactedText || "");
    patchDocument(targetDocId, (doc) => ({ exported: { ...(doc.exported || {}), redacted: true } }));
  }

  async function handleRestoreFiles(fileList) {
    const files = [...(fileList || [])];
    const source = restoreSource(files[0]?.name || "");
    if (!source) {
      const msg = "账号里还没有可还原的脱敏记录。先用占位符方式完成一篇脱敏，再上传脱敏稿";
      addLog(msg);
      toast({ message: msg, tone: "warning", duration: 4000 });
      return;
    }
    const supported = files.filter((file) => isSupportedUpload(file.name, "restore"));
    files
      .filter((file) => !isSupportedUpload(file.name, "restore"))
      .forEach((file) => addLog(`已跳过不支持的还原稿：${file.name}`));
    if (!supported.length) {
      addLog("没有可还原的文件。支持 TXT、Markdown、Word、Excel、PowerPoint 和 PDF");
      return;
    }
    for (const file of supported) {
      await handleRestoreDocx(file, restoreSource(file.name) || source);
    }
  }

  async function handleRestoreDocx(file, sourceOverride) {
    if (!file) return;
    const source = restoreSource(file.name) || (sourceOverride?.doc ? sourceOverride : restoreSource());
    const map = source?.map;
    if (!map) {
      const msg = "账号里还没有可还原的脱敏记录。先用占位符方式完成一篇脱敏，再上传脱敏稿";
      addLog(msg);
      toast({ message: msg, tone: "warning", duration: 4000 });
      if (restoreDocxRef.current) restoreDocxRef.current.value = "";
      return;
    }
    const lower = file.name.toLowerCase();
    if (!lower.endsWith(".docx") && !isExcelFile(file.name) && !isPptFile(file.name) && !isPdfFile(file.name) && !isPlainTextFile(file.name)) {
      addLog("还原稿必须选择 TXT、Markdown、Word、Excel、PowerPoint 或 PDF 文件");
      return;
    }
    const fileBase64 = await fileToBase64(file);
    const fileText = isPlainTextFile(file.name) ? decodeTextBytes(await file.arrayBuffer()) : "";
    const sourceName = source?.doc?.name || activeDoc.name;
    const nextState = {
      ...restoreState,
      docxName: file.name,
      docxBase64: fileBase64,
      docxText: fileText,
      redactionMap: map,
      sourceDocumentId: persistableDocId(source?.doc?.id || activeDoc.id),
      sourceDocumentName: sourceName,
      restoredName: "",
      restoredBase64: "",
      redactedText: "",
      restoredText: "",
    };
    setRestoreState(nextState);
    addLog(`已选择改稿：${file.name}，按账号里的全部脱敏记录还原`);
    await buildRestorePreview(nextState);
    if (restoreDocxRef.current) restoreDocxRef.current.value = "";
  }

  async function applyRestoreResult(nextState, payload, requestSeq = restoreRequestRef.current.seq) {
    if (restoreRequestRef.current.seq !== requestSeq) return;
    if (!canAcceptRestorePayload(payload)) {
      const reason = describeIncompleteRestore(payload, nextState.docxName);
      addLog(reason);
      toast({ message: reason, tone: "info", duration: 4500 });
      return;
    }
    const unmatchedCount = Math.max(0, Number(payload.unmatched_count || 0));
    const unmatchedTokens = Array.isArray(payload.unmatched_tokens) ? payload.unmatched_tokens : [];
    const excel = isExcelFile(nextState.docxName);
    const rawSourceId = bestRestoreParent(payload.redaction_map, redactedDocs, nextState.sourceDocumentId || activeDoc.id);
    const sourceId = persistableDocId(rawSourceId) || null;
    const sourceName = redactedDocs.find((doc) => doc.id === sourceId)?.name || nextState.sourceDocumentName || activeDoc.name;
    const reused = excel ? reuseSessionRestorePdfs(nextState, sourceFile) : null;
    setRestoreState((current) => ({
      ...current,
      restoredName: payload.filename,
      restoredBase64: payload.file_base64,
      redactedText: payload.redacted_text || "",
      restoredText: payload.restored_text || "",
    }));
    if (payload.lexicon) setLexiconInfo(payload.lexicon);

    const pdf = isPdfFile(nextState.docxName) || isPdfFile(payload.filename);
    const tempId = makeDocId();
    const mergedMap = payload.redaction_map
      ? {
          ...payload.redaction_map,
          pdf_layout: payload.redaction_map.pdf_layout || nextState.redactionMap?.pdf_layout,
        }
      : nextState.redactionMap || null;
    const restoredDoc = createDocument({
      id: tempId,
      isDraft: false,
      kind: "restored",
      parent_id: sourceId,
      name: payload.filename || nextState.docxName,
      paneView: "result",
      sourceFile: {
        name: payload.filename || nextState.docxName,
        type: "restore-preview",
        originalBase64: payload.file_base64,
        canonicalRestored: true,
        restoreInputName: nextState.docxName,
        restoreInputBase64: nextState.docxBase64,
        restoredName: payload.filename,
        restoredBase64: payload.file_base64,
        redactedName: nextState.docxName,
        redactedBase64: nextState.docxBase64,
        highlightOriginalBase64: payload.highlight_original_base64 || "",
        highlightRedactedBase64: payload.highlight_redacted_base64 || "",
        highlightVersion: payload.highlight_version || "",
        workbook: payload.workbook || null,
        redactedWorkbook: payload.restored_workbook || null,
        previewPdf: pdf ? nextState.docxBase64 : reused?.previewPdf || "",
        previewPdfError: "",
        redactedPreviewPdf: pdf ? payload.file_base64 : reused?.redactedPreviewPdf || "",
        redactedPreviewPdfError: "",
        needsRestorePdf: Boolean(excel && !reused),
        unmatchedCount,
        unmatchedTokens,
      },
      sourceText: payload.redacted_text || "",
      redactedText: payload.restored_text || "",
      redactionMap: mergedMap,
      sourceMode: "review",
    });
    setDocuments((current) => [...current.filter((doc) => !doc.isDraft && doc.id !== tempId), restoredDoc]);
    setActiveId(tempId);
    expandLeft();
    if (unmatchedCount > 0) {
      const partialMsg = `已还原可匹配的占位符（另有 ${unmatchedCount} 处未匹配占位符已保留原样）`;
      addLog(partialMsg);
      toast({ message: partialMsg, tone: "info", duration: 4500 });
    } else {
    addLog(`已按账号里的脱敏记录还原，还原稿挂在「${sourceName}」下面`);
    }

    const draftFields = restoreDraftFields(nextState, payload, {
      excel,
      pdf,
      text: isPlainTextFile(nextState.docxName),
    });
    const extraUploads = {
      ...(draftFields || {}),
      ...(payload.highlight_original_base64 ? { highlightOriginalBase64: payload.highlight_original_base64 } : {}),
      ...(payload.highlight_redacted_base64 ? { highlightRedactedBase64: payload.highlight_redacted_base64 } : {}),
      ...(payload.highlight_version ? { highlightVersion: payload.highlight_version } : {}),
      ...(pdf && nextState.docxBase64 ? { redactedName: nextState.docxName, redactedBase64: nextState.docxBase64, previewPdf: nextState.docxBase64 } : {}),
      ...(pdf && payload.file_base64 ? { redactedPreviewPdf: payload.file_base64 } : {}),
    };
    void (async () => {
      try {
        const restoredFile = base64ToFile(payload.filename || nextState.docxName, payload.file_base64);
        invalidateDocumentList();
        const uploaded = normalizeDocument(
          await uploadFile("/api/documents/upload", restoredFile, { parent_id: sourceId, kind: "restored" })
        );
        const docId = uploaded?.id;
        if (!docId) return;
        blobRequestsRef.current.set(docId, true);
        const persistedDoc = {
          ...restoredDoc,
          id: docId,
          sourceFile: {
            ...restoredDoc.sourceFile,
            ...(uploaded?.sourceFile?.storagePath ? { storagePath: uploaded.sourceFile.storagePath } : {}),
          },
        };
        setDocuments((current) =>
          current.map((doc) =>
            doc.id === tempId
              ? {
                  ...persistedDoc,
                  paneView: doc.paneView || persistedDoc.paneView,
                  excelView: doc.excelView || persistedDoc.excelView,
                  selectedId: doc.selectedId ?? persistedDoc.selectedId,
                }
              : doc
          )
        );
        setActiveId((current) => (current === tempId ? docId : current));
        if (Object.keys(extraUploads).length && persistableDocId(docId)) {
          pendingUploadsRef.current[docId] = extraUploads;
        }
        persistWorkspace(persistedDoc, { immediate: true });
      } catch {
        // Keep the local restored document visible even if background upload fails.
      }
    })();
  }

  async function buildRestorePreview(nextState) {
    if (!nextState.docxBase64) return;
    const map = nextState.redactionMap || restoreSource()?.map || currentRestoreMap();
    const documentId = persistableDocId(nextState.sourceDocumentId || activeDoc.id);
    if (!map) {
      const msg = "账号里还没有可还原的脱敏记录。先用占位符方式完成一篇脱敏，再上传脱敏稿";
      addLog(msg);
      toast({ message: msg, tone: "warning", duration: 4000 });
      return;
    }

    const requestSeq = ++restoreRequestRef.current.seq;
    setProcessing(true);
    setRestoreBusy(true);
    try {
      const textRestore = isPlainTextFile(nextState.docxName);
      const restorePath = textRestore
        ? "/api/restore-text"
        : isExcelFile(nextState.docxName)
          ? "/api/restore-xlsx"
          : isPdfFile(nextState.docxName)
            ? "/api/restore-pdf"
            : isPptFile(nextState.docxName) ? "/api/restore-pptx" : "/api/restore-docx";
      let payload = await postJson(
        restorePath,
        textRestore
          ? {
              redacted_text: nextState.docxText || "",
              document_id: documentId,
              redaction_map: map,
              allow_partial: true,
            }
          : {
              filename: nextState.docxName,
              file_base64: nextState.docxBase64,
              document_id: documentId,
              redaction_map: map,
              allow_partial: true,
            }
      );
      if (restoreRequestRef.current.seq !== requestSeq) return;
      if (!canAcceptRestorePayload(payload)) {
        const reason = describeIncompleteRestore(payload, nextState.docxName);
        addLog(reason);
        toast({ message: reason, tone: "info", duration: 4500 });
        return;
      }
      if (textRestore) {
        const extension = textDocumentExtension(nextState.docxName);
        const filename = `${String(nextState.docxName || "还原").replace(/\.[^.]+$/, "")}_还原.${extension}`;
        payload = {
          ...payload,
          filename,
          file_base64: textToBase64(payload.restored_text || ""),
          redacted_text: nextState.docxText || "",
        };
      }
      await applyRestoreResult(
        { ...nextState, redactionMap: map, sourceDocumentId: documentId },
        payload,
        requestSeq
      );
    } catch (error) {
      if (restoreRequestRef.current.seq === requestSeq) {
        const raw = String(error?.message || "");
        const message = /占位符|不可逆|还原|placeholder|irreversible|restor/i.test(raw) ? raw : `还原提示：${raw}`;
        addLog(message);
        toast({ message, tone: "info", duration: 4500 });
      }
    } finally {
      if (restoreRequestRef.current.seq === requestSeq) {
        setProcessing(false);
        setRestoreBusy(false);
      }
    }
  }

  async function restoreActiveDocument() {
    if (scratchRestore) {
      if (!currentRestoreMap()) {
        addLog("账号里还没有可还原的脱敏记录。先用占位符方式完成一篇脱敏");
        return;
      }
      await runScratchRestore(activeDoc, activeDoc.sourceText || "", ++scratchRestoreRef.current.seq);
      patchActive({ paneView: "result" }, { persist: false });
      return;
    }
    const map = currentRestoreMap();
    if (!map) {
      addLog(isRestoredDoc(activeDoc) ? "当前已是还原稿。请先点开对应的脱敏文件" : "请先点开一篇已脱敏的文件，再还原");
      return;
    }
    const existing = documents.find(
      (doc) => !doc.isDraft && isRestoredDoc(doc) && !isScratchRestore(doc) && doc.parent_id === activeDoc.id
    );
    const currentRev = Number(map.review_revision || 0);
    if (existing && Number(existing.redactionMap?.review_revision || 0) === currentRev) {
      patchDocument(existing.id, { paneView: "result" }, { persist: false });
      setActiveId(existing.id);
      expandLeft();
      return;
    }

    const file = sourceFile || {};
    const docName = file.name || activeDoc.name || "还原";
    const stem = String(docName).replace(/\.[^.]+$/, "").replace(/_(?:占位符脱敏|脱敏|redacted)$/i, "");
    const effectiveType =
      file.type && file.type !== "text"
        ? file.type
        : isWordFile(docName)
          ? "docx"
          : isExcelFile(docName)
            ? "xlsx"
            : isPptFile(docName)
              ? "pptx"
              : isPdfFile(docName)
                ? "pdf"
                : isImageFile(docName)
                  ? "image"
                  : file.type || "text";
    const imagePdf = effectiveType === "image" && Boolean(file.pdfMeta || file.ocrPdfBase64 || file.blobUrls?.ocrPdfBase64);
    const pdf = imagePdf || effectiveType === "pdf";
    const excel = effectiveType === "xlsx";
    const word = effectiveType === "docx";
    const ppt = effectiveType === "pptx";
    const restoredExt = pdf
      ? "pdf"
      : excel
        ? "xlsx"
        : word
          ? "docx"
          : ppt
            ? "pptx"
            : textDocumentExtension(docName);
    const restoredName = `${stem}_还原.${restoredExt}`;
    const redactedDraftName = file.redactedName || `${stem}_脱敏.${restoredExt}`;
    const redactedTextVal =
      redactedText
      || (sourceText ? redactWithItems(sourceText, map.items || [], "placeholder") : "");
    const restoredTextVal =
      sourceText
      || (redactedTextVal ? restoreTextWithMap(redactedTextVal, map) : "");
    if (!restoredTextVal && !pdf && !excel && !word && !ppt) {
      addLog("当前这篇还没有脱敏结果，请先识别");
      return;
    }
    const restoredBase64Val = pdf
      ? (imagePdf ? file.ocrPdfBase64 || "" : file.originalBase64 || "")
      : word || excel || ppt
        ? file.previewBase64 || file.originalBase64 || ""
        : textToBase64(restoredTextVal);
    const redactedBase64Val = file.redactedBase64 || "";
    const maskedName = /_(涂黑|星号脱敏|blacked_out|masked|redacted_black|redacted_asterisk)(\.[^.]+)?$/i.test(file.redactedName || "");
    const initialPreviewPdf = pdf
      ? !maskedName && !file.previewPending
        ? redactedPdfSource(file) || originalPdfSource(file)
        : ""
      : "";
    const initialRestoredPdf = pdf ? originalPdfSource(file) : "";
    const initialBlobUrls = pdf
      ? {
          ...(file.blobUrls || {}),
          ...(initialPreviewPdf ? { previewPdf: initialPreviewPdf, redactedBase64: initialPreviewPdf } : {}),
          ...(initialRestoredPdf ? { redactedPreviewPdf: initialRestoredPdf, originalBase64: initialRestoredPdf } : {}),
        }
      : file.blobUrls
        ? { ...file.blobUrls }
        : undefined;
    const tempId = existing?.id || makeDocId();
    const parentId = activeDoc.id;
    const parentName = activeDoc.name;
    const restoredDoc = createDocument({
      id: tempId,
      isDraft: false,
      kind: "restored",
      parent_id: parentId,
      name: restoredName,
      paneView: "result",
      sourceFile: {
        name: restoredName,
        type: "restore-preview",
        originalBase64: restoredBase64Val,
        canonicalRestored: true,
        restoreInputName: redactedDraftName,
        restoreInputBase64: redactedBase64Val,
        restoredName,
        restoredBase64: restoredBase64Val,
        redactedName: redactedDraftName,
        redactedBase64: redactedBase64Val,
        highlightOriginalBase64: file.highlightOriginalBase64 || "",
        highlightRedactedBase64: file.highlightRedactedBase64 || "",
        highlightVersion: file.highlightVersion || (word || ppt ? "pastel-fill-v2" : ""),
        workbook: file.redactedWorkbook || file.workbook || null,
        redactedWorkbook: file.workbook || null,
        previewPdf: initialPreviewPdf,
        previewPdfError: "",
        redactedPreviewPdf: initialRestoredPdf,
        redactedPreviewPdfError: "",
        pdfMeta: file.pdfMeta || null,
        blobUrls: initialBlobUrls,
        needsRestorePdf: false,
      },
      sourceText: redactedTextVal,
      redactedText: restoredTextVal,
      redactionMap: map,
      sourceMode: "review",
    });

    setRestoreState((current) => ({
      ...current,
      docxName: redactedDraftName,
      docxBase64: redactedBase64Val,
      docxText: redactedTextVal,
      restoredName,
      restoredBase64: restoredBase64Val,
      redactedText: redactedTextVal,
      restoredText: restoredTextVal,
      redactionMap: map,
      sourceDocumentId: parentId,
      sourceDocumentName: parentName,
    }));
    setDocuments((current) => [...current.filter((doc) => !doc.isDraft && doc.id !== tempId), restoredDoc]);
    setActiveId(tempId);
    expandLeft();
    addLog(`已按账号里的脱敏记录还原，还原稿挂在「${parentName}」下面`);

    void (async () => {
      try {
        let latestRedactedName = redactedDraftName;
        let latestRedactedBase64 = redactedBase64Val;
        const needPlaceholderExport =
          (word || excel || ppt || pdf)
          && (
            file.previewPending
            || maskedName
            || (pdf && !initialPreviewPdf)
            || ((word || ppt) && !latestRedactedBase64 && !file.blobUrls?.officeRedactedPdf)
          );
        if (needPlaceholderExport) {
          const exportType = effectiveType === "image" ? "pdf" : effectiveType;
          const exportSourceName = effectiveType === "image" ? docName.replace(/\.[^.]+$/, ".pdf") : docName;
          const exported = await postJson(`/api/export-redacted-${exportType}`, {
            filename: exportSourceName,
            file_base64: effectiveType === "image"
              ? (file.ocrPdfBase64 || "")
              : exportType === "pdf"
                ? storedPdfOr(file, parentId, file.originalBase64)
                : (file.originalBase64 || ""),
            redaction_map: map,
            source_text: sourceText,
            enable_ocr: recognizeOptions().enable_ocr,
            pdf_meta: file.pdfMeta || null,
            preview: true,
            redaction_mode: "placeholder",
            document_id: persistableDocId(parentId),
          }).catch(() => null);
          if (exported?.file_base64) {
            latestRedactedName = exported.filename || latestRedactedName;
            latestRedactedBase64 = exported.file_base64;
            patchDocument(
              parentId,
              (doc) => ({
                sourceFile: {
                  ...doc.sourceFile,
                  redactedName: latestRedactedName,
                  redactedBase64: latestRedactedBase64,
                  highlightOriginalBase64: exported.highlight_original_base64 || doc.sourceFile?.highlightOriginalBase64 || "",
                  highlightRedactedBase64: exported.highlight_redacted_base64 || doc.sourceFile?.highlightRedactedBase64 || "",
                  highlightVersion: exported.highlight_version || doc.sourceFile?.highlightVersion || "",
                },
              }),
              { persist: false }
            );
          }
        }
        const draftSourceDoc = {
          ...restoredDoc,
          sourceFile: {
            ...restoredDoc.sourceFile,
            restoreInputName: latestRedactedName,
            restoreInputBase64: latestRedactedBase64,
            redactedName: latestRedactedName,
            redactedBase64: latestRedactedBase64,
            previewPdf: pdf ? (latestRedactedBase64 || restoredDoc.sourceFile.previewPdf) : restoredDoc.sourceFile.previewPdf,
          },
        };
        if (persistableDocId(parentId)) {
          invalidateDocumentList();
          const saved = normalizeDocument(
            await postJson(`/api/documents/${encodeURIComponent(parentId)}/restore`, {
              workspace: persistableWorkspace(draftSourceDoc),
            })
          );
          if (saved?.id) {
            const finalId = saved.id;
            blobRequestsRef.current.set(finalId, true);
            const mergedBlobUrls = {
              ...(saved.sourceFile?.blobUrls || {}),
              ...(draftSourceDoc.sourceFile.blobUrls || {}),
            };
            const updatedRestoredDoc = {
              ...draftSourceDoc,
              id: finalId,
              sourceFile: {
                ...draftSourceDoc.sourceFile,
                ...(saved.sourceFile?.storagePath ? { storagePath: saved.sourceFile.storagePath } : {}),
                workbook: draftSourceDoc.sourceFile.workbook || saved.sourceFile?.workbook || null,
                redactedWorkbook: draftSourceDoc.sourceFile.redactedWorkbook || saved.sourceFile?.redactedWorkbook || saved.sourceFile?.workbook || null,
                blobUrls: Object.keys(mergedBlobUrls).length ? mergedBlobUrls : undefined,
              },
            };
            setDocuments((current) =>
              current.map((doc) =>
                doc.id === tempId || doc.id === finalId
                  ? {
                      ...updatedRestoredDoc,
                      paneView: doc.paneView || updatedRestoredDoc.paneView,
                      excelView: doc.excelView || updatedRestoredDoc.excelView,
                      selectedId: doc.selectedId ?? updatedRestoredDoc.selectedId,
                    }
                  : doc
              )
            );
            if (finalId !== tempId) {
              setActiveId((current) => (current === tempId ? finalId : current));
            }
            return;
          }
        }
        setDocuments((current) =>
          current.map((doc) =>
            doc.id === tempId
              ? {
                  ...draftSourceDoc,
                  paneView: doc.paneView || draftSourceDoc.paneView,
                  excelView: doc.excelView || draftSourceDoc.excelView,
                  selectedId: doc.selectedId ?? draftSourceDoc.selectedId,
                }
              : doc
          )
        );
      } catch {
        // Local restore preview stays immediately usable even if background persistence fails.
      }
    })();
  }

  function scheduleScratchRestore(doc) {
    const text = String(doc.sourceText || "");
    const prevTimer = scratchRestoreRef.current.timers.get(doc.id);
    if (prevTimer) window.clearTimeout(prevTimer);
    const seq = ++scratchRestoreRef.current.seq;
    const timer = window.setTimeout(() => {
      scratchRestoreRef.current.timers.delete(doc.id);
      void runScratchRestore(doc, text, seq);
    }, 300);
    scratchRestoreRef.current.timers.set(doc.id, timer);
  }

  async function runScratchRestore(doc, text, seq = ++scratchRestoreRef.current.seq) {
    const prevTimer = scratchRestoreRef.current.timers.get(doc.id);
    if (prevTimer) {
      window.clearTimeout(prevTimer);
      scratchRestoreRef.current.timers.delete(doc.id);
    }
    const fallback = restoreSource();
    const clientMap = collectClientRestoreMap(doc);
    const key = `${doc.id}:${doc.parent_id || ""}:${text}`;
    if (!text.trim()) {
      scratchRestoreRef.current.lastSent.set(doc.id, key);
      patchDocument(
        doc.id,
        (current) => ({
          redactedText: "",
          redactionMap: null,
          recognitionError: "",
          sourceFile: {
            ...current.sourceFile,
            unmatchedCount: 0,
            unmatchedTokens: [],
          },
        }),
        { immediate: true }
      );
      return;
    }
    try {
      const payload = await postJson("/api/restore-text", {
        redacted_text: text,
        document_id: persistableDocId(doc.parent_id || fallback?.doc?.id) || undefined,
        redaction_map: clientMap,
        allow_partial: true,
      });
      if (scratchRestoreRef.current.seq !== seq) return;
      scratchRestoreRef.current.lastSent.set(doc.id, key);
      if (payload.lexicon) setLexiconInfo(payload.lexicon);
      const matchedParentId = bestRestoreParent(payload.redaction_map, redactedDocs, doc.parent_id);
      patchDocument(
        doc.id,
        (current) => ({
          redactedText: payload.restored_text ?? text,
          redactionMap: payload.redaction_map || clientMap || current.redactionMap,
          ...(matchedParentId ? { parent_id: matchedParentId } : {}),
        recognitionError: "",
          sourceFile: {
            ...current.sourceFile,
            unmatchedCount: Number(payload.unmatched_count || 0),
            unmatchedTokens: payload.unmatched_tokens || [],
            placeholderCount: Number(payload.placeholder_count || 0),
            appliedCount: Number(payload.applied_count || 0),
          },
        }),
        { immediate: true }
      );
    } catch (error) {
      if (scratchRestoreRef.current.seq === seq) {
        addLog(`还原预览失败：${error.message}`);
        const current = documentsRef.current.find((item) => item.id === doc.id);
        if (current?.redactionMap) setJobNote(doc.id, error.message);
        else patchDocument(doc.id, { recognitionError: error.message });
      }
    }
  }

  async function fillRestorePdfs(redactedName, redactedBase64, restoredName, restoredBase64, docId = activeDoc.id) {
    const patchPreview = (partial) => {
      patchDocument(docId, (doc) => ({
        sourceFile: {
          ...doc.sourceFile,
          needsRestorePdf: false,
          ...partial,
        },
      }));
    };
    try {
      patchPreview({
        redactedPreviewPdf: "",
        redactedPreviewPdfError: "",
        previewPdf: "",
        previewPdfError: "",
      });
    } catch (error) {
      addLog(`还原预览失败：${error.message}`);
      patchPreview({
        redactedPreviewPdfError: error.message,
        previewPdfError: error.message,
      });
    }
  }

  async function downloadRestoredDocx() {
    if (!restoredDownload) {
      addLog("请先打开一篇已完成的还原文件");
      return;
    }
    try {
      const checkBeforeDownload = await flushExportSaves([activeDoc.id]);
      if (restoredDownload.endpoint) {
        await downloadEndpoint(restoredDownload.endpoint, restoredDownload.name, checkBeforeDownload);
      } else {
        downloadBase64(restoredDownload.name, restoredDownload.base64);
      }
      addLog("已下载还原稿");
    } catch (error) {
      addLog(`下载还原稿失败：${error.message}`);
      throw error;
    }
  }

  function changeExcelZoom(nextZoom) {
    setExcelView((current) => {
      const zoom = Math.min(3, Math.max(0.1, Math.round(nextZoom * 100) / 100));
      if (Math.abs((current.zoom || 1) - zoom) < 0.001) return current;
      return {
        ...current,
        zoom,
        fit: false,
      };
    });
  }

  function changeExcelScroll(scroll) {
    setExcelView((current) => {
      const ratioX = Number.isFinite(scroll.scrollRatioX) ? scroll.scrollRatioX : current.scrollRatioX || 0;
      const ratioY = Number.isFinite(scroll.scrollRatioY) ? scroll.scrollRatioY : current.scrollRatioY || 0;
      const page = Number.isFinite(scroll.page) && scroll.page >= 1 ? scroll.page : current.page || 1;
      const totalPages = Number.isFinite(scroll.totalPages) && scroll.totalPages >= 1 ? scroll.totalPages : current.totalPages || 0;
      const pageOffsetRatio = Number.isFinite(scroll.pageOffsetRatio) ? scroll.pageOffsetRatio : current.pageOffsetRatio || 0;
      if (
        Math.abs(current.scrollLeft - scroll.scrollLeft) < 2 &&
        Math.abs(current.scrollTop - scroll.scrollTop) < 2 &&
        Math.abs((current.scrollRatioX || 0) - ratioX) < 0.002 &&
        Math.abs((current.scrollRatioY || 0) - ratioY) < 0.002 &&
        (current.page || 1) === page &&
        Math.abs((current.pageOffsetRatio || 0) - pageOffsetRatio) < 0.002
      ) {
        return current;
      }
      return {
        ...current,
        scrollLeft: scroll.scrollLeft,
        scrollTop: scroll.scrollTop,
        scrollRatioX: ratioX,
        scrollRatioY: ratioY,
        page,
        totalPages,
        pageOffsetRatio,
      };
    });
  }

  function changeExcelSheet(index) {
    setExcelView((current) => {
      if ((current.sheetIndex || 0) === index) return current;
      return { ...current, sheetIndex: index, scrollTop: 0, scrollRatioY: 0 };
    });
  }

  function fitExcelZoom(zoom) {
    setExcelView((current) => {
      if (!current.fit || Math.abs(current.zoom - zoom) < 0.01) return current;
      return { ...current, zoom };
    });
  }

  function revealResultItem(id) {
    const item = allItems.find((candidate) => candidate.id === id);
    const key = item ? groupKey(item) : "";
    if (!key || !resultListRef.current) return false;
    const target = [...resultListRef.current.querySelectorAll("[data-result-group-key]")].find(
      (node) => node.dataset.resultGroupKey === key
    );
    if (!target) return false;
    target.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" });
    if (
      pendingResultRevealRef.current?.kind === "item"
      && pendingResultRevealRef.current?.id === id
    ) {
      pendingResultRevealRef.current = null;
    }
    return true;
  }

  function revealResultRegion(id) {
    if (!resultListRef.current) return false;
    const target =
      resultListRef.current.querySelector(`[data-result-region-id="${CSS.escape(id)}"]`)
      || [...resultListRef.current.querySelectorAll("[data-result-region-ids]")].find((node) =>
        (node.dataset.resultRegionIds || "").split(" ").includes(id)
    );
    if (!target) return false;
    target.scrollIntoView({ block: "center", inline: "nearest", behavior: "smooth" });
    if (
      pendingResultRevealRef.current?.kind === "region"
      && pendingResultRevealRef.current?.id === id
    ) {
      pendingResultRevealRef.current = null;
    }
    return true;
  }

  function queueResultReveal(kind, id) {
    pendingResultRevealRef.current = { kind, id };
    const item = kind === "region" ? null : allItems.find((candidate) => candidate.id === id);
    if (kind === "region") {
      const region = mapRegions.find((candidate) => candidate.id === id);
      expandType(region ? regionBucketId(region) : REGION_SECTION_KEY);
    } else if (item) expandType(item.entity_type);
    setResultView("all");
    setSearchText("");
    expandRight();
    window.setTimeout(
      () => (kind === "region" ? revealResultRegion(id) : revealResultItem(id)),
      0
    );
  }

  function findVisibleMark(root, selector) {
    if (!root) return null;
    const candidates = [...root.querySelectorAll(selector)];
    return (
      candidates.find((node) => !node.closest?.(".pdf-preview-layer.is-standby"))
      || candidates[0]
      || null
    );
  }

  function scrollPreviewSelection(selector, onMissing) {
    setTimeout(() => {
      const sourceMark = findVisibleMark(sourceReviewRef.current, selector);
      const redactedMark = findVisibleMark(redactedRef.current, selector);
      if (!sourceMark && !redactedMark) {
        onMissing?.();
        return;
      }
      sourceMark?.scrollIntoView({
        block: "center",
        inline: "center",
        behavior: "auto",
      });
      if (!sourceMark) {
        redactedMark?.scrollIntoView({
          block: "center",
          inline: "center",
          behavior: "auto",
        });
      }
      const left =
        resolveScroller(sourceReviewRef.current)
        || resolveScroller(sourceEditRef.current)
        || resolveScroller(sourceTextRef.current);
      const right = resolveScroller(redactedRef.current);
      const leader = sourceMark && left ? left : right;
      const metrics = readScrollMetrics(leader);
      [left, right].forEach((node) => applyScrollMetrics(node, metrics));
      changeExcelScroll(metrics);
    }, 0);
  }

  function selectItem(idOrItem, options = {}) {
    const isObj = idOrItem && typeof idOrItem === "object";
    const id = isObj ? idOrItem.id : idOrItem;
    if (!id) return;
    const isActiveMapItem = mapItems.some((candidate) => candidate.id === id);
    if (!isActiveMapItem && isObj) {
      setPreviewFocusItem({
        ...idOrItem,
        redacted_text: idOrItem.redacted_text || `{{未脱敏_${id}}}`,
      });
      if (paneView === "result" && !isRestorePreview) {
        patchActive({ paneView: "source" }, { persist: false });
      }
    } else {
      setPreviewFocusItem(null);
    }
    setSelectedId(id);
    setSelectedRegionId("");
    setPreviewFocusRegion(null);
    if (options.revealResult) queueResultReveal("item", id);
    if (options.scroll) {
      if (!isRestorePreview && previewKind === "text" && (paneView === "source" || !isActiveMapItem) && sourceMode === "edit" && !activeDoc.sourceDirty) {
        setSourceMode("review");
      }
      if (previewKind === "xlsx") {
        const targetItem =
          (isObj ? idOrItem : null)
          || mapItems.find((candidate) => candidate.id === id)
          || removedItems.find((candidate) => candidate.id === id)
          || (activeDoc.hints || []).find((candidate) => candidate.id === id);
        if (targetItem && Number.isFinite(Number(targetItem.start))) {
          const wb =
            (paneView === "result" && showRedactedPreview ? sourceFile?.redactedWorkbook : null)
            || sourceFile?.workbook;
          const sheets = wb?.sheets?.length ? wb.sheets : parseSpreadsheetSheets(sourceText);
          const targetSheetIdx = sheetIndexForItem(sheets, targetItem);
          if (targetSheetIdx >= 0 && targetSheetIdx !== (excelView.sheetIndex || 0)) {
            changeExcelSheet(targetSheetIdx);
          }
        }
      }
      let attempts = 0;
      // Office draws its document in an iframe canvas, without entity DOM marks.
      // Dispatch on every click, including clicking the already-selected item.
      const officeRoots = [sourceReviewRef.current, redactedRef.current]
        .filter((root) => {
          const frame = root?.querySelector(".office-preview-frame");
          return frame?.getClientRects().length > 0;
        });
      officeRoots.forEach((root) => root.dispatchEvent(new CustomEvent(OFFICE_FOCUS_EVENT, { detail: { id } })));
      const tryScrollItem = () => {
        scrollPreviewSelection(`[data-entity-id="${CSS.escape(id)}"]`, () => {
          attempts += 1;
          if (attempts < 25) {
            window.setTimeout(tryScrollItem, 120);
          }
        });
      };
      if (!officeRoots.length) tryScrollItem();
    }
    if (options.anchorRect && !isRestorePreview && redactionMap) {
      const item = mapItems.find((candidate) => candidate.id === id);
      if (item) {
        const group = groupedItems.find((candidate) => candidate.key === groupKey(item));
        const rec = recommendForSelection(item.original_text, item, item.entity_type);
        const targetGroup = group || { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], sources: [item.source], count: 1 };
        const inBlacklist = isGroupInBlacklist(targetGroup);
        const inWhitelist = !inBlacklist && isGroupInWhitelist(targetGroup);
        setSelectionTool({
          mode: "existing",
          itemId: item.id,
          groupKey: group?.key || groupKey(item),
          type: item.entity_type,
          recommendedTypes: rec.recommended,
          inBlacklist,
          inWhitelist,
          count: group?.count || 1,
          x: options.anchorRect.left + options.anchorRect.width / 2,
          y: options.anchorRect.bottom,
        });
      }
    } else if (!options.keepToolbar) {
      setSelectionTool(null);
    }
  }

  function selectRegion(idOrRegion, options = {}) {
    const isObj = idOrRegion && typeof idOrRegion === "object";
    const id = isObj ? idOrRegion.id : idOrRegion;
    if (!id) return;
    const activeRegion = mapRegions.find((candidate) => candidate.id === id);
    const region =
      activeRegion
      || (isObj ? idOrRegion : removedRegions.find((candidate) => candidate.id === id));
    if (!activeRegion && region) {
      setPreviewFocusRegion(region);
      if (paneView === "result" && !isRestorePreview) {
        patchActive({ paneView: "source" }, { persist: false });
      }
    } else {
      setPreviewFocusRegion(null);
    }
    setSelectedRegionId(id);
    setSelectedId(null);
    setPreviewFocusItem(null);
    if (options.revealResult) queueResultReveal("region", id);
    if (options.anchorRect && !isRestorePreview && redactionMap) {
      if (activeRegion) {
        const label = regionGroupKey(region);
        const sameGroup = mapRegions.filter((candidate) => regionGroupKey(candidate) === label);
        const requestId = `region-existing-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
        setSelectionTool({
          mode: "region-existing",
          requestId,
          regionId: region.id,
          confirmed: region.confirmed !== false,
          page: region.page,
          bbox: region.bbox,
          coordinate_space: region.coordinate_space || "normalized",
          regionLabel: label,
          count: sameGroup.length || 1,
          groupRegionIds: sameGroup.map((item) => item.id),
          similarAdditions: [],
          matchingBusy: true,
          x: options.anchorRect.left + options.anchorRect.width / 2,
          y: options.anchorRect.bottom,
        });
        const matchPromise = (async () => {
          try {
            const candidates = await fetchSimilarRegionCandidates({
              page: region.page,
              bbox: region.bbox,
              label,
            });
            const additions = candidates.filter(
              (cand) =>
                !(
                  Number(cand.page) === Number(region.page)
                  && regionBoxesOverlap(cand.bbox || [], region.bbox || [])
                )
            );
            if (regionMatchReqRef.current?.id === requestId) {
              setSelectionTool((current) =>
                current && current.requestId === requestId
                  ? {
                      ...current,
                      similarAdditions: additions,
                      matchingBusy: false,
                    }
                  : current
              );
            }
            return additions;
          } catch {
            if (regionMatchReqRef.current?.id === requestId) {
              setSelectionTool((current) =>
                current && current.requestId === requestId
                  ? { ...current, matchingBusy: false }
                  : current
              );
            }
            return [];
          }
        })();
        regionMatchReqRef.current = { id: requestId, promise: matchPromise };
      }
    } else if (!options.keepToolbar) {
      setSelectionTool(null);
    }
    if (options.scroll) {
      const targetPage = Math.max(1, Number(region?.page) || 1);
      const bbox = Array.isArray(region?.bbox) ? region.bbox.map(Number) : null;
      const offsetRatio =
        bbox && bbox.length === 4 && Number.isFinite(bbox[1])
          ? Math.max(0, Math.min(0.85, bbox[1] - 0.12))
          : 0;
      const jumpToRegionPage = () => {
        const pageMetrics = {
          page: targetPage,
          pageOffsetRatio: offsetRatio,
        };
        setExcelView((current) => ({
          ...current,
          ...pageMetrics,
        }));
        const left =
          resolveScroller(sourceReviewRef.current)
          || resolveScroller(sourceEditRef.current)
          || resolveScroller(sourceTextRef.current);
        const right = resolveScroller(redactedRef.current);
        [left, right].forEach((node) => applyScrollMetrics(node, pageMetrics));
      };
      jumpToRegionPage();
      let attempts = 0;
      const tryRevealMark = () => {
        scrollPreviewSelection(`[data-region-id="${CSS.escape(id)}"]`, () => {
          attempts += 1;
          jumpToRegionPage();
          if (attempts < 10) {
            window.setTimeout(tryRevealMark, 90);
          }
        });
      };
      tryRevealMark();
    }
  }

  function revealNextPendingRegion() {
    const pending = mapRegions.filter((region) => !region.confirmed);
    if (!pending.length) return;
    const currentIndex = pending.findIndex((region) => region.id === selectedRegionId);
    const next = pending[(currentIndex + 1) % pending.length] || pending[0];
    selectRegion(next.id, { scroll: true, revealResult: true });
  }

  function logRecognition(payload, prefix = "", pdfMeta = null) {
    const total = payload.redaction_map?.statistics?.total || 0;
    const modelCount =
      payload.redaction_map?.items?.filter((item) =>
        ["modelscope-raner", "ernie-ner", "ernie-raw", "gliner2.5-multi", "custom-gliner"].includes(item.source)
      ).length || 0;
    const recognition = enableRaner
      ? `已识别 ${total} 个字段，模型补充 ${modelCount} 个`
      : `已识别 ${total} 个字段，模型识别未启用`;

    let pdfInfo = "";
    if (pdfMeta) {
      pdfInfo = `；PDF 共 ${pdfMeta.page_count || 0} 页`;
      if (pdfMeta.engine) pdfInfo += `，模式：${pdfEngineLabel(pdfMeta.engine)}`;
      if (pdfMeta.pages_using_ocr?.length) pdfInfo += `，OCR 页：${pdfMeta.pages_using_ocr.join("、")}`;
    }
    const snapshotInfo = payload.recognition_snapshot_cached
      ? "；已保存全字段识别快照"
      : "";
    addLog(
      prefix
        ? `${prefix}；${recognition}${pdfInfo}${snapshotInfo}`
        : `${recognition}${pdfInfo}${snapshotInfo}`
    );
  }

  const restoreNote = scratchRestore
    ? currentRestoreMap()
      ? "按账号里的脱敏记录自动还原"
      : "在左侧还原列表点 +，上传脱敏稿或新建脱敏稿"
    : currentRestoreMap()
      ? `按「${activeDoc.name}」的映射表还原`
      : "请先点开一篇已脱敏的文件";

  const undoPeek = undoHistoryRef.current.peek(activeDoc.id);
  const redoPeek = undoHistoryRef.current.peekRedo(activeDoc.id);
  const canUndo = Boolean(undoPeek);
  const canRedo = Boolean(redoPeek);

  if (!hydrated && !recoveryError) return <div role="status" className="empty-state">正在读取文件和待保存修订…</div>;
  if (recoveryError) return (
    <div role="alert" className="empty-state">
      <p>读取文件和待保存修订失败：{recoveryError}</p>
      <button type="button" onClick={() => { setRecoveryError(""); setRecoveryAttempt((value) => value + 1); }}>重新读取</button>
    </div>
  );

  return (
    <div className="shell" role="region" aria-label="文件脱敏工作台">
      <header className="topbar">
        <div className="meta-row">
          <div className="document-meta">
            <div className="meta-main">
              <span className="meta-file" title={activeFileAddressHint}>{sourceName}</span>
              {saveFailures[activeDoc.id] && <button type="button" title={saveFailures[activeDoc.id].message}
                onClick={() => lastSaveErrorRef.current[activeDoc.id]?.status === 409 ? adoptStoredWorkspace(activeDoc.id)
                  : persistWorkspace(persistLatestRef.current[activeDoc.id], { immediate: true })}>
                {lastSaveErrorRef.current[activeDoc.id]?.status === 409 ? "保存冲突，核对版本" : "保存失败，重试"}</button>}
              <ol className="workflow-track" aria-label="当前文件进度">
                {workflowSteps({
                  hasSource: Boolean(sourceText),
                  uploading: Boolean(activeDoc.uploading),
                  hasMap: Boolean(redactionMap),
                  recognizing: recognizeBusy,
                  checked: checkPassed,
                  exported: Boolean(exported.redacted),
                  openCount: regionUnconfirmed,
                }).map((step, index) => (
                  <li
                    key={step.label}
                    className={`workflow-step is-${step.state}`}
                    aria-current={step.state === "current" || step.state === "busy" ? "step" : undefined}
                  >
                    <span className="workflow-node" aria-hidden="true">
                      {step.state === "done" ? (
                        <Check size={10} strokeWidth={3} />
                      ) : step.state === "busy" ? (
                        <Loader2 size={11} className="workflow-spin" />
                      ) : (
                        index + 1
                      )}
                    </span>
                    <span className="workflow-label">{step.label}</span>
                    {step.badge > 0 && (
                      <span
                        className="workflow-badge"
                        title={`还有 ${step.badge} 条建议待处理`}
                        onClick={revealNextPendingRegion}
                      >
                        {step.badge}
                      </span>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </div>

        <div className="top-actions">
          <QueueSummary
            uploading={redactQueue.uploading}
            recognizing={redactQueue.recognizing}
            paused={redactQueue.paused}
            review={redactQueue.review}
            done={redactQueue.done}
            failed={redactQueue.failed}
            pending={redactQueue.pending}
          />
          <div className="toolbar">
            <input
              ref={uploadRef}
              className="hidden-input"
              type="file"
              multiple
              accept={(uploadMode === "restore" ? SUPPORTED_RESTORE_SUFFIXES : SUPPORTED_UPLOAD_SUFFIXES).join(",")}
              onChange={(event) => {
                addPendingFiles(event.target.files);
                event.target.value = "";
              }}
            />
            <button
              className="btn btn-ai"
              title="把当前脱敏文件发给知乎直答审单（对方看不到真实隐私，结果回到本地自动还原）"
              disabled={activeDoc.isDraft || !persistableDocId(activeDoc.id)}
              onClick={() => requireAccount("chat", () => sendToChat())}
            >
              <MessageCircle size={16} />
              <span>发给知乎直答</span>
            </button>
          </div>

          <div className="top-export">
            <div className="export-title" title="编号跨文件复用；还原仅使用当前文件的映射">
              <span>脱敏</span>
            </div>
            <button className="btn btn-primary" title="选择文件和脱敏类型后开始，可一次选多份" onClick={() => openUploadDialog("redact")}>
              <Upload size={16} />
              <span>文件脱敏</span>
            </button>
            <button
              className="btn btn-export"
              title="选择要下载的脱敏稿，多份会打包"
              onClick={() => setDownloadPicker("redact")}
              disabled={processing || (!redactedDocs.length && !(activeDoc.isDraft && activeDoc.redactionMap))}
            >
              <Download size={16} />
              <span>脱敏下载</span>
              {regionUnconfirmed > 0 && !exported.redacted && <i className="btn-dot" aria-hidden="true" />}
            </button>
          </div>

          <div className="top-restore">
            <div className="restore-title" title={restoreNote}>
              <span>还原</span>
            </div>
            <button className="btn" title="上传改过的脱敏稿，自动按账号里的脱敏记录还原，可一次选多份" onClick={() => openUploadDialog("restore")}>
              <Upload size={16} />
              <span>脱敏还原</span>
            </button>
            <button
              className="btn btn-export"
              title="选择要下载的还原稿，多份会打包"
              onClick={() => setDownloadPicker("restore")}
              disabled={processing || !restoredDocs.length}
            >
              <Download size={16} />
              <span>还原下载</span>
            </button>
            <button
              className="btn btn-warn"
              title="按当前打开的脱敏文件和映射表还原"
              onClick={restoreActiveDocument}
              disabled={processing || !currentRestoreMap()}
            >
              <RotateCcw size={16} />
              <span>还原当前文件</span>
            </button>
          </div>
        </div>

      </header>

      <div className="workspace-frame">
        {!leftOpen && (
          <button type="button" className="side-dock" onClick={() => toggleLeftByUser(true)} aria-expanded="false" aria-label="展开文件栏">
            <FileText size={16} />
            <span>文件</span>
            {fileDocs.length > 0 && <small>{fileDocs.length}</small>}
          </button>
        )}

        <div className="workspace" ref={workspaceRef}>
        {leftOpen && (
        <div className="workspace-panel workspace-side-left" style={{ flexBasis: sideWidths.left }}>
          <aside className="sidebar workbench-file-sidebar">
            <div className="side-toolbar">
              <span>文件</span>
              <button type="button" className="panel-collapse" onClick={() => toggleLeftByUser(false)} aria-label="收起文件栏">
                <ChevronLeft size={16} />
              </button>
            </div>
            <div className="sidebar-file-sections">
              <SidebarFileList
                title="脱敏文件"
                emptyText={!hydrated ? "正在读取文件…" : "还没有脱敏文件"}
                docs={redactedDocs}
                activeId={activeDoc.id}
                onSelect={selectDocument}
                onRemove={removeDocument}
                recognizingIds={recognizingIds}
                docJobs={docJobs}
                summary={redactQueue}
                addLabel="上传脱敏文件"
                onAdd={() => openUploadDialog("redact")}
              />
              <SidebarFileList
                title="还原文件"
                emptyText="正在读取文件…"
                docs={restoredDocs}
                parentNames={parentNameMap}
                activeId={activeDoc.id}
                onSelect={selectDocument}
                onRemove={removeDocument}
                recognizingIds={recognizingIds}
                docJobs={docJobs}
                addLabel="上传还原文件"
                onAdd={() => openUploadDialog("restore")}
                compactEmpty={hydrated}
                minSearchDocs={5}
              />
            </div>
            <section className="side-section activity-log">
              <div className="section-kicker">日志</div>
              <div className="log-list">
                {logs.map((line) => (
                  <span key={line}>{line}</span>
                ))}
              </div>
            </section>
          </aside>
        </div>
        )}

        {leftOpen && (
          <SideResizer
            side="left"
            label="调整文件栏宽度"
            width={sideWidths.left}
            room={() => sideRoom("left")}
            onChange={(width) => resizeSide("left", width)}
            onCommit={(width) => commitSideWidth("left", width)}
          />
        )}

        <div className="workspace-panel workspace-main">
          <div className="editor-grid">
            <div className="editor-panel">
              <section className={`doc-pane doc-pane-${previewKind}`}>
                <div className="pane-head single-pane-head">
                  <div className="pane-head-main">
                    <div className="view-switch" role="tablist" aria-label="预览切换">
                      <button type="button" role="tab" aria-selected={paneView === "source"} className={paneView === "source" ? "active" : ""} onClick={() => switchPaneView("source")}>
                        {isRestorePreview ? "脱敏预览" : "原件预览"}
                      </button>
                      <button type="button" role="tab" aria-selected={paneView === "result"} className={paneView === "result" ? "active" : ""} onClick={() => switchPaneView("result")}>
                        {isRestorePreview ? "还原结果" : "脱敏预览"}
                      </button>
                    </div>
                    {!isRestorePreview && (
                      <div className="history-nav" role="group" aria-label="编辑历史">
                        <button
                          type="button"
                          className="history-nav-btn"
                          disabled={recognizeBusy || activeJobPaused || !canUndo}
                          onClick={() => undoReview()}
                          title={undoPeek ? `后退（撤销：${undoPeek.label}，快捷键 Z）` : "后退（暂无可撤销操作）"}
                          aria-label={undoPeek ? `后退：${undoPeek.label}` : "后退"}
                        >
                          <Undo2 size={15} />
                        </button>
                        <button
                          type="button"
                          className="history-nav-btn"
                          disabled={recognizeBusy || activeJobPaused || !canRedo}
                          onClick={() => redoReview()}
                          title={redoPeek ? `前进（重做：${redoPeek.label}，快捷键 Shift+Z）` : "前进（暂无可重做操作）"}
                          aria-label={redoPeek ? `前进：${redoPeek.label}` : "前进"}
                        >
                          <Redo2 size={15} />
                        </button>
                      </div>
                    )}
                    {((showUploadOverlay || restoreBusy || (scratchRestore && sourceFile?.unmatchedCount > 0) || (!redactionMap && activeDoc.recognitionError)) && !jobRunning) && (
                      <small>
                        {showUploadOverlay
                          ? uploadBusy.total > 1
                            ? `正在上传 ${uploadBusy.index}/${uploadBusy.total}`
                            : "正在上传原件…"
                          : restoreBusy
                            ? "正在生成还原预览…"
                            : scratchRestore && sourceFile?.unmatchedCount > 0
                              ? `${sourceText.length} 字符 · 有 ${sourceFile.unmatchedCount} 处占位符不在当前账号记录中`
                              : activeDoc.recognitionError
                                ? `自动脱敏失败：${activeDoc.recognitionError}`
                                : ""}
                      </small>
                    )}
                    {jobNotes[activeDoc.id] && (
                      <span className="job-note" role="status">
                        <span>{jobNotes[activeDoc.id]}</span>
                        <button type="button" aria-label="关闭" onClick={() => setJobNote(activeDoc.id, "")}>×</button>
                      </span>
                    )}
                    {!isRestorePreview && highlightReady && regionUnconfirmed > 0 && (
                      <button
                        type="button"
                        className="pending-region-pill"
                        onClick={revealNextPendingRegion}
                        title={`还有 ${regionUnconfirmed} 条建议待处理`}
                      >
                        {`${regionUnconfirmed} 条建议待处理`}
                      </button>
                    )}
                  </div>
                  <div className="pane-head-actions">
                    {!isRestorePreview && jobRunning && (
                      <div className="pane-job-controls">
                        <span
                          className={`pane-job-progress${activeJobPaused ? " is-paused" : ""}`}
                          title={activeJobProgress?.detail || (activeJobPaused ? "脱敏已暂停" : "正在脱敏")}
                        >
                          {compactJobProgressText(activeJob)}
                        </span>
                        <button
                          type="button"
                          className={`pane-icon-btn job-toggle-btn${activeJobPaused ? " is-resume" : " is-stop"}`}
                          onClick={() => controlActiveJob(activeJobPaused ? "resume" : "pause")}
                          title={activeJobPaused ? "继续脱敏" : "暂停脱敏"}
                          aria-label={activeJobPaused ? "继续脱敏" : "暂停脱敏"}
                        >
                          {activeJobPaused ? <Play size={15} /> : <Pause size={15} />}
                        </button>
                        <button
                          type="button"
                          className="pane-icon-btn job-cancel-btn"
                          onClick={cancelActiveJob}
                          title={redactionMap ? "取消重新脱敏（恢复上次结果）" : "取消脱敏"}
                          aria-label={redactionMap ? "取消重新脱敏（恢复上次结果）" : "取消脱敏"}
                        >
                          <X size={15} />
                        </button>
                        <span className="pane-head-sep" aria-hidden="true" />
                      </div>
                    )}
                    {showUploadOverlay && <span className="pane-badge running">上传中</span>}
                    {!isRestorePreview && (
                      <div className="entity-type-picker" ref={entityTypeMenuRef}>
                        <button
                          type="button"
                          className="entity-type-btn pane-icon-action"
                          title="脱敏设置：配置文章脱敏形式、脱敏字段及各字段输出样式"
                          aria-label="脱敏设置"
                          disabled={recognizeBusy || activeDoc.uploading}
                          aria-expanded={entityTypeOpen}
                          onClick={(event) => {
                            setPdfModeOpen(false);
                            setEntityMenuAnchor(event.currentTarget.getBoundingClientRect());
                            setEntityTypeOpen((open) => !open);
                          }}
                        >
                          <SlidersHorizontal size={15} />
                          <ChevronDown size={12} />
                        </button>
                        {entityTypeOpen && (
                          <EntityTypePickerMenu
                            types={catalogTypes()}
                            entityTypes={entityTypes}
                            extraRuleIds={extraRuleIds}
                            catalogRules={catalogRules()}
                            outputRules={activeProcessingOptions.output_policy.types}
                            defaultOutputMode={activePdfMode}
                            onOutputRuleChange={changeOutputRule}
                            onDefaultOutputModeChange={setActivePdfRedactionMode}
                            onSaveMyDefaults={saveMyOutputDefaults}
                            onRestoreMyDefaults={() => restoreOutputDefaults(false)}
                            onRestoreFactoryDefaults={() => restoreOutputDefaults(true)}
                            outputBusy={recognizeBusy || activeDoc.uploading}
                            onToggleType={toggleEntityType}
                            onToggleAll={toggleAllEntityTypes}
                            onToggleExtra={toggleExtraRule}
                            onToggleSubtype={toggleSubtype}
                            onCreateCustomType={createCustomTypeInline}
                            onUpdateCustomTypeExamples={updateCustomTypeExamplesInline}
                            anchor={entityMenuAnchor}
                            menuRef={entityTypeFloatingRef}
                            regionTools={{
                              selected: sealRegionEnabled,
                              signatureSelected: signatureRegionEnabled,
                              qrcodeSelected: qrcodeRegionEnabled,
                              logoSelected: logoRegionEnabled,
                              sealCount: mapRegions.filter((region) => isAutomaticStampRegion(region)).length,
                              signatureCount: mapRegions.filter(isAutomaticSignatureRegion).length,
                              qrcodeCount: mapRegions.filter(isAutomaticQrcodeRegion).length,
                              logoCount: mapRegions.filter(isAutomaticLogoRegion).length,
                              onToggle: toggleSealRegion,
                              onToggleSignature: toggleSignatureRegion,
                              onToggleQrcode: toggleQrcodeRegion,
                              onToggleLogo: toggleLogoRegion,
                            }}
                          />
                        )}
                      </div>
                    )}
                    {!isRestorePreview && (previewKind === "pdf" || previewKind === "docx" || previewKind === "pptx") && (
                      <button
                        type="button"
                        className={`reredact-btn region-mode-btn pane-icon-action${regionEditing ? " active" : ""}`}
                        title={
                          regionEditing
                            ? "退出框选模式（拖拽框选 Logo、二维码、印章或任意区域；按 Esc 也可退出）"
                            : "框选区域：在页面上拖拽画框，涂黑 Logo、二维码、印章或任意区域"
                        }
                        aria-label={regionEditing ? "退出框选" : "框选区域"}
                        disabled={processing || recognizeBusy || activeJobPaused || !redactionMap}
                        aria-pressed={regionEditing}
                        onClick={() => {
                          setPdfModeOpen(false);
                          setEntityTypeOpen(false);
                          setSelectionTool(null);
                          setPdfPicks([]);
                          setRegionEditing((open) => !open);
                        }}
                      >
                        <ScanSearch size={15} />
                      </button>
                    )}
                    {((!isRestorePreview && previewKind === "text" && (paneView !== "source" || sourceMode === "review" || Boolean(redactionMap))) || scratchRestore) && Boolean(sourceText.trim()) && (
                      <button
                        type="button"
                        className={`reredact-btn source-mode-btn pane-icon-action ${paneView === "source" && sourceMode === "edit" ? "is-highlight" : "is-edit"}`}
                        title={paneView === "source" && sourceMode === "edit" ? "高亮预览：切换到彩色高亮标注视图，可在文中框选添加字段" : "编辑原文：切换回文本框继续修改原文"}
                        aria-label={paneView === "source" && sourceMode === "edit" ? "高亮预览" : "编辑原文"}
                        disabled={processing || recognizeBusy}
                        onClick={() => {
                          if (paneView === "source" && sourceMode === "edit") {
                            if (scratchRestore) {
                              void runScratchRestore(activeDoc, sourceText);
                              setSourceMode("review");
                            } else if (activeDoc.sourceDirty && canManualReredact(activeDoc)) {
                              const nextDoc = { ...activeDoc, sourceMode: "review" };
                              setSourceMode("review");
                              void rerunRecognize(nextDoc);
                            } else {
                              setSourceMode("review");
                            }
                          } else {
                            patchActive({ paneView: "source", sourceMode: "edit" }, { persist: false });
                            queueMicrotask(() => sourceTextRef.current?.focus());
                          }
                        }}
                      >
                        {paneView === "source" && sourceMode === "edit" ? <Highlighter size={15} /> : <Pencil size={15} />}
                      </button>
                    )}
                    {!isRestorePreview && (
                      <button
                        type="button"
                        className="reredact-btn pane-icon-action"
                        title={!redactionMap ? "开始脱敏" : "重新脱敏：按当前设置从原文重新识别"}
                        aria-label={!redactionMap ? "开始脱敏" : "重新脱敏"}
                        disabled={processing || recognizeBusy || !entityTypes.length || !canManualReredact(activeDoc)}
                        onClick={() => rerunRecognize(activeDoc)}
                      >
                        {recognizeBusy ? <Loader2 size={15} className="spin" /> : <RotateCcw size={15} />}
                      </button>
                    )}
                    {(restoreBusy || sourceFile?.previewPending || sourceFile?.previewRefreshError || (activeDoc.recognitionError && !redactionMap && !recognizeBusy && !activeJobPaused)) && (
                      sourceFile?.previewRefreshError && !recognizeBusy && !restoreBusy && !sourceFile?.previewPending && !isRestorePreview ? (
                        <button
                          type="button"
                          className="reredact-btn pane-icon-action preview-retry-icon-btn"
                          aria-label="重试版式更新"
                          title={`版式更新失败：${sourceFile.previewRefreshError}（点击重试）`}
                          disabled={processing || !redactionMap}
                          onClick={() => scheduleRedactedPdfRefresh(redactionMap, sourceFile, activeDoc.id)}
                        >
                          <TriangleAlert size={15} aria-hidden="true" />
                        </button>
                      ) : (
                        <span className={restoreBusy || sourceFile?.previewPending ? "pane-badge running" : "pane-badge error"} title={sourceFile?.previewRefreshError || undefined}>
                          {restoreBusy ? "预览中" : sourceFile?.previewPending ? "更新版式中" : sourceFile?.previewRefreshError ? "版式更新失败" : isRestorePreview ? "还原失败" : "脱敏失败"}
                        </span>
                      )
                    )}
                  </div>
                </div>
                <RetainedOfficePane key={readerKey + "-source"} active={paneView === "source"}
                  artifact={officePane && !annotationMode && !showUploadOverlay ? prefetchSource : ""} name={prefetchSourceName}>
                {sourceFile?.parseError && <div role="alert" className="office-preview-fallback-note">正文解析未完成：{sourceFile.parseError}。可尝试原件预览；修复转换环境后重新上传再脱敏。</div>}
                {showUploadOverlay ? (
                  <div className="typed-preview source-upload">
                    <div className="redact-progress-host">
                      <RedactProgress
                        kind={previewFileKind({ name: uploadBusy.name, type: "" })}
                        title="正在打开原文件"
                        detail={
                          uploadBusy.total > 1
                            ? `${uploadBusy.index}/${uploadBusy.total}  ${uploadBusy.name}`
                            : uploadBusy.name
                        }
                      />
                    </div>
                  </div>
                ) : annotationMode ? (
                  <><div className="annotation-note">选择需要脱敏的原文，再使用“手动添加字段”。此视图用于精确标注，版式请切回原件预览。</div><textarea ref={sourceTextRef} readOnly value={sourceText} aria-label="字段标注原文" spellCheck="false" /></>
                ) : (scratchRestore ? sourceMode === "edit" : (!isRestorePreview && sourceMode === "edit" && previewKind === "text")) ? (
                  <textarea
                    ref={sourceTextRef}
                    value={sourceText}
                    onChange={(event) => setSourceText(event.target.value)}
                    spellCheck="false"
                    placeholder={
                      scratchRestore
                        ? "在这里写入或修改带 {{人名_0001}} 等占位符的文字，切到「还原结果」即可查看自动还原内容。"
                        : "可直接粘贴或修改这段示例。上传文件后会自动脱敏。"
                    }
                  />
                ) : (
                  <div
                    className="typed-preview source-review"
                    ref={paneView === "source" ? sourceReviewRef : null}
                    onDoubleClick={(event) => {
                      if ((scratchRestore || (!isRestorePreview && previewKind === "text")) && !event.target?.closest?.("[data-entity-id]")) {
                        setSourceMode("edit");
                        queueMicrotask(() => sourceTextRef.current?.focus());
                      }
                    }}
                    onMouseUp={(event) => {
                      if (event.target?.closest?.("[data-entity-id], .xlsx-pdf-overlay")) return;
                      window.setTimeout(() => setSelectionTool(selectionToolFor(window.getSelection())), 0);
                    }}
                  >
                    <TypedDocumentView
                      key={activeDoc.id}
                      documentKey={activeDoc.id}
                      kind={previewKind}
                      text={sourceText}
                      workbook={sourceFile?.workbook}
                      previewHtml={sourceFile?.previewHtml}
                      officeFile={
                        inlineExcelPreview || inlineWordHighlight
                          ? ""
                          : sourceOfficeBytes(sourceFile, viewingHighlight)
                      }
                      officeName={
                        isRestorePreview
                          ? sourceFile?.restoreInputName || sourceFile?.redactedName || sourceFile?.name
                          : sourceFile?.previewName || sourceFile?.name
                      }
                      previewPdf={sourceVisualPdf(previewKind, sourceFile)}
                      livePreviewPdf={
                        isRestorePreview && previewKind === "pdf" && !sourceVisualPdf(previewKind, sourceFile)
                          ? redactedVisualPdf(previewKind, sourceFile)
                          : ""
                      }
                      preferLivePreview={
                        Boolean(
                          isRestorePreview
                          && previewKind === "pdf"
                          && !sourceVisualPdf(previewKind, sourceFile)
                        )
                      }
                      liveRedactionMode={
                        isRestorePreview && previewKind === "pdf" && !sourceVisualPdf(previewKind, sourceFile)
                          ? "placeholder"
                          : ""
                      }
                      pageCount={sourceFile?.pdfMeta?.page_count}
                      ocrPages={sourceFile?.pdfMeta?.remote_ocr_pages}
                      previewPdfError={sourceFile?.previewPdfError}
                      items={viewingHighlight || (scratchRestore && sourceMode === "review") ? previewSourceItems : []}
                      itemLayout={viewingHighlight ? redactionMap?.pdf_layout : {}}
                      peerText={!isRestorePreview && viewingHighlight && activePdfMode === "placeholder" ? redactedText : ""}
                      selectedId={selectedId}
                      onSelect={selectItem}
                      mode={isRestorePreview ? "redacted" : "source"}
                      lead
                      regions={!isRestorePreview && highlightReady ? previewSourceRegions : []}
                      regionEditing={!isRestorePreview && highlightReady && regionEditing}
                      selectedRegionId={selectedRegionId}
                      onAddRegion={handleRegionDraft}
                      onSelectRegion={(id, opts) =>
                        selectRegion(id, { revealResult: true, ...(opts || {}) })
                      }
                      onUpdateRegion={updateRegionBBox}
                      onUpdateItemLayout={updateItemLayoutBBox}
                      onPickText={!isRestorePreview && Boolean(redactionMap) ? handlePagePickText : undefined}
                      pendingFieldPicks={!isRestorePreview ? pdfPicks : []}
                      emptyText={
                        blobsLoading && !inlineWordHighlight
                          ? <RedactProgress kind={previewKind} title="正在打开文件" detail="正在载入原件…" />
                          : isRestorePreview && (restoreBusy || (previewKind === "xlsx" && !sourceFile?.workbook && !sourceFile?.previewPdf && !sourceFile?.previewPdfError))
                            ? <RedactProgress kind={previewKind} title="正在生成脱敏稿预览" />
                            : undefined
                      }
                      excelView={excelView}
                      onExcelZoom={changeExcelZoom}
                      onExcelFit={fitExcelZoom}
                      onExcelSheet={changeExcelSheet}
                      excelLoadState={excelLoadState}
                      pickable={inlineExcelPreview && !isRestorePreview && highlightReady}
                      pickedCells={excelPicks}
                      onToggleCell={handleExcelToggleCell}
                    />
                  </div>
                )}
                </RetainedOfficePane>
                <RetainedOfficePane key={readerKey + "-result-" + (officePane ? officeReviewRevision : "")} active={paneView !== "source"}
                  artifact={officePane && showRedactedPreview && !recognizeBusy && !activeJobPaused && !officeResultStale ? prefetchRedacted : ""} name={prefetchRedactedName}>
                <div
                  className={showRedactedPreview || recognizeBusy || activeJobPaused || restoreBusy ? "typed-preview" : "typed-preview muted"}
                  ref={paneView === "source" ? null : redactedRef}
                  onMouseUp={(event) => {
                    if (event.target?.closest?.("[data-entity-id], .xlsx-pdf-overlay")) return;
                    window.setTimeout(() => setSelectionTool(showRedactedPreview ? selectionToolFor(window.getSelection(), "redacted") : null), 0);
                  }}
                >
                  {(recognizeBusy || activeJobPaused) && !isRestorePreview ? (
                    <div className="redact-progress-host">
                      <RedactProgress
                        live={!activeJobPaused}
                        tone={activeJobPaused ? "paused" : "running"}
                        kind={previewKind}
                        title={activeJobPaused ? "脱敏已暂停" : redactionMap ? "正在重新脱敏…" : "正在脱敏中…"}
                        detail={
                          activeJobPaused
                            ? (activeJobProgress?.detail || activeDoc.name || "点击右上角图标可继续或取消")
                            : (activeJobProgress?.detail || activeDoc.name || "")
                        }
                        percent={activeJobProgress?.percent ?? undefined}
                      />
                    </div>
                  ) : officeResultStale ? (
                    <div className="redact-progress-host">
                      {sourceFile?.previewRefreshError
                        ? <div role="alert">版式更新失败：{sourceFile.previewRefreshError}</div>
                        : <RedactProgress kind={previewKind} title="正在更新脱敏预览" />}
                    </div>
                  ) : (
                  <TypedDocumentView
                    key={activeDoc.id}
                    documentKey={activeDoc.id}
                    kind={previewKind}
                    text={redactedPreviewText({
                      kind: previewKind,
                      isRestorePreview,
                      redactionMap,
                      showRedactedPreview,
                      redactedText,
                    })}
                    peerText={!isRestorePreview ? sourceText : ""}
                    workbook={
                      showRedactedPreview
                        ? isRestorePreview
                          ? sourceFile?.redactedWorkbook || sourceFile?.workbook
                          : sourceFile?.workbook
                        : null
                    }
                    officeFile={
                      showRedactedPreview && !inlineExcelPreview && !inlineWordHighlight
                        ? redactedOfficeBytes(sourceFile, viewingHighlight)
                        : ""
                    }
                    officeName={
                      isRestorePreview
                        ? sourceFile?.restoredName || sourceFile?.name
                        : sourceFile?.redactedName || sourceFile?.name
                    }
                    previewPdf={
                      showRedactedPreview
                        ? redactedVisualPdf(previewKind, sourceFile)
                        : ""
                    }
                    pageCount={sourceFile?.pdfMeta?.page_count}
                    ocrPages={sourceFile?.pdfMeta?.remote_ocr_pages}
                    livePreviewPdf={
                      showRedactedPreview && livePdfRedactionPreview
                        ? sourceVisualPdf(previewKind, sourceFile)
                        : ""
                    }
                    preferLivePreview={
                      Boolean(
                        sourceFile?.previewPending
                        || sourceFile?.previewRefreshError
                        || !pdfRegionPreviewCurrent
                      )
                    }
                    previewPdfError={showRedactedPreview ? sourceFile?.redactedPreviewPdfError : ""}
                    items={showRedactedPreview ? (previewKind === "pdf" || isRestorePreview ? mapItems : shownMapItems) : []}
                    itemLayout={showRedactedPreview ? redactionMap?.pdf_layout : {}}
                    selectedId={selectedId}
                    onSelect={selectItem}
                    mode={isRestorePreview ? "restored" : "redacted"}
                    lead={false}
                    onPickText={showRedactedPreview && !isRestorePreview && Boolean(redactionMap) ? handlePagePickText : undefined}
                    pendingFieldPicks={!isRestorePreview ? pdfPicks : []}
                    emptyText={
                      isRestorePreview
                        ? scratchRestore
                          ? activeDoc.recognitionError
                            ? `还原预览失败：${activeDoc.recognitionError}`
                            : currentRestoreMap()
                              ? "写入脱敏稿后，这里会显示还原结果"
                              : "账号里还没有可还原的脱敏记录"
                          : restoreBusy || blobsLoading || (previewKind === "xlsx" && !sourceFile?.redactedWorkbook && !sourceFile?.redactedPreviewPdf && !sourceFile?.redactedPreviewPdfError)
                          ? <RedactProgress kind={previewKind} title="正在生成还原预览" />
                          : "还原预览未生成"
                        : blobsLoading && !inlineWordHighlight
                          ? <RedactProgress kind={previewKind} title="正在打开文件" detail="正在载入原件…" />
                        : activeDoc.recognitionError && !redactionMap
                          ? `自动脱敏失败：${activeDoc.recognitionError}。请点击“重新脱敏”重试`
                          : originalPdfPreviewRequired && sourceFile?.previewPending
                            ? <RedactProgress kind="pdf" title={`正在生成${pdfModeLabel(activePdfMode)}原版式预览`} />
                            : originalPdfPreviewRequired && (sourceFile?.previewRefreshError || sourceFile?.redactedPreviewPdfError)
                              ? `PDF 原版式预览生成失败：${sourceFile.previewRefreshError || sourceFile.redactedPreviewPdfError}`
                              : originalPdfPreviewRequired
                                ? <RedactProgress kind="pdf" title={`正在生成${pdfModeLabel(activePdfMode)}原版式预览`} />
                          : "上传后会自动脱敏"
                    }
                    excelView={excelView}
                    onExcelZoom={changeExcelZoom}
                    onExcelFit={fitExcelZoom}
                    onExcelSheet={changeExcelSheet}
                    excelLoadState={excelLoadState}
                    regions={showRedactedPreview && (livePdfRedactionPreview || previewKind === "docx" || previewKind === "pptx") ? mapRegions : []}
                    regionEditing={!isRestorePreview && regionEditing}
                    selectedRegionId={selectedRegionId}
                    onAddRegion={handleRegionDraft}
                    onSelectRegion={(id, opts) =>
                      selectRegion(id, { revealResult: true, ...(opts || {}) })
                    }
                    onUpdateRegion={updateRegionBBox}
                    onUpdateItemLayout={updateItemLayoutBBox}
                    liveRedactionMode={(livePdfRedactionPreview || previewKind === "docx" || previewKind === "pptx") ? activePdfMode : ""}
                  />
                  )}
                </div>
                </RetainedOfficePane>
              </section>
            </div>
          </div>
        </div>

        {rightOpen && (
          <SideResizer
            side="right"
            label={isRestorePreview ? "调整还原结果宽度" : "调整识别结果宽度"}
            width={sideWidths.right}
            room={() => sideRoom("right")}
            onChange={(width) => resizeSide("right", width)}
            onCommit={(width) => commitSideWidth("right", width)}
          />
        )}

        {rightOpen && (
        <div className="workspace-panel workspace-side-right" style={{ flexBasis: sideWidths.right }}>
          <aside className="result-panel rr-panel">
            <div className="pane-head">
              <div>
                <span>{isRestorePreview ? "还原结果" : "识别结果"}</span>
                <small>
                  {isRestorePreview
                    ? resultCounts.total
                      ? `已还原 ${resultCounts.total} 项 · ${resultCounts.occurrences} 处${sourceFile?.unmatchedCount > 0 ? ` · ${sourceFile.unmatchedCount} 处未匹配` : ""}`
                      : scratchRestore && !sourceText.trim()
                        ? "写入脱敏稿后自动统计还原结果"
                        : "未检测到可还原的占位符"
                    : resultCounts.total
                    ? `${resultCounts.total} 项 · ${resultCounts.occurrences} 处已脱敏`
                    : redactionMap ? "没有识别到敏感信息" : "上传后自动识别"}
                </small>
              </div>
              <div className="pane-head-actions">
                <button
                  type="button"
                  className="panel-collapse"
                  onClick={() => toggleRightByUser(false)}
                  aria-label={isRestorePreview ? "收起还原结果" : "收起识别结果"}
                >
                  <ChevronRight size={16} />
                </button>
              </div>
            </div>

            <div className="rr-tools">
              <label className="rr-search">
                <Search size={14} aria-hidden="true" />
                <input
                  type="search"
                  name="redact-result-search"
                  className="result-search"
                  value={searchText}
                  readOnly={!searchEditable}
                  autoComplete="off"
                  autoCorrect="off"
                  autoCapitalize="off"
                  spellCheck={false}
                  data-lpignore="true"
                  data-1p-ignore="true"
                  data-bwignore="true"
                  data-form-type="other"
                  onMouseDown={(event) => {
                    event.currentTarget.readOnly = false;
                    setSearchEditable(true);
                  }}
                  onFocus={(event) => {
                    event.currentTarget.readOnly = false;
                    setSearchEditable(true);
                  }}
                  onBlur={() => setSearchEditable(false)}
                  onChange={(event) => setSearchText(event.target.value)}
                  placeholder={isRestorePreview ? "搜索还原内容或占位符" : "搜索结果"}
                />
                {searchText ? (
                  <button type="button" onClick={() => setSearchText("")} aria-label="清空搜索">
                    <X size={13} />
                  </button>
                ) : (
                  <kbd>/</kbd>
                )}
              </label>
              {!isRestorePreview && <ResultViews view={resultView} onView={setResultView} counts={resultCounts} />}
            </div>

            <div ref={resultListRef} className="rr-list" aria-label={isRestorePreview ? "还原字段列表" : "识别字段列表"}>
              {!isRestorePreview && resultView === "removed" ? (
                <RemovedList
                  buckets={visibleRemovedByType}
                  groups={visibleRemoved}
                  regions={visibleRemovedRegions}
                  selectedItemId={selectedId}
                  selectedRegionId={selectedRegionId}
                  onSelectItem={(item) => selectItem(item, { scroll: true })}
                  onSelectRegion={(region) => selectRegion(region, { scroll: true })}
                  isBlacklistedGroup={isGroupInBlacklist}
                  onRestore={restoreGroup}
                  onRestoreBucket={restoreBucket}
                  onRestoreRegion={(region) => restoreRegions([region])}
                  onRestoreAllRegions={restoreRegions}
                />
              ) : !isRestorePreview && resultView === "blacklist" ? (
                <BlacklistList
                  hits={visibleBlacklist}
                  otherCount={Math.max(0, (blacklistEntries || []).filter((entry) => entry.enabled !== false).length - docBlacklistHits.length)}
                  loading={blacklistEntries === null}
                  busyId={blacklistBusyId}
                  selectedItemId={selectedId}
                  onSelect={(itemOrId) => selectItem(itemOrId, { scroll: true })}
                  onToggleFileRedaction={toggleBlacklistEntryFileRedaction}
                  onRemove={removeFromBlacklist}
                  onConvertToWhitelist={convertBlacklistEntryToWhitelist}
                  onManage={() => navigate("/settings?dict=blacklist")}
                />
              ) : !isRestorePreview && resultView === "whitelist" ? (
                <WhitelistList
                  hits={visibleWhitelist}
                  otherCount={Math.max(0, (whitelistEntries || []).filter((entry) => entry.enabled !== false).length - docWhitelistHits.length)}
                  loading={whitelistEntries === null}
                  busyId={whitelistBusyId}
                  selectedItemId={selectedId}
                  onSelect={(itemOrId) => selectItem(itemOrId, { scroll: true })}
                  onToggleFileRedaction={toggleWhitelistEntryFileRedaction}
                  onRemove={removeFromWhitelist}
                  onConvertToBlacklist={convertWhitelistEntryToBlacklist}
                  onManage={() => navigate("/settings?dict=whitelist")}
                />
              ) : visibleByType.length === 0 && visibleRegions.length === 0 ? (
                <div className="empty-results">
                  {searchText ? "没有匹配的结果" : isRestorePreview ? "暂无还原结果" : "暂无识别结果"}
                </div>
              ) : (
                <>
                  {!isRestorePreview && visibleRegions.length > 0 && (
                    <RegionBucket
                      regions={visibleRegions}
                      collapsedTypes={collapsedTypes}
                      onToggleType={toggleTypeCollapsed}
                      selectedRegionId={selectedRegionId}
                      onSelect={(id) => selectRegion(id, { scroll: true })}
                      onApply={setRegionConfirmed}
                      onRemove={removeRegion}
                      onRemoveAll={removeRegions}
                      onChangeLabel={(region, nextLabel) => updateRegionLabel(region.id, nextLabel)}
                    />
                  )}
                  <ResultBuckets
                    buckets={visibleByType}
                    collapsedTypes={collapsedTypes}
                    onToggleType={toggleTypeCollapsed}
                    selectedKey={selectedKey}
                    selectedItemId={selectedId}
                    onSelect={(id) => selectItem(id, { scroll: true })}
                    onRemoveOne={(item, group) => removeOne(item, group)}
                    onRemoveGroup={(group) => removeGroup(group)}
                    onRemoveBucket={removeBucket}
                    onWhitelist={(group) => removeGroup(group, true)}
                    onBlacklist={(group) => addGroupToBlacklist(group)}
                    onRemoveFromBlacklist={(group) => removeGroupFromBlacklist(group)}
                    onRemoveFromWhitelist={(group) => removeGroupFromWhitelist(group)}
                    isBlacklistedGroup={isGroupInBlacklist}
                    isWhitelistedGroup={isGroupInWhitelist}
                    onChangeType={changeGroupType}
                    onCreateCustomType={(name, exampleText) => createCustomTypeInline(name, exampleText)}
                    onRecommendTypes={(group, currentItem) =>
                      recommendForSelection(
                        currentItem?.original_text || group?.item?.original_text || "",
                        currentItem || group?.item,
                        group?.item?.entity_type
                      ).recommended
                    }
                    typeOptions={typeOptions}
                    redactionMode={isRestorePreview ? "placeholder" : activePdfMode}
                    readOnly={isRestorePreview}
                  />
                </>
              )}
            </div>

            {!isRestorePreview && previewKind === "xlsx" && excelPicks.length > 0 && (
              <div className="rr-add">
                <TypeMenu
                  value={manualType}
                  options={typeOptions}
                  recommendedTypes={
                    recommendForSelection(
                      excelPicks[0]?.originalText || excelPicks[0]?.value || "",
                      excelPicks[0] || null,
                      manualType
                    ).recommended
                  }
                  onCreateCustomType={(name) =>
                    createCustomTypeInline(name, excelPicks[0]?.originalText || excelPicks[0]?.value || "")
                  }
                  onChange={setManualType}
                  label="类型"
                />
                <button type="button" onClick={addManualEntity}>
                  <Plus size={14} />
                  {`脱敏选中的 ${excelPicks.length} 个单元格`}
                </button>
              </div>
            )}
          </aside>
        </div>
        )}
      </div>

        {!rightOpen && (
          <button
            type="button"
            className={!isRestorePreview && regionUnconfirmed > 0 ? "side-dock has-pending" : "side-dock"}
            onClick={() => toggleRightByUser(true)}
            aria-expanded="false"
            aria-label={
              isRestorePreview
                ? "展开还原结果"
                : regionUnconfirmed > 0
                  ? `展开识别结果，${regionUnconfirmed} 条建议待处理`
                  : "展开识别结果"
            }
          >
            <ScanSearch size={16} />
            <span>{isRestorePreview ? "还原结果" : "识别结果"}</span>
            {!isRestorePreview && regionUnconfirmed > 0 ? (
              <em className="side-dock-pending">{`${regionUnconfirmed} 条建议`}</em>
            ) : (
              resultCounts.total + (isRestorePreview ? 0 : mapRegions.length) > 0 && (
                <small>{resultCounts.total + (isRestorePreview ? 0 : mapRegions.length)}</small>
              )
            )}
          </button>
        )}
      </div>
      {activeSelectionTool && (
        <SelectionToolbar
          tool={activeSelectionTool}
          typeOptions={typeOptions}
          onCreateCustomType={(name) => createCustomTypeInline(name, activeSelectionTool.text || "")}
          onType={(type) => {
            if (activeSelectionTool.mode === "existing") {
              const item = mapItems.find((candidate) => candidate.id === activeSelectionTool.itemId);
              const group =
                (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
                || groupedItems.find((candidate) => candidate.key === activeSelectionTool.groupKey)
                || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], count: 1 } : null);
              if (group) changeGroupType(group, type);
            }
            setSelectionTool((current) => (current ? { ...current, type } : current));
          }}
          onMark={(everywhere) => markSelection(activeSelectionTool, everywhere)}
          onMarkTableRanges={(ranges, type, label) => void markTableVectorRanges(ranges, type, label)}
          onRemoveTableRanges={(ranges, label) => removeTableVectorRanges(ranges, label)}
          onRemoveWhitelistAndMark={() => markSelection(activeSelectionTool, true, { removeWhitelist: true })}
          onBlacklist={() => {
            if (activeSelectionTool.mode === "existing") {
              const item = mapItems.find((candidate) => candidate.id === activeSelectionTool.itemId);
              const group =
                (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
                || groupedItems.find((candidate) => candidate.key === activeSelectionTool.groupKey)
                || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], count: 1 } : null);
              setSelectionTool(null);
              setPdfPicks([]);
              if (group) void addGroupToBlacklist(group);
              return;
            }
            void markSelection(activeSelectionTool, true, { blacklist: true });
          }}
          onRemoveFromBlacklist={() => {
            if (activeSelectionTool.mode === "existing") {
              const item = mapItems.find((candidate) => candidate.id === activeSelectionTool.itemId);
              const group =
                (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
                || groupedItems.find((candidate) => candidate.key === activeSelectionTool.groupKey)
                || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], count: 1 } : null);
              setSelectionTool(null);
              setPdfPicks([]);
              if (group) void removeGroupFromBlacklist(group);
              return;
            }
            const matched = findMatchingBlacklistEntries([activeSelectionTool.text]);
            setSelectionTool(null);
            setPdfPicks([]);
            if (matched.length) void removeFromBlacklist(matched[0]);
          }}
          onRemoveFromWhitelist={() => {
            const item = mapItems.find((candidate) => candidate.id === activeSelectionTool.itemId);
            const group =
              (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
              || groupedItems.find((candidate) => candidate.key === activeSelectionTool.groupKey)
              || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], count: 1 } : null);
            setSelectionTool(null);
            setPdfPicks([]);
            if (group) void removeGroupFromWhitelist(group);
          }}
          onWhitelist={() => {
            if (activeSelectionTool.mode !== "existing") {
              const textVal = String(activeSelectionTool.text || "").trim();
              const entityType = activeSelectionTool.type || "ORGANIZATION";
              setSelectionTool(null);
              setPdfPicks([]);
              window.getSelection()?.removeAllRanges();
              if (!textVal) return;
              if (findMatchingBlacklistEntries([textVal], entityType).length > 0) {
                const msg = `「${textVal}」已在黑名单中，不能直接加入白名单；如需修改请先移出黑名单或在黑名单列表中操作`;
                addLog(msg);
                toast({ message: msg, tone: "warning" });
                return;
              }
              postJson("/api/redaction-config/whitelist", {
                values: [textVal],
                entity_type: entityType,
                reject_conflict: true,
              })
                .then((saved) => {
                  const addedItems = saved.items || [];
                  const nextWl = updateCachedWhitelist(
                    (current) => mergeSavedEntries(current || [], addedItems),
                    whitelistEntries
                  );
                  setWhitelistEntries(nextWl);
                  whitelistRef.current = null;
                  window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
                  const message = `已将「${textVal}」加入白名单，后续识别将自动免脱敏`;
                  addLog(message);
                  toast({ message, tone: "whitelist", duration: 2500 });
                })
                .catch((error) => {
                  addLog(`加入白名单失败：${error.message}`);
                  toast({ message: error.message || "加入白名单失败", tone: "warning" });
                });
              return;
            }
            const item = mapItems.find((candidate) => candidate.id === activeSelectionTool.itemId);
            const group =
              (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
              || groupedItems.find((candidate) => candidate.key === activeSelectionTool.groupKey)
              || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], count: 1 } : null);
            setSelectionTool(null);
            setPdfPicks([]);
            if (group) void removeGroup(group, true);
          }}
          onRemoveOne={() => {
            if (selectionTool.mode === "region-existing" && selectionTool.regionId) {
              const targetRegionId = selectionTool.regionId;
              setSelectionTool(null);
              setPdfPicks([]);
              removeRegion(targetRegionId);
              return;
            }
            const item = mapItems.find((candidate) => candidate.id === selectionTool.itemId);
            const group =
              (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
              || groupedItems.find((candidate) => candidate.key === selectionTool.groupKey)
              || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], count: 1 } : null);
            setSelectionTool(null);
            setPdfPicks([]);
            if (item && group) removeOne(item, group);
          }}
          onRemoveAll={() => {
            if (selectionTool.mode === "region-existing" && selectionTool.regionId) {
              const targetRegion = mapRegions.find((r) => r.id === selectionTool.regionId);
              const groupIds = Array.isArray(selectionTool.groupRegionIds) && selectionTool.groupRegionIds.length
                ? new Set(selectionTool.groupRegionIds)
                : null;
              const groupRegions = groupIds
                ? mapRegions.filter((r) => groupIds.has(r.id))
                : targetRegion
                  ? mapRegions.filter((r) => regionGroupKey(r) === regionGroupKey(targetRegion))
                  : [];
              setSelectionTool(null);
              setPdfPicks([]);
              if (groupRegions.length > 1) removeRegions(groupRegions);
              else removeRegion(selectionTool.regionId);
              return;
            }
            const item = mapItems.find((candidate) => candidate.id === selectionTool.itemId);
            const group =
              (item && groupedItems.find((candidate) => candidate.key === groupKey(item)))
              || groupedItems.find((candidate) => candidate.key === selectionTool.groupKey)
              || (item ? { key: groupKey(item), item, items: [item], originalTexts: [item.original_text], count: 1 } : null);
            setSelectionTool(null);
            setPdfPicks([]);
            if (group) void removeGroup(group);
          }}
          onRegionLabel={(nextLabel) => {
            setManualRegionLabel(nextLabel);
            if (selectionTool.mode === "region-existing" && selectionTool.regionId) {
              updateRegionLabel(selectionTool.regionId, nextLabel);
            }
            setSelectionTool((current) => (current ? { ...current, regionLabel: nextLabel } : current));
          }}
          onMarkRegion={(everywhere = true) => {
            void markRegionDraft(selectionTool, everywhere);
          }}
          onRecognizeRegionText={() => {
            void recognizeRegionDraftText(selectionTool);
          }}
          onClose={() => {
            regionMatchReqRef.current = { id: "", promise: null };
            setSelectionTool(null);
            setPdfPicks([]);
          }}
        />
      )}
      {uploadMode &&
        createPortal(
          <div className="upload-overlay" role="presentation" onClick={closeUploadDialog}>
            <div
              className="upload-dialog"
              role="dialog"
              aria-modal="true"
              aria-labelledby="upload-dialog-title"
              onClick={(event) => event.stopPropagation()}
            >
              <div className="upload-dialog-head">
                <div>
                  <strong id="upload-dialog-title">{uploadMode === "restore" ? "上传并还原" : "上传并脱敏"}</strong>
                  <p>
                    {uploadMode === "restore"
                      ? "选改过的脱敏稿，系统自动还原。支持 TXT、Markdown、Word、Excel、PPT、PDF，不含图片。确定后加入左侧「还原文件」。"
                      : "先选原件，再勾要处理的类型。Word、Excel、PPT、PDF 和图片都可以。确定后加入左侧「脱敏文件」。"}
                  </p>
                </div>
                <button type="button" className="upload-close" title="关闭" onClick={closeUploadDialog}>
                  <X size={16} />
                </button>
              </div>
              <div className="upload-dialog-content">
              <div
                className={`upload-dropzone${dropActive ? " is-active" : ""}${pendingFiles.length ? " has-files" : ""}`}
                onDragEnter={(event) => {
                  event.preventDefault();
                  setDropActive(true);
                }}
                onDragOver={(event) => {
                  event.preventDefault();
                  setDropActive(true);
                }}
                onDragLeave={(event) => {
                  event.preventDefault();
                  if (!event.currentTarget.contains(event.relatedTarget)) setDropActive(false);
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  setDropActive(false);
                  addPendingFiles(event.dataTransfer.files, uploadMode);
                }}
              >
                <div className="upload-file-fan" aria-hidden="true">
                  <span className="fan-doc is-word">W</span>
                  <span className="fan-doc is-ppt">P</span>
                  <span className="fan-doc is-pdf">PDF</span>
                  <span className="fan-doc is-xls">X</span>
                  {uploadMode === "restore" ? (
                    <span className="fan-doc is-txt">TXT</span>
                  ) : (
                    <span className="fan-doc is-img">JPG</span>
                  )}
                </div>
                <div className="upload-drop-actions">
                  <button type="button" onClick={() => uploadRef.current?.click()}>
                    <Paperclip size={15} />
                    {uploadMode === "restore" ? "上传脱敏稿" : "上传文件"}
                  </button>
                  <button
                    type="button"
                    onClick={uploadMode === "restore" ? createScratchRestore : createScratchRedact}
                  >
                    <Plus size={15} />
                    {uploadMode === "restore" ? "新建脱敏稿" : "新建原文"}
                  </button>
                </div>
              </div>
              {pendingFiles.length > 0 && (
                <ul className="upload-file-list">
              {pendingFiles.map((file) => {
                const pendingPath = String(file.path || file.webkitRelativePath || file.name || "");
                return (
                <li key={`${file.name}-${file.size}-${file.lastModified}`} title={pendingPath}>
                  <FileText size={14} />
                  <span>{file.name}</span>
                      <small>{Math.max(1, Math.round(file.size / 1024))} KB</small>
                      <button
                        type="button"
                        className="upload-close"
                        title="移除"
                        onClick={() =>
                          setPendingFiles((current) =>
                            current.filter(
                              (item) =>
                                !(item.name === file.name && item.size === file.size && item.lastModified === file.lastModified)
                            )
                          )
                        }
                      >
                        <X size={14} />
                      </button>
                    </li>
                );
              })}
                </ul>
              )}
              {uploadMode === "restore" ? (
                restoreSource() ? (
                  <p className="upload-restore-note">
                    <ShieldCheck size={16} aria-hidden="true" />
                    <span>
                      <b>自动还原</b>
                      会用你账号里全部的脱敏记录，把改稿中的占位符换回原文，不用选映射表。
                    </span>
                  </p>
                ) : (
                  <p className="upload-restore-note is-empty">
                    <ShieldCheck size={16} aria-hidden="true" />
                    <span>
                      <b>还没有可还原的记录</b>
                      先用占位符方式完成一篇脱敏，之后带占位符的改稿都能在这里还原。若要对原文件进行脱敏，可点下方「改为文件脱敏」。
                    </span>
                  </p>
                )
              ) : (
                <div className="upload-type-block">
                  <div className="upload-type-head">
                    <strong>脱敏类型</strong>
                    <button type="button" className="ghost-btn" onClick={toggleUploadAllEntityTypes}>
                      {selectedTypeCount(uploadEntityTypes) === catalogTypes().length
                      && uploadSealRegionEnabled
                      && uploadSignatureRegionEnabled
                      && uploadQrcodeRegionEnabled
                      && uploadLogoRegionEnabled
                        ? "取消全选"
                        : "全选"}
                    </button>
                  </div>
                  <div className="upload-type-section">
                    <small>页面区域（PDF / 图片扫描件）</small>
                    <div className="upload-type-grid">
                      <label className={uploadSealRegionEnabled ? "is-on" : ""}>
                        <input
                          type="checkbox"
                          checked={uploadSealRegionEnabled}
                          onChange={() => persistUploadSealRegionEnabled(!uploadSealRegionEnabled)}
                        />
                        印章 / 签章
                      </label>
                      <label className={uploadSignatureRegionEnabled ? "is-on" : ""}>
                        <input
                          type="checkbox"
                          checked={uploadSignatureRegionEnabled}
                          onChange={() => persistUploadSignatureRegionEnabled(!uploadSignatureRegionEnabled)}
                        />
                        手写签名
                      </label>
                      <label className={uploadQrcodeRegionEnabled ? "is-on" : ""}>
                        <input
                          type="checkbox"
                          checked={uploadQrcodeRegionEnabled}
                          onChange={() => persistUploadQrcodeRegionEnabled(!uploadQrcodeRegionEnabled)}
                        />
                        二维码 / 条码
                      </label>
                      <label className={uploadLogoRegionEnabled ? "is-on" : ""}>
                        <input
                          type="checkbox"
                          checked={uploadLogoRegionEnabled}
                          onChange={() => persistUploadLogoRegionEnabled(!uploadLogoRegionEnabled)}
                        />
                        Logo / 图形
                      </label>
                    </div>
                  </div>
                  {catalogTypeGroups()
                    .filter((group) => group.id !== "extension")
                    .map((group) => (
                      <div className="upload-type-section" key={group.id}>
                        <small>{group.label}</small>
                        <div className="upload-type-grid">
                          {group.types.map((type) => (
                            <label key={type.id} className={uploadEntityTypes.includes(type.id) ? "is-on" : ""}>
                              <input
                                type="checkbox"
                                checked={uploadEntityTypes.includes(type.id)}
                                onChange={() => toggleUploadEntityType(type.id)}
                              />
                              {type.label}
                            </label>
                          ))}
                        </div>
                      </div>
                    ))}
                  {catalogTypeGroups().some((group) => group.id === "extension") && (
                    <>
                      <button
                        type="button"
                        className={`upload-more${uploadMoreTypes ? " is-open" : ""}`}
                        onClick={() => setUploadMoreTypes((open) => !open)}
                      >
                        更多类型
                        <ChevronDown size={14} />
                      </button>
                      {uploadMoreTypes && (
                        <div className="upload-type-section">
                          <small>{ENTITY_TYPE_GROUPS.extension}</small>
                          <div className="upload-type-grid">
                            {catalogTypeGroups()
                              .find((group) => group.id === "extension")
                              ?.types.map((type) => (
                              <label key={type.id} className={uploadEntityTypes.includes(type.id) ? "is-on" : ""}>
                                <input
                                  type="checkbox"
                                  checked={uploadEntityTypes.includes(type.id)}
                                  onChange={() => toggleUploadEntityType(type.id)}
                                />
                                {type.label}
                              </label>
                              ))}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
              {uploadMode === "redact" && (
                <div className="upload-pdf-mode">
                  <strong>脱敏方式<small>所有文件通用，之后也可以在脱敏预览上方切换</small></strong>
                  <div className="upload-mode-grid">
                    {REDACTION_MODE_OPTIONS.map((option) => (
                      <label key={option.value} className={pdfRedactionMode === option.value ? "is-on" : ""}>
                        <input
                          type="radio"
                          name="pdf-redaction-mode"
                          value={option.value}
                          checked={pdfRedactionMode === option.value}
                          onChange={() => setPdfRedactionMode(option.value)}
                        />
                        <span>
                          <b>
                            {option.uploadLabel}
                            <em className={`mode-restore-tag ${option.restorable ? "is-restorable" : "is-irreversible"}`}>
                              {option.statusLabel}
                            </em>
                          </b>
                          <small>{option.hint}</small>
                        </span>
                      </label>
                    ))}
                  </div>
                </div>
              )}
              </div>
              <div className="upload-actions">
                <button type="button" onClick={closeUploadDialog}>
                  取消
                </button>
                {uploadMode === "restore" && !restoreSource() && (
                  <button
                    type="button"
                    className="switch-redact-btn"
                    onClick={() => {
                      setPdfRedactionMode(loadRedactionMode());
                      setUploadEntityTypes(loadEntityTypes());
                      setUploadExtraRuleIds(loadExtraRuleIds());
                      setUploadSealRegionEnabled(loadSealRegionEnabled());
                      setUploadSignatureRegionEnabled(loadSignatureRegionEnabled());
                      setUploadQrcodeRegionEnabled(loadQrcodeRegionEnabled());
                      setUploadLogoRegionEnabled(loadLogoRegionEnabled());
                      setUploadMode("redact");
                    }}
                  >
                    改为文件脱敏
                  </button>
                )}
                <button
                  type="button"
                  className="primary-action"
                  disabled={
                    !pendingFiles.length
                    || (uploadMode === "restore" ? !restoreSource() : !uploadEntityTypes.length)
                  }
                  onClick={confirmUploadDialog}
                >
                  {uploadMode === "restore" ? "确定并开始还原" : "确定并开始脱敏"}
                </button>
              </div>
            </div>
          </div>,
          document.body
        )}
      {pendingDelete && (
        <Modal label="删除文件" width={440} onClose={cancelPendingDelete} initialFocus={deleteCancelRef}>
          <div className="ui-dialog-body">
            <div className="ui-dialog-head">
              <span className="ui-dialog-icon tone-danger" aria-hidden="true">
                <Trash2 size={18} />
              </span>
              <div>
                <strong>确定删除这个文件？</strong>
                <p className="ui-dialog-message">「{pendingDelete.name}」将从资料库彻底删除，无法恢复。</p>
              </div>
            </div>
            <div className="ui-dialog-actions">
              <button type="button" ref={deleteCancelRef} onClick={cancelPendingDelete} disabled={deleting}>
                取消
              </button>
              <button type="button" className="ui-btn-danger" onClick={confirmPendingDelete} disabled={deleting}>
                {deleting ? "正在删除…" : "确定删除"}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {shortcutsOpen && <ShortcutsDialog groups={REVIEW_SHORTCUT_GROUPS} onClose={() => setShortcutsOpen(false)} />}
      {processingOptionsOpen && sourceFile?.type === "xlsx" && <ColumnRulesDialog key={activeDoc.id} document={{ ...activeDoc, sourceFile: { ...sourceFile, processingOptions: activeProcessingOptions } }} busy={recognizeBusy} onClose={() => setProcessingOptionsOpen(false)} onSave={(settings) => {
        if (saveProcessingOptions(settings, "Excel 列规则已保存，重新脱敏后生效", "修改 Excel 列规则")) setProcessingOptionsOpen(false);
      }} />}
      {downloadPicker === "redact" && (() => {
        const rows = redactPickRows();
        return (
          <DownloadPickerDialog
            title="脱敏下载"
            allowFileNameChoice
            initialRedactNames={activeProcessingOptions.output_policy.redact_names}
            onPreviewNames={previewExportNames}
            hint="默认选中当前稿件，多选自动打包为 ZIP。"
            rows={rows}
            initialSelection={defaultRedactSelection(rows, activeDoc.id)}
            activeId={activeDoc.id}
            emptyText="还没有脱敏稿，先用「文件脱敏」上传文件。"
            onClose={() => setDownloadPicker(null)}
            onDownload={(plan) => downloadRedactedPlan(plan, rows)}
          />
        );
      })()}
      {downloadPicker === "restore" && (() => {
        const rows = restorePickRows();
        return (
          <DownloadPickerDialog
            title="还原下载"
            hint="默认选中当前稿件，多选自动打包为 ZIP。"
            rows={rows}
            initialSelection={defaultRestoreSelection(rows, activeDoc)}
            activeId={activeDoc.id}
            emptyText="还没有还原稿，先用「还原当前文件」或「脱敏还原」生成。"
            onClose={() => setDownloadPicker(null)}
            onDownload={downloadRestoredPlan}
          />
        );
      })()}
    </div>
  );
}
