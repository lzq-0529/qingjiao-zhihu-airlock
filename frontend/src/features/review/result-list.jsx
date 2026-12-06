import React from "react";
import { ArrowLeft, ArrowLeftRight, ArrowRight, Ban, ChevronDown, ChevronLeft, ChevronRight, CircleMinus, EyeOff, ListMinus, ListPlus, RotateCcw, ShieldAlert, ShieldCheck, ShieldOff, Trash2 } from "lucide-react";
import { cleanToken, entityLabel, regionTextLabel, roleLabel, sourceLabel } from "./item-groups";
import { isRestorableMode, maskSymbol } from "./redaction-mode";
import { SOURCE_KINDS, sourceKind } from "./source-kind";
import { REGION_TYPE_OPTIONS } from "./selection-toolbar";
import { TypeMenu } from "./type-menu";
import "./result-list.css";

// Results panel: one line per recognised value, grouped by type. Values take effect as soon
// as they are recognised; the list is for removing mistakes, not for confirming each one.

export const RESULT_VIEWS = [
  { id: "all", label: "已脱敏" },
  { id: "removed", label: "已取消" },
  { id: "blacklist", label: "黑名单" },
  { id: "whitelist", label: "白名单" },
];

export function ResultViews({ view, onView, counts }) {
  return (
    <div className="rr-views" role="tablist" aria-label="识别结果视图">
      {RESULT_VIEWS.map((tab) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          aria-selected={view === tab.id}
          className={`is-${tab.id}${view === tab.id ? " active" : ""}`}
          onClick={() => onView(tab.id)}
        >
          {tab.label}
          {tab.id !== "all" && counts[tab.id] ? <em>{counts[tab.id]}</em> : null}
        </button>
      ))}
    </div>
  );
}

export function ResultBuckets({
  buckets,
  collapsedTypes,
  onToggleType,
  selectedKey,
  selectedItemId,
  onSelect,
  onRemoveOne,
  onRemoveGroup,
  onRemoveBucket,
  onWhitelist,
  onBlacklist,
  onRemoveFromBlacklist,
  onRemoveFromWhitelist,
  isBlacklistedGroup,
  isWhitelistedGroup,
  onChangeType,
  onCreateCustomType,
  onRecommendTypes,
  typeOptions,
  redactionMode,
  readOnly = false,
}) {
  return buckets.map((bucket) => {
    const collapsed = collapsedTypes.has(bucket.type);
    const occurrences = bucket.groups.reduce((sum, group) => sum + group.count, 0);
    return (
      <section className="rr-bucket" key={bucket.type}>
        <div
          className={`rr-bucket-head${collapsed ? " collapsed" : ""}`}
          onClick={() => onToggleType(bucket.type)}
        >
          <span
            className={`rr-tag token-${bucket.type.toLowerCase()}`}
            role="button"
            tabIndex={0}
            aria-expanded={!collapsed}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onToggleType(bucket.type);
              }
            }}
          >
            {bucket.label}
          </span>
          {!readOnly && onRemoveBucket && (
            <button
              type="button"
              className="rr-bucket-action"
              onClick={(event) => {
                event.stopPropagation();
                onRemoveBucket(bucket);
              }}
              onKeyDown={(event) => event.stopPropagation()}
              title="取消该分类全部脱敏"
              aria-label="取消该分类全部脱敏"
            >
              <Ban size={16} aria-hidden="true" />
            </button>
          )}
          <BucketCount items={bucket.groups.length} occurrences={occurrences} />
          <ChevronDown size={14} className="rr-chevron" aria-hidden="true" />
        </div>
        {!collapsed && (
          <BucketBody
            bucket={bucket}
            selectedKey={selectedKey}
            selectedItemId={selectedItemId}
            onSelect={onSelect}
            onRemoveOne={onRemoveOne}
            onRemoveGroup={onRemoveGroup}
            onWhitelist={onWhitelist}
            onBlacklist={onBlacklist}
            onRemoveFromBlacklist={onRemoveFromBlacklist}
            onRemoveFromWhitelist={onRemoveFromWhitelist}
            isBlacklistedGroup={isBlacklistedGroup}
            isWhitelistedGroup={isWhitelistedGroup}
            onChangeType={onChangeType}
            onCreateCustomType={onCreateCustomType}
            onRecommendTypes={onRecommendTypes}
            typeOptions={typeOptions}
            redactionMode={redactionMode}
            readOnly={readOnly}
          />
        )}
      </section>
    );
  });
}

function BucketBody({
  bucket,
  selectedKey,
  selectedItemId,
  onSelect,
  onRemoveOne,
  onRemoveGroup,
  onWhitelist,
  onBlacklist,
  onRemoveFromBlacklist,
  onRemoveFromWhitelist,
  isBlacklistedGroup,
  isWhitelistedGroup,
  onChangeType,
  onCreateCustomType,
  onRecommendTypes,
  typeOptions,
  redactionMode,
  readOnly,
}) {
  const PAGE_SIZE = 120;
  const groups = bucket.groups || [];
  const [visibleLimit, setVisibleLimit] = React.useState(PAGE_SIZE);
  React.useEffect(() => {
    setVisibleLimit(PAGE_SIZE);
  }, [bucket.type, groups.length]);

  const activeIndex = selectedKey ? groups.findIndex((g) => g.key === selectedKey) : -1;
  const visibleGroups = React.useMemo(() => {
    if (groups.length <= visibleLimit) return groups;
    const head = groups.slice(0, visibleLimit);
    if (activeIndex >= visibleLimit && groups[activeIndex]) {
      return [...head, groups[activeIndex]];
    }
    return head;
  }, [groups, visibleLimit, activeIndex]);
  const remaining = Math.max(0, groups.length - visibleGroups.length);

  return (
    <div className="rr-bucket-body">
      {visibleGroups.map((group) => (
        <ResultRow
          key={group.key}
          group={group}
          active={group.key === selectedKey}
          selectedItemId={selectedItemId}
          onSelect={onSelect}
          onRemoveOne={onRemoveOne}
          onRemoveGroup={onRemoveGroup}
          onWhitelist={onWhitelist}
          onBlacklist={onBlacklist}
          onRemoveFromBlacklist={onRemoveFromBlacklist}
          onRemoveFromWhitelist={onRemoveFromWhitelist}
          isBlacklistedGroup={isBlacklistedGroup}
          isWhitelistedGroup={isWhitelistedGroup}
          onChangeType={onChangeType}
          onCreateCustomType={onCreateCustomType}
          onRecommendTypes={onRecommendTypes}
          typeOptions={typeOptions}
          redactionMode={redactionMode}
          readOnly={readOnly}
        />
      ))}
      {remaining > 0 && (
        <button
          type="button"
          className="rr-show-more"
          onClick={() => setVisibleLimit((n) => n + PAGE_SIZE)}
        >
          {`展开更多（还有 ${remaining} 项）`}
        </button>
      )}
    </div>
  );
}

