import hashlib
import json
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_PATH = (
    REPO_ROOT
    / "docs"
    / "fund"
    / "strategic-policy-existing-data-coverage-matrix-v1-2026-08-09.json"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact() -> dict:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def test_coverage_matrix_bindings_match_exact_bytes() -> None:
    artifact = _artifact()

    for binding in artifact["bindings"].values():
        path = REPO_ROOT / binding["path"]
        assert path.is_file()
        assert _sha256(path) == binding["sha256"]


def test_all_six_sleeves_are_present_once() -> None:
    sleeves = _artifact()["sleeves"]
    ids = [sleeve["sleeve_id"] for sleeve in sleeves]

    assert ids == [
        "cash_EUR_overnight",
        "global_equity",
        "nominal_EUR_government_bonds",
        "EUR_inflation_linked_bonds",
        "physical_gold",
        "broad_commodities",
    ]
    assert len(ids) == len(set(ids)) == 6


def test_matrix_is_metadata_only_and_opens_no_authority() -> None:
    artifact = _artifact()

    assert all(value is False for value in artifact["controls"].values())
    assert all(value is False for value in artifact["authority"].values())
    assert artifact["next_step"].startswith("construct_SP2_results_blind")
