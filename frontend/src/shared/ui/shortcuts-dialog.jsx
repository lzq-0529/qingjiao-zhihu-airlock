import React from "react";
import { X } from "lucide-react";
import { Modal } from "./modal";

export function Kbd({ children }) {
  return <kbd className="ui-kbd">{children}</kbd>;
}

/**
 * groups: [{ title, items: [{ keys: ["J", "↓"], label: "下一项" }] }]
 * Several keys in one item are alternatives, shown separated by a slash.
 */
export function ShortcutsDialog({ groups, onClose }) {
  return (
    <Modal label="键盘快捷键" width={480} onClose={onClose}>
      <div className="ui-dialog-body">
        <div className="ui-dialog-head">
          <div>
            <strong>键盘快捷键</strong>
            <p className="ui-dialog-message">焦点在输入框里时快捷键不生效。</p>
          </div>
          <button type="button" className="ui-dialog-close" aria-label="关闭" onClick={onClose}>
            <X size={16} />
          </button>
        </div>
        {groups.map((group) => (
          <section key={group.title} className="ui-shortcut-group">
            <h3>{group.title}</h3>
            <dl>
              {group.items.map((item) => (
                <div key={item.label} className="ui-shortcut-row">
                  <dt>
                    {item.keys.map((key, index) => (
                      <React.Fragment key={key}>
                        {index > 0 && <span className="ui-kbd-or">/</span>}
                        <Kbd>{key}</Kbd>
                      </React.Fragment>
                    ))}
                  </dt>
                  <dd>{item.label}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Modal>
  );
}
