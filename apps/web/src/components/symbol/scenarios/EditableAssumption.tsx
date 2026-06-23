"use client";

import React, { useState, useRef, useEffect, useCallback } from "react";

type Props = {
  label: string;
  value: number;
  format: (v: number) => string;
  min: number;
  max: number;
  step: number;
  onChange: (newValue: number) => void;
  originalValue?: number;
  hint?: string;
};

/**
 * EditableAssumption — click-to-edit assumption value with popover slider.
 *
 * Display mode: formatted value with dotted underline + hover highlight.
 * Edit mode: popover with slider + number input + reset button.
 * Delta mode: when value ≠ originalValue, shows colored delta + "was X".
 */
export function EditableAssumption({
  label,
  value,
  format,
  min,
  max,
  step,
  onChange,
  originalValue,
  hint,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [localValue, setLocalValue] = useState(value);
  const popoverRef = useRef<HTMLDivElement>(null);
  const isModified = originalValue !== undefined && Math.abs(value - originalValue) > step * 0.5;

  // Sync local value when prop changes
  useEffect(() => { setLocalValue(value); }, [value]);

  // Close popover on outside click
  useEffect(() => {
    if (!editing) return;
    const handler = (e: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setEditing(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [editing]);

  const handleSliderChange = useCallback((newVal: number) => {
    setLocalValue(newVal);
    onChange(newVal);
  }, [onChange]);

  const handleReset = useCallback(() => {
    if (originalValue !== undefined) {
      setLocalValue(originalValue);
      onChange(originalValue);
    }
  }, [originalValue, onChange]);

  return (
    <div style={{ position: "relative", display: "inline-block" }}>
      {/* Display mode — clickable value */}
      {/* Editable "chip" — reads as a tappable control, not static text, so a
          non-expert discovers they can drive the model (discoverability audit). */}
      <button
        type="button"
        onClick={() => setEditing(true)}
        title={hint || `Tap to test your own ${label}`}
        className="rd-num"
        style={{
          background: isModified ? "var(--accent-bg, rgba(26,143,212,0.14))" : "var(--accent-bg, rgba(26,143,212,0.07))",
          border: "1px solid var(--accent-border, rgba(26,143,212,0.35))",
          padding: "1px 7px",
          cursor: "pointer",
          fontFamily: "inherit",
          fontVariantNumeric: "tabular-nums",
          fontSize: "inherit",
          fontWeight: 600,
          color: isModified ? "var(--accent, #1A8FD4)" : "var(--text)",
          transition: "background 0.15s, color 0.15s",
          borderRadius: 6,
          lineHeight: 1.5,
        }}
        onMouseEnter={(e) => {
          (e.currentTarget).style.background = "var(--accent-bg, rgba(26,143,212,0.2))";
        }}
        onMouseLeave={(e) => {
          (e.currentTarget).style.background = isModified ? "var(--accent-bg, rgba(26,143,212,0.14))" : "var(--accent-bg, rgba(26,143,212,0.07))";
        }}
      >
        {format(value)}
        <span style={{
          marginLeft: 4,
          fontSize: "0.72em",
          opacity: 0.95,
          color: "var(--accent, #1A8FD4)",
        }}>✎</span>
      </button>

      {/* Modified indicator */}
      {isModified && originalValue !== undefined && (
        <div style={{
          fontSize: "0.58rem",
          color: "var(--muted)",
          marginTop: 1,
        }}>
          was {format(originalValue)}
        </div>
      )}

      {/* Edit popover */}
      {editing && (
        <div
          ref={popoverRef}
          style={{
            position: "absolute",
            top: "100%",
            left: 0,
            marginTop: 6,
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: 10,
            padding: "10px 14px",
            boxShadow: "0 8px 32px rgba(0,0,0,0.5)",
            zIndex: 99999,
            minWidth: 220,
            maxWidth: "min(280px, 90vw)",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <div style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}>
            <span style={{
              fontSize: "0.68rem",
              fontWeight: 700,
              color: "var(--text-2)",
              textTransform: "uppercase",
              letterSpacing: "0.04em",
            }}>
              {label}
            </span>
            {isModified && (
              <button
                type="button"
                onClick={handleReset}
                style={{
                  background: "transparent",
                  border: "none",
                  fontSize: "0.64rem",
                  color: "var(--muted)",
                  cursor: "pointer",
                  fontFamily: "inherit",
                  padding: "1px 4px",
                }}
                title="Reset to original"
              >
                ↩ Reset
              </button>
            )}
          </div>

          <input
            type="range"
            min={min}
            max={max}
            step={step}
            value={localValue}
            onChange={(e) => handleSliderChange(parseFloat(e.target.value))}
            style={{ width: "100%", accentColor: "var(--accent, #1A8FD4)" }}
          />

          <div style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}>
            <span style={{
              fontSize: "0.64rem",
              color: "var(--muted)",
            }}>
              {format(min)}
            </span>
            <span className="rd-num" style={{
              fontSize: "0.84rem",
              fontWeight: 700,
              fontVariantNumeric: "tabular-nums",
              color: isModified ? "var(--accent)" : "var(--text)",
            }}>
              {format(localValue)}
            </span>
            <span style={{
              fontSize: "0.64rem",
              color: "var(--muted)",
            }}>
              {format(max)}
            </span>
          </div>

          {hint && (
            <div style={{ fontSize: "0.62rem", color: "var(--muted)", lineHeight: 1.4 }}>
              {hint}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
