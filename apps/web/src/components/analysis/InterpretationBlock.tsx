"use client";

export function InterpretationBlock({ text }: { text: string }) {
  if (!text) return null;
  return (
    <div className="interpretationBlock">
      <p>{text}</p>
    </div>
  );
}
