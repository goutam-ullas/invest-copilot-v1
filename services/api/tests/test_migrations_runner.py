from __future__ import annotations

from pathlib import Path

from scripts import migrate


class _DummyConn:
    def execute(self, *args, **kwargs):
        return []


class _DummyBegin:
    def __enter__(self):
        return _DummyConn()

    def __exit__(self, exc_type, exc, tb):
        return False


class _DummyEngine:
    def begin(self):
        return _DummyBegin()

    def connect(self):
        return _DummyBegin().__enter__()


def test_apply_migrations_sorted_and_idempotent(monkeypatch, tmp_path: Path):
    mdir = tmp_path / "migrations"
    mdir.mkdir(parents=True)
    (mdir / "0002_two.sql").write_text("SELECT 2;")
    (mdir / "0001_one.sql").write_text("SELECT 1;")

    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", mdir)
    monkeypatch.setattr(migrate, "get_engine", lambda: _DummyEngine())

    applied: set[str] = set()

    def fake_applied_versions():
        return set(applied)

    monkeypatch.setattr(migrate, "_applied_versions", fake_applied_versions)

    out1 = migrate.apply_migrations()
    assert out1 == ["0001_one", "0002_two"]

    applied.update(out1)
    out2 = migrate.apply_migrations()
    assert out2 == []
