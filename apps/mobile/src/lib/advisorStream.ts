/**
 * Analyst streaming chat client.
 *
 * RN's built-in fetch can't stream a response body, so we use `expo/fetch`,
 * which exposes a real ReadableStream. Auth + base URL come from @dawo/core's
 * configured adapter (the same Supabase Bearer token used by every other call).
 *
 * SSE protocol (matches the web's streamAdvisorMessage):
 *   POST {streamUrl}/advisor/stream
 *   body: { message, session_id, history: [{role, content}] }
 *   each line "data: {json}" → { type?, token?, thinking?, done?,
 *     tool?, id?, result?, summary?, error? }
 */
import { fetch as expoFetch } from "expo/fetch";
import { getAdapter } from "@dawo/core";

export type ChatTurn = { role: "user" | "assistant"; content: string };

export type StreamHandlers = {
  onToken: (token: string) => void;
  onDone: () => void;
  onError: (err: string) => void;
  onThinking?: (text: string) => void;
  onToolStart?: (tool: string, toolId: string) => void;
  onToolComplete?: (tool: string, toolId: string, result: any, summary: string) => void;
  onToolError?: (tool: string, toolId: string, error: string) => void;
};

export function streamAdvisorMessage(
  message: string,
  sessionId: string | null,
  history: ChatTurn[],
  handlers: StreamHandlers,
  context?: { screen?: string; current_symbol?: string | null },
): () => void {
  let aborted = false;
  const controller = new AbortController();

  (async () => {
    try {
      const adapter = getAdapter();
      const token = await adapter.getAuthToken();
      const headers: Record<string, string> = {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
      };
      if (token) headers["Authorization"] = `Bearer ${token}`;

      const url = `${adapter.getStreamUrl()}/advisor/stream`;
      const res = await expoFetch(url, {
        method: "POST",
        headers,
        body: JSON.stringify({
          message,
          session_id: sessionId,
          history,
          screen: context?.screen ?? null,
          current_symbol: context?.current_symbol ?? null,
        }),
        signal: controller.signal,
      });

      if (!res.ok || !res.body) {
        if (res.status === 429) {
          handlers.onError("You've hit today's chat limit. Pro is free during beta.");
          return;
        }
        handlers.onError(`Advisor stream error ${res.status}`);
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done || aborted) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          try {
            const chunk = JSON.parse(line.slice(6));

            if (chunk.type === "thinking" && chunk.thinking && handlers.onThinking) {
              handlers.onThinking(chunk.thinking);
            } else if (chunk.type === "tool_start" && handlers.onToolStart) {
              handlers.onToolStart(chunk.tool ?? "", chunk.id ?? "");
            } else if (chunk.type === "tool_complete" && handlers.onToolComplete) {
              handlers.onToolComplete(
                chunk.tool ?? "",
                chunk.id ?? "",
                chunk.result ?? null,
                chunk.summary ?? "",
              );
            } else if (chunk.type === "tool_error" && handlers.onToolError) {
              handlers.onToolError(chunk.tool ?? "", chunk.id ?? "", chunk.error ?? "");
            } else if (chunk.token) {
              handlers.onToken(chunk.token);
            }

            if (chunk.done) {
              handlers.onDone();
              return;
            }
          } catch {
            /* skip malformed chunk */
          }
        }
      }
      if (!aborted) handlers.onDone();
    } catch (err: unknown) {
      if (!aborted) {
        handlers.onError(err instanceof Error ? err.message : "Stream failed");
      }
    }
  })();

  return () => {
    aborted = true;
    controller.abort();
  };
}
