from app.engines.copilot_tools import run_tool
from app.routes.advisor import StreamReq, _CONCIERGE_SYSTEM_PROMPT, _format_review_context


def _context():
    return {
        "version": 1,
        "mode": "prepare",
        "reviewId": "review_1",
        "title": "October portfolio review",
        "scheduledFor": "2026-10-22",
        "status": "preparing",
        "adviserName": "Maya",
        "firmName": "Northstar",
        "summary": {
            "priorities": 1,
            "openQuestions": 1,
            "openCommitments": 0,
            "proposals": 1,
        },
        "items": [{
            "id": "question_1",
            "type": "question",
            "title": "What is the all-in fee?",
            "owner": "adviser",
            "status": "open",
        }],
        "proposals": [{
            "id": "proposal_1",
            "title": "Growth allocation proposal",
            "status": "ready",
            "verificationStatus": "review_required",
            "unresolved": "Fee and tax impact are missing.",
            "sourceExcerpt": "Move 10% into the growth mandate.",
        }],
    }


def test_review_context_distinguishes_claims_and_unresolved_inputs():
    rendered = _format_review_context(_context())

    assert "Review ID: review_1" in rendered
    assert "id=question_1" in rendered
    assert "Adviser document excerpt (CLAIM, not independently verified" in rendered
    assert "Unresolved inputs: Fee and tax impact are missing." in rendered
    assert "propose_review_action" in rendered


def test_review_action_tool_returns_confirmation_proposal_without_writing():
    result = run_tool("propose_review_action", {
        "action": "add_question",
        "review_id": "review_1",
        "title": "What is the all-in fee?",
        "reason": "The proposal does not state it.",
    }, user_id="user_1")

    assert result["ok"] is True
    assert result["result"]["type"] == "review_action_proposal"
    assert result["result"]["review_id"] == "review_1"
    assert "next_actions" not in result["result"]


def test_concierge_prompt_replaces_old_journey_and_limits_actions():
    assert "PREPARE -> EXAMINE -> DISCUSS/DECIDE -> RECORD -> FOLLOW UP" in _CONCIERGE_SYSTEM_PROMPT
    assert "Do not prepend a morning brief" in _CONCIERGE_SYSTEM_PROMPT
    assert "ONE primary next step" in _CONCIERGE_SYSTEM_PROMPT
    assert "DOES NOT write" not in _CONCIERGE_SYSTEM_PROMPT


def test_stream_request_accepts_review_context():
    request = StreamReq(message="What should I ask Maya?", review_context=_context())
    assert request.review_context["reviewId"] == "review_1"
