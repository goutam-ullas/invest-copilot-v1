# Vendored frontier artifacts

Byte-for-byte copies of three research outputs from `docs/fund/`, kept here
because the deployed image is built from `services/api/` and cannot reach the
repository root. Without them the frontier returns `artifacts_unavailable` in
production — which is what it did, correctly, on the first deploy.

`docs/fund/` remains the source of truth. The loader prefers it when present
and falls back to these copies, so development reads the originals and only
production reads the vendored ones.

**If a research artifact is revised, re-copy it here.** A stale copy would
serve figures that no longer match the artifact they claim to come from, and
nothing would fail to say so. There is a test that compares the two.