function BucketCount({ items, occurrences }) {
  return (
    <small className="rr-bucket-count">
      {`${items} 项`}{occurrences > items && <span>{` · ${occurrences} 处`}</span>}
    </small>
  );
}

function ResultRow({
  group,
  active,
  selectedItemId,
  onSelect,
  onRemoveOne,
  onRemoveGroup,
  onWhitelist,
  onBlacklist,
  onRemoveFromBlacklist,
  onRemoveFromWhitelist,
  isBlacklistedGroup,
  isWhitelistedGroup,
  onChangeType,
  onCreateCustomType,
  onRecommendTypes,
  typeOptions,
  redactionMode,
  readOnly = false,
}) {
  const [open, setOpen] = React.useState(true);
  React.useEffect(() => {
    if (active) setOpen(true);
  }, [active]);
  const index = Math.max(0, group.items.findIndex((item) => item.id === selectedItemId));
  const current = group.items[index] || group.item;
  const step = (delta) => {
    const next = group.items[(index + delta + group.items.length) % group.items.length];
    if (next) onSelect(next.id);
  };
  const toggle = () => {
    if (!open) onSelect(current.id);
    setOpen(!open);
  };
  const label = group.originalTexts[0] || group.item.original_text;
  const effectiveShownToken =
    typeof current?.rendered_text === "string"
      ? (current.rendered_text === "" ? "（置空）" : current.rendered_text)
      : isRestorableMode(redactionMode)
        ? cleanToken(group.item.redacted_text)
        : maskSymbol(redactionMode);
  const token = effectiveShownToken;
  const kind = sourceKind(group.sources);
  const inBlacklist = isBlacklistedGroup ? Boolean(isBlacklistedGroup(group)) : kind === "blacklist";
  const inWhitelist = !inBlacklist && Boolean(isWhitelistedGroup?.(group));
  const effectiveKind = inBlacklist ? "blacklist" : kind === "blacklist" ? "manual" : kind;
  const expanded = !readOnly && active && open;
  if (readOnly) {
    return (
      <article
        className={`rr-row readonly token-${group.item.entity_type.toLowerCase()}${active ? " active" : ""}`}
        data-result-group-key={group.key}
      >
        <div className="rr-line">
          <button
            type="button"
            className="rr-main"
            onClick={() => onSelect(current.id)}
            title="定位到还原位置"
          >
            <span className="rr-text">{label}</span>
            <span className="rr-tail">
              {token && (
                <span className="rr-token rr-restore-token" title={`由占位符 ${group.item.redacted_text || token} 还原`}>
                  <ArrowLeft size={11} aria-hidden="true" />
                  {token}
                </span>
              )}
            </span>
            {group.originalTexts.length > 1 && <span className="rr-more">{`等 ${group.originalTexts.length} 种写法`}</span>}
            {group.count > 1 && !active && <span className="rr-count">×{group.count}</span>}
          </button>
          {group.count > 1 && active && (
            <span className="rr-occ">
              <button type="button" onClick={() => step(-1)} aria-label="上一处"><ChevronLeft size={13} /></button>
              <span>{index + 1}/{group.count}</span>
              <button type="button" onClick={() => step(1)} aria-label="下一处"><ChevronRight size={13} /></button>
            </span>
          )}
        </div>
      </article>
    );
  }
  return (
    <article
      className={`rr-row token-${group.item.entity_type.toLowerCase()}${active ? " active" : ""}${expanded ? " expanded" : ""}`}
      data-result-group-key={group.key}
    >
      <div className="rr-line">
        <button
          type="button"
          className="rr-main"
          onClick={active ? toggle : () => onSelect(group.item.id)}
          title={active ? (open ? "收起" : "展开") : "定位到原文"}
          aria-expanded={active ? open : undefined}
        >
          <span className="rr-text">{label}</span>
          <span className="rr-tail">
            {expanded && token && (
              <span className="rr-token" title="导出时替换成的文字">
                <ArrowRight size={12} aria-hidden="true" />
                {token}
              </span>
            )}
            <span className={`rr-src ${effectiveKind}`} title={[...new Set(group.sources.map(sourceLabel))].join(" / ")}>
              {SOURCE_KINDS[effectiveKind]}
            </span>
            {inBlacklist && (
              <span className="rr-src status-normal" title="黑名单命中项，当前文件已正常强制脱敏">
                已脱敏
              </span>
            )}
            {inWhitelist && (
              <>
                <span className="rr-src whitelist-override" title="该词在全局白名单中">
                  白名单
                </span>
                <span className="rr-src status-override" title="白名单默认不脱敏，当前文件已临时设为脱敏">
                  已脱敏
                </span>
              </>
            )}
          </span>
          {group.originalTexts.length > 1 && <span className="rr-more">{`等 ${group.originalTexts.length} 种写法`}</span>}
          {group.count > 1 && !expanded && <span className="rr-count">×{group.count}</span>}
        </button>
        {group.count > 1 && expanded && (
          <span className="rr-occ">
            <button type="button" onClick={() => step(-1)} aria-label="上一处"><ChevronLeft size={13} /></button>
            <span>{index + 1}/{group.count}</span>
            <button type="button" onClick={() => step(1)} aria-label="下一处"><ChevronRight size={13} /></button>
          </span>
        )}
        <button
          type="button"
          className="rr-icon rr-fold"
          onClick={active ? toggle : () => onSelect(group.item.id)}
          aria-label={expanded ? "收起" : "展开"}
          aria-expanded={expanded}
        >
          <ChevronDown size={14} />
        </button>
      </div>
      {expanded && (
        <div className="rr-detail">
          {group.item.role && <div className="rr-meta">主体：{roleLabel(group.item.role)}</div>}
          <div className="rr-actions">
            <TypeMenu
              value={group.item.entity_type}
              options={typeOptions}
              recommendedTypes={onRecommendTypes ? onRecommendTypes(group, current) : undefined}
              onCreateCustomType={
                onCreateCustomType
                  ? (name) => onCreateCustomType(name, current?.original_text || group.item.original_text)
                  : null
              }
              onChange={(type) => onChangeType(group, type)}
              label="修改类型"
              compact
              className={`rr-type token-${group.item.entity_type.toLowerCase()}`}
            />
            <div className="rr-act-group">
            {inBlacklist ? (
              <>
                {group.count > 1 ? (
                  <>
                    <button
                      type="button"
                      className="rr-act rr-act-icon rr-act-danger-soft"
                      onClick={() => onRemoveOne?.(current, group)}
                      title="仅取消当前这 1 处（Shift + X）"
                      aria-label="仅取消此处"
                    >
                      <CircleMinus size={16} aria-hidden="true" />
                      <span className="rr-act-badge">1</span>
                    </button>
                    <button
                      type="button"
                      className="rr-act rr-act-icon rr-act-danger"
                      onClick={() => onRemoveGroup(group)}
                      title={`仅在本文件内取消全部 ${group.count} 处，全局黑名单对其他文件仍生效（X）`}
                      aria-label={`仅本文件取消 ${group.count} 处`}
                    >
                      <Ban size={16} aria-hidden="true" />
                      <span className="rr-act-badge">{group.count}</span>
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="rr-act rr-act-icon rr-act-danger"
                    onClick={() => onRemoveGroup(group)}
                    title="仅在本文件内取消脱敏此项，全局黑名单对其他文件仍生效（X）"
                    aria-label="仅本文件取消"
                  >
                    <Ban size={16} aria-hidden="true" />
                  </button>
                )}
                {onRemoveFromBlacklist && (
                  <button
                    type="button"
                    className="rr-act rr-act-icon rr-act-blacklist"
                    onClick={() => onRemoveFromBlacklist(group)}
                    title="移出全局黑名单，并取消本文件脱敏"
                    aria-label="移出黑名单"
                  >
                    <ShieldOff size={16} aria-hidden="true" />
                  </button>
                )}
              </>
            ) : inWhitelist ? (
              <>
                {group.count > 1 ? (
                  <>
                    <button
                      type="button"
                      className="rr-act rr-act-icon rr-act-danger-soft"
                      onClick={() => onRemoveOne?.(current, group)}
                      title="仅取消当前这 1 处（Shift + X）"
                      aria-label="仅取消此处"
                    >
                      <CircleMinus size={16} aria-hidden="true" />
                      <span className="rr-act-badge">1</span>
                    </button>
                    <button
                      type="button"
                      className="rr-act rr-act-icon rr-act-enable"
                      onClick={() => onRemoveGroup(group)}
                      title={`取消本文件全部 ${group.count} 处临时脱敏，恢复白名单默认不脱敏（X）`}
                      aria-label={`恢复不脱敏 ${group.count} 处`}
                    >
                      <RotateCcw size={16} aria-hidden="true" />
                      <span className="rr-act-badge">{group.count}</span>
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="rr-act rr-act-icon rr-act-enable"
                    onClick={() => onRemoveGroup(group)}
                    title="取消本文件内的临时脱敏，恢复白名单默认不脱敏（X）"
                    aria-label="恢复不脱敏"
                  >
                    <RotateCcw size={16} aria-hidden="true" />
                  </button>
                )}
                {onRemoveFromWhitelist && (
                  <button
                    type="button"
                    className="rr-act rr-act-icon rr-act-whitelist"
                    onClick={() => onRemoveFromWhitelist(group)}
                    title="移出全局白名单，保持本文件及后续文件脱敏"
                    aria-label="移出白名单"
                  >
                    <ShieldOff size={16} aria-hidden="true" />
                  </button>
                )}
              </>
            ) : (
              <>
                {group.count > 1 ? (
                  <>
                    <button
                      type="button"
                      className="rr-act rr-act-icon rr-act-danger-soft"
                      onClick={() => onRemoveOne?.(current, group)}
                      title="仅取消当前这 1 处（Shift + X）"
                      aria-label="仅取消此处"
                    >
                      <CircleMinus size={16} aria-hidden="true" />
                      <span className="rr-act-badge">1</span>
                    </button>
                    <button
                      type="button"
                      className="rr-act rr-act-icon rr-act-danger"
                      onClick={() => onRemoveGroup(group)}
                      title={`取消本文件全部 ${group.count} 处（X）`}
                      aria-label={`取消全部 ${group.count} 处`}
                    >
                      <Ban size={16} aria-hidden="true" />
                      <span className="rr-act-badge">{group.count}</span>
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="rr-act rr-act-icon rr-act-danger"
                    onClick={() => onRemoveGroup(group)}
                    title="本文件不再脱敏此项（X）"
                    aria-label="取消脱敏"
                  >
                    <Ban size={16} aria-hidden="true" />
                  </button>
                )}
                <button
                  type="button"
                  className="rr-act rr-act-icon rr-act-whitelist"
                  onClick={() => onWhitelist(group)}
                  title="加入白名单，后续文件自动跳过"
                  aria-label="加入白名单"
                >
                  <ShieldCheck size={16} aria-hidden="true" />
                </button>
                {onBlacklist && (
                  <button
                    type="button"
                    className="rr-act rr-act-icon rr-act-blacklist"
                    onClick={() => onBlacklist(group)}
                    title="加入黑名单，后续所有文件遇到该词均全局强制脱敏"
                    aria-label="加入黑名单"
                  >
                    <ShieldAlert size={16} aria-hidden="true" />
                  </button>
                )}
              </>
            )}
            </div>
          </div>
        </div>
      )}
    </article>
  );
}

