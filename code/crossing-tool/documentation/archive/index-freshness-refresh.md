# R2b - Completed index freshness-metadata conversion

> Historical record only, not current engineering instructions. Consult only when explicitly investigating historical implementation decisions; do not execute archived procedures. Current authority: [AGENTS.md](../../AGENTS.md), [engineering guide](../engineering-guide.md) and [roadmap](../development-roadmap.md).

Production freshness-metadata refresh is operator-confirmed completed.
The conversion established equivalence using existing committed dependency
evidence and preserved vocabulary/statistics contents and generation timestamps.
The assistant did not access production or execute the refresh.

R2c removed the one-time refresh functions, old-token reconstruction, source-stamp
comparison and conversion-only tests. This page records the completed procedure;
there is no replacement conversion mechanism or dual-token acceptance.

Ordinary index consumption uses the permanent
[dependency contract](../engineering-guide.md#v31r2b-vocabulary-and-cached-summary-reads).
Missing, invalid or stale indexes are not implicitly rebuilt. When an actual
dependency or normalization rule changes, use the existing explicit commands:

```bash
crossing index vocabulary --media movie --family all --force
crossing index vocabulary --media gameplay --family all --force
crossing index stats --force
```

Rebuild only the affected family/scope, then statistics if necessary. These are
source-consuming operations with their existing integrity responsibilities,
not R2c production actions.
