# Hand-off log - #258 MODEL benchmark references

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/258-feat-model-benchmark/spec.md (on branch
feat/model-benchmark, its first commit).
Scrutinize especially:
- The D5 coincide/dedup semantics: benchmark ref identical to a tickers
  constituent collapses to one column. Check every consumer that reads
  `model.benchmark_ticker.ticker` as a column name (Simulation, Analytics,
  Presentation/Excel) for assumptions that the benchmark column is distinct
  from traded columns; also check the alloc/dump surfaces.
- The D4 deletion of the unconditional benchmark line from
  `_reserved_reference_names`: confirm `real_names` truly covers every
  real-benchmark collision case today, and that no existing test or behavior
  depends on the deleted entry.
- The D6 orchestrator changes against the actual #245 code paths: the
  composite trigger, `_fetch_composite_prices` iteration order,
  `source_frequencies`/`live_indexes` bookkeeping for the benchmark ref, and
  whether the memo-cache key needs no change for the benchmark case.
- The D7 coverage-row extension: `_composite_coverage_rows` shape and whether
  emitting a benchmark row breaks any coverage-warning consumer or test.
- D2 uniform host frequency: confirm `validate_model_references`'s existing
  flow already produces this behavior for benchmark-only refs, or whether the
  placement rewrite (D1) accidentally short-circuits it.
- The `[ADM-MB]` sample: `MODEL|TDM` must resolve across the frozen-example
  catalog (configs/tdm.ini [TDM]) with the repo's default config_dir, and the
  imposed-window run must be viable from ADM's start_date.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.
