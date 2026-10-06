"use client";

import React from "react";
import { Icon } from "@/components/ui/Icon";
import {
  addWealthProposal,
  addWealthReviewItem,
  createWealthReview,
  getWealthReviewWorkspace,
  importDocumentContext,
  saveWealthRelationship,
  updateWealthProposal,
  updateWealthReview,
  updateWealthReviewItem,
  type WealthReviewItem,
  type WealthReviewWorkspace,
} from "@/lib/client";
import type { WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";
import { trackEvent } from "@/providers/PostHogProvider";


type Props = {
  candidates: WorkspaceDecisionCandidate[];
  mode?: "prepare" | "followup";
  onExamine: (candidate: WorkspaceDecisionCandidate) => void;
  onAskDawo?: (prompt: string) => void;
};

const EMPTY_SUMMARY = { open_questions: 0, priorities: 0, open_commitments: 0, proposals: 0 };

function readableDate(value: string | null | undefined): string {
  if (!value) return "Date not set";
  const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function nextReviewTitle(value: string | null | undefined): string {
  if (!value) return "Portfolio review";
  const date = new Date(value.length === 10 ? `${value}T12:00:00` : value);
  if (Number.isNaN(date.getTime())) return "Portfolio review";
  return `${new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric" }).format(date)} portfolio review`;
}

function errorMessage(value: unknown): string {
  if (value instanceof Error) return value.message;
  return "That did not save. Please try again.";
}

export function ReviewWorkspace({ candidates, mode = "prepare", onExamine, onAskDawo }: Props) {
  const [workspace, setWorkspace] = React.useState<WealthReviewWorkspace | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [question, setQuestion] = React.useState("");
  const [commitment, setCommitment] = React.useState("");
  const [commitmentOwner, setCommitmentOwner] = React.useState<"client" | "adviser" | "shared">("client");
  const [meetingNotes, setMeetingNotes] = React.useState("");
  const [outcome, setOutcome] = React.useState("");
  const [profile, setProfile] = React.useState({
    management_style: "advised" as "advised" | "hybrid" | "self_directed",
    adviser_name: "",
    firm_name: "",
    next_review_at: "",
    review_cadence: "quarterly" as "monthly" | "quarterly" | "semiannual" | "annual" | "as_needed",
  });
  const proposalInputRef = React.useRef<HTMLInputElement>(null);

  const load = React.useCallback(async () => {
    try {
      const next = await getWealthReviewWorkspace();
      setWorkspace(next);
      if (next.relationship) {
        setProfile({
          management_style: next.relationship.management_style,
          adviser_name: next.relationship.adviser_name || "",
          firm_name: next.relationship.firm_name || "",
          next_review_at: next.relationship.next_review_at?.slice(0, 10) || "",
          review_cadence: (next.relationship.review_cadence as typeof profile.review_cadence) || "quarterly",
        });
      }
      setMeetingNotes(next.active_review?.meeting_notes || "");
      setOutcome(next.active_review?.outcome_summary || "");
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  React.useEffect(() => { void load(); }, [load]);

  const active = workspace?.active_review ?? null;
  const followup = workspace?.followup_review ?? active;
  const items = workspace?.items ?? [];
  const priorities = items.filter((item) => item.item_type === "priority");
  const questions = items.filter((item) => item.item_type === "question");
  const commitments = items.filter((item) => item.item_type === "commitment");
  const summary = workspace?.summary ?? EMPTY_SUMMARY;
  const addedSources = React.useMemo(
    () => new Set(priorities.map((item) => item.source_ref).filter(Boolean)),
    [priorities],
  );
  const askContext = React.useMemo(() => {
    const agenda = [...priorities, ...questions].map((item) => `- ${item.title}`).join("\n") || "- No agenda items yet";
    const proposalContext = (workspace?.proposals ?? []).map((proposal) => [
      `Proposal: ${proposal.title}`,
      proposal.unresolved_notes ? `Unresolved: ${proposal.unresolved_notes}` : null,
      proposal.source_text ? proposal.source_text.slice(0, 3500) : null,
    ].filter(Boolean).join("\n")).join("\n\n") || "No adviser proposal attached.";
    return `Agenda:\n${agenda}\n\n${proposalContext}`;
  }, [priorities, questions, workspace?.proposals]);

  const run = async (task: () => Promise<unknown>) => {
    setSaving(true);
    setError(null);
    try {
      await task();
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const saveSetup = () => run(async () => {
    await saveWealthRelationship({
      ...profile,
      next_review_at: profile.next_review_at || null,
      base_currency: "USD",
    });
    await createWealthReview({
      title: nextReviewTitle(profile.next_review_at),
      scheduled_for: profile.next_review_at || null,
    });
    trackEvent("wealth_review_started", { management_style: profile.management_style, has_adviser: Boolean(profile.adviser_name) });
  });

  const startNextReview = () => run(async () => {
    await createWealthReview({
      title: nextReviewTitle(workspace?.relationship?.next_review_at),
      scheduled_for: workspace?.relationship?.next_review_at || null,
    });
    trackEvent("wealth_review_started", { source: "completed_review" });
  });

  const addQuestion = () => {
    if (!active || !question.trim()) return;
    const title = question.trim();
    setQuestion("");
    void run(async () => {
      await addWealthReviewItem(active.id, { item_type: "question", title });
      trackEvent("wealth_review_question_added", { review_id: active.id });
    });
  };

  const addCommitment = () => {
    if (!active || !commitment.trim()) return;
    const title = commitment.trim();
    setCommitment("");
    void run(async () => {
      await addWealthReviewItem(active.id, {
        item_type: "commitment",
        title,
        owner_role: commitmentOwner,
      });
      trackEvent("wealth_review_commitment_added", { review_id: active.id, owner: commitmentOwner });
    });
  };

  const addPriority = (candidate: WorkspaceDecisionCandidate) => {
    if (!active || addedSources.has(candidate.id)) return;
    void run(async () => {
      await addWealthReviewItem(active.id, {
        item_type: "priority",
        title: candidate.title,
        detail: candidate.reason,
        source_ref: candidate.id,
      });
      trackEvent("wealth_review_priority_added", { review_id: active.id, candidate_id: candidate.id });
    });
  };

  const handleProposal = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!active || !file) return;
    await run(async () => {
      const extracted = await importDocumentContext(file);
      if (!extracted.ok || !extracted.text) throw new Error(extracted.error || "Dawo could not read this document.");
      await addWealthProposal(active.id, {
        title: file.name.replace(/\.[^.]+$/, "") || "Adviser proposal",
        source_filename: file.name,
        source_format: extracted.format || file.type || "document",
        source_text: extracted.text,
      });
      trackEvent("wealth_review_proposal_added", { review_id: active.id, format: extracted.format || file.type });
    });
  };

  if (loading) {
    return <div className="reviewWorkspace reviewWorkspaceLoading">Loading your review…</div>;
  }

  if (!workspace?.relationship) {
    return (
      <section className="reviewWorkspace reviewSetup" aria-labelledby="review-setup-title">
        <div className="reviewSetupIntro">
          <span className="reviewEyebrow">Your review workspace</span>
          <h1 id="review-setup-title">Prepare for the conversation, not just the portfolio.</h1>
          <p>Bring Dawo&apos;s priorities, your questions, and your adviser&apos;s proposal into one review you can return to.</p>
        </div>
        <div className="reviewSetupForm">
          <label>
            <span>How you manage</span>
            <select value={profile.management_style} onChange={(event) => setProfile((value) => ({ ...value, management_style: event.target.value as typeof profile.management_style }))}>
              <option value="advised">With a wealth manager</option>
              <option value="hybrid">Together with a wealth manager</option>
              <option value="self_directed">Mostly myself</option>
            </select>
          </label>
          <label><span>Adviser</span><input value={profile.adviser_name} onChange={(event) => setProfile((value) => ({ ...value, adviser_name: event.target.value }))} placeholder="Name" /></label>
          <label><span>Firm</span><input value={profile.firm_name} onChange={(event) => setProfile((value) => ({ ...value, firm_name: event.target.value }))} placeholder="Firm name" /></label>
          <label><span>Next review</span><input type="date" value={profile.next_review_at} onChange={(event) => setProfile((value) => ({ ...value, next_review_at: event.target.value }))} /></label>
          <label>
            <span>Cadence</span>
            <select value={profile.review_cadence} onChange={(event) => setProfile((value) => ({ ...value, review_cadence: event.target.value as typeof profile.review_cadence }))}>
              <option value="quarterly">Quarterly</option>
              <option value="semiannual">Twice a year</option>
              <option value="annual">Annually</option>
              <option value="monthly">Monthly</option>
              <option value="as_needed">As needed</option>
            </select>
          </label>
          <button type="button" className="reviewPrimary" disabled={saving} onClick={saveSetup}>{saving ? "Setting up…" : "Start my review"}</button>
          {error && <p className="reviewError" role="alert">{error}</p>}
        </div>
      </section>
    );
  }

  if (mode === "followup") {
    return (
      <section className="reviewWorkspace reviewFollowup" aria-labelledby="review-followup-title">
        <div className="reviewSectionHeading">
          <div><span className="reviewEyebrow">Review follow-up</span><h2 id="review-followup-title">{followup ? `Commitments from ${followup.title}` : "No review commitments yet"}</h2></div>
          <span className="reviewStatus">{commitments.filter((item) => item.status !== "done").length} open</span>
        </div>
        <ReviewItems items={commitments} saving={saving} onToggle={(item) => void run(() => updateWealthReviewItem(item.id, { status: item.status === "done" ? "open" : "done" }))} />
        {!commitments.length && <p className="reviewQuiet">No follow-ups have been recorded for the latest review.</p>}
      </section>
    );
  }

  if (!active) {
    return (
      <section className="reviewWorkspace reviewEmpty">
        <span className="reviewEyebrow">Review complete</span>
        <h1>Your record is preserved.</h1>
        <p>{workspace.recent_reviews[0]?.outcome_summary || "Start the next review when another conversation is on the horizon."}</p>
        <button type="button" className="reviewPrimary" disabled={saving} onClick={startNextReview}>{saving ? "Starting…" : "Start next review"}</button>
        {error && <p className="reviewError" role="alert">{error}</p>}
      </section>
    );
  }

  return (
    <section className="reviewWorkspace" aria-labelledby="review-workspace-title">
      <header className="reviewHero">
        <div>
          <span className="reviewEyebrow">{active.status === "ready" ? "Ready for your meeting" : "Next portfolio review"}</span>
          <h1 id="review-workspace-title">{active.title}</h1>
          <p>{workspace.relationship.adviser_name || workspace.relationship.firm_name
            ? `With ${[workspace.relationship.adviser_name, workspace.relationship.firm_name].filter(Boolean).join(" · ")}`
            : "Your client-owned review"}</p>
        </div>
        <div className="reviewHeroAction">
          <time>{readableDate(active.scheduled_for)}</time>
          <button
            type="button"
            className="reviewPrimary"
            disabled={saving}
            onClick={() => void run(() => updateWealthReview(active.id, { status: active.status === "ready" ? "preparing" : "ready" }))}
          >
            {active.status === "ready" ? "Keep preparing" : "Ready for meeting"}
          </button>
        </div>
      </header>

      <div className="reviewPulse" aria-label="Review status">
        <div><strong>{summary.priorities}</strong><span>priorities</span></div>
        <div><strong>{summary.open_questions}</strong><span>questions</span></div>
        <div><strong>{summary.proposals}</strong><span>proposals</span></div>
        <div><strong>{summary.open_commitments}</strong><span>follow-ups</span></div>
      </div>

      <div className="reviewColumns">
        <div className="reviewMainColumn">
          <section className="reviewSection">
            <div className="reviewSectionHeading">
              <div><span className="reviewEyebrow">Agenda</span><h2>What is worth discussing</h2></div>
              {onAskDawo && <button type="button" className="reviewTextButton" onClick={() => onAskDawo(`Prepare me for ${active.title}. Use the portfolio priorities, my questions, and the attached proposal context to identify the most important questions, the evidence behind them, and what remains unresolved.\n\n${askContext}\n\nResearch only, not advice.`)}>Ask Dawo</button>}
            </div>
            <ReviewItems items={[...priorities, ...questions]} saving={saving} onToggle={(item) => void run(() => updateWealthReviewItem(item.id, { status: item.status === "done" ? "open" : "done" }))} onExamine={(item) => {
              const candidate = candidates.find((value) => value.id === item.source_ref);
              if (candidate) onExamine(candidate);
            }} />
            <div className="reviewComposer">
              <input value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") addQuestion(); }} placeholder="Add a question for the meeting" aria-label="Question for the meeting" />
              <button type="button" disabled={!question.trim() || saving} onClick={addQuestion}><Icon name="plus" size={16} />Add</button>
            </div>
          </section>

          <section className="reviewSection">
            <div className="reviewSectionHeading"><div><span className="reviewEyebrow">Portfolio priorities</span><h2>Choose what earns meeting time</h2></div></div>
            <div className="reviewCandidateList">
              {candidates.slice(0, 3).map((candidate) => {
                const added = addedSources.has(candidate.id);
                return (
                  <article key={candidate.id} className="reviewCandidate">
                    <div><strong>{candidate.title}</strong><p>{candidate.reason}</p></div>
                    <div className="reviewCandidateActions">
                      <button type="button" className="reviewTextButton" onClick={() => onExamine(candidate)}>Examine</button>
                      <button type="button" disabled={added || saving} onClick={() => addPriority(candidate)}>{added ? "In agenda" : "Add to agenda"}</button>
                    </div>
                  </article>
                );
              })}
              {!candidates.length && <p className="reviewQuiet">Connect a portfolio to bring Dawo&apos;s ranked priorities into this review.</p>}
            </div>
          </section>

          <section className="reviewSection">
            <div className="reviewSectionHeading"><div><span className="reviewEyebrow">Meeting record</span><h2>What was said and decided</h2></div></div>
            <label className="reviewTextarea"><span>Notes</span><textarea value={meetingNotes} onChange={(event) => setMeetingNotes(event.target.value)} placeholder="Capture the important explanation, assumption, or disagreement." /></label>
            <label className="reviewTextarea"><span>Outcome</span><textarea value={outcome} onChange={(event) => setOutcome(event.target.value)} placeholder="What did you agree, defer, or decide not to change?" /></label>
            <div className="reviewRecordActions">
              <button type="button" className="reviewSecondary" disabled={saving} onClick={() => void run(() => updateWealthReview(active.id, { meeting_notes: meetingNotes, outcome_summary: outcome, status: "held" }))}>Save notes</button>
              <button type="button" className="reviewPrimary" disabled={saving || !outcome.trim()} onClick={() => void run(async () => {
                await updateWealthReview(active.id, { meeting_notes: meetingNotes, outcome_summary: outcome, status: "complete" });
                trackEvent("wealth_review_completed", { review_id: active.id, commitments: commitments.length });
              })}>Complete review</button>
            </div>
          </section>
        </div>

        <aside className="reviewSideColumn">
          <section className="reviewSection reviewProposalSection">
            <div className="reviewSectionHeading"><div><span className="reviewEyebrow">Proposal</span><h2>Verify before you compare</h2></div></div>
            <input ref={proposalInputRef} type="file" accept=".pdf,.csv,.xlsx,.md,.txt" hidden onChange={(event) => void handleProposal(event)} />
            {!workspace.proposals.length ? (
              <button type="button" className="reviewUpload" disabled={saving} onClick={() => proposalInputRef.current?.click()}><Icon name="document" size={20} /><strong>Add adviser proposal</strong><span>PDF, spreadsheet, or document</span></button>
            ) : workspace.proposals.map((proposal) => (
              <article className="reviewProposal" key={proposal.id}>
                <div className="reviewProposalTitle"><Icon name="document" size={17} /><strong>{proposal.title}</strong></div>
                <span>{proposal.source_filename || "Pasted proposal"}</span>
                <p>{proposal.unresolved_notes || "Review the extracted assumptions before comparison."}</p>
                {proposal.source_text && <details className="reviewProposalPreview"><summary>Source preview</summary><p>{proposal.source_text.slice(0, 700)}{proposal.source_text.length > 700 ? "…" : ""}</p></details>}
                {onAskDawo && <button type="button" className="reviewTextButton" onClick={() => onAskDawo(`Help me examine this adviser proposal against my portfolio and review agenda. Separate what the document states from what still needs confirmation. Do not recommend a transaction.\n\n${askContext}`)}>Examine with Dawo</button>}
                <button type="button" className="reviewSecondary" disabled={saving || proposal.extraction_status === "verified"} onClick={() => void run(() => updateWealthProposal(proposal.id, { extraction_status: "verified", status: "ready", unresolved_notes: "" }))}>{proposal.extraction_status === "verified" ? "Source reviewed" : "Confirm source reviewed"}</button>
              </article>
            ))}
            {workspace.proposals.length > 0 && <button type="button" className="reviewTextButton" onClick={() => proposalInputRef.current?.click()}>Add another proposal</button>}
          </section>

          <section className="reviewSection">
            <div className="reviewSectionHeading"><div><span className="reviewEyebrow">Follow-up</span><h2>Who owes what next</h2></div></div>
            <ReviewItems items={commitments} saving={saving} onToggle={(item) => void run(() => updateWealthReviewItem(item.id, { status: item.status === "done" ? "open" : "done" }))} />
            <div className="reviewCommitmentComposer">
              <input value={commitment} onChange={(event) => setCommitment(event.target.value)} placeholder="Add a commitment" aria-label="Review commitment" />
              <select value={commitmentOwner} onChange={(event) => setCommitmentOwner(event.target.value as typeof commitmentOwner)} aria-label="Commitment owner"><option value="client">Me</option><option value="adviser">Adviser</option><option value="shared">Shared</option></select>
              <button type="button" disabled={!commitment.trim() || saving} onClick={addCommitment}><Icon name="plus" size={16} aria-label="Add commitment" /></button>
            </div>
          </section>
        </aside>
      </div>
      {error && <p className="reviewError" role="alert">{error}</p>}
    </section>
  );
}


function ReviewItems({
  items,
  saving,
  onToggle,
  onExamine,
}: {
  items: WealthReviewItem[];
  saving: boolean;
  onToggle: (item: WealthReviewItem) => void;
  onExamine?: (item: WealthReviewItem) => void;
}) {
  if (!items.length) return null;
  return (
    <div className="reviewItemList">
      {items.map((item) => (
        <div key={item.id} className={`reviewItem${item.status === "done" ? " is-done" : ""}`}>
          <button type="button" className="reviewCheck" disabled={saving} onClick={() => onToggle(item)} aria-label={item.status === "done" ? `Reopen ${item.title}` : `Complete ${item.title}`}><span /></button>
          <div><strong>{item.title}</strong>{item.detail && <p>{item.detail}</p>}<small>{item.item_type === "commitment" ? `${item.owner_role === "client" ? "You" : item.owner_role === "adviser" ? "Adviser" : "Shared"}${item.due_at ? ` · ${readableDate(item.due_at)}` : ""}` : item.status === "discussed" ? "Discussed" : null}</small></div>
          {onExamine && item.source_ref && <button type="button" className="reviewTextButton" onClick={() => onExamine(item)}>Examine</button>}
        </div>
      ))}
    </div>
  );
}
