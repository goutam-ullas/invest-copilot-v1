"use client";

/**
 * One contextual section toolbar, used by every tab that has sections.
 *
 * Portfolio, Decisions and Research each grew their own — a jump bar, a stage
 * rail and a row of pills — which meant three visual languages for the same
 * idea and no way to tell, from the shape of the thing, that you were looking
 * at the same kind of control. This is that control: quiet surface context on
 * the left and one compact mode switcher on the right.
 *
 * `gate` is what makes the Plan rail different from the other two, and it is
 * the only difference that should exist. There a later step genuinely cannot
 * be reached — a path to a target you have not chosen is not a screen anyone
 * can render — so those items are disabled and say why. Portfolio and Research
 * gate nothing, because reading their sections in any order costs nothing.
 *
 * The control deliberately avoids numbering. Portfolio and Research are not
 * ordered tasks, and Decisions/Plan is flexible enough that a literal stepper
 * made the product feel more rigid than the user's actual workflow.
 */

import React from "react";

export type SectionNavItem<K extends string = string> = {
  key: K;
  label: string;
  /** Shown on hover; on a gated item, why it cannot be opened yet. */
  hint?: string;
  disabled?: boolean;
};

export function SectionNav<K extends string>({
  title,
  items,
  active,
  onSelect,
  notice,
}: {
  /** The tab's own name, sitting to the left of its sections. */
  title: string;
  items: SectionNavItem<K>[];
  active: K;
  onSelect: (key: K) => void;
  /** Visible helper text for locked/gated groups. Tooltips do not exist on touch. */
  notice?: React.ReactNode;
}) {
  const activeItem = items.find((item) => item.key === active);
  const itemsRef = React.useRef<HTMLDivElement>(null);

  React.useLayoutEffect(() => {
    const scroller = itemsRef.current;
    const selected = scroller?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!scroller || !selected || scroller.clientWidth <= 0) return;
    const left = selected.offsetLeft;
    const right = left + selected.offsetWidth;
    const visibleLeft = scroller.scrollLeft;
    const visibleRight = visibleLeft + scroller.clientWidth;
    if (left < visibleLeft) {
      scroller.scrollTo({ left: Math.max(0, left - 8), behavior: "auto" });
    } else if (right > visibleRight) {
      scroller.scrollTo({ left: right - scroller.clientWidth + 8, behavior: "auto" });
    }
  }, [active, items.length]);

  return (
    <nav aria-label={`${title} sections`} className="sectionNav">
      <div className="sectionNavContext">
        <span className="sectionNavTitle">{title}</span>
        {activeItem?.hint ? <span className="sectionNavActiveHint">{activeItem.hint}</span> : null}
      </div>
      <div className="sectionNavItems" ref={itemsRef}>
        {items.map((item) => {
          const isActive = item.key === active;
          return (
            <button
              key={item.key}
              type="button"
              disabled={item.disabled}
              title={item.hint}
              aria-current={isActive ? "page" : undefined}
              onClick={() => !item.disabled && onSelect(item.key)}
              className={`sectionNavItem${isActive ? " sectionNavItemActive" : ""}`}
            >
              <span className="sectionNavItemLabel">{item.label}</span>
            </button>
          );
        })}
      </div>
      {notice ? <div className="sectionNavNotice">{notice}</div> : null}
    </nav>
  );
}
