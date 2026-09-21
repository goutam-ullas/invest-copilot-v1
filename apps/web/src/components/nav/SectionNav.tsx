"use client";

/**
 * One section nav, used by every tab that has sections.
 *
 * Portfolio, Plan and Research each grew their own — a jump bar, a stage rail
 * and a row of pills — which meant three visual languages for the same idea
 * and no way to tell, from the shape of the thing, that you were looking at
 * the same kind of control. This is that control: the section name on the
 * left, the numbered items beside it.
 *
 * `gate` is what makes the Plan rail different from the other two, and it is
 * the only difference that should exist. There a later step genuinely cannot
 * be reached — a path to a target you have not chosen is not a screen anyone
 * can render — so those items are disabled and say why. Portfolio and Research
 * gate nothing, because reading their sections in any order costs nothing.
 *
 * The numbers are a deliberate consistency choice rather than a claim that
 * every set is a sequence. Portfolio's are chapter numbers down one continuous
 * page; Plan's are genuine steps; Research's are neither, and are there so the
 * three navs read as one control. Where an order is not real, nothing else on
 * the screen implies it is.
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
  return (
    <nav aria-label={`${title} sections`} className="sectionNav">
      <span className="sectionNavTitle">{title}</span>
      <div className="sectionNavItems">
        {items.map((item, index) => {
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
              <span className="sectionNavNum">{index + 1}</span>
              {item.label}
            </button>
          );
        })}
      </div>
      {notice ? <div className="sectionNavNotice">{notice}</div> : null}
    </nav>
  );
}
