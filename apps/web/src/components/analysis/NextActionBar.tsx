"use client";

type Action = {
  label: string;
  onClick: () => void;
  primary?: boolean;
};

export function NextActionBar({ actions }: { actions: Action[] }) {
  if (!actions.length) return null;
  return (
    <div className="nextActionBar">
      {actions.map((a, i) => (
        <button
          key={i}
          className={`nextActionBtn ${a.primary ? "nextActionBtnPrimary" : ""}`}
          onClick={a.onClick}
        >
          {a.label}
        </button>
      ))}
    </div>
  );
}
