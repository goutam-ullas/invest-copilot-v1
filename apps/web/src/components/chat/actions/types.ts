/**
 * Shared types for the chat action-panel system (2026-05-15).
 *
 * Each tool-shortcut button in CopilotPanel maps to one ActionPanel
 * picker. Pickers gather structured parameters and assemble a
 * fully-formed natural-language prompt that the advisor LLM can route
 * unambiguously to the right tool call (no half-sentences, no LLM
 * guessing).
 */

export type ActionType =
  | "stress_test"
  | "what_if"
  | "screen"
  | "forensics";

export type ActionPickerProps = {
  /** Called when the user submits the picker. The picker is responsible
   *  for assembling a fully-formed prompt; this callback sends it to
   *  the chat as a regular user message. */
  onSubmit: (prompt: string) => void;
  /** Called when the user cancels (clicks the chip again or Esc). */
  onClose: () => void;
};
