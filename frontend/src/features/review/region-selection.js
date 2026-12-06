export function mapForEntitySelection(
  redactionMap,
  entityTypes,
  extraRuleIds,
  sealEnabled,
  signatureEnabled = true,
  qrcodeEnabled = true,
  logoEnabled = true
) {
  if (!redactionMap) return redactionMap;
  const selectedTypes = new Set(entityTypes || []);
  const selectedRules = new Set(extraRuleIds || []);
  // "-MONEY.unit_price" in the type list switches that subtype off.
  const excludedSubtypes = new Set(
    (entityTypes || [])
      .filter((value) => String(value).startsWith("-"))
      .map((value) => String(value).slice(1))
  );
  const keepItem = (item) =>
    selectedTypes.has(item?.entity_type)
    && (!item?.rule_id || selectedRules.has(item.rule_id))
    && !(item?.subtype && excludedSubtypes.has(item.subtype));
  const items = (redactionMap.items || []).filter(keepItem);
  const exclusions = (redactionMap.exclusions || []).filter(keepItem);
  const regions = dedupNestedStampRegions(
    (redactionMap.regions || []).filter((region) => {
      if (!sealEnabled && isAutomaticStampRegion(region)) return false;
      if (!signatureEnabled && isAutomaticSignatureRegion(region)) return false;
      if (!qrcodeEnabled && isAutomaticQrcodeRegion(region)) return false;
      if (!logoEnabled && isAutomaticLogoRegion(region)) return false;
      return true;
    })
  );
  const statistics = items.reduce(
    (counts, item) => {
      if (!item?.entity_type) return counts;
      const prev = Object.hasOwn(counts, item.entity_type) ? Number(counts[item.entity_type]) || 0 : 0;
      return {
        ...counts,
        [item.entity_type]: prev + 1,
      };
    },
    { total: items.length, region_total: regions.length }
  );
  return {
    ...redactionMap,
    items,
    exclusions,
    regions,
    locked_types: (redactionMap.locked_types || []).filter((type) =>
      selectedTypes.has(type)
    ),
    statistics,
    review_revision:
      Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
  };
}

export function mapForSealSelection(
  redactionMap,
  sealEnabled,
  signatureEnabled = true,
  qrcodeEnabled = true,
  logoEnabled = true
) {
  if (!redactionMap || (sealEnabled && signatureEnabled && qrcodeEnabled && logoEnabled)) return redactionMap;
  const regions = Array.isArray(redactionMap.regions) ? redactionMap.regions : [];
  const nextRegions = regions.filter((region) => {
    if (!sealEnabled && isAutomaticStampRegion(region)) return false;
    if (!signatureEnabled && isAutomaticSignatureRegion(region)) return false;
    if (!qrcodeEnabled && isAutomaticQrcodeRegion(region)) return false;
    if (!logoEnabled && isAutomaticLogoRegion(region)) return false;
    return true;
  });
  if (nextRegions.length === regions.length) return redactionMap;
  return {
    ...redactionMap,
    regions: nextRegions,
    review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
    statistics: {
      ...(redactionMap.statistics || {}),
      region_total: nextRegions.length,
    },
  };
}

export function dedupNestedStampRegions(regions) {
  const list = Array.isArray(regions) ? regions : [];
  const stamps = list.filter(isAutomaticStampRegion);
  if (stamps.length <= 1) return list;
  return list.filter((region, regionIdx) => {
    if (!isAutomaticStampRegion(region) || !Array.isArray(region.bbox) || region.bbox.length !== 4) {
      return true;
    }
    const [rx0, ry0, rx1, ry1] = region.bbox.map(Number);
    const rArea = Math.max((rx1 - rx0) * (ry1 - ry0), 1e-6);
    const page = region.page || 1;
    return !list.some((other, otherIdx) => {
      if (other === region || !isAutomaticStampRegion(other) || (other.page || 1) !== page || !Array.isArray(other.bbox) || other.bbox.length !== 4) {
        return false;
      }
      const [ox0, oy0, ox1, oy1] = other.bbox.map(Number);
      const oArea = Math.max((ox1 - ox0) * (oy1 - oy0), 1e-6);
      const ix0 = Math.max(rx0, ox0);
      const iy0 = Math.max(ry0, oy0);
      const ix1 = Math.min(rx1, ox1);
      const iy1 = Math.min(ry1, oy1);
      if (!(ix1 > ix0 && iy1 > iy0)) return false;
      const interArea = (ix1 - ix0) * (iy1 - iy0);
      if (Math.abs(oArea - rArea) <= rArea * 0.05 && interArea / rArea >= 0.85) {
        return otherIdx < regionIdx;
      }
      if (oArea <= rArea * 1.05) return false;
      return interArea / rArea >= 0.6;
    });
  });
}

