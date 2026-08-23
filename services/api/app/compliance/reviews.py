"""The review register — one place that knows what has actually been signed off.

Four external reviews gate this product: a tax review of the section 1291
computation, securities counsel in two jurisdictions, a share-class verification
for the workbench universe, and a data-licence disposition for the century
evidence. Each was previously expressed as its own scattered flag, which made it
impossible to answer the only question that matters — *what are we currently
relying on that nobody has checked?*

Every review here has three possible states, and the distinction between the
last two is the point:

- ``PENDING``  — not done; the gated feature refuses.
- ``ASSUMED``  — the owner has instructed us to proceed as though it were done.
  The feature runs, and every surface it touches says so out loud.
- ``SIGNED``   — a named professional has signed off, recorded here with the
  date and scope of what they actually reviewed.

``ASSUMED`` is deliberately not silent. A product that cannot tell the
difference between "a professional confirmed this" and "we decided to proceed"
will eventually present the second as the first, and the people this is built
for are precisely the ones who would be harmed by that. So an assumed review
carries its own disclosure string, and any response derived from it is labelled.

An assumption also does not invent facts. Where a review would have supplied
*data* — the missing quarterly interest rates being the live example — assuming
it changes the authorisation, not the arithmetic. The engine still refuses to
price what it cannot compute.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

PENDING = "pending"
ASSUMED = "assumed"
SIGNED = "signed"

VALID_STATES = frozenset({PENDING, ASSUMED, SIGNED})


@dataclass(frozen=True)
class Review:
    key: str
    title: str
    reviewer_type: str
    unblocks: tuple[str, ...]
    state: str = PENDING
    signed_by: str | None = None
    signed_on: str | None = None
    scope: str | None = None
    notes: str = ""

    def is_cleared(self) -> bool:
        """Whether the gated feature may run at all."""
        return self.state in (ASSUMED, SIGNED)

    def disclosure(self) -> str | None:
        """What a user must be told about the basis for this output."""
        if self.state == SIGNED:
            return None
        if self.state == ASSUMED:
            return (
                f"{self.title} has not been completed by a qualified "
                f"{self.reviewer_type}. This output is provided on the owner's "
                "instruction to proceed, and should not be relied on as reviewed."
            )
        return f"{self.title} is outstanding; this feature is unavailable."


def _state_from_env(key: str, default: str) -> str:
    raw = os.getenv(f"REVIEW_{key.upper()}", default).strip().lower()
    return raw if raw in VALID_STATES else default


# ---------------------------------------------------------------------------
# The register.
#
# Default state is read from the environment so a deployment can be moved from
# assumed to signed without a code change, but the default in code is the
# honest one: nothing is signed.
# ---------------------------------------------------------------------------
REGISTER: dict[str, Review] = {
    "pfic_tax": Review(
        key="pfic_tax",
        title="Tax review of the section 1291 computation and its rate tables",
        reviewer_type="US tax professional (CPA, EA or tax attorney)",
        unblocks=("pfic_calculator",),
        state=_state_from_env("pfic_tax", PENDING),
        notes=(
            "Clearing this authorises the calculator to serve. It does not supply "
            "the 66 missing quarterly section 6621 rates: the engine still refuses "
            "any holding whose period they cover."
        ),
    ),
    "us_securities": Review(
        key="us_securities",
        title="US securities counsel opinion on the diagnostic",
        reviewer_type="US securities lawyer",
        unblocks=("diagnostic_us",),
        state=_state_from_env("us_securities", PENDING),
        notes=(
            "Question: does a personalised cross-border tax and position "
            "diagnostic, sold for a fixed fee alongside an impersonal library, "
            "avoid being an investment adviser under the 1940 Act?"
        ),
    ),
    "india_securities": Review(
        key="india_securities",
        title="Indian counsel opinion on advising NRIs",
        reviewer_type="Indian securities lawyer",
        unblocks=("diagnostic_india_assets",),
        state=_state_from_env("india_securities", PENDING),
        notes=(
            "SEBI's exemption for offshore clients expressly does not reach NRIs "
            "and PIOs, so a diagnostic touching Indian holdings needs a view on "
            "whether it falls outside 'investment advice'."
        ),
    ),
    "uk_counsel": Review(
        key="uk_counsel",
        title="UK counsel opinion on the diagnostic",
        reviewer_type="UK financial services lawyer",
        unblocks=("diagnostic_uk",),
        state=_state_from_env("uk_counsel", PENDING),
        notes=(
            "Two questions, not one: whether the diagnostic stays outside advising "
            "on investments under RAO Article 53, and separately whether anything "
            "in it is a financial promotion under s.21 FSMA, which bites even when "
            "something is not advice."
        ),
    ),
    "nl_counsel": Review(
        key="nl_counsel",
        title="Dutch counsel opinion on the diagnostic",
        reviewer_type="Dutch financial services lawyer (AFM perimeter)",
        unblocks=("diagnostic_nl",),
        state=_state_from_env("nl_counsel", PENDING),
        notes=(
            "MiFID II's trigger is a personal recommendation on a specific "
            "financial instrument. The diagnostic names no instrument, which is "
            "the narrowest of the four perimeters -- but narrowest is not none."
        ),
    ),
    "share_class": Review(
        key="share_class",
        title="Share-class verification for the workbench universe",
        reviewer_type="operations check against each fund's KID or factsheet",
        unblocks=("workbench_universe",),
        state=_state_from_env("share_class", PENDING),
        notes=(
            "Per-instrument, not blanket. Admission remains an explicit act with a "
            "cited source even when this review is cleared."
        ),
    ),
    "data_licence": Review(
        key="data_licence",
        title="Commercial licence disposition for the century datasets",
        reviewer_type="counsel or vendor contract",
        unblocks=("library_frontier_figures", "workbench_century_stress"),
        state=_state_from_env("data_licence", PENDING),
        notes=(
            "Covers JST Macrohistory, the AQR data library and Ken French. The "
            "modern tier (Polygon, FRED, ECB, AMFI) is already clear and is not "
            "gated by this."
        ),
    ),
}


def get(key: str) -> Review:
    review = REGISTER.get(key)
    if review is None:
        raise KeyError(f"unknown review: {key}")
    return review


def is_cleared(key: str) -> bool:
    """Whether the feature gated by ``key`` may run."""
    try:
        return get(key).is_cleared()
    except KeyError:
        return False


def disclosures(*keys: str) -> list[str]:
    """Every disclosure a response touching these reviews must carry."""
    out: list[str] = []
    for key in keys:
        try:
            message = get(key).disclosure()
        except KeyError:
            continue
        if message:
            out.append(message)
    return out


def basis(*keys: str) -> dict:
    """Machine-readable statement of what a response rests on.

    Attached to every gated payload so a caller — and the interface — can always
    tell whether it is looking at reviewed work.
    """
    states = {}
    for key in keys:
        try:
            review = get(key)
        except KeyError:
            continue
        states[key] = {
            "state": review.state,
            "signed_by": review.signed_by,
            "signed_on": review.signed_on,
        }
    return {
        "reviews": states,
        "fully_signed": all(v["state"] == SIGNED for v in states.values()) if states else False,
        "disclosures": disclosures(*keys),
    }


def outstanding() -> list[Review]:
    """Every review not yet signed, worst first. Drives the register document."""
    order = {PENDING: 0, ASSUMED: 1, SIGNED: 2}
    return sorted(
        (r for r in REGISTER.values() if r.state != SIGNED),
        key=lambda r: (order[r.state], r.key),
    )


def summary() -> dict:
    """Whole-register status, for an ops endpoint or a status page."""
    return {
        "signed": [r.key for r in REGISTER.values() if r.state == SIGNED],
        "assumed": [r.key for r in REGISTER.values() if r.state == ASSUMED],
        "pending": [r.key for r in REGISTER.values() if r.state == PENDING],
        "all_signed": all(r.state == SIGNED for r in REGISTER.values()),
    }
