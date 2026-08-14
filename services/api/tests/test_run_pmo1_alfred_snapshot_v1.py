from pathlib import Path

import pytest

from scripts import run_pmo1_alfred_snapshot_v1 as runner


def test_write_once_is_canonical_and_refuses_overwrite(tmp_path: Path):
    output = tmp_path / "private" / "manifest.json"
    runner.write_once(output, b'{"a":1}\n')
    assert output.read_bytes() == b'{"a":1}\n'
    assert output.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        runner.write_once(output, b'{"a":2}\n')
    assert not list(output.parent.glob(".*.tmp-*"))
