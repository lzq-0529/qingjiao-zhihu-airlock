import React, { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Save,
  SlidersHorizontal,
  UserRound,
} from "lucide-react";
import { deleteJson, getJson, postJson, putJson } from "../app/api";
import { useAuth } from "../app/auth";
import { useToast } from "../shared/ui";
import { EntityTypePickerMenu, selectedTypeCount, subtypeToken } from "../shared/entity-type-picker";
import { RedactionDictionaryCard } from "../features/workbench/redaction-dictionary-card";
import {
  applyBulkEntries,
  disableConflictingEntries,
  mergeSavedEntries,
  removeConflictingEntries,
} from "../features/workbench/redaction-list-model";
import {
  DEFAULT_ENTITY_TYPES,
  ENTITY_TYPE_STORAGE_KEY,
  EXTRA_RULE_STORAGE_KEY,
  QRCODE_REGION_STORAGE_KEY,
  LOGO_REGION_STORAGE_KEY,
  RETIRED_ENTITY_TYPES,
  RETIRED_EXTRA_RULES,
  SEAL_REGION_STORAGE_KEY,
  SIGNATURE_REGION_STORAGE_KEY,
  buildCatalogTypes,
  buildTypeOptions,
  cleanEntityTypes,
  cleanExtraRules,
  createCustomTypeShared,
  deleteCustomTypeShared,
  fetchBlacklistShared,
  fetchCustomTypesShared,
  fetchPreferencesShared,
  fetchRegexCatalogShared,
  fetchWhitelistShared,
  isLegacyDefaultEntityTypes,
  loadCachedBlacklist,
  loadCachedCustomCategories,
  loadCachedCustomTypes,
  loadCachedRegexCatalog,
  loadCachedWhitelist,
  loadEntityTypes,
  loadExtraRuleIds,
  loadLogoRegionEnabled,
  loadQrcodeRegionEnabled,
  loadSealRegionEnabled,
  loadSignatureRegionEnabled,
  saveCachedBlacklist,
  saveCachedCustomTypes,
  saveCachedWhitelist,
  splitDictionaryValues,
  updateCachedBlacklist,
  updateCachedWhitelist,
  updateCustomTypeExamplesShared,
  userScopedKey,
} from "../features/workbench/workbench-config";

function summarizeTargetNames(values) {
  const clean = Array.from(
    new Set(
      (Array.isArray(values) ? values : [values])
        .map((val) => String(val || "").trim())
        .filter(Boolean)
    )
  );
  return {
    count: clean.length,
    first: clean[0] || "",
    preview: clean.slice(0, 3).join(", "),
  };
}

