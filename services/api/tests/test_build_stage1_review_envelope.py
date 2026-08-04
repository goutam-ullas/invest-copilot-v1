import hashlib
import json

from scripts.build_stage1_review_envelope import _load


def test_envelope_loader_hashes_exact_serialized_bytes(tmp_path):
    path = tmp_path / "artifact.json"
    path.write_text(json.dumps({"value": 1}) + "\n", encoding="utf-8")

    payload, digest = _load(path)

    assert payload == {"value": 1}
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
