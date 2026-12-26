# Open source release readiness

The source is licensed under MIT. This checklist tracks repository-level work
that should be completed before making a public release or inviting broad
contributions.

- [ ] Review tracked files and Git history for credentials, personal or client
  financial data, production exports, and private research artifacts.
- [ ] Remove or replace `services/api/test_cols.db` with a reproducible,
  synthetic fixture if it is needed by tests.
- [ ] Review account and broker CSV fixtures to confirm they are synthetic and
  safe to redistribute.
- [ ] Review research data, generated reports, and documentation for source
  terms and redistribution rights; remove material that cannot be published.
- [ ] Review deployment workflows and configuration for live app names,
  production behavior, and assumptions that should not run for forks.
- [ ] Audit all Git history, not only the current checkout, for credentials and
  private data. Removing a value in a later commit does not erase it from public
  history; rotate any credential that was ever committed and rewrite history
  before release if required.
- [ ] Confirm third-party assets, patches, datasets, and copied code carry
  compatible licenses and required notices.
- [ ] Add a dependency license inventory and document required provider API
  credentials for local development.
- [ ] Update setup instructions to describe supported local development paths
  and clearly mark features that require paid or licensed providers.

The MIT license applies to project-authored code and documentation. It does not
grant rights to third-party datasets, provider services, trademarks, or other
materials whose terms are separate.
