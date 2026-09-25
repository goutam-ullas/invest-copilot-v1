"use client";

/**
 * Icon — the single app-wide icon primitive (Phase 0, 2026-06-25).
 *
 * Before this, every nav/action/account glyph was a hand-rolled inline <svg>
 * scattered across AppRail / AppLayout / TopNav, each re-declaring viewBox,
 * stroke width, linecaps, and (slightly inconsistent) path data. This collapses
 * them onto a curated set of lucide-react icons behind ONE semantic name map,
 * so grid (24px viewBox), stroke (1.8), and color (currentColor) are uniform —
 * and call sites read by intent (`<Icon name="portfolio" />`) not by path.
 *
 * Convention (matches lucide defaults so active/hover/theme states are unchanged):
 *   • 24px viewBox (lucide), `size` drives width=height (px), default 18
 *   • default strokeWidth 1.8, `currentColor` fill via stroke (lucide default)
 *
 * Add a new glyph by extending ICON_MAP — keep names semantic (what it means in
 * the UI), never the lucide icon name, so the underlying icon can be re-skinned
 * later without touching call sites.
 */

import React from "react";
import type { LucideIcon } from "lucide-react";
import {
  CalendarDays,
  ChartNoAxesCombined,
  Rows3,
  ScanSearch,
  Rocket,
  ChartColumn,
  PieChart,
  Activity,
  Library,
  Settings,
  Upload,
  Link2,
  Target,
  CircleUser,
  CreditCard,
  Palette,
  Globe,
  Key,
  Receipt,
  SquarePen,
  Plus,
  History,
  MessageSquare,
  Bell,
  MoreHorizontal,
  MoreVertical,
  Menu,
  UserPlus,
  LogOut,
  CircleHelp,
  X,
  Search,
  Zap,
  FolderOpen,
  ArrowLeft,
  Trash2,
  Paperclip,
  Square,
  ArrowUp,
  CornerDownLeft,
  FileText,
  Shuffle,
  ShieldCheck,
  Compass,
  Layers,
  Waypoints,
} from "lucide-react";

/** Semantic glyph names used across the nav/chrome. Intent-named, not icon-named. */
export const ICON_MAP = {
  // ── primary navigation ──
  today: CalendarDays,
  portfolio: ChartNoAxesCombined,
  positions: Rows3,
  ideas: ScanSearch,
  plan: Waypoints,
  ipo: Rocket,
  markets: ChartColumn,
  sectors: PieChart,
  themes: Layers,
  macro: Activity,
  watch: Activity,
  saved: Library,
  deploy: Compass,
  // ── chat / conversation controls ──
  newChat: SquarePen,
  newChatPlus: Plus,
  sessions: History,
  dawo: MessageSquare,
  back: ArrowLeft,
  trash: Trash2,
  paperclip: Paperclip,
  plus: Plus,
  stop: Square,
  send: ArrowUp,
  enter: CornerDownLeft,
  whatif: Shuffle,
  document: FileText,
  // ── account / chrome ──
  bell: Bell,
  settings: Settings,
  account: CircleUser,
  // ── settings sections ──
  billing: CreditCard,
  appearance: Palette,
  region: Globe,
  apiKeys: Key,
  tax: Receipt,
  // ── quick actions ──
  import: Upload,
  connect: Link2,
  goal: Target,
  actions: Zap,
  spaces: FolderOpen,
  // ── menus / overflow ──
  more: MoreHorizontal,
  moreVertical: MoreVertical,
  menu: Menu,
  // ── demo / auth ──
  tour: CircleHelp,
  signup: UserPlus,
  signout: LogOut,
  shield: ShieldCheck,
  // ── misc ──
  close: X,
  search: Search,
} satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof ICON_MAP;

export type IconProps = {
  name: IconName;
  /** Width = height in px. Default 18 (lucide renders at 24 viewBox). */
  size?: number;
  /** Stroke weight. Default 1.8 to match the existing house style. */
  strokeWidth?: number;
  className?: string;
  /** Decorative by default; pass a label to expose it to assistive tech. */
  "aria-label"?: string;
  style?: React.CSSProperties;
};

export function Icon({ name, size = 18, strokeWidth = 1.8, className, style, "aria-label": ariaLabel }: IconProps) {
  const Glyph = ICON_MAP[name] ?? CircleHelp;
  return (
    <Glyph
      width={size}
      height={size}
      strokeWidth={strokeWidth}
      className={className}
      style={style}
      aria-hidden={ariaLabel ? undefined : true}
      aria-label={ariaLabel}
      role={ariaLabel ? "img" : undefined}
    />
  );
}
