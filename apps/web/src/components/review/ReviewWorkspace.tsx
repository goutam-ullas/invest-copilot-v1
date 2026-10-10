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
  type WealthReview,
  type WealthReviewWorkspace,
} from "@/lib/client";
import type { WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";
import { useAuth } from "@/providers/AuthProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import {
  buildReviewAssistantContext,
  type ReviewAssistantContext,
} from "@/lib/reviewAssistantContext";


type Props = {
  candidates: WorkspaceDecisionCandidate[];
  mode?: "prepare" | "followup";
  onExamine: (candidate: WorkspaceDecisionCandidate) => void;
  onAskDawo?: (prompt: string) => void;
  onAssistantContextChange?: (context: ReviewAssistantContext | null) => void;
};

type ReviewProfile = {
  management_style: "advised" | "hybrid" | "self_directed";
  adviser_name: string;
  firm_name: string;
  next_review_at: string;
  review_cadence: "monthly" | "quarterly" | "semiannual" | "annual" | "as_needed";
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

export function ReviewWorkspace({ candidates, mode = "prepare", onExamine, onAskDawo, onAssistantContextChange }: Props) {
  const { displayCurrency } = useAuth();
  const [workspace, setWorkspace] = React.useState<WealthReviewWorkspace | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [question, setQuestion] = React.useState("");
  const [commitment, setCommitment] = React.useState("");
  const [commitmentOwner, setCommitmentOwner] = React.useState<"client" | "adviser" | "shared">("client");
  const [commitmentDueAt, setCommitmentDueAt] = React.useState("");
  const [meetingNotes, setMeetingNotes] = React.useState("");
  const [outcome, setOutcome] = React.useState("");
  const [notesSaveState, setNotesSaveState] = React.useState<"idle" | "pending" | "saving" | "saved" | "error">("idle");
  const [editingDetails, setEditingDetails] = React.useState(false);
  const [profile, setProfile] = React.useState<ReviewProfile>({
    management_style: "advised",
    adviser_name: "",
    firm_name: "",
    next_review_at: "",
    review_cadence: "quarterly",
  });
  const proposalInputRef = React.useRef<HTMLInputElement>(null);
  const notesDirtyRef = React.useRef(false);
  const loadedReviewRef = React.useRef<string | null>(null);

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
      const nextReviewId = next.active_review?.id ?? null;
      if (loadedReviewRef.current !== nextReviewId || !notesDirtyRef.current) {
        setMeetingNotes(next.active_review?.meeting_notes || "");
        setOutcome(next.active_review?.outcome_summary || "");
        notesDirtyRef.current = false;
        setNotesSaveState("idle");
      }
      loadedReviewRef.current = nextReviewId;
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  React.useEffect(() => { void load(); }, [load]);

  React.useEffect(() => {
    const refresh = () => { void load(); };
    window.addEventListener("wealth-review-updated", refresh);
    return () => window.removeEventListener("wealth-review-updated", refresh);
  }, [load]);

  React.useEffect(() => {
    onAssistantContextChange?.(buildReviewAssistantContext(workspace, mode));
    return () => onAssistantContextChange?.(null);
  }, [mode, onAssistantContextChange, workspace]);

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
  const openAgendaItems = [...priorities, ...questions].filter((item) => !["discussed", "done", "deferred"].includes(item.status));
  const unresolvedProposals = (workspace?.proposals ?? []).filter((proposal) => (
    proposal.extraction_status !== "verified" || Boolean(proposal.unresolved_notes?.trim())
  ));
  const hasAgenda = priorities.length + questions.length > 0;
  const canComplete = Boolean(outcome.trim()) && openAgendaItems.length === 0 && unresolvedProposals.length === 0;

  React.useEffect(() => {
    if (!active || !notesDirtyRef.current) return;
    const timer = window.setTimeout(async () => {
      setNotesSaveState("saving");
      try {
        await updateWealthReview(active.id, { meeting_notes: meetingNotes, outcome_summary: outcome });
        notesDirtyRef.current = false;
        setNotesSaveState("saved");
      } catch (err) {
        setError(errorMessage(err));
        setNotesSaveState("error");
      }
    }, 900);
    return () => window.clearTimeout(timer);
  }, [active, meetingNotes, outcome]);

  React.useEffect(() => {
    const warnBeforeLeaving = (event: BeforeUnloadEvent) => {
      if (!notesDirtyRef.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warnBeforeLeaving);
    return () => window.removeEventListener("beforeunload", warnBeforeLeaving);
  }, []);

  const run = async (task: () => Promise<unknown>): Promise<boolean> => {
    setSaving(true);
    setError(null);
    try {
      await task();
      await load();
      return true;
    } catch (err) {
      setError(errorMessage(err));
      return false;
    } finally {
      setSaving(false);
    }
  };

  const saveSetup = () => run(async () => {
    await saveWealthRelationship({
      ...profile,
      next_review_at: profile.next_review_at || null,
      base_currency: displayCurrency,
    });
    await createWealthReview({
      title: nextReviewTitle(profile.next_review_at),
      scheduled_for: profile.next_review_at || null,
    });
    trackEvent("wealth_review_started", { management_style: profile.management_style, has_adviser: Boolean(profile.adviser_name) });
  });

  const saveDetails = async () => {
    const ok = await run(async () => {
      await saveWealthRelationship({
        ...profile,
        next_review_at: profile.next_review_at || null,
        base_currency: workspace?.relationship?.base_currency || displayCurrency,
      });
      if (active) {
        await updateWealthReview(active.id, {
          title: nextReviewTitle(profile.next_review_at),
          scheduled_for: profile.next_review_at || null,
        });
      }
    });
    if (ok) setEditingDetails(false);
  };

  const startNextReview = () => run(async () => {
    await saveWealthRelationship({
      ...profile,
      next_review_at: profile.next_review_at || null,
      base_currency: workspace?.relationship?.base_currency || displayCurrency,
    });
    await createWealthReview({
      title: nextReviewTitle(profile.next_review_at),
      scheduled_for: profile.next_review_at || null,
    });
    trackEvent("wealth_review_started", { source: "completed_review" });
  });

  const addQuestion = () => {
    if (!active || !question.trim()) return;
    const title = question.trim();
    void (async () => {
      const ok = await run(async () => {
      await addWealthReviewItem(active.id, { item_type: "question", title });
      trackEvent("wealth_review_question_added", { review_id: active.id });
      });
      if (ok) setQuestion("");
    })();
  };

  const addCommitment = () => {
    if (!active || !commitment.trim()) return;
    const title = commitment.trim();
    void (async () => {
      const ok = await run(async () => {
      await addWealthReviewItem(active.id, {
        item_type: "commitment",
        title,
        owner_role: commitmentOwner,
        due_at: commitmentDueAt || null,
      });
      trackEvent("wealth_review_commitment_added", { review_id: active.id, owner: commitmentOwner });
      });
      if (ok) {
        setCommitment("");
        setCommitmentDueAt("");
      }
    })();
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

  const saveNotes = async () => {
    if (!active) return;
    const ok = await run(() => updateWealthReview(active.id, {
      meeting_notes: meetingNotes,
      outcome_summary: outcome,
      status: active.status === "preparing" ? "held" : active.status,
    }));
    if (ok) {
      notesDirtyRef.current = false;
      setNotesSaveState("saved");
    }
  };

  const completeReview = async () => {
    if (!active || !canComplete) return;
    const ok = await run(async () => {
      await updateWealthReview(active.id, {
        meeting_notes: meetingNotes,
        outcome_summary: outcome,
        status: "complete",
      });
      trackEvent("wealth_review_completed", { review_id: active.id, commitments: commitments.length });
    });
    if (ok) {
      notesDirtyRef.current = false;
      setNotesSaveState("saved");
    }
  };

  if (loading) {
    return <div className="reviewWorkspace reviewWorkspaceLoading">Loading your review…</div>;
  }

  if (!workspace?.relationship) {
    return (
      <section className="reviewWorkspace reviewSetup" aria-labelledby="review-setup-title">
        <div className="reviewSetupIntro">
          <span className="reviewEyebrow">Your client-owned review</span>
          <h1 id="review-setup-title">Build the brief for your next wealth review.</h1>
          <p>Bring Dawo&apos;s priorities, your questions, and your adviser&apos;s proposal into one record that stays useful after the conversation.</p>
        </div>
        <div className="reviewSetupForm">
          <ReviewProfileFields profile={profile} onChange={setProfile} />
          <button type="button" className="reviewPrimary" disabled={saving} onClick={saveSetup}>{saving ? "Building…" : "Build my review brief"}</button>
          {error && <p className="reviewError" role="alert">{error}</p>}
        </div>
      </section>
    );
  }

  if (mode === "followup") {
    return (
      <section className="reviewWorkspace reviewFollowup" aria-labelledby="review-followup-title">
        <div className="reviewSectionHeading">
          <div><span className="reviewEyebrow">After the review</span><h2 id="review-followup-title">{followup ? `What still needs to happen from ${followup.title}` : "No follow-up yet"}</h2></div>
          <span className="reviewStatus">{commitments.filter((item) => item.status !== "done").length} open</span>
        </div>
        <ReviewItems items={commitments} saving={saving} onToggle={(item) => void run(() => updateWealthReviewItem(item.id, { status: item.status === "done" ? "open" : "done" }))} />
        {!commitments.length && <p className="reviewQuiet">No open commitments remain from the latest wealth review.</p>}
      </section>
    );
  }

  if (!active) {
    return (
      <section className="reviewWorkspace reviewEmpty">
        <span className="reviewEyebrow">Review complete</span>
        <h1>Your record is preserved.</h1>
        <p>{workspace.recent_reviews[0]?.outcome_summary || "Start the next review when another conversation is on the horizon."}</p>
        <div className="reviewNextReview">
          <label><span>Next review</span><input type="date" value={profile.next_review_at} onChange={(event) => setProfile((value) => ({ ...value, next_review_at: event.target.value }))} /></label>
          <button type="button" className="reviewPrimary" disabled={saving} onClick={startNextReview}>{saving ? "Starting…" : "Start next wealth review"}</button>
        </div>
        <ReviewHistory reviews={workspace.recent_reviews} />
        {error && <p className="reviewError" role="alert">{error}</p>}
      </section>
    );
  }

  return (
    <section className="reviewWorkspace" aria-labelledby="review-workspace-title">
      <header className="reviewHero">
        <div>
          <span className="reviewEyebrow">{active.status === "ready" ? "Agenda ready" : "Next portfolio review"}</span>
          <h1 id="review-workspace-title">{active.title}</h1>
          <p>{workspace.relationship.adviser_name || workspace.relationship.firm_name
            ? `With ${[workspace.relationship.adviser_name, workspace.relationship.firm_name].filter(Boolean).join(" · ")}`
            : "Your client-owned review"}</p>
          <button type="button" className="reviewTextButton" onClick={() => setEditingDetails((value) => !value)}>{editingDetails ? "Close details" : "Edit review details"}</button>
        </div>
        <div className="reviewHeroAction">
          <time>{readableDate(active.scheduled_for)}</time>
          <button
            type="button"
            className="reviewPrimary"
            disabled={saving || !hasAgenda}
            onClick={() => void run(() => updateWealthReview(active.id, { status: active.status === "ready" ? "preparing" : "ready" }))}
          >
            {active.status === "ready" ? "Reopen agenda" : "Mark agenda ready"}
          </button>
        </div>
      </header>

      {editingDetails && (
        <div className="reviewSetupForm reviewInlineDetails">
          <ReviewProfileFields profile={profile} onChange={setProfile} />
          <button type="button" className="reviewPrimary" disabled={saving} onClick={() => void saveDetails()}>{saving ? "Saving…" : "Save details"}</button>
        </div>
      )}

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
            <ReviewItems
              items={[...priorities, ...questions]}
              saving={saving}
              doneStatus="discussed"
              onToggle={(item) => void run(() => updateWealthReviewItem(item.id, { status: ["discussed", "deferred"].includes(item.status) ? "open" : "discussed" }))}
              onDefer={(item) => void run(() => updateWealthReviewItem(item.id, { status: item.status === "deferred" ? "open" : "deferred" }))}
              canExamine={(item) => candidates.some((value) => value.id === item.source_ref)}
              onExamine={(item) => {
              const candidate = candidates.find((value) => value.id === item.source_ref);
              if (candidate) onExamine(candidate);
              }}
            />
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
                      <button type="button" disabled={added || saving} onClick={() => addPriority(candidate)}>{added ? "In next review" : "Add to review"}</button>
                    </div>
                  </article>
                );
              })}
              {!candidates.length && <p className="reviewQuiet">Connect a portfolio to bring Dawo&apos;s ranked priorities into this review.</p>}
            </div>
          </section>

          <section className="reviewSection">
            <div className="reviewSectionHeading"><div><span className="reviewEyebrow">Meeting record</span><h2>What was said and decided</h2></div></div>
            <label className="reviewTextarea"><span>Notes</span><textarea value={meetingNotes} onChange={(event) => { setMeetingNotes(event.target.value); notesDirtyRef.current = true; setNotesSaveState("pending"); }} placeholder="Capture the important explanation, assumption, or disagreement." /></label>
            <label className="reviewTextarea"><span>Outcome</span><textarea value={outcome} onChange={(event) => { setOutcome(event.target.value); notesDirtyRef.current = true; setNotesSaveState("pending"); }} placeholder="What did you agree, defer, or decide not to change?" /></label>
            <div className="reviewRecordStatus" aria-live="polite">
              {notesSaveState === "saving" ? "Saving…" : notesSaveState === "saved" ? "Saved" : notesSaveState === "error" ? "Not saved" : notesSaveState === "pending" ? "Autosaves shortly" : ""}
            </div>
            {!canComplete && (
              <p className="reviewCompletionGuide">
                {!outcome.trim() ? "Write the outcome" : null}
                {!outcome.trim() && (openAgendaItems.length > 0 || unresolvedProposals.length > 0) ? " · " : null}
                {openAgendaItems.length > 0 ? `Discuss or defer ${openAgendaItems.length} agenda item${openAgendaItems.length === 1 ? "" : "s"}` : null}
                {openAgendaItems.length > 0 && unresolvedProposals.length > 0 ? " · " : null}
                {unresolvedProposals.length > 0 ? `Resolve ${unresolvedProposals.length} proposal${unresolvedProposals.length === 1 ? "" : "s"}` : null}
              </p>
            )}
            <div className="reviewRecordActions">
              <button type="button" className="reviewSecondary" disabled={saving} onClick={() => void saveNotes()}>Save now</button>
              <button type="button" className="reviewPrimary" disabled={saving || !canComplete} onClick={() => void completeReview()}>Save review and follow-up</button>
            </div>
          </section>
        </div>

        <aside className="reviewSideColumn">
          <section className="reviewSection reviewProposalSection">
            <div className="reviewSectionHeading"><div><span className="reviewEyebrow">Adviser proposal</span><h2>Examine before you compare</h2></div></div>
            <input ref={proposalInputRef} type="file" accept=".pdf,.csv,.xlsx,.docx,.md,.txt" hidden onChange={(event) => void handleProposal(event)} />
            {!workspace.proposals.length ? (
              <button type="button" className="reviewUpload" disabled={saving} onClick={() => proposalInputRef.current?.click()}><Icon name="document" size={20} /><strong>Add adviser proposal</strong><span>PDF, spreadsheet, Word, or text</span></button>
            ) : workspace.proposals.map((proposal) => (
              <article className="reviewProposal" key={proposal.id}>
                <div className="reviewProposalTitle"><Icon name="document" size={17} /><strong>{proposal.title}</strong></div>
                <span>{proposal.source_filename || "Pasted proposal"}</span>
                {proposal.unresolved_notes
                  ? <p className="reviewProposalUnresolved"><strong>Still to confirm:</strong> {proposal.unresolved_notes}</p>
                  : <p>{proposal.extraction_status === "verified" ? "Source text and required inputs are confirmed." : "Review the extracted assumptions before comparison."}</p>}
                {proposal.source_text && <details className="reviewProposalPreview"><summary>Read extracted source</summary><p>{proposal.source_text}</p></details>}
                {onAskDawo && <button type="button" className="reviewTextButton" onClick={() => onAskDawo(`Help me examine this adviser proposal against my portfolio and review agenda. Separate what the document states from what still needs confirmation. Do not recommend a transaction.\n\n${askContext}`)}>Examine with Dawo</button>}
                {proposal.extraction_status !== "verified" ? (
                  <button type="button" className="reviewSecondary" disabled={saving} onClick={() => void run(() => updateWealthProposal(proposal.id, {
                    extraction_status: "verified",
                    status: proposal.unresolved_notes?.trim() ? "draft" : "ready",
                  }))}>Confirm source text</button>
                ) : proposal.unresolved_notes?.trim() ? (
                  <button type="button" className="reviewSecondary" disabled={saving} onClick={() => void run(() => updateWealthProposal(proposal.id, { status: "ready", unresolved_notes: "" }))}>Mark inputs resolved</button>
                ) : <span className="reviewVerified">Verified</span>}
              </article>
            ))}
            {workspace.proposals.length > 0 && <button type="button" className="reviewTextButton" onClick={() => proposalInputRef.current?.click()}>Add another proposal</button>}
            <p className="reviewQuiet">Dawo examines the proposal and its portfolio consequences, not the adviser.</p>
          </section>

          <section className="reviewSection">
            <div className="reviewSectionHeading"><div><span className="reviewEyebrow">Follow-up</span><h2>Who owes what next</h2></div></div>
            <ReviewItems items={commitments} saving={saving} onToggle={(item) => void run(() => updateWealthReviewItem(item.id, { status: item.status === "done" ? "open" : "done" }))} />
            <div className="reviewCommitmentComposer">
              <input value={commitment} onChange={(event) => setCommitment(event.target.value)} placeholder="Add a commitment" aria-label="Review commitment" />
              <select value={commitmentOwner} onChange={(event) => setCommitmentOwner(event.target.value as typeof commitmentOwner)} aria-label="Commitment owner"><option value="client">Me</option><option value="adviser">Adviser</option><option value="shared">Shared</option></select>
              <input type="date" value={commitmentDueAt} onChange={(event) => setCommitmentDueAt(event.target.value)} aria-label="Commitment due date" />
              <button type="button" disabled={!commitment.trim() || saving} onClick={addCommitment}><Icon name="plus" size={16} aria-label="Add commitment" /></button>
            </div>
          </section>
        </aside>
      </div>
      <ReviewHistory reviews={workspace.recent_reviews} />
      {error && <p className="reviewError" role="alert">{error}</p>}
    </section>
  );
}


