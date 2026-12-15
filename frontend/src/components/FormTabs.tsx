import { useId, useRef } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Icon } from "./Icon";
import type { IconName } from "./Icon";

export interface FormTab {
  key: string;
  label: string;
  icon: IconName;
  /** The tab holds required fields (shown with a star). */
  required?: boolean;
  /** Something in the tab must be fixed (shown in red). */
  invalid?: boolean;
  content: ReactNode;
}

/** Sections of a long form as tabs (WAI-ARIA tabs pattern: arrows, Home, End), with
 *  Previous / Next and "Tab n of N" in the footer. Every panel stays mounted, so what was
 *  typed in a tab is kept while another one is shown. */
export function FormTabs({
  tabs,
  active,
  onChange,
  label,
  footer,
}: {
  tabs: FormTab[];
  active: number;
  onChange: (index: number) => void;
  label: string;
  /** Right side of the footer (reset, submit…). */
  footer: ReactNode;
}) {
  const { t } = useTranslation();
  const id = useId();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const go = (index: number) => {
    const next = (index + tabs.length) % tabs.length;
    onChange(next);
    refs.current[next]?.focus();
  };
  const onKey = (e: KeyboardEvent, index: number) => {
    const target = {
      ArrowRight: index + 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: tabs.length - 1,
    }[e.key];
    if (target === undefined) return;
    e.preventDefault();
    go(target);
  };
  return (
    <>
      <div className="form-tabs" role="tablist" aria-label={label}>
        {tabs.map((tab, i) => (
          <button
            key={tab.key}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="tab"
            id={`${id}-tab-${tab.key}`}
            aria-controls={`${id}-panel-${tab.key}`}
            aria-selected={i === active}
            tabIndex={i === active ? 0 : -1}
            className={tab.invalid ? "invalid" : undefined}
            onClick={() => onChange(i)}
            onKeyDown={(e) => onKey(e, i)}
          >
            <Icon name={tab.icon} size={18} />
            <span>{tab.label}</span>
            {tab.required && (
              <span className="req" title={t("formTabs.required")}>
                *
              </span>
            )}
          </button>
        ))}
      </div>
      {tabs.map((tab, i) => (
        <div
          key={tab.key}
          role="tabpanel"
          id={`${id}-panel-${tab.key}`}
          aria-labelledby={`${id}-tab-${tab.key}`}
          hidden={i !== active}
          className="form-grid form-tab-panel"
        >
          {tab.content}
        </div>
      ))}
      <footer className="form-tabs-footer">
        <div className="form-tabs-steps">
          <button
            type="button"
            className="secondary small"
            disabled={active === 0}
            onClick={() => onChange(active - 1)}
          >
            <Icon name="arrow_back" size={16} />
            {t("formTabs.previous")}
          </button>
          <button
            type="button"
            className="secondary small"
            disabled={active === tabs.length - 1}
            onClick={() => onChange(active + 1)}
          >
            {t("formTabs.next")}
            <Icon name="arrow_forward" size={16} />
          </button>
          <span className="muted small">
            {t("formTabs.step", { n: active + 1, count: tabs.length })}
          </span>
        </div>
        <div className="actions">{footer}</div>
      </footer>
    </>
  );
}