export function autoApplySealDetections(regions) {
  return dedupNestedStampRegions(regions).map((region) =>
    isAutomaticSealRegion(region)
      && !region.confirmed
      && !region.redaction_disabled
      ? {
          ...region,
          confirmed: true,
          redaction_disabled: false,
          action: "black_box",
        }
      : region
  );
}

export function setRegionRedaction(redactionMap, regionId, confirmed) {
  if (!redactionMap) return redactionMap;
  const regions = redactionMap.regions || [];
  if (!regions.some((region) => region.id === regionId)) {
    return redactionMap;
  }
  return {
    ...redactionMap,
    regions: regions.map((region) =>
      region.id === regionId
        ? {
            ...region,
            confirmed,
            redaction_disabled: !confirmed,
            action: "black_box",
          }
        : region
    ),
    review_revision:
      Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
  };
}

export function mapForPdfModeSelection(redactionMap, mode) {
  if (!redactionMap) return redactionMap;
  const redactionMode = mode === "word_placeholder" ? "placeholder" : mode;
  const regions = Array.isArray(redactionMap.regions) ? redactionMap.regions : [];
  const nextRegions =
    redactionMode === "black_box"
      ? autoApplySealDetections(regions)
      : regions.map((region) => {
          if (region?.auto_confirmed_by_mode) {
            const copy = { ...region, confirmed: false };
            delete copy.auto_confirmed_by_mode;
            return copy;
          }
          return region;
        });
  return {
    ...redactionMap,
    regions: nextRegions,
    redaction_mode: redactionMode,
    review_revision: Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
  };
}

export function confirmAllPdfRegions(redactionMap) {
  if (!redactionMap || !(redactionMap.regions || []).length) {
    return redactionMap;
  }
  return {
    ...redactionMap,
    regions: redactionMap.regions.map((region) => ({
      ...region,
      confirmed: true,
      redaction_disabled: false,
      action: "black_box",
    })),
    review_revision:
      Math.max(0, Number(redactionMap.review_revision) || 0) + 1,
  };
}

export function isAutomaticSealRegion(region) {
  return (
    region?.entity_type === "SEAL"
    && String(region?.source || "").startsWith("seal-")
  );
}

export function isAutomaticSignatureRegion(region) {
  return (
    isAutomaticSealRegion(region)
    && (
      region?.source === "seal-signature-candidate"
      || region?.recognized_text === "手写签名"
    )
  );
}

export function isAutomaticQrcodeRegion(region) {
  return (
    isAutomaticSealRegion(region)
    && (
      region?.source === "seal-qrcode-candidate"
      || region?.recognized_text === "二维码"
    )
  );
}

export function isAutomaticLogoRegion(region) {
  return (
    isAutomaticSealRegion(region)
    && (
      region?.source === "seal-logo-candidate"
      || region?.recognized_text === "Logo/图形"
      || region?.recognized_text === "企业Logo"
    )
  );
}

export function isAutomaticStampRegion(region) {
  return (
    isAutomaticSealRegion(region)
    && !isAutomaticSignatureRegion(region)
    && !isAutomaticQrcodeRegion(region)
    && !isAutomaticLogoRegion(region)
  );
}

export function filterRegionsForResults(
  regions,
  {
    statusFilter = "all",
    typeFilter = "all",
    searchText = "",
  } = {}
) {
  const query = String(searchText || "").trim().toLowerCase();
  return dedupNestedStampRegions(regions || []).filter((region) => {
    if (statusFilter === "unconfirmed" && region.confirmed) return false;
    if (statusFilter === "confirmed" && !region.confirmed) return false;
    if (statusFilter === "hint") return false;
    const type = region.entity_type || "SEAL";
    if (typeFilter !== "all" && typeFilter !== type) return false;
    if (!query) return true;
    const sourceLabel =
      region.source === "manual-region"
        ? region.recognized_text === "不明文字"
          ? "不明文字"
          : "人工框选"
        : "自动识别";
    const categoryKeywords = isAutomaticSignatureRegion(region) || region.recognized_text === "手写签名"
      ? "手写签名 签字 页面区域"
      : isAutomaticQrcodeRegion(region) || region.recognized_text === "二维码" || region.recognized_text === "二维码/条码"
        ? "二维码 条码 页面区域"
        : isAutomaticLogoRegion(region) || region.source === "manual-region"
          ? "Logo 图形 商标 徽标 页面区域"
          : "印章 签章 公章 页面区域";
    return [
      categoryKeywords,
      `第 ${region.page || 1} 页`,
      sourceLabel,
      region.recognized_text,
    ]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(query));
  });
}
