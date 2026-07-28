"""QV v2 blend helper — the QV+NSI seat weighting (quality/value/nsi). Pure, no DB. See app/evals/qv_pod.py."""
from app.evals import qv_pod as qp


def test_blend_z_weighted_average():
    r = {"_z_quality": 1.0, "_z_value": -1.0, "_z_nsi": 2.0}
    # 0.425*1 + 0.425*(-1) + 0.15*2 = 0.30, over full weight 1.0
    assert abs(qp._blend_z(r, qp.QV2_WEIGHTS) - 0.30) < 1e-9


def test_blend_z_renormalizes_over_finite_components():
    # nsi missing -> renormalize over quality+value only (0.425 each -> 0.5/0.5)
    r = {"_z_quality": 2.0, "_z_value": 0.0, "_z_nsi": None}
    assert abs(qp._blend_z(r, qp.QV2_WEIGHTS) - 1.0) < 1e-9


def test_blend_z_none_when_no_component():
    assert qp._blend_z({"_z_quality": None, "_z_value": None, "_z_nsi": None}, qp.QV2_WEIGHTS) is None


def test_blend_z_ignores_nonfinite():
    r = {"_z_quality": float("inf"), "_z_value": 1.0, "_z_nsi": 1.0}
    # inf quality dropped -> value+nsi renormalized (0.425/0.15) -> (1*0.425 + 1*0.15)/0.575 = 1.0
    assert abs(qp._blend_z(r, qp.QV2_WEIGHTS) - 1.0) < 1e-9


def test_weights_sum_and_membership():
    facs = dict(qp.QV2_WEIGHTS)
    assert abs(sum(facs.values()) - 1.0) < 1e-9
    assert facs["nsi"] == 0.15 and facs["quality"] == 0.425 and facs["value"] == 0.425