export function SettingsPage() {
  const { user, isGuest } = useAuth();
  const toast = useToast();
  const [entityTypes, setEntityTypes] = useState(loadEntityTypes);
  const [extraRuleIds, setExtraRuleIds] = useState(loadExtraRuleIds);
  const [sealRegionEnabled, setSealRegionEnabled] = useState(loadSealRegionEnabled);
  const [signatureRegionEnabled, setSignatureRegionEnabled] = useState(loadSignatureRegionEnabled);
  const [qrcodeRegionEnabled, setQrcodeRegionEnabled] = useState(loadQrcodeRegionEnabled);
  const [logoRegionEnabled, setLogoRegionEnabled] = useState(loadLogoRegionEnabled);
  const [catalog, setCatalog] = useState(loadCachedRegexCatalog);
  const [customTypes, setCustomTypes] = useState(loadCachedCustomTypes);
  const [customCategories, setCustomCategories] = useState(loadCachedCustomCategories);
  const initialWhitelist = useMemo(() => loadCachedWhitelist(), []);
  const [whitelist, setWhitelist] = useState(initialWhitelist.items);
  const [whitelistLoading, setWhitelistLoading] = useState(!initialWhitelist.loaded);
  const initialBlacklist = useMemo(() => loadCachedBlacklist(), []);
  const [blacklist, setBlacklist] = useState(initialBlacklist.items);
  const [blacklistLoading, setBlacklistLoading] = useState(!initialBlacklist.loaded);
  const [blacklistBusy, setBlacklistBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [whitelistBusy, setWhitelistBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    refresh().catch((reason) => setError(reason.message || "设置加载失败"));
    function onConfigChanged(event) {
      const cachedWl = loadCachedWhitelist();
      if (cachedWl.loaded) {
        setWhitelist(cachedWl.items);
        setWhitelistLoading(false);
      }
      const cachedBl = loadCachedBlacklist();
      if (cachedBl.loaded) {
        setBlacklist(cachedBl.items);
        setBlacklistLoading(false);
      }
      setCustomTypes(loadCachedCustomTypes());
      setCustomCategories(loadCachedCustomCategories());
      if (event?.detail?.fromCache) return;
      refreshWhitelist().catch(() => {});
      refreshBlacklist().catch(() => {});
    }
    function onPrefsChanged() {
      setEntityTypes(loadEntityTypes());
      setExtraRuleIds(loadExtraRuleIds());
      setSealRegionEnabled(loadSealRegionEnabled());
      setSignatureRegionEnabled(loadSignatureRegionEnabled());
      setQrcodeRegionEnabled(loadQrcodeRegionEnabled());
      setLogoRegionEnabled(loadLogoRegionEnabled());
    }
    window.addEventListener("szzz:redaction-config-changed", onConfigChanged);
    window.addEventListener("szzz:personal-preferences-changed", onPrefsChanged);
    return () => {
      window.removeEventListener("szzz:redaction-config-changed", onConfigChanged);
      window.removeEventListener("szzz:personal-preferences-changed", onPrefsChanged);
    };
  }, []);

  async function refresh() {
    if (!catalog.types?.length) setLoading(true);
    setError("");
    try {
      const [
        preferences,
        catalogPayload,
        [typePayload, categoryPayload],
        whitelistPayload,
        blacklistPayload,
      ] =
        await Promise.all([
          fetchPreferencesShared(getJson),
          fetchRegexCatalogShared(getJson),
          fetchCustomTypesShared(getJson),
          fetchWhitelistShared(getJson),
          fetchBlacklistShared(getJson),
        ]);
      const defaultTypes = preferences.configured
        ? preferences.default_entity_types
        : readStoredList(ENTITY_TYPE_STORAGE_KEY, preferences.default_entity_types || DEFAULT_ENTITY_TYPES);
      const defaultRules = preferences.configured
        ? preferences.default_extra_rule_ids
        : readStoredList(EXTRA_RULE_STORAGE_KEY, preferences.default_extra_rule_ids || []);
      const cleanedTypes = cleanEntityTypes(defaultTypes);
      setEntityTypes(
        !preferences.configured && isLegacyDefaultEntityTypes(cleanedTypes)
          ? [...DEFAULT_ENTITY_TYPES]
          : cleanedTypes
      );
      setExtraRuleIds(cleanExtraRules(defaultRules));
      setSealRegionEnabled(
        preferences.configured
          ? preferences.seal_region_enabled ?? true
          : loadSealRegionEnabled()
      );
      setSignatureRegionEnabled(
        preferences.configured
          ? preferences.signature_region_enabled ?? true
          : loadSignatureRegionEnabled()
      );
      setQrcodeRegionEnabled(
        preferences.configured
          ? preferences.qrcode_region_enabled ?? true
          : loadQrcodeRegionEnabled()
      );
      setLogoRegionEnabled(
        preferences.configured
          ? preferences.logo_region_enabled ?? true
          : loadLogoRegionEnabled()
      );
      setCatalog({
        types: catalogPayload.types || [],
        rules: catalogPayload.rules || [],
      });
      setCustomTypes(typePayload?.items || []);
      setCustomCategories(categoryPayload?.items || []);
      setWhitelist(whitelistPayload?.items || []);
      setWhitelistLoading(false);
      setBlacklist(blacklistPayload?.items || []);
      setBlacklistLoading(false);
    } finally {
      setLoading(false);
      setWhitelistLoading(false);
      setBlacklistLoading(false);
    }
  }

  async function refreshWhitelist() {
    const payload = await fetchWhitelistShared(getJson, { force: true });
    setWhitelist(payload?.items || []);
    setWhitelistLoading(false);
  }

  async function refreshBlacklist() {
    const payload = await fetchBlacklistShared(getJson, { force: true });
    setBlacklist(payload?.items || []);
    setBlacklistLoading(false);
  }

  const types = useMemo(
    () => buildCatalogTypes(catalog.types, customTypes, customCategories),
    [catalog.types, customTypes, customCategories]
  );

  const rules = useMemo(
    () =>
      (catalog.rules || []).filter(
        (item) =>
          !RETIRED_EXTRA_RULES.includes(item.id)
          && !RETIRED_ENTITY_TYPES.includes(item.entity_type)
      ),
    [catalog.rules]
  );

  const categoryCount = useMemo(() => {
    if (!types.length) return 5;
    return (
      new Set(
        types.map((item) => item.group || (item.extension ? "extension" : "proper_noun"))
      ).size + 1
    );
  }, [types]);

  const regionSelectedCount =
    (sealRegionEnabled ? 1 : 0)
    + (signatureRegionEnabled ? 1 : 0)
    + (qrcodeRegionEnabled ? 1 : 0)
    + (logoRegionEnabled ? 1 : 0);
  const selectedCount = useMemo(() => {
    if (!types.length) return selectedTypeCount(entityTypes) + regionSelectedCount;
    const typeIds = new Set(types.map((item) => item.id));
    return entityTypes.filter((id) => typeIds.has(id)).length + regionSelectedCount;
  }, [types, entityTypes, regionSelectedCount]);
  const totalTypeCount = (types.length || 21) + 4;

  const typeOptions = useMemo(
    () => buildTypeOptions(catalog.types, customTypes),
    [catalog.types, customTypes]
  );

  function toggleType(type) {
    const removing = entityTypes.includes(type);
    setEntityTypes((current) =>
      removing ? current.filter((item) => item !== type) : [...current, type]
    );
    if (removing) {
      const ruleIds = new Set(
        rules.filter((rule) => rule.entity_type === type).map((rule) => rule.id)
      );
      setExtraRuleIds((current) => current.filter((id) => !ruleIds.has(id)));
    }
  }

  function toggleAllTypes() {
    const ids = types.map((item) => item.id);
    const clearing =
      ids.every((id) => entityTypes.includes(id))
      && sealRegionEnabled
      && signatureRegionEnabled
      && qrcodeRegionEnabled
      && logoRegionEnabled;
    setEntityTypes(clearing ? [] : ids);
    setSealRegionEnabled(!clearing);
    setSignatureRegionEnabled(!clearing);
    setQrcodeRegionEnabled(!clearing);
    setLogoRegionEnabled(!clearing);
    if (clearing) setExtraRuleIds([]);
  }

  function toggleSubtype(subtypeId) {
    const token = subtypeToken(subtypeId);
    setEntityTypes((current) =>
      current.includes(token) ? current.filter((item) => item !== token) : [...current, token]
    );
  }

  function toggleExtraRule(rule) {
    setExtraRuleIds((current) =>
      current.includes(rule.id)
        ? current.filter((item) => item !== rule.id)
        : [...current, rule.id]
    );
    if (!entityTypes.includes(rule.entity_type)) {
      setEntityTypes((current) => [...current, rule.entity_type]);
    }
  }

  async function savePreferences() {
    if (!selectedTypeCount(entityTypes)) {
      setError("请至少选择一个默认脱敏字段");
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const payload = await putJson("/api/redaction-config/preferences", {
        default_entity_types: entityTypes,
        default_extra_rule_ids: extraRuleIds,
        enable_raner: true,
        enable_ocr: true,
        seal_region_enabled: sealRegionEnabled,
        signature_region_enabled: signatureRegionEnabled,
        qrcode_region_enabled: qrcodeRegionEnabled,
        logo_region_enabled: logoRegionEnabled,
      });
      const nextTypes = cleanEntityTypes(payload.default_entity_types);
      const nextRules = cleanExtraRules(payload.default_extra_rule_ids);
      const nextSeal = payload.seal_region_enabled ?? sealRegionEnabled;
      const nextSignature = payload.signature_region_enabled ?? signatureRegionEnabled;
      const nextQrcode = payload.qrcode_region_enabled ?? qrcodeRegionEnabled;
      const nextLogo = payload.logo_region_enabled ?? logoRegionEnabled;
      setEntityTypes(nextTypes);
      setExtraRuleIds(nextRules);
      setSealRegionEnabled(nextSeal);
      setSignatureRegionEnabled(nextSignature);
      setQrcodeRegionEnabled(nextQrcode);
      setLogoRegionEnabled(nextLogo);
      writeStoredList(ENTITY_TYPE_STORAGE_KEY, nextTypes);
      writeStoredList(EXTRA_RULE_STORAGE_KEY, nextRules);
      try {
        window.localStorage.setItem(
          userScopedKey(SEAL_REGION_STORAGE_KEY) || SEAL_REGION_STORAGE_KEY,
          nextSeal ? "1" : "0"
        );
        window.localStorage.setItem(
          userScopedKey(SIGNATURE_REGION_STORAGE_KEY) || SIGNATURE_REGION_STORAGE_KEY,
          nextSignature ? "1" : "0"
        );
        window.localStorage.setItem(
          userScopedKey(QRCODE_REGION_STORAGE_KEY) || QRCODE_REGION_STORAGE_KEY,
          nextQrcode ? "1" : "0"
        );
        window.localStorage.setItem(
          userScopedKey(LOGO_REGION_STORAGE_KEY) || LOGO_REGION_STORAGE_KEY,
          nextLogo ? "1" : "0"
        );
      } catch {
        /* ignore */
      }
      window.dispatchEvent(new Event("szzz:personal-preferences-changed"));
      toast({ message: "设置已保存，新上传文件将采用这些默认脱敏字段。", tone: "success" });
    } catch (reason) {
      setError(reason.message || "保存设置失败");
    } finally {
      setSaving(false);
    }
  }

  async function addWhitelist({ entries, input, entityType, note }) {
    const batchEntries = Array.isArray(entries) && entries.length
      ? entries
      : splitDictionaryValues(input).map((val) => ({
          value: val,
          entity_type: entityType || "ORGANIZATION",
          note: String(note || "").trim(),
        }));
    if (!batchEntries.length) {
      toast({ message: "请填写至少一条白名单内容", tone: "warning" });
      return false;
    }
    setWhitelistBusy(true);
    setError("");
    try {
      const saved = await postJson("/api/redaction-config/whitelist", {
        entries: batchEntries,
        values: batchEntries.map((item) => item.value),
        entity_type: batchEntries[0]?.entity_type || entityType || "ORGANIZATION",
        note: batchEntries[0]?.note || String(note || "").trim(),
      });
      const addedItems = saved?.items || [];
      const disabledConflicts = saved?.conflicts_disabled || [];
      const nextWl = updateCachedWhitelist(
        (current) => mergeSavedEntries(current, addedItems),
        whitelist
      );
      setWhitelist(nextWl);
      const nextBl = updateCachedBlacklist(
        (current) => disableConflictingEntries(current, addedItems),
        blacklist
      );
      setBlacklist(nextBl);
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      const summary = summarizeTargetNames(batchEntries.map((item) => item.value));
      toast({
        message: disabledConflicts.length
          ? summary.count === 1
            ? `已添加白名单「${summary.first}」，并已自动停用冲突的黑名单项「${disabledConflicts.join(", ")}」。`
            : `已添加白名单「${summary.preview}」等 ${summary.count} 条，并已自动停用冲突的黑名单项「${disabledConflicts.join(", ")}」。`
          : summary.count === 1
            ? `已添加白名单「${summary.first}」。`
            : `已添加白名单「${summary.preview}」等 ${summary.count} 条。`,
        tone: "whitelist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "添加白名单失败", tone: "warning" });
      return false;
    } finally {
      setWhitelistBusy(false);
    }
  }

  async function bulkWhitelist(action, ids = []) {
    if (!ids.length) return false;
    const idSet = new Set(ids);
    const currentWl = loadCachedWhitelist().loaded ? loadCachedWhitelist().items : whitelist;
    const targetItems = currentWl.filter((item) => item && idSet.has(item.id));
    const summary = summarizeTargetNames(targetItems.map((item) => item.value));
    setWhitelistBusy(true);
    setError("");
    try {
      await postJson("/api/redaction-config/whitelist/bulk", { ids, action });
      const nextWl = updateCachedWhitelist(
        (current) => applyBulkEntries(current, ids, action),
        whitelist
      );
      setWhitelist(nextWl);
      if (action === "enable") {
        const enabledRows = nextWl.filter(
          (item) => item && idSet.has(item.id) && item.enabled !== false
        );
        if (enabledRows.length) {
          const nextBl = updateCachedBlacklist(
            (current) => disableConflictingEntries(current, enabledRows),
            blacklist
          );
          setBlacklist(nextBl);
        }
      }
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      toast({
        message:
          action === "delete"
            ? summary.count === 1
              ? `已从白名单删除「${summary.first}」。`
              : summary.count > 1
                ? `已从白名单删除「${summary.preview}」等 ${summary.count} 条。`
                : "所选白名单已删除。"
            : action === "enable"
              ? summary.count === 1
                ? `已启用白名单「${summary.first}」。`
                : summary.count > 1
                  ? `已启用白名单「${summary.preview}」等 ${summary.count} 条。`
                  : "所选白名单已启用。"
              : summary.count === 1
                ? `已停用白名单「${summary.first}」。`
                : summary.count > 1
                  ? `已停用白名单「${summary.preview}」等 ${summary.count} 条。`
                  : "所选白名单已停用。",
        tone: "whitelist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "更新白名单失败", tone: "warning" });
      return false;
    } finally {
      setWhitelistBusy(false);
    }
  }

  async function updateWhitelist(itemId, body) {
    setWhitelistBusy(true);
    setError("");
    try {
      const updated = await putJson(`/api/redaction-config/whitelist/${encodeURIComponent(itemId)}`, body);
      const nextWl = updateCachedWhitelist(
        (current) => current.map((item) => (item.id === itemId ? { ...item, ...updated } : item)),
        whitelist
      );
      setWhitelist(nextWl);
      if (updated && updated.enabled !== false) {
        const nextBl = updateCachedBlacklist(
          (current) => disableConflictingEntries(current, [updated]),
          blacklist
        );
        setBlacklist(nextBl);
      }
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      toast({
        message: updated?.value ? `已保存白名单「${updated.value}」的修改。` : "已保存白名单修改。",
        tone: "whitelist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "更新白名单失败", tone: "warning" });
      return false;
    } finally {
      setWhitelistBusy(false);
    }
  }

  async function createCustomTypeInline(name, optionsOrExamples = []) {
    try {
      const isObj =
        optionsOrExamples
        && typeof optionsOrExamples === "object"
        && !Array.isArray(optionsOrExamples);
      const examples = Array.isArray(optionsOrExamples)
        ? optionsOrExamples
        : Array.isArray(optionsOrExamples?.examples)
          ? optionsOrExamples.examples
          : [];
      const definition = isObj ? String(optionsOrExamples.definition || "").trim() : "";
      const result = await createCustomTypeShared({
        postJson,
        name,
        definition,
        examples,
        customTypes,
      });
      if (!result) return null;
      if (result.isNew) {
        setCustomTypes(result.nextCustomTypes);
        setEntityTypes((current) => {
          const next = current.includes(result.code) ? current : [...current, result.code];
          writeStoredList(ENTITY_TYPE_STORAGE_KEY, next);
          return next;
        });
        window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
        window.dispatchEvent(new Event("szzz:personal-preferences-changed"));
        toast({ message: `已创建自定义脱敏字段「${result.created.name}」。`, tone: "success" });
      }
      return result.code;
    } catch (reason) {
      toast({ message: reason.message || "创建自定义字段失败", tone: "warning" });
      return null;
    }
  }

  async function updateCustomTypeExamples(typeOrId, examplesOrPatch = []) {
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
      if (isPatch && !Array.isArray(examplesOrPatch.examples)) {
        toast({ message: `已更新自定义字段「${result.updated.name}」。`, tone: "success" });
      } else {
        toast({
          message: `已更新「${result.updated.name}」的匹配词条（当前共 ${(result.updated.examples || []).length} 个）。`,
          tone: "success",
        });
      }
      return true;
    } catch (reason) {
      toast({ message: reason.message || "更新自定义词条失败", tone: "warning" });
      return false;
    }
  }

  async function deleteCustomType(type) {
    try {
      const result = await deleteCustomTypeShared({
        deleteJson,
        typeOrId: type?.customId || type?.id,
        customTypes,
      });
      if (!result) return false;
      setCustomTypes(result.nextCustomTypes);
      setEntityTypes((current) => {
        const next = current.filter((id) => id !== result.deleted.code);
        writeStoredList(ENTITY_TYPE_STORAGE_KEY, next);
        return next;
      });
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      window.dispatchEvent(new Event("szzz:personal-preferences-changed"));
      toast({ message: `已删除自定义字段「${result.deleted.name}」。`, tone: "success" });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "删除自定义字段失败", tone: "warning" });
      return false;
    }
  }

  async function addBlacklist({ entries, input, entityType, note }) {
    const batchEntries = Array.isArray(entries) && entries.length
      ? entries
      : splitDictionaryValues(input).map((val) => ({
          value: val,
          entity_type: entityType || "PERSON",
          note: String(note || "").trim(),
        }));
    if (!batchEntries.length) {
      toast({ message: "请填写至少一条黑名单内容", tone: "warning" });
      return false;
    }
    setBlacklistBusy(true);
    setError("");
    try {
      const saved = await postJson("/api/redaction-config/blacklist", {
        entries: batchEntries,
        values: batchEntries.map((item) => item.value),
        entity_type: batchEntries[0]?.entity_type || entityType || "PERSON",
        note: batchEntries[0]?.note || String(note || "").trim(),
      });
      const addedItems = saved?.items || [];
      const disabledConflicts = saved?.conflicts_disabled || [];
      const nextBl = updateCachedBlacklist(
        (current) => mergeSavedEntries(current, addedItems),
        blacklist
      );
      setBlacklist(nextBl);
      const nextWl = updateCachedWhitelist(
        (current) => disableConflictingEntries(current, addedItems),
        whitelist
      );
      setWhitelist(nextWl);
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      const summary = summarizeTargetNames(batchEntries.map((item) => item.value));
      toast({
        message: disabledConflicts.length
          ? summary.count === 1
            ? `已添加黑名单「${summary.first}」，并已自动停用冲突的白名单项「${disabledConflicts.join(", ")}」。`
            : `已添加黑名单「${summary.preview}」等 ${summary.count} 条，并已自动停用冲突的白名单项「${disabledConflicts.join(", ")}」。`
          : summary.count === 1
            ? `已添加黑名单「${summary.first}」。`
            : `已添加黑名单「${summary.preview}」等 ${summary.count} 条。`,
        tone: "blacklist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "添加黑名单失败", tone: "warning" });
      return false;
    } finally {
      setBlacklistBusy(false);
    }
  }

  async function bulkBlacklist(action, ids = []) {
    if (!ids.length) return false;
    const idSet = new Set(ids);
    const currentBl = loadCachedBlacklist().loaded ? loadCachedBlacklist().items : blacklist;
    const targetItems = currentBl.filter((item) => item && idSet.has(item.id));
    const summary = summarizeTargetNames(targetItems.map((item) => item.value));
    setBlacklistBusy(true);
    setError("");
    try {
      await postJson("/api/redaction-config/blacklist/bulk", { ids, action });
      const nextBl = updateCachedBlacklist(
        (current) => applyBulkEntries(current, ids, action),
        blacklist
      );
      setBlacklist(nextBl);
      if (action === "enable") {
        const enabledRows = nextBl.filter(
          (item) => item && idSet.has(item.id) && item.enabled !== false
        );
        if (enabledRows.length) {
          const nextWl = updateCachedWhitelist(
            (current) => disableConflictingEntries(current, enabledRows),
            whitelist
          );
          setWhitelist(nextWl);
        }
      }
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      toast({
        message:
          action === "delete"
            ? summary.count === 1
              ? `已从黑名单删除「${summary.first}」。`
              : summary.count > 1
                ? `已从黑名单删除「${summary.preview}」等 ${summary.count} 条。`
                : "所选黑名单已删除。"
            : action === "enable"
              ? summary.count === 1
                ? `已启用黑名单「${summary.first}」。`
                : summary.count > 1
                  ? `已启用黑名单「${summary.preview}」等 ${summary.count} 条。`
                  : "所选黑名单已启用。"
              : summary.count === 1
                ? `已停用黑名单「${summary.first}」。`
                : summary.count > 1
                  ? `已停用黑名单「${summary.preview}」等 ${summary.count} 条。`
                  : "所选黑名单已停用。",
        tone: "blacklist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "更新黑名单失败", tone: "warning" });
      return false;
    } finally {
      setBlacklistBusy(false);
    }
  }

  async function updateBlacklist(itemId, body) {
    setBlacklistBusy(true);
    setError("");
    try {
      const updated = await putJson(`/api/redaction-config/blacklist/${encodeURIComponent(itemId)}`, body);
      const nextBl = updateCachedBlacklist(
        (current) => current.map((item) => (item.id === itemId ? { ...item, ...updated } : item)),
        blacklist
      );
      setBlacklist(nextBl);
      if (updated && updated.enabled !== false) {
        const nextWl = updateCachedWhitelist(
          (current) => disableConflictingEntries(current, [updated]),
          whitelist
        );
        setWhitelist(nextWl);
      }
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      toast({
        message: updated?.value ? `已保存黑名单「${updated.value}」的修改。` : "已保存黑名单修改。",
        tone: "blacklist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "更新黑名单失败", tone: "warning" });
      return false;
    } finally {
      setBlacklistBusy(false);
    }
  }

  async function convertToBlacklist(items = []) {
    const entries = (Array.isArray(items) ? items : [])
      .filter((item) => item && item.value)
      .map((item) => ({
        value: item.value,
        entity_type: item.entity_type || "PERSON",
        note: String(item.note || "").trim(),
      }));
    if (!entries.length) return false;
    const summary = summarizeTargetNames(entries.map((item) => item.value));
    setWhitelistBusy(true);
    setBlacklistBusy(true);
    setError("");
    try {
      const saved = await postJson("/api/redaction-config/blacklist", {
        entries,
        values: entries.map((item) => item.value),
        entity_type: entries[0].entity_type,
        note: entries[0].note,
        remove_conflict: true,
      });
      const addedItems = saved?.items || [];
      const nextBl = updateCachedBlacklist(
        (current) => mergeSavedEntries(current, addedItems),
        blacklist
      );
      setBlacklist(nextBl);
      const nextWl = updateCachedWhitelist(
        (current) => removeConflictingEntries(current, entries),
        whitelist
      );
      setWhitelist(nextWl);
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      toast({
        message:
          summary.count === 1
            ? `已将「${summary.first}」转为黑名单`
            : `已将「${summary.preview}」等 ${summary.count} 条转为黑名单`,
        tone: "blacklist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "转为黑名单失败", tone: "warning" });
      return false;
    } finally {
      setWhitelistBusy(false);
      setBlacklistBusy(false);
    }
  }

  async function convertToWhitelist(items = []) {
    const entries = (Array.isArray(items) ? items : [])
      .filter((item) => item && item.value)
      .map((item) => ({
        value: item.value,
        entity_type: item.entity_type || "ORGANIZATION",
        note: String(item.note || "").trim(),
      }));
    if (!entries.length) return false;
    const summary = summarizeTargetNames(entries.map((item) => item.value));
    setBlacklistBusy(true);
    setWhitelistBusy(true);
    setError("");
    try {
      const saved = await postJson("/api/redaction-config/whitelist", {
        entries,
        values: entries.map((item) => item.value),
        entity_type: entries[0].entity_type,
        note: entries[0].note,
        remove_conflict: true,
      });
      const addedItems = saved?.items || [];
      const nextWl = updateCachedWhitelist(
        (current) => mergeSavedEntries(current, addedItems),
        whitelist
      );
      setWhitelist(nextWl);
      const nextBl = updateCachedBlacklist(
        (current) => removeConflictingEntries(current, entries),
        blacklist
      );
      setBlacklist(nextBl);
      window.dispatchEvent(new CustomEvent("szzz:redaction-config-changed", { detail: { fromCache: true } }));
      toast({
        message:
          summary.count === 1
            ? `已将「${summary.first}」转为白名单`
            : `已将「${summary.preview}」等 ${summary.count} 条转为白名单`,
        tone: "whitelist",
      });
      return true;
    } catch (reason) {
      toast({ message: reason.message || "转为白名单失败", tone: "warning" });
      return false;
    } finally {
      setBlacklistBusy(false);
      setWhitelistBusy(false);
    }
  }

  return (
    <div className="personal-settings" role="region" aria-label="设置">
      <section className="personal-settings-hero">
        <div>
          <div className="personal-settings-kicker">仅对当前账号生效</div>
          <h1>设置</h1>
          <p>管理当前账号的默认脱敏字段、黑名单和白名单。</p>
        </div>
        <div className="personal-settings-hero-side">
          <div className="personal-account">
            <UserRound size={22} />
            <div>
              <strong>{isGuest ? "知乎黑客松开放体验" : user?.display_name || user?.username}</strong>
              <span>{isGuest ? "当前已开启全功能免登录演示" : `@${user?.username}`}</span>
            </div>
          </div>
        </div>
      </section>

      {error && <div className="personal-settings-banner error">{error}</div>}

      <div className="personal-settings-grid">
        <section className="personal-settings-card">
          <div className="personal-settings-card-head">
            <div className="personal-settings-card-icon">
              <SlidersHorizontal size={18} />
            </div>
            <div>
              <h2>默认脱敏字段</h2>
              <p>新上传文件默认采用这里的字段；仍可在识别结果区域临时调整。</p>
            </div>
            <div className="personal-settings-card-head-actions">
              <span>{`${categoryCount} 大类 · 已选 ${selectedCount}/${totalTypeCount}`}</span>
              <button
                type="button"
                className="primary-action personal-settings-save"
                disabled={saving || loading || !selectedTypeCount(entityTypes)}
                onClick={savePreferences}
              >
                <Save size={14} />
                {saving ? "保存中…" : "保存默认字段"}
              </button>
            </div>
          </div>
          {loading ? (
            <div className="personal-settings-empty">正在加载字段目录…</div>
          ) : (
            <EntityTypePickerMenu
              embedded
              types={types}
              entityTypes={entityTypes}
              extraRuleIds={extraRuleIds}
              catalogRules={rules}
              onToggleType={toggleType}
              onToggleAll={toggleAllTypes}
              onToggleExtra={toggleExtraRule}
              onToggleSubtype={toggleSubtype}
              onCreateCustomType={createCustomTypeInline}
              onUpdateCustomTypeExamples={updateCustomTypeExamples}
              onDeleteCustomType={deleteCustomType}
              regionTools={{
                selected: sealRegionEnabled,
                signatureSelected: signatureRegionEnabled,
                qrcodeSelected: qrcodeRegionEnabled,
                logoSelected: logoRegionEnabled,
                onToggle: () => setSealRegionEnabled((value) => !value),
                onToggleSignature: () => setSignatureRegionEnabled((value) => !value),
                onToggleQrcode: () => setQrcodeRegionEnabled((value) => !value),
                onToggleLogo: () => setLogoRegionEnabled((value) => !value),
              }}
            />
          )}
        </section>

        <RedactionDictionaryCard
          whitelist={whitelist}
          whitelistLoading={whitelistLoading}
          whitelistBusy={whitelistBusy}
          onAddWhitelist={addWhitelist}
          onBulkWhitelist={bulkWhitelist}
          onUpdateWhitelist={updateWhitelist}
          onConvertToBlacklist={convertToBlacklist}
          blacklist={blacklist}
          blacklistLoading={blacklistLoading}
          blacklistBusy={blacklistBusy}
          onAddBlacklist={addBlacklist}
          onBulkBlacklist={bulkBlacklist}
          onUpdateBlacklist={updateBlacklist}
          onConvertToWhitelist={convertToWhitelist}
          typeOptions={typeOptions}
          customTypes={customTypes}
          onCreateCustomType={createCustomTypeInline}
        />
      </div>
    </div>
  );
}

function readStoredList(key, fallback) {
  try {
    const scoped = userScopedKey(key);
    const value = JSON.parse(window.localStorage.getItem(scoped || key) || "null");
    if (Array.isArray(value)) return value;
  } catch {
    /* use server defaults */
  }
  return fallback;
}

function writeStoredList(key, value) {
  try {
    window.localStorage.setItem(userScopedKey(key) || key, JSON.stringify(value));
  } catch {
    /* settings are still persisted on the server */
  }
}
