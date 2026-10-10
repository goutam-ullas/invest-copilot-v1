export function fallbackMessageForContext(opts?: { screen?: string; currentSymbol?: string; reviewContext?: unknown }): string {
  if (opts?.reviewContext) {
    return "I couldn't complete that review check. Your agenda, proposal, and follow-ups are unchanged; retry when you're ready and I will continue from the active review rather than fill the gap with an unsupported answer.";
  }
  if (opts?.screen === "strategy" || opts?.screen === "plan") {
    return "I couldn't complete the deeper explanation in time. The live decision brief is still computed from your current portfolio inputs: confirm the decision scope, capital affected, tax coverage, and research read before you price or save the route.";
  }
  if (opts?.currentSymbol) {
    return `I couldn't complete the deeper ${opts.currentSymbol} explanation in time. The company read on screen remains the source of truth for the market bar, evidence, and next check. I have not filled the gap with a generic answer.`;
  }
  if (opts?.screen === "portfolio") {
    return "I couldn't complete the deeper explanation in time. Your Portfolio view still shows the current holdings, exposures, and decision priorities; open the highest-priority item to work from the underlying facts.";
  }
  return "I couldn't complete the deeper analysis in time. I have stopped the request instead of returning an unsupported answer. The data already shown in the workspace remains available, and you can retry the analysis.";
}