export function RemovedList({
  buckets = [],
  groups = [],
  regions = [],
  selectedItemId = "",
  selectedRegionId = "",
  onSelectItem,
  onSelectRegion,
  isBlacklistedGroup,
  onRestore,
  onRestoreBucket,
  onRestoreRegion,
  onRestoreAllRegions,
}) {
  const [collapsedTypes, setCollapsedTypes] = React.useState(() => new Set());
  const toggleType = (type) => {
    setCollapsedTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  };
  const resolvedBuckets = buckets.length
    ? buckets
    : (() => {
        const byType = new Map();
        groups.forEach((group) => {
          const type = group?.item?.entity_type || "OTHER";
          if (!byType.has(type)) byType.set(type, { type, label: type, groups: [] });
          byType.get(type).groups.push(group);
        });
        return [...byType.values()];
      })();

  const regionsCollapsed = collapsedTypes.has("__regions");
  const removedRegionBuckets = React.useMemo(() => {
    return REGION_BUCKETS.map((bucket) => {
      const bucketRegions = regions.filter((region) => regionBucketId(region) === bucket.id);
      const map = new Map();
      bucketRegions.forEach((region) => {
        const key = regionItemGroupKey(region);
        if (!map.has(key)) map.set(key, []);
        map.get(key).push(region);
      });
      return {
        ...bucket,
        regions: bucketRegions,
        groups: [...map.entries()].map(([key, items]) => ({ key, items })),
      };
    }).filter((bucket) => bucket.regions.length > 0);
  }, [regions]);

  if (!resolvedBuckets.length && !regions.length) {
    return <div className="empty-results">没有取消脱敏的内容</div>;
  }

  return (
    <>
      {removedRegionBuckets.map((bucket) => {
        const bucketCollapsed = collapsedTypes.has(bucket.id);
        return (
          <section className="rr-bucket rr-bucket-regions" key={bucket.id}>
            <div
              className={`rr-bucket-head${bucketCollapsed ? " collapsed" : ""}`}
              onClick={() => toggleType(bucket.id)}
            >
              <span
                className={`rr-tag ${bucket.tokenClass}`}
                role="button"
                tabIndex={0}
                aria-expanded={!bucketCollapsed}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    toggleType(bucket.id);
                  }
                }}
              >
                {bucket.label}
              </span>
              {onRestoreAllRegions && (
                <button
                  type="button"
                  className="rr-bucket-action is-restore"
                  onClick={(event) => {
                    event.stopPropagation();
                    onRestoreAllRegions(bucket.regions);
                  }}
                  onKeyDown={(event) => event.stopPropagation()}
                  title="恢复该分类全部脱敏"
                  aria-label="恢复该分类全部脱敏"
                >
                  <RotateCcw size={15} aria-hidden="true" />
                </button>
              )}
              <BucketCount items={bucket.groups.length} occurrences={bucket.regions.length} />
              <ChevronDown size={14} className="rr-chevron" aria-hidden="true" />
            </div>
            {!bucketCollapsed && (
              <div className="rr-bucket-body">
                {bucket.groups.map(({ items }) => {
                  const active = items.some((item) => item.id === selectedRegionId);
                  const idx = Math.max(0, items.findIndex((item) => item.id === selectedRegionId));
                  const region = items[idx] || items[0];
                  const step = (delta) => {
                    const next = items[(idx + delta + items.length) % items.length];
                    if (next) onSelectRegion?.(next);
                  };
                  const labelText =
                    regionTextLabel(region.recognized_text)
                    || (region.source === "manual-region" ? "人工框选" : "自动识别");
                  const displayText =
                    items.length > 1 && !active
                      ? labelText
                      : `第 ${region.page} 页 · ${labelText}`;
                  return (
                    <article
                      key={region.id}
                      className={`rr-row removed region-result-row ${bucket.tokenClass}${active ? " active" : ""}`}
                    >
                      <div className="rr-line">
                        <button
                          type="button"
                          className="rr-main region-result-main"
                          title={`定位到第 ${region.page} 页`}
                          onClick={() => onSelectRegion?.(region)}
                        >
                          <span className={`rr-swatch ${bucket.tokenClass}`} aria-hidden="true" />
                          <span className="rr-text">{displayText}</span>
                          {items.length > 1 && !active && <span className="rr-count">×{items.length}</span>}
                        </button>
                        {items.length > 1 && active && (
                          <span className="rr-occ">
                            <button type="button" onClick={() => step(-1)} aria-label="上一处"><ChevronLeft size={13} /></button>
                            <span>{idx + 1}/{items.length}</span>
                            <button type="button" onClick={() => step(1)} aria-label="下一处"><ChevronRight size={13} /></button>
                          </span>
                        )}
                        <button
                          type="button"
                          className="rr-icon text"
                          onClick={() =>
                            items.length > 1 && onRestoreAllRegions
                              ? onRestoreAllRegions(items)
                              : onRestoreRegion?.(region)
                          }
                          title="恢复脱敏"
                        >
                          <RotateCcw size={13} />
                          恢复
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        );
      })}
      {resolvedBuckets.map((bucket) => {
        const collapsed = collapsedTypes.has(bucket.type);
        const occurrences = bucket.groups.reduce((sum, group) => sum + group.count, 0);
        return (
          <section className="rr-bucket" key={bucket.type}>
            <div
              className={`rr-bucket-head${collapsed ? " collapsed" : ""}`}
              onClick={() => toggleType(bucket.type)}
            >
              <span
                className={`rr-tag token-${bucket.type.toLowerCase()}`}
                role="button"
                tabIndex={0}
                aria-expanded={!collapsed}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    toggleType(bucket.type);
                  }
                }}
              >
                {bucket.label}
              </span>
              {onRestoreBucket && (
                <button
                  type="button"
                  className="rr-bucket-action is-restore"
                  onClick={(event) => {
                    event.stopPropagation();
                    onRestoreBucket(bucket);
                  }}
                  onKeyDown={(event) => event.stopPropagation()}
                  title="恢复该分类全部脱敏"
                  aria-label="恢复该分类全部脱敏"
                >
                  <RotateCcw size={15} aria-hidden="true" />
                </button>
              )}
              <BucketCount items={bucket.groups.length} occurrences={occurrences} />
              <ChevronDown size={14} className="rr-chevron" aria-hidden="true" />
            </div>
            {!collapsed && (
              <div className="rr-bucket-body">
                {bucket.groups.map((group) => {
                  const inBlacklist = isBlacklistedGroup
                    ? Boolean(isBlacklistedGroup(group))
                    : (group.sources || []).includes("blacklist");
                  const active = group.items.some((item) => item.id === selectedItemId);
                  const idx = Math.max(0, group.items.findIndex((item) => item.id === selectedItemId));
                  const current = group.items[idx] || group.item;
                  const step = (delta) => {
                    const next = group.items[(idx + delta + group.items.length) % group.items.length];
                    if (next) onSelectItem?.(next);
                  };
                  return (
                    <article
                      key={group.key}
                      className={`rr-row removed token-${group.item.entity_type.toLowerCase()}${active ? " active" : ""}`}
                    >
                      <div className="rr-line">
                        <button
                          type="button"
                          className="rr-main"
                          title="定位到原文"
                          onClick={() => onSelectItem?.(current)}
                        >
                          <span className={`rr-swatch token-${group.item.entity_type.toLowerCase()}`} aria-hidden="true" />
                          <span className="rr-text">{group.originalTexts[0] || group.item.original_text}</span>
                          {inBlacklist && (
                            <span className="rr-tail">
                              <span className="rr-src blacklist">黑名单</span>
                              <span className="rr-src status-override" title="黑名单默认强制脱敏，当前文件已取消脱敏">
                                未脱敏
                              </span>
                            </span>
                          )}
                          {group.count > 1 && !active && <span className="rr-count">×{group.count}</span>}
                        </button>
                        {group.count > 1 && active && (
                          <span className="rr-occ">
                            <button type="button" onClick={() => step(-1)} aria-label="上一处"><ChevronLeft size={13} /></button>
                            <span>{idx + 1}/{group.count}</span>
                            <button type="button" onClick={() => step(1)} aria-label="下一处"><ChevronRight size={13} /></button>
                          </span>
                        )}
                        <button type="button" className="rr-icon text" onClick={() => onRestore(group)} title="恢复脱敏">
                          <RotateCcw size={13} />
                          恢复
                        </button>
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        );
      })}
    </>
  );
}

function groupDictionaryHitsByType(hits, defaultType) {
  const byType = new Map();
  for (const hit of hits || []) {
    const type = String(hit?.entry?.entity_type || defaultType || "ORGANIZATION");
    const label = hit?.entry?.field_name || entityLabel(type);
    if (!byType.has(type)) {
      byType.set(type, { type, label, hits: [] });
    }
    byType.get(type).hits.push(hit);
  }
  return [...byType.values()];
}

// Whitelist entries found in this document: normal state is unredacted (green); overridden state is redacted (orange).
export function WhitelistList({
  hits,
  otherCount,
  loading,
  busyId,
  selectedItemId = "",
  onSelect,
  onToggleFileRedaction,
  onRemove,
  onConvertToBlacklist,
  onManage,
}) {
  const [collapsedTypes, setCollapsedTypes] = React.useState(() => new Set());
  const toggleType = (type) => {
    setCollapsedTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  };
  const buckets = React.useMemo(() => groupDictionaryHitsByType(hits, "ORGANIZATION"), [hits]);

  return (
    <>
      {loading && !hits.length ? (
        <div className="empty-results">正在读取白名单…</div>
      ) : !hits.length ? (
        <div className="empty-results">这份文件里没有白名单内容</div>
      ) : (
        buckets.map((bucket) => {
          const collapsed = collapsedTypes.has(bucket.type);
          const occurrences = bucket.hits.reduce((sum, hit) => sum + (hit.count || 0), 0);
          return (
            <section className="rr-bucket" key={bucket.type}>
              <div
                className={`rr-bucket-head${collapsed ? " collapsed" : ""}`}
                onClick={() => toggleType(bucket.type)}
              >
                <span
                  className={`rr-tag token-${bucket.type.toLowerCase()}`}
                  role="button"
                  tabIndex={0}
                  aria-expanded={!collapsed}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      toggleType(bucket.type);
                    }
                  }}
                >
                  {bucket.label}
                </span>
                <BucketCount items={bucket.hits.length} occurrences={occurrences} />
                <ChevronDown size={14} className="rr-chevron" aria-hidden="true" />
              </div>
              {!collapsed && (
                <div className="rr-bucket-body rr-whitelist">
                  {bucket.hits.map(({ entry, count, isRedacted = false, partiallyRedacted = false, matchedItems = [], navItems = [] }) => {
                    const targets = navItems.length ? navItems : matchedItems;
                    const active = targets.some((item) => item.id === selectedItemId);
                    const idx = Math.max(0, targets.findIndex((item) => item.id === selectedItemId));
                    const currentTarget = targets[idx] || targets[0];
                    const step = (delta) => {
                      const next = targets[(idx + delta + targets.length) % targets.length];
                      if (next && onSelect) onSelect(next);
                    };
                    return (
                      <article
                        key={entry.id}
                        className={`rr-row rr-dict-hit-row token-${bucket.type.toLowerCase()}${active ? " active" : ""}`}
                      >
                        <div className="rr-line">
                          <button
                            type="button"
                            className={`rr-main${currentTarget && onSelect ? "" : " static"}`}
                            title={entry.note || (currentTarget ? "定位到原文" : undefined)}
                            onClick={() => {
                              if (currentTarget && onSelect) onSelect(currentTarget);
                            }}
                          >
                            <span className="rr-text">{entry.value}</span>
                            {count > 1 && !active && <span className="rr-count">×{count}</span>}
                          </button>
                          {targets.length > 1 && active && (
                            <span className="rr-occ">
                              <button type="button" onClick={() => step(-1)} aria-label="上一处"><ChevronLeft size={13} /></button>
                              <span>{idx + 1}/{targets.length}</span>
                              <button type="button" onClick={() => step(1)} aria-label="下一处"><ChevronRight size={13} /></button>
                            </span>
                          )}
                          <button
                            type="button"
                            className={`rr-toggle ${!isRedacted ? "on" : "pending"}`}
                            disabled={busyId === entry.id}
                            onClick={() => onToggleFileRedaction?.(entry, !isRedacted)}
                            title={
                              !isRedacted
                                ? "白名单默认不脱敏（正常）；点击改为仅在本文件脱敏"
                                : "当前文件已临时脱敏（与白名单相反）；点击恢复不脱敏"
                            }
                          >
                            {partiallyRedacted ? "部分脱敏" : !isRedacted ? "未脱敏" : "已脱敏"}
                          </button>
                        </div>
                        <div className="rr-detail rr-dict-detail">
                          <div className="rr-actions rr-dict-actions">
                            {onToggleFileRedaction && (
                              <>
                                {(!isRedacted || partiallyRedacted) && (
                                  <button
                                    type="button"
                                    className="rr-act rr-act-icon rr-act-danger-soft"
                                    disabled={busyId === entry.id}
                                    onClick={() => onToggleFileRedaction(entry, true)}
                                    title="本文件脱敏：保留全局白名单不变，仅在当前文件内脱敏该词"
                                    aria-label="本文件脱敏"
                                  >
                                    <EyeOff size={16} aria-hidden="true" />
                                  </button>
                                )}
                                {isRedacted && (
                                  <button
                                    type="button"
                                    className="rr-act rr-act-icon rr-act-enable"
                                    disabled={busyId === entry.id}
                                    onClick={() => onToggleFileRedaction(entry, false)}
                                    title="恢复不脱敏：取消当前文件内的临时脱敏，恢复白名单默认不脱敏"
                                    aria-label="恢复不脱敏"
                                  >
                                    <RotateCcw size={16} aria-hidden="true" />
                                  </button>
                                )}
                              </>
                            )}
                            {onConvertToBlacklist && (
                              <button
                                type="button"
                                className="rr-act rr-act-icon rr-act-blacklist"
                                disabled={busyId === entry.id}
                                onClick={() => onConvertToBlacklist(entry)}
                                title="转黑名单：从白名单转为全局黑名单，并立即脱敏本文件"
                                aria-label="转黑名单"
                              >
                                <ArrowLeftRight size={16} aria-hidden="true" />
                              </button>
                            )}
                            <button
                              type="button"
                              className="rr-act rr-act-icon rr-act-whitelist"
                              disabled={busyId === entry.id}
                              onClick={() => onRemove(entry)}
                              title="移出全局白名单并恢复本文件脱敏"
                              aria-label="移出白名单"
                            >
                              <ShieldOff size={16} aria-hidden="true" />
                            </button>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          );
        })
      )}
      <p className="rr-whitelist-foot">
        {otherCount > 0 ? `另有 ${otherCount} 条不在这份文件里 · ` : "白名单对所有文件生效 · "}
        <button type="button" className="link" onClick={onManage}>
          在设置里管理
        </button>
      </p>
    </>
  );
}

// Blacklist entries found in this document: normal state is redacted (green); overridden state is unredacted (orange).
export function BlacklistList({
  hits,
  otherCount,
  loading,
  busyId,
  selectedItemId = "",
  onSelect,
  onToggleFileRedaction,
  onRemove,
  onConvertToWhitelist,
  onManage,
}) {
  const [collapsedTypes, setCollapsedTypes] = React.useState(() => new Set());
  const toggleType = (type) => {
    setCollapsedTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  };
  const buckets = React.useMemo(() => groupDictionaryHitsByType(hits, "PERSON"), [hits]);

  return (
    <>
      {loading && !hits.length ? (
        <div className="empty-results">正在读取黑名单…</div>
      ) : !hits.length ? (
        <div className="empty-results">这份文件里没有黑名单内容</div>
      ) : (
        buckets.map((bucket) => {
          const collapsed = collapsedTypes.has(bucket.type);
          const occurrences = bucket.hits.reduce((sum, hit) => sum + (hit.count || 0), 0);
          return (
            <section className="rr-bucket" key={bucket.type}>
              <div
                className={`rr-bucket-head${collapsed ? " collapsed" : ""}`}
                onClick={() => toggleType(bucket.type)}
              >
                <span
                  className={`rr-tag token-${bucket.type.toLowerCase()}`}
                  role="button"
                  tabIndex={0}
                  aria-expanded={!collapsed}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      toggleType(bucket.type);
                    }
                  }}
                >
                  {bucket.label}
                </span>
                <BucketCount items={bucket.hits.length} occurrences={occurrences} />
                <ChevronDown size={14} className="rr-chevron" aria-hidden="true" />
              </div>
              {!collapsed && (
                <div className="rr-bucket-body rr-whitelist">
                  {bucket.hits.map(({ entry, count, isRedacted = true, partiallyRedacted = false, matchedItems = [], navItems = [] }) => {
                    const targets = navItems.length ? navItems : matchedItems;
                    const active = targets.some((item) => item.id === selectedItemId);
                    const idx = Math.max(0, targets.findIndex((item) => item.id === selectedItemId));
                    const currentTarget = targets[idx] || targets[0];
                    const step = (delta) => {
                      const next = targets[(idx + delta + targets.length) % targets.length];
                      if (next && onSelect) onSelect(next);
                    };
                    const fullyRedacted = isRedacted && !partiallyRedacted;
                    return (
                      <article
                        key={entry.id}
                        className={`rr-row rr-dict-hit-row token-${bucket.type.toLowerCase()}${active ? " active" : ""}`}
                      >
                        <div className="rr-line">
                          <button
                            type="button"
                            className={`rr-main${currentTarget && onSelect ? "" : " static"}`}
                            title={entry.note || (currentTarget ? "定位到原文" : undefined)}
                            onClick={() => {
                              if (currentTarget && onSelect) onSelect(currentTarget);
                            }}
                          >
                            <span className="rr-text">{entry.value}</span>
                            {count > 1 && !active && <span className="rr-count">×{count}</span>}
                          </button>
                          {targets.length > 1 && active && (
                            <span className="rr-occ">
                              <button type="button" onClick={() => step(-1)} aria-label="上一处"><ChevronLeft size={13} /></button>
                              <span>{idx + 1}/{targets.length}</span>
                              <button type="button" onClick={() => step(1)} aria-label="下一处"><ChevronRight size={13} /></button>
                            </span>
                          )}
                          <button
                            type="button"
                            className={`rr-toggle ${fullyRedacted ? "on" : "pending"}`}
                            disabled={busyId === entry.id}
                            onClick={() => onToggleFileRedaction?.(entry, !fullyRedacted)}
                            title={
                              fullyRedacted
                                ? "黑名单默认强制脱敏（正常）；点击改为仅在本文件不脱敏"
                                : "当前文件已取消或部分取消脱敏（与黑名单相反）；点击恢复脱敏"
                            }
                          >
                            {partiallyRedacted ? "部分脱敏" : isRedacted ? "已脱敏" : "未脱敏"}
                          </button>
                        </div>
                        <div className="rr-detail rr-dict-detail">
                          <div className="rr-actions rr-dict-actions">
                            {onToggleFileRedaction && (
                              <>
                                {isRedacted && (
                                  <button
                                    type="button"
                                    className="rr-act rr-act-icon rr-act-danger-soft"
                                    disabled={busyId === entry.id}
                                    onClick={() => onToggleFileRedaction(entry, false)}
                                    title="本文件不脱敏：保留全局黑名单不变，仅在当前文件内取消该词脱敏"
                                    aria-label="本文件不脱敏"
                                  >
                                    <Ban size={16} aria-hidden="true" />
                                  </button>
                                )}
                                {!fullyRedacted && (
                                  <button
                                    type="button"
                                    className="rr-act rr-act-icon rr-act-enable"
                                    disabled={busyId === entry.id}
                                    onClick={() => onToggleFileRedaction(entry, true)}
                                    title="恢复脱敏：恢复当前文件内对该黑名单词的强制脱敏"
                                    aria-label="恢复脱敏"
                                  >
                                    <RotateCcw size={16} aria-hidden="true" />
                                  </button>
                                )}
                              </>
                            )}
                            {onConvertToWhitelist && (
                              <button
                                type="button"
                                className="rr-act rr-act-icon rr-act-whitelist"
                                disabled={busyId === entry.id}
                                onClick={() => onConvertToWhitelist(entry)}
                                title="转白名单：从黑名单转为全局白名单，并取消本文件脱敏"
                                aria-label="转白名单"
                              >
                                <ArrowLeftRight size={16} aria-hidden="true" />
                              </button>
                            )}
                            <button
                              type="button"
                              className="rr-act rr-act-icon rr-act-blacklist"
                              disabled={busyId === entry.id}
                              onClick={() => onRemove(entry)}
                              title="移出全局黑名单"
                              aria-label="移出黑名单"
                            >
                              <ShieldOff size={16} aria-hidden="true" />
                            </button>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          );
        })
      )}
      <p className="rr-whitelist-foot">
        {otherCount > 0 ? `另有 ${otherCount} 条不在这份文件里 · ` : "黑名单对所有文件强制脱敏 · "}
        <button type="button" className="link" onClick={onManage}>
          在设置里管理
        </button>
      </p>
    </>
  );
}

export const REGION_BUCKETS = [
  { id: "__regions_seal", label: "印章/签章", tokenClass: "token-seal" },
  { id: "__regions_signature", label: "手写签名", tokenClass: "token-seal" },
  { id: "__regions_qrcode", label: "二维码/条码", tokenClass: "token-seal" },
  { id: "__regions_logo", label: "Logo/图形", tokenClass: "token-seal" },
];

function regionItemGroupKey(region) {
  if (!region) return "Logo/图形";
  const text = regionTextLabel(region.recognized_text) || String(region.recognized_text || "").trim();
  if (text) return text;
  return region.source === "manual-region" ? "人工框选" : "印章/签章";
}

export function regionBucketId(region) {
  const key = regionItemGroupKey(region);
  const src = String(region?.source || "");
  if (key === "手写签名") {
    return "__regions_signature";
  }
  if (key === "二维码" || key === "二维码/条码" || key === "二维码 / 条码") {
    return "__regions_qrcode";
  }
  if (
    key === "Logo/图形"
    || key === "Logo / 图形"
    || key === "企业Logo"
    || key === "人工框选"
    || key === "不明文字"
  ) {
    return "__regions_logo";
  }
  if (
    key === "印章/签章"
    || key === "印章 / 签章"
    || key === "圆形公章"
    || key === "椭圆印章"
    || key === "椭圆章"
    || key === "方形印章"
    || key === "骑缝章"
    || key === "印章"
  ) {
    return "__regions_seal";
  }
  if (src === "seal-signature-candidate") return "__regions_signature";
  if (src === "seal-qrcode-candidate") return "__regions_qrcode";
  if (src === "seal-logo-candidate" || src === "manual-region") return "__regions_logo";
  return "__regions_seal";
}

function RegionRow({
  region,
  sameGroup,
  active,
  onSelect,
  onApply,
  onRemove,
  onRemoveAll,
  onChangeLabel,
}) {
  const [open, setOpen] = React.useState(true);
  React.useEffect(() => {
    if (active) setOpen(true);
  }, [active]);
  const index = Math.max(0, sameGroup.findIndex((item) => item.id === region.id));
  const current = sameGroup[index] || region;
  const step = (delta) => {
    const next = sameGroup[(index + delta + sameGroup.length) % sameGroup.length];
    if (next) onSelect(next.id);
  };
  const toggle = () => {
    if (!open) onSelect(current.id);
    setOpen(!open);
  };
  const expanded = active && open;
  const allConfirmed = sameGroup.every((item) => item.confirmed);
  const isManual = sameGroup.every((item) => item.source === "manual-region");
  const labelText =
    regionTextLabel(current.recognized_text)
    || (current.source === "manual-region" ? "人工框选" : "自动识别");
  const displayText =
    sameGroup.length > 1 && !expanded
      ? labelText
      : `第 ${current.page} 页 · ${labelText}`;
  return (
    <article
      className={`rr-row token-seal region-result-row${active ? " active" : ""}${expanded ? " expanded" : ""}${allConfirmed ? "" : " suggested"}`}
      data-result-region-id={current.id}
      data-result-region-ids={sameGroup.map((item) => item.id).join(" ")}
      aria-current={active ? "true" : undefined}
    >
      <div className="rr-line">
        <button
          type="button"
          className="rr-main region-result-main"
          onClick={active ? toggle : () => onSelect(current.id)}
          title={active ? (open ? "收起" : "展开") : `定位到第 ${current.page} 页`}
          aria-expanded={active ? open : undefined}
        >
          <span className="rr-text">{displayText}</span>
          <span className="rr-tail">
            <span className={`rr-src ${isManual ? "manual" : "model"}`}>
              {isManual ? "手动" : "自动识别"}
            </span>
          </span>
          {sameGroup.length > 1 && !expanded && <span className="rr-count">×{sameGroup.length}</span>}
        </button>
        {sameGroup.length > 1 && expanded && (
          <span className="rr-occ">
            <button type="button" onClick={() => step(-1)} aria-label="上一处"><ChevronLeft size={13} /></button>
            <span>{index + 1}/{sameGroup.length}</span>
            <button type="button" onClick={() => step(1)} aria-label="下一处"><ChevronRight size={13} /></button>
          </span>
        )}
        <button
          type="button"
          className="rr-icon rr-fold"
          onClick={active ? toggle : () => onSelect(current.id)}
          aria-label={expanded ? "收起" : "展开"}
          aria-expanded={expanded}
        >
          <ChevronDown size={14} />
        </button>
      </div>
      {expanded && (
        <div className="rr-detail">
          <div className="rr-actions">
            <TypeMenu
              value={regionItemGroupKey(current)}
              options={REGION_TYPE_OPTIONS}
              recommendedTypes={[regionItemGroupKey(current)]}
              onChange={(val) => onChangeLabel?.(current, val)}
              label="修改类型"
              compact
              className="rr-type token-seal"
            />
            <div className="rr-act-group">
            {sameGroup.length > 1 ? (
              <>
                <button
                  type="button"
                  className="rr-act rr-act-icon rr-act-danger-soft"
                  onClick={() => onRemove(current.id)}
                  title="仅取消当前这 1 处（Shift + X）"
                  aria-label="仅取消此处"
                >
                  <CircleMinus size={16} aria-hidden="true" />
                  <span className="rr-act-badge">1</span>
                </button>
                <button
                  type="button"
                  className="rr-act rr-act-icon rr-act-danger"
                  onClick={() => onRemoveAll?.(sameGroup)}
                  title={`取消本文件全部 ${sameGroup.length} 处（X）`}
                  aria-label={`取消全部 ${sameGroup.length} 处`}
                >
                  <Ban size={16} aria-hidden="true" />
                  <span className="rr-act-badge">{sameGroup.length}</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                className="rr-act rr-act-icon rr-act-danger"
                onClick={() => onRemove(current.id)}
                title="本文件不再脱敏此项（X）"
                aria-label="取消脱敏"
              >
                <Ban size={16} aria-hidden="true" />
              </button>
            )}
            </div>
          </div>
        </div>
      )}
    </article>
  );
}

export function RegionBucket({
  regions,
  collapsed,
  collapsedTypes = null,
  onToggle,
  onToggleType = null,
  selectedRegionId,
  onSelect,
  onApply,
  onRemove,
  onRemoveAll,
  onChangeLabel,
}) {
  const buckets = React.useMemo(() => {
    return REGION_BUCKETS.map((bucket) => {
      const bucketRegions = regions.filter((region) => regionBucketId(region) === bucket.id);
      const groupsByKey = new Map();
      bucketRegions.forEach((region) => {
        const key = regionItemGroupKey(region);
        if (!groupsByKey.has(key)) groupsByKey.set(key, []);
        groupsByKey.get(key).push(region);
      });
      return {
        ...bucket,
        regions: bucketRegions,
        groupsByKey,
        open: bucketRegions.filter((region) => !region.confirmed).length,
      };
    }).filter((bucket) => bucket.regions.length > 0);
  }, [regions]);

  return buckets.map(({ id: bucketId, label, tokenClass, regions: bucketRegions, groupsByKey, open }) => {
    const isCollapsed = collapsedTypes ? collapsedTypes.has(bucketId) : Boolean(collapsed);
    const handleToggle = () => {
      if (onToggleType) onToggleType(bucketId);
      else onToggle?.();
    };
    return (
      <section
        key={bucketId}
        className={`rr-bucket rr-bucket-regions${open > 0 ? " has-pending" : ""}`}
      >
        <div
          className={`rr-bucket-head${isCollapsed ? " collapsed" : ""}`}
          onClick={handleToggle}
        >
          <span
            className={`rr-tag ${tokenClass}`}
            role="button"
            tabIndex={0}
            aria-expanded={!isCollapsed}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                handleToggle();
              }
            }}
          >
            {label}
          </span>
          {onRemoveAll && bucketRegions.length > 0 && (
            <button
              type="button"
              className="rr-bucket-action"
              onClick={(event) => {
                event.stopPropagation();
                onRemoveAll(bucketRegions);
              }}
              onKeyDown={(event) => event.stopPropagation()}
              title="取消该分类全部脱敏"
              aria-label="取消该分类全部脱敏"
            >
              <Ban size={16} aria-hidden="true" />
            </button>
          )}
          {open ? (
            <small className="rr-bucket-count pending">{`${open} 条建议待处理`}</small>
          ) : (
            <BucketCount items={groupsByKey.size} occurrences={bucketRegions.length} />
          )}
          <ChevronDown size={14} className="rr-chevron" aria-hidden="true" />
        </div>
        {!isCollapsed && (
          <div className="rr-bucket-body">
            {[...groupsByKey.entries()].map(([key, sameGroup]) => {
              const active = sameGroup.some((item) => item.id === selectedRegionId);
              const current = sameGroup.find((item) => item.id === selectedRegionId) || sameGroup[0];
              return (
                <RegionRow
                  key={key}
                  region={current}
                  sameGroup={sameGroup}
                  active={active}
                  onSelect={onSelect}
                  onApply={onApply}
                  onRemove={onRemove}
                  onRemoveAll={onRemoveAll}
                  onChangeLabel={onChangeLabel}
                />
              );
            })}
          </div>
        )}
      </section>
    );
  });
}
