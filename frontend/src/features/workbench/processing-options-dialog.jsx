import { useState } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { Modal } from "../../shared/ui";
import { ENTITY_LABELS, SELECTABLE_ENTITY_TYPES } from "./workbench-config";
import { processingOptionsFor, validateProcessingOptions } from "./processing-options.js";
import "./processing-options.css";

export function ColumnRulesDialog({ document, busy, onClose, onSave }) {
  const [settings, setSettings] = useState(() => processingOptionsFor(document));
  const [error, setError] = useState("");
  function column(index, patch) {
    setSettings((current) => ({ ...current, column_rules: current.column_rules.map((rule, i) => i === index ? { ...rule, ...patch } : rule) }));
  }
  function save(event) {
    event.preventDefault();
    try { onSave(validateProcessingOptions(settings)); } catch (err) { setError(err.message); }
  }
  return <Modal label="Excel 列规则" width={760} onClose={onClose}>
    <form className="processing-dialog" onSubmit={save}>
      <div className="processing-head"><h2>Excel 列规则</h2><button type="button" className="icon-btn" onClick={onClose} aria-label="关闭"><X size={18} /></button></div>
      <p className="processing-hint">仅应用于当前 Excel。保存后重新脱敏生效；取消不会修改规则。</p>
      <section><h3>表格列规则</h3><p className="processing-hint">在逐项识别前处理命中的列，适用于大台账。按顺序使用首条命中规则，表头和公式保留。</p>
        {settings.column_rules.map((rule, index) => <div className="processing-column" key={rule.id}><div className="processing-row"><select aria-label={`规则${index + 1}操作`} value={rule.action} onChange={(e) => column(index, { action: e.target.value })}><option value="redact">整列脱敏</option><option value="skip">跳过识别</option></select><select aria-label={`规则${index + 1}匹配方式`} value={rule.header.match} onChange={(e) => column(index, { header: { ...rule.header, match: e.target.value } })}><option value="literal">表头等于</option><option value="wildcard">通配符</option><option value="regex">安全正则</option></select><input aria-label={`规则${index + 1}表头`} placeholder="如：手机号" maxLength={200} value={rule.header.pattern} onChange={(e) => column(index, { header: { ...rule.header, pattern: e.target.value } })} /><button className="icon-btn" aria-label={`移除列规则${index + 1}`} type="button" onClick={() => setSettings({ ...settings, column_rules: settings.column_rules.filter((_, i) => i !== index) })}><Trash2 size={15} /></button></div>
          <div className="processing-row">{rule.action === "redact" && <select aria-label={`规则${index + 1}字段类型`} value={rule.entity_type} onChange={(e) => column(index, { entity_type: e.target.value })}>{SELECTABLE_ENTITY_TYPES.map((type) => <option value={type} key={type}>{ENTITY_LABELS[type]}</option>)}</select>}<label>表头行<input aria-label={`规则${index + 1}表头行`} type="number" min="1" value={rule.header_row} onChange={(e) => column(index, { header_row: Number(e.target.value), start_row: Number(e.target.value) + 1 })} /></label><label>结束行<input aria-label={`规则${index + 1}结束行`} type="number" placeholder="全部" value={rule.end_row ?? ""} onChange={(e) => column(index, { end_row: e.target.value ? Number(e.target.value) : null })} /></label><input aria-label={`规则${index + 1}工作表`} placeholder="工作表名，留空应用全部" value={rule.sheets.join("，")} onChange={(e) => column(index, { sheets: e.target.value.split(/[,，]/).map((name) => name.trim()).filter(Boolean) })} /></div>
        </div>)}
        <button className="btn" type="button" disabled={settings.column_rules.length >= 100} onClick={() => setSettings({ ...settings, column_rules: [...settings.column_rules, { id: `column-${Date.now()}-${settings.column_rules.length}`, action: "redact", header: { match: "literal", pattern: "" }, entity_type: "PHONE", sheets: [], header_row: 1, start_row: 2 }] })}><Plus size={14} />添加列规则</button>
      </section>
      {error && <p className="processing-warning" role="alert">{error}</p>}
      <div className="processing-footer"><button className="btn" type="button" onClick={onClose}>取消</button><button className="btn primary" type="submit" disabled={busy}>保存列规则</button></div>
    </form>
  </Modal>;
}
