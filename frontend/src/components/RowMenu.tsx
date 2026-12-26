import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { Icon } from "./Icon";
import type { IconName } from "./Icon";

export interface RowAction {
  icon: IconName;
  /** What the menu shows (e.g. "Delete"). */
  label: string;
  /** Full description, used as accessible name (e.g. "Delete policy Nightly"). */
  title: string;
  onClick: () => void;
  /** Set apart at the end of the menu, in red. */
  danger?: boolean;
  disabled?: boolean;
}

const ITEM_HEIGHT = 40;

/** The less used actions of a table row, behind one button. */
export function RowMenu({
  name,
  actions,
}: {
  /** What the row is about: the button is "More actions: Nightly". */
  name: string;
  actions: RowAction[];
}) {
  const { t } = useTranslation();
  // Fixed on screen: a table scrolls and would cut the menu.
  const [place, setPlace] = useState<{ top: number; right: number } | null>(
    null,
  );
  const box = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const open = place !== null;

  useEffect(() => {
    if (!open) return;
    box.current?.querySelector<HTMLElement>("[role=menuitem]:not(:disabled)")
      ?.focus({ preventScroll: true });
    const close = () => setPlace(null);
    const outside = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) close();
    };
    document.addEventListener("mousedown", outside);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("mousedown", outside);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  if (actions.length === 0) return null;

  const toggle = () => {
    const at = button.current?.getBoundingClientRect();
    if (open || !at) return setPlace(null);
    const height = actions.length * ITEM_HEIGHT + 16;
    const below = at.bottom + 4;
    setPlace({
      top:
        below + height > window.innerHeight
          ? Math.max(8, at.top - 4 - height)
          : below,
      right: Math.max(
        8,
        document.documentElement.clientWidth - at.right,
      ),
    });
  };
  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      setPlace(null);
      button.current?.focus();
      return;
    }
    if (e.key === "Tab") return setPlace(null);
    const items = [
      ...e.currentTarget.querySelectorAll<HTMLElement>(
        "[role=menuitem]:not(:disabled)",
      ),
    ];
    const at = items.indexOf(document.activeElement as HTMLElement);
    const next = {
      ArrowDown: (at + 1) % items.length,
      ArrowUp: (at - 1 + items.length) % items.length,
      Home: 0,
      End: items.length - 1,
    }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    items[next]?.focus();
  };

  return (
    <span className="row-menu" ref={box}>
      <button
        ref={button}
        type="button"
        className="small icon-btn secondary"
        title={t("rowMenu.label")}
        aria-label={t("rowMenu.title", { name })}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={toggle}
      >
        <Icon name="more" size={16} />
      </button>
      {place && (
        <div
          className="row-menu-panel"
          role="menu"
          aria-label={t("rowMenu.title", { name })}
          style={place}
          onKeyDown={onKeyDown}
        >
          {[...actions]
            .sort((a, b) => Number(a.danger ?? 0) - Number(b.danger ?? 0))
            .map((a) => (
              <button
                key={a.title}
                type="button"
                role="menuitem"
                className={a.danger ? "danger" : undefined}
                title={a.title}
                aria-label={a.title}
                disabled={a.disabled}
                onClick={() => {
                  setPlace(null);
                  a.onClick();
                }}
              >
                <Icon name={a.icon} size={18} />
                <span>{a.label}</span>
              </button>
            ))}
        </div>
      )}
    </span>
  );
}
