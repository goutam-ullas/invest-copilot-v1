export type PendingToolInvocation = {
  type: string;
  tool?: string;
  toolId?: string;
};

export const FIRST_RESPONSE_TIMEOUT_MS = 45_000;

export function matchesToolInvocation(
  message: PendingToolInvocation,
  tool: string,
  toolId: string,
): boolean {
  if (message.type !== "tool_start") return false;
  if (message.toolId && toolId) return message.toolId === toolId;
  return message.tool === tool;
}

export function extractSuggestions(text: string): { cleanText: string; suggestions: string[] } {
  const suggestions: string[] = [];
  const cleanText = text.replace(/\[SUGGEST:\s*([^\]]+)\]/g, (_, question) => {
    suggestions.push(question.trim());
    return "";
  }).trim();
  return { cleanText, suggestions: suggestions.slice(0, 2) };
}
