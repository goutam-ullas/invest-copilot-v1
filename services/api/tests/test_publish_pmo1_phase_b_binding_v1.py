from __future__ import annotations

import pytest

from app.fund_policy import pmo1_phase_b_binding_publisher_v1 as publisher
from scripts import publish_pmo1_phase_b_binding_v1 as script


def test_all_production_activation_constants_remain_none() -> None:
    assert publisher.PUBLICATION_ACTIVATION_SHA256 is None
    assert publisher.PUBLICATION_ACCEPTANCE_PATH is None
    assert publisher.PUBLICATION_ACCEPTANCE_SHA256 is None


def test_launcher_rejects_before_any_filesystem_access(monkeypatch) -> None:
    touched = False

    def forbidden(*_args, **_kwargs):
        nonlocal touched
        touched = True
        raise AssertionError("filesystem access occurred")

    for name in ("open", "stat", "lstat", "access", "listdir"):
        monkeypatch.setattr(publisher.os, name, forbidden)
    with pytest.raises(publisher.BindingPublisherError, match="not authorized"):
        script.main()
    assert touched is False


def test_launcher_accepts_no_arguments_or_environment_activation(monkeypatch) -> None:
    monkeypatch.setenv("PUBLICATION_ACTIVATION_SHA256", "a" * 64)
    with pytest.raises(TypeError):
        script.main("a" * 64)  # type: ignore[call-arg]
    with pytest.raises(publisher.BindingPublisherError, match="not authorized"):
        script.main()
