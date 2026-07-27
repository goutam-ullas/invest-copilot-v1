"""Country-rotation pod (1G) — pure helpers, no DB. See app/evals/country_rotation_pod.py.

The pod reuses rotation_pod's tested scoring/weighting on a country-ETF universe; these lock the universe
sanity and the L/S weight construction on that universe.
"""
from app.evals import country_rotation_pod as crp


def test_universe_is_sane():
    assert len(crp.COUNTRY_ETFS) >= 2 * crp.TOP_K          # enough countries to form a top-k/bottom-k book
    assert len(set(crp.COUNTRY_ETFS)) == len(crp.COUNTRY_ETFS)  # no dupes
    assert crp.COUNTRY_MODEL_VERSION == "country_rotation:v1"


def test_ls_weights_dollar_neutral_gross_one():
    # synthetic cross-country scores -> long top-k / short bottom-k, gross 1, net ~0
    scores = {etf: i for i, etf in enumerate(crp.COUNTRY_ETFS)}   # strictly increasing rank
    w = crp._rotation_weights(scores, top_k=crp.TOP_K)
    assert w, "weights produced"
    assert abs(sum(w.values())) < 1e-9                      # dollar-neutral
    assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9  # gross 1
    # the highest-scored countries are long, lowest are short
    assert w[crp.COUNTRY_ETFS[-1]] > 0 and w[crp.COUNTRY_ETFS[0]] < 0