function ReviewItems({
  items,
  saving,
  onToggle,
  onExamine,
  canExamine,
  onDefer,
  doneStatus = "done",
}: {
  items: WealthReviewItem[];
  saving: boolean;
  onToggle: (item: WealthReviewItem) => void;
  onExamine?: (item: WealthReviewItem) => void;
  canExamine?: (item: WealthReviewItem) => boolean;
  onDefer?: (item: WealthReviewItem) => void;
  doneStatus?: "done" | "discussed";
}) {
  if (!items.length) return null;
  return (
    <div className="reviewItemList">
      {items.map((item) => {
        const isDone = item.status === doneStatus || item.status === "done" || item.status === "deferred";
        const isExaminable = Boolean(onExamine && item.source_ref && (canExamine?.(item) ?? true));
        return (
          <div key={item.id} className={`reviewItem${isDone ? " is-done" : ""}`}>
            <button type="button" className="reviewCheck" disabled={saving} onClick={() => onToggle(item)} aria-label={isDone ? `Reopen ${item.title}` : doneStatus === "discussed" ? `Mark discussed: ${item.title}` : `Complete ${item.title}`}><span /></button>
            <div><strong>{item.title}</strong>{item.detail && <p>{item.detail}</p>}<small>{item.item_type === "commitment" ? `${item.owner_role === "client" ? "You" : item.owner_role === "adviser" ? "Adviser" : "Shared"}${item.due_at ? ` · ${readableDate(item.due_at)}` : " · No due date"}` : item.status === "discussed" ? "Discussed" : item.status === "deferred" ? "Deferred" : null}</small></div>
            <div className="reviewItemActions">
              {isExaminable && <button type="button" className="reviewTextButton" onClick={() => onExamine?.(item)}>Examine</button>}
              {onExamine && item.source_ref && !isExaminable && <small>Priority changed</small>}
              {onDefer && <button type="button" className="reviewTextButton" disabled={saving} onClick={() => onDefer(item)}>{item.status === "deferred" ? "Reopen" : "Defer"}</button>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ReviewProfileFields({
  profile,
  onChange,
}: {
  profile: ReviewProfile;
  onChange: React.Dispatch<React.SetStateAction<ReviewProfile>>;
}) {
  return (
    <>
      <label>
        <span>How you manage</span>
        <select value={profile.management_style} onChange={(event) => onChange((value) => ({ ...value, management_style: event.target.value as ReviewProfile["management_style"] }))}>
          <option value="advised">With a wealth manager</option>
          <option value="hybrid">Together with a wealth manager</option>
          <option value="self_directed">Mostly myself</option>
        </select>
      </label>
      <label><span>Adviser</span><input value={profile.adviser_name} onChange={(event) => onChange((value) => ({ ...value, adviser_name: event.target.value }))} placeholder="Name" /></label>
      <label><span>Firm</span><input value={profile.firm_name} onChange={(event) => onChange((value) => ({ ...value, firm_name: event.target.value }))} placeholder="Firm name" /></label>
      <label><span>Next review</span><input type="date" value={profile.next_review_at} onChange={(event) => onChange((value) => ({ ...value, next_review_at: event.target.value }))} /></label>
      <label>
        <span>Cadence</span>
        <select value={profile.review_cadence} onChange={(event) => onChange((value) => ({ ...value, review_cadence: event.target.value as ReviewProfile["review_cadence"] }))}>
          <option value="quarterly">Quarterly</option>
          <option value="semiannual">Twice a year</option>
          <option value="annual">Annually</option>
          <option value="monthly">Monthly</option>
          <option value="as_needed">As needed</option>
        </select>
      </label>
    </>
  );
}

function ReviewHistory({ reviews }: { reviews: WealthReview[] }) {
  if (!reviews.length) return null;
  return (
    <details className="reviewHistory">
      <summary>Past reviews <span>{reviews.length}</span></summary>
      <div>
        {reviews.map((review) => (
          <article key={review.id}>
            <strong>{review.title}</strong>
            <time>{readableDate(review.completed_at || review.updated_at)}</time>
            {review.outcome_summary && <p>{review.outcome_summary}</p>}
          </article>
        ))}
      </div>
    </details>
  );
}
