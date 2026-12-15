# Hand-off log - #346 `tassall --publish`: a static site of linked HTML reports

Append-only. Newest entry at the end.

## Spec-review request #1 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

1. **The parallel path (D6, D13).** Report pages are written inside
   `_execute_loaded_run`, so under `--workers N` they are written by spawned
   workers into one shared build folder. Check that `SiteRequest` is picklable
   under spawn, that growing `RunTask` by one element is the right seam (and
   every place that builds or unpacks the tuple is covered), that concurrent
   writers cannot collide given the pre-run file-name check, and that
   `report_file` reaches the parent on the returned record.
2. **Reusing the Excel builders (D7).** The spec says `web.py` gets every table
   from `format_effective_window`, `build_summary_row`,
   `build_annual_hub_table`, `build_monthly_hub_table`, `build_metrics_table`,
   `build_allocation_table` and `build_parameters_table`. Confirm each is
   callable without workbook state and returns what D9 needs. Note where a
   builder returns non-numeric placeholders (for example `"N/A"` in
   `build_metrics_table`) that the JSON rules in D12 must survive. Confirm the
   one new public period-table builder can replace the private path inside
   `_build_monthly_hub_layout` without changing any workbook output.
3. **The display-only rule (D7) against D8 and D9.** Go section by section and
   flag anything the page is asked to show that no builder or contract field
   provides, since that would force arithmetic into `web.py` or `site.js`. In
   particular: the monthly grid for an `ME` model (is exactly one period per
   calendar month guaranteed, including the first and last partial periods?),
   the "Offense and defense" CAGR and max drawdown from `universe_metrics`, the
   open holding on the "Where it stands now" card, and the lede's start-year
   comparison when `start_date` strings carry asterisk decoration.
4. **`Model.title` from the INI `name:` key (D11).** Check for any conflict
   with how the model store treats raw keys, `[DEFAULT]` inheritance, the
   existing `--set name=...` rejection and its message, `_model_field_types`
   making a new `str` field settable, verify mode, and any test that
   enumerates or classifies `Model` fields.
5. **Pre-run checks on summary names (D3).** The checks run before hydration
   using `spec.display_name or section_name`. Confirm that always equals the
   `RunSummaryRecord.model_name` the run later produces (section-name casing,
   the file-folded display name for a section present in two files), and that
   `published_names` therefore matches what a `MODEL|` constituent names.
6. **The "compared" rule (D9).** The spec treats an `ASSET` model whose single
   traded ticker equals the benchmark ticker as its own benchmark. Check that
   against how the unified frames key the model, the benchmark and the per-asset
   column when they are the same ticker, and say whether the rule is right or
   needs a different test.
7. **Owned folders and the copy (D4, D5).** Look for any path where publish
   could delete or overwrite outside a marked folder: a destination inside the
   build folder or the reverse, the output folder itself configured as the
   destination, case-insensitive name clashes on Windows, a reserved name in the
   pages folder, an interrupted first copy. Say whether "marker copied first"
   is enough.
8. **The `[publish]` loader (D2).** Check the rules against the conventions in
   `config.py`, and estimate how many tests construct `AppConfig` directly and
   need the new field.
9. **Flag interactions (D1, D3, D5).** `--publish` with the Excel flags and
   their auto-open behaviour, with big-batch mode at 50 or more runs, and with
   `--dry-run`. Check that an exit status of 1 on a failed model fits how
   `main()` ends today and does not skip the summary block or the auto-open.
10. **Package data (D12).** Confirm the `pyproject.toml` package-data approach
    and `importlib.resources` work for this repo's editable install and pass
    strict mypy.
11. **Size and sequencing.** Say whether the five tiers are the right cut, and
    whether the xenon budget in `presentation/cli.py` and `orchestrator.py` is
    realistic as specified or needs the publish flow moved elsewhere.
12. **Claims about current behaviour.** The spec states as fact that
    `trades_report` exists only for monthly tactical models, that the Excel
    presenter already receives `Model`, that `name:` is ignored by the engine
    today, and that `--all` resolves 11 models at the engine root. Verify each.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #1 (Codex, 2026-12-14)

Reviewed draft v1 on `feat/publish-html-site`. Findings in order of impact:

1. **The proposed engine default makes the clean first publish impossible (D2/D5).** The actual engine-root `--all --dry-run` resolved 11 models. Hydrating them showed that both `Universe-Demo` and `Universe-Demo-EW` end on 2003-12-31 (`configs/universe-demo.ini`). Applying the proposed override to Universe-Demo produced a start of 2008-07-01 with that same end. There are no live periods. ADM's documented start is genuine, but it does not establish a common window across this catalog. Drop the engine-wide start override and describe the differing windows, or choose an explicit catalog/window policy that works for both historical demos and ADM. Keep the engine acceptance check on the actual resolved set and assert exit 0 and a report for each record. A shared requested start alone also cannot guarantee identical effective windows or end dates.

2. **The copy can destroy caller-owned inputs (D3-D5/D10).** Checking only build versus destination misses `pages = "output/site/source"`: preparing a marked build deletes the source before wrapping it. Putting the build beneath the pages tree can copy the growing site into itself. A destination containing the pages tree can prune the source. Check all three resolved roots pairwise for equality and ancestry before mutation, including case and existing aliases on Windows. Destination equal to `output_dir` is already an ancestor of the build and must fail even when marked. A marker on a root also does not confine an in-place write through an existing symlink, junction or hard-linked destination file. Specify how to reject or safely replace such entries, require a regular marker, and recheck ownership and containment immediately before destructive work. Test an outside sentinel surviving a refusal. Include top-level reserved names with mixed case, a directory named `index.html`, case-colliding extra pages on a case-sensitive source, Windows device names such as `CON.html` and overlong report components.

3. **First-copy and retry semantics need a decision (D3-D5).** Creating a missing destination in preflight changes it even on dry-run or model failure. Use a non-mutating best-effort reachability check and create only on successful publish. Reconcile stale file/directory type changes before copying descendants (`guide` as a file on one run, directory on the next, and vice versa). Copying the marker first makes an interrupted first transfer recognizable on retry. It cannot make an in-place transfer atomic or guarantee the Drive stays available after preflight. Specify a nonzero status and accurate console message on copy failure, preserve the completed local site, and test interruption followed by a successful retry. Reserve the "left untouched" promise for a skipped copy.

4. **Workers lack the information to construct a working report shell (D6/D10/D13).** Identical `SiteRequest(build_dir, run_label, published_names)` values can require either `../index.html` or `../models.html` for Models and different Home/extra-page navigation. The prototype even hardcodes the latter in its report breadcrumb. Discover pages in parent preflight, pass an ordered tuple of labels and site-relative hrefs (or finish the shell in the parent), and use the same navigation for the shell and breadcrumb. Test actual hrefs from a nested report with no pages, with extras only, and with a caller index plus extras. Handle extra filenames containing URL-significant characters as path components. Give wrapped pages an explicit pass-through script behavior: the prototype's unknown-kind fallback renders the models UI. Clarify that the offline-resource guarantee applies to shipped/generated content, or validate caller HTML if that guarantee also covers verbatim trusted fragments.

5. **Resolved, named and successfully published models are different sets (D3/D8/D9).** For successful runs, `_build_run_specs` counts section names case-insensitively and folds the filename into ambiguous display names. `load_section` keeps the canonical section spelling and `_build_summary_record` uses the same display-name fallback. On hydration failure, however, `_run_one_spec` falls back to the encoded `spec.model_name` (e.g. `configs/a.ini:Core`) for an unambiguous section. Carry the resolved summary name through the publish failure path. Also, `_parse_model_reference` retains the reference spelling, while `resolve_reference` resolves bare names case-insensitively and rejects ambiguity. A valid `MODEL|core` will miss an exact lookup for `Core`. Map references to their unique resolved section and canonical href for links and pins. Keep the explicit exact-match policy for the trading list. Finally a standalone constituent can fail even if its portfolio run succeeds: a pre-run name does not guarantee a report exists. Finalize links against successful records or provide another explicit working local target. Test different-case, ambiguous, excluded and failed constituents, including on the local partial site. Write each report to completion before exposing its final filename.

6. **Membership portfolios do not have fixed weights (D8/D9/D13).** The hydrated `Universe-Demo-EW` has seven union tickers and `portfolio_config.weights == []` by design (`model_store.py::_parse_portfolio_config`). Zipping them yields no parts, or raises with strict zip. Apply the configured-weight card and constituent pairing only to fixed-weight portfolios. Specify a membership-mode caption or omit the card, without calculating weights in Presentation or identifying all historical members as current holdings. Cover this case separately from the fixed MODEL blend and ordinary fixed portfolio.

7. **Define missing and mixed display values section by section (D7-D9/D12).**
   - The seven named Excel builders are callable without a workbook. Use `COL_KEY_MODEL` and the bare benchmark ticker for series, pass `annual_inflation`, `active_annual_returns` and `active_period_returns` explicitly, and match periods/years by index. The active differences come from Analytics' shared observations, which may cover fewer periods than either annual summary. The annual and monthly builders and summary row already perform their documented grouping/formatting. Reuse them. The new model period builder can wrap the existing ticker/possession resolvers and `build_monthly_hub_table`; preserve spoke handling, optional columns, the None case, column coordinates and reserved chart spacing in `_build_monthly_hub_layout`.
   - The `ME` grid is feasible. Tactical scores and buy-and-hold trading indices are resampled onto a single ME label per bucket, and Simulation clips that period index. Partial first/last months do not add a second row. Use one cell per *available* label, leave missing cells blank, take year totals from the annual table, and test a partial end plus clipped start. Define labels for supported MS and quarterly frequencies as well as D/B and anchored weeks. The prototype's weekly/otherwise-monthly switch is insufficient.
   - The allocation table has marker/separator rows and uses display labels Offensive/Defensive. Universe metrics are keyed by the lowercase contract constants and Analytics skips a hypothetical with fewer than two valid observations. Keep held-period statistics and show unavailable CAGR/max drawdown as blank. Sort the asset subset globally for "most-held first"; the builder groups assets by universe first.
   - The monthly tactical gate is confirmed: `_compute_gated_trades_report` requires TAA config, nonempty indicator universes and ME. Current signal comes from terminal decisions, whereas the open episode requires valid terminal *held* allocations. Handle a signal with no open trade, no signal, awaiting data, and multi-slot holdings. The trade already carries number, duration, weights, returns and partial as-of. Use these directly. For self-benchmark ASSET, D9's traded ticker equality is appropriate: Simulation writes `model` separately, inserts the benchmark at its ticker, then skips an already present per-asset key. Test an ASSET with a different section name and the same traded/benchmark ticker, plus a benchmark-status model compared with a different ticker.
   - The summary tiles, growth/drawdowns, active bars, trade context and D8 metrics all have upstream values. Use the scored records' `end_balance` and nullable `score`. Keep the asterisk in displayed dates but extract the four-digit start year *after* removing the leading asterisk, only from successful dated rows. Specify the all-failed lede and test two dates in the same year, one decorated. The D8 model/chip counts are UI counts. D9's Settings item count has no corresponding value in the parameter rows, which contain formatted strings and some integers. Shorten long text and expose the full value, or explicitly define counts only for typed collections. A long description containing commas is not a list.
   - Metric groups, empty strings, ISO dates and literal `N/A` coexist with numbers and missing data. Normalize scalar types and non-finite numbers recursively before strict JSON encoding. Do not coerce placeholders to zero. Check nulls in chart/heat-map inputs and missing Score sorting both ways. Safely inserting text into the embedded JSON must be paired with text-safe rendering by the script.

8. **Define title inheritance and override failure timing (D2/D11).** Model Store builds identity from the section and currently ignores the INI `name` annotation. A stripped `raw.get("name", "")` on the SectionProxy inherits the file and global DEFAULT cascade. State that policy and test inherited title, section override and explicit blank. `_model_field_types` uses `get_type_hints(Model)`, so the CLI parses title as a string. Adding it only to `non_overridable_fields` yields the generic unknown-field error at application time; name has its own tested identity/rename message. Give title an annotation-specific diagnostic and preserve the name diagnostic. Distinguish grammar/type errors in `_collect_base_overrides` from semantic override failures during hydration/application; if forbidden global publish keys must fail preflight, check them there. Verify baselines are raw metadata plus fixed comparison fields and need no new title field. No exhaustive Model-field classification test was found. A frozen defaulted PublishConfig fits the loader, and the only direct AppConfig constructors found were the two in config.py, zero in tests. Reuse the table/unknown-key conventions, with publish-specific paths in error messages. Test ordinary mode with a well-typed publish override containing bad model grammar.

9. **Batch wiring, gates and acceptance (D1/D5/D6/D12).** A top-level frozen SiteRequest of paths, strings and tuples is spawn-picklable. Extend the RunTask alias, parallel list construction, worker unpack/forward and serial call, through `_run_one_spec` to `_execute_loaded_run`. Tests in `tests/test_orchestrator.py` construct the old tuple in the contended-worker, worker-forwarding and pickle tests. The existing ordered (record, workbook paths) return and parent scoring preserve a site-relative string on the record. Keep HTML out of the workbook path list. With safe prechecked unique report names and parent-owned shared assets there is no inter-worker report collision. Test a real two-worker CSV batch for parent records matching readable reports, with one worker-side render failure and intact sibling pages.
   - Publish should use all-target workbook behavior: suppress per-model opens, keep explicit and automatic summary opens. At 50 runs `run_batch` enables the summary workbook and `_print_summary_block` already suppresses the inline table. Test 49/50, plus a failed model opening the local front page exactly once. Normal `main()` returns None, while verify already uses `sys.exit(1)`. Exit 1 for a failed publish after building, reporting and requesting the open. Handle no resolved models before preflight. Keep dry-run free of writes, model runs and opens.
   - Setuptools already discovers packages under src. Package-relative `site_assets/*` on `tassall.presentation` and typed `importlib.resources.files(...).joinpath(...).read_bytes()` work with the proposed layout, without treating a Traversable as a filesystem Path. Verify every required asset, including the binary ICO, from a built wheel installed outside the checkout as well as editable mode. The future code still needs strict mypy. Payload-only tests cannot detect a broken tab, incorrect pin order after sorting or a hardcoded relative link; add these interactions to the owner's file-URL browser pass or cover them in a browser smoke test.
   - The five tiers are viable after the inputs and failure contracts above are settled. Measured Radon complexity today is 9 each for `main` and `_validate_main_args`, 7 for `run_batch` and the parallel dispatcher, and 4 for `_execute_loaded_run`. Delegate publish flag validation and mode execution, keep filesystem assembly outside the CLI, and reuse the existing batch execution options. The CI thresholds also include max-modules B and max-average A. No Analytics, Simulation or hosted application changes are needed for these corrections.

NO-GO

## Spec-review request #2 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

This is a RE-REVIEW of draft v2, to confirm that review #1 folded cleanly. The
spec's "Review log" section at the end lists the disposition of each of your
nine findings. Check each fold against the code, and check that the fixes did
not open new gaps:

1. **Finding 1 (engine start date).** The engine's `tassall.toml` now gets no
   `[publish]` table (D2), and the acceptance run is the actual resolved set
   with exit 0 and a report per record. Confirm nothing else in the spec still
   assumes a common window at the engine root.
2. **Findings 2 and 3 (folders and copy).** D3's three-root overlap check, D4's
   regular-file marker and "links are never followed" rule, and D5's copy
   steps, copy-failure status and retry claim. Say whether the hard-link rule
   (more than one link means remove before writing) and the read-only
   reachability check are implementable as written on Windows, and whether
   anything destructive can still happen before a check that should have
   stopped it.
3. **Finding 4 (navigation).** `SiteRequest` now carries `navigation` and
   `models_href` (D13), computed in the parent before the run (D10). Confirm a
   worker has everything it needs for the shell and the breadcrumb, and that
   restricting wrapped page file names to `[A-Za-z0-9._-]+` removes the
   encoding problem.
4. **Finding 5 (names).** D3 step 3 sets `RunSpec.display_name` on every
   publish spec. Confirm that leaves successful `model_name` values, run ids,
   log labels and workbook file names unchanged, and fixes the failure path.
   Check the case-insensitive reference lookup in D13 against
   `resolve_reference`, and the placeholder-page rule in D6.
5. **Finding 6 (membership portfolios).** The fixed-weight test in D9 and the
   `constituents` rule in D13.
6. **Finding 7 (display values).** The builder-call rules in D7, the grid rule
   in D9, the normalisation rules in D12. One deliberate change beyond your
   finding: the period label for any frequency other than `ME`, `W-*`, `D` and
   `B` is the generic "Period", with no special case for other aliases. Say if
   a supported frequency needs its own label.
7. **Finding 8 (title and overrides).** D11's inheritance policy (same cascade
   as `notes`) and D2's three failure stages for `[publish] set`.
8. **Finding 9 and the two declined parts.** The wiring list in D6, the wheel
   check in Acceptance, and the two items the Review log declines (the 49/50
   threshold test and an automated browser test). If you think either decline
   leaves a real risk uncovered, say which risk.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #2 (Codex, 2026-12-14)

Reviewed draft v2 at `a32b88d` on `feat/publish-html-site`. The engine-window, worker navigation, failure-placeholder and membership-portfolio changes address their original cases. Four corrections remain before implementation.

1. **Blocker - enforce the no-follow rule at the roots and at the extra-page source (D3-D5, D10).** The three-way resolved-path check handles ordinary equal, parent and child layouts. It does not establish that a path is safe to traverse. For example, if `output/site` itself is a junction to a different marked directory, resolving it and testing ownership accepts the target. Deleting its children then cleans that other directory. Likewise, an ordinary pages root can contain a subdirectory junction into the build or destination: the roots pass every overlap check, but the recursive extra-entry copy can read back into the site it is building. Specify non-following inspection of configured roots and their traversal paths before enumerating or clearing them, and a policy for source-side links at every depth (simplest: reject them in read-only preflight). Repeat the relevant root/overlap checks before clearing the build as well as before copying. D5's proposed two-argument `publish_site(build_dir, destination)` cannot recheck the pages root without receiving it or a validated plan. Test a root junction and a nested source junction with outside sentinels. These checks can use local paths and need no Drive fixture.

2. **Blocker - make the Windows ownership and retry rules executable (D4/D5).** The read-only nearest-existing-ancestor check is feasible; stop at the drive/UNC anchor if none exists. It establishes directory reachability only. Write access, free space and later Drive availability are properly left to copy-time error handling. The hard-link rule is also feasible, but obtain the count from a fresh path-level `lstat` of a regular file. On this Windows Python 3.12 checkout, `Path("pyproject.toml").lstat().st_nlink` was 1 and `DirEntry.stat(follow_symlinks=False).st_nlink` was 0 for the same file. Allow in-place writes only for a confirmed single link; replace the entry safely or fail when the count cannot be established. Add a hard-linked destination file with an outside sibling as a test: the sibling must retain its original bytes. Treat the ownership marker specially. V2 accepts a regular hard-linked marker, then step 3 removes a multiply linked entry before recreating it. An interruption in that gap leaves a nonempty unmarked destination, which the promised retry must refuse. Preserve an existing valid marker throughout the copy (skip it in the ordinary copy loop), reject a multiply linked marker before mutation, or replace it atomically. Exercise the chosen rule. Also prune only *stale* empty directories so an empty caller-supplied directory present in the build survives the copy.

3. **Blocker - validate the complete Windows filename (D3/D4).** The sanitizer preserves internal dots. A section named `CON.notes` survives the specified whole-stem device test and produces `CON.notes.html`, which Windows reserves. The same happens with `LPT1.returns.html`. I verified both using the target interpreter's `PureWindowsPath.is_reserved()` without opening either path. Check the completed basename using Windows device rules on every host, including the portion before its first dot. Test both names and a valid dotted neighbor. This belongs in preflight: a worker render failure would send the parent back to the same unusable path to write its placeholder.

4. **Blocker - resolve constituent links by the store's identity (D8/D9/D13).** Exact and different-case bare section references work with the revised rule, and ambiguous bare references fail hydration. But `resolve_reference` delegates to the full target grammar. With the tracked fixtures, `MODEL|baa-test.ini` passed `ModelStore.validate_model_references` on a portfolio and resolved to `configs/test/baa-test.ini`, section `BAA-Aggressive-Test`. That section is in the non-excluded set. A comparison between the literal ticker `baa-test.ini` and the published summary names misses both its report link and its trading pin. Preserve the original spelling for display. Have the CLI/orchestrator supply the published identity or href from the resolved (file, section) pair for links and pins. Keep resolution out of Presentation. Add the single-section filename case alongside different-case, excluded and failed sleeves. The placeholder scheme itself works once a link identifies the right model.

Other folds checked:

- **Engine window (finding 1).** D2, the file list, and Acceptance all leave the engine TOML alone. No live requirement assumes a common engine window. The two demos end in 2003 and ADM's July 2008 start is documented as the earliest fully clean window. Tighten the explanatory claim that *any* common start gives some model no periods: the evidence establishes that the proposed 2008 start is after the demos end and that an earlier start need not give all models clean, comparable coverage. The acceptance run over the actual resolved set is appropriate.
- **Navigation and run names (findings 4/5).** The ordered navigation tuple, `models_href`, and known report depth give workers the shell and breadcrumb; the allowed ASCII characters are URL-unreserved. Specify that a caller's `INDEX.HTML` is emitted as canonical `index.html` when treated as Home so the front-page open also works on a case-sensitive filesystem. Publish-only assignment of the canonical or already-folded `display_name` preserves success summaries. Loaded-run logs and run IDs use `config.name`; workbook filenames use the run ID. Load-failure records now receive the intended name, and the pre-hydration failure debug label changes accordingly. Same-directory temporary writes, parent-written placeholders and empty failed-record `report_file` fit the existing error path.
- **Membership and display (findings 6/7).** Nonempty configured weights with matching arity select fixed portfolios; membership portfolios correctly omit the card and have empty constituents. The D7 builder inputs, index joins, optional active series, open-holding handling and universe-stat fallbacks fit the current contracts. The generic "Period Returns" label is accurate for MS and quarterly aliases. Bare W is normalized to W-FRI; no additional label is required. Preserve the actual terminal ME label whenever it exists, even if it represents a partial month. A mid-year fixture alone does not exercise that case. Recursive normalization plus strict JSON and text-safe rendering cover numeric and textual values; include explicit nulls for pandas missing sentinels if encountered.
- **Title and overrides (finding 8).** SectionProxy supplies the stated defaults cascade and explicit blank override, as it does for notes. The dedicated title rejection preserves the existing name diagnostic and verify fields. Loader type checks, publish-time grammar/non-overridable checks, and per-model semantic failures are compatible with the existing parser and orchestrator. For strict typing, adapt the config tuple to the list accepted by `_collect_base_overrides`, or widen that helper to a read-only sequence.
- **Batch and acceptance (finding 9).** D6 covers serial and spawn wiring, ordered parent records and the existing tuple fixtures. The scratch wheel install and resource read exercise the non-editable distribution. The declined threshold test is covered by existing tests at and immediately below `BIG_SWEEP_THRESHOLD`, plus the new publish open-flag checks. The owner's file-URL browser pass covers the interaction risk; explicitly include missing Score sorting last in both directions there, since JSON alone cannot exercise the JavaScript comparator. Neither declined test requires a new dependency or blocks this feature.

NO-GO

## Spec-review request #3 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

This is a RE-REVIEW of draft v3, to confirm that review #2 folded cleanly. The
spec's "Review log" section lists the disposition of each of your four
blockers and the smaller points. Check each fold against the code, and check
that the fixes did not open new gaps:

1. **Blocker 1 (links at the roots and in the pages source).** D4 now defines
   a link (`Path.is_symlink()` or `Path.is_junction()`). D3 refuses a root that
   is itself a link, D10 refuses a link at any depth in the pages folder, and
   the three root checks are one function that runs before the run, before the
   build folder is cleared (D4) and before the copy (D5, which now receives the
   pages folder). Confirm this closes the root-junction and nested-junction
   cases, and that the order of the pre-run checks never lists or reads a
   folder before its root has been checked.
2. **Blocker 2 (ownership and retry).** D5: the link count is a fresh
   `os.lstat(path).st_nlink`; an existing marker is never rewritten, replaced
   or removed; a marker with more than one hard link is not a valid marker
   (D4); only stale directories are removed; reachability stops at the drive or
   UNC anchor (D3). Confirm the retry claim now holds for an interruption at
   any point.
3. **One part of blocker 2 is declined, with evidence: please check the
   reasoning.** You asked for in-place overwrite only on a confirmed single
   link, failing when the count cannot be established. On the owner's Google
   Drive volume (`G:`, reported by `GetVolumeInformationW` as FAT32 without
   hard-link support) `os.lstat(path).st_nlink` is 0 for every file. Your rule
   would refuse that destination or delete and recreate every file on it. The
   spec removes before writing only when the count is greater than 1. Say
   whether a count of 0 can ever hide a second link on a filesystem that
   supports hard links.
4. **Blocker 3 (device names).** D4 tests the part of the completed file name
   before its first dot, on every host, and D10 applies the same rule to a
   wrapped page's file name. Confirm no reserved name survives the sanitiser
   (trailing dots and spaces, `CONIN$`, superscript digits).
5. **Blocker 4 (constituent identity).** D13: `SiteRequest.published` carries
   (file key, section key, summary name) per spec; a new `Constituent`
   contract carries the reference as spelled, the weight and the published
   summary name; one orchestrator helper resolves each `MODEL` reference with
   `resolve_reference` and looks it up; `web.py` does no matching. Confirm the
   file key and section key match in a spawned worker and the parent, that
   `constituents` being empty outside a publish breaks nothing, and that the
   helper fits in `_execute_loaded_run` within the complexity limit. Note the
   spec says `MODEL|file.ini:SECTION` cannot load because
   `_is_safe_excel_name` forbids the colon; say if that is wrong.
6. **Smaller points.** The reworded engine-window paragraph (D2), `INDEX.HTML`
   written as `index.html` (D10), the partial last month in the grid (D9),
   `None` / `pd.NA` / `pd.NaT` to `null` (D12), and the missing-Score sort
   moved from the payload tests to the owner's browser pass.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #3 (Codex, 2026-12-14)

Reviewed draft v3 at `f843532` on `feat/publish-html-site`. Three corrections remain.

1. **D3/D4/D10 - validate paths before discovering pages.** D3 step 4 discovers the pages and builds navigation; step 5 performs the root checks. Discovering pages already lists the pages root. This contradicts the ordered checklist immediately below it. Make discovery part of the validated pages walk: check all roots first, then collect entries and navigation in the same no-follow walk. Check for a link before using `exists()` so a dangling link is refused too. The new checks cover a junction at the root itself and a nested junction encountered during preflight. They still miss a junction in a root's parent path: for example, when `output_dir` is a junction, `output_dir/site` can be an ordinary marked directory reached through that junction. Repeating a leaf-only check before clearing still permits that deletion. Check existing path components before traversing them, or explicitly define a trusted ancestor boundary. Use the same no-follow rule when reading caller pages after the batch, since a nested entry can change after preflight. Acceptance should show zero discovery calls for a refused pages root, an intact sentinel for a linked build parent, and refusal of a source directory replaced by a link between preflight and assembly.

2. **D5 - keep in-place overwrite for the owner's Drive, but scope the zero-count exception.** I independently queried `G:\` with `GetVolumeInformationW`: it reports FAT32, flags `0x106`, with `FILE_SUPPORTS_HARD_LINKS` clear. Overwriting ordinary files in place there is appropriate. **Yes, a fresh `os.lstat().st_nlink == 0` can conceal a second link on a capable volume.** CPython 3.12.10's Windows slow path falls back to parent-directory attributes after certain access or sharing failures. That conversion zero-initializes the file information, leaves the link count unset, and can return successful metadata for an ordinary file. This follows from the interpreter source; no overwrite experiment was needed. For a zero count, permit in-place overwrite when the actual destination volume is known to lack hard-link support. On a capable or unidentified volume, obtain a reliable count, replace the directory entry without writing through it, or report a copy failure. A positive count above one already has the right handling. Apply the distinction to marker validation as well. Test zero with a known incapable volume and with an unknown/capable volume; the latter must preserve an outside alias. This preserves the Drive behavior without a new package. [CPython Windows stat fallback](https://github.com/python/cpython/blob/v3.12.10/Modules/posixmodule.c#L1723-L1740) and [access/sharing error path](https://github.com/python/cpython/blob/v3.12.10/Modules/posixmodule.c#L1819-L1849). [Windows volume capability flags](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getvolumeinformationw).

3. **D13 - use the canonical section spelling returned by the store for the publish identity.** For ordinary aliases the revised design works: the tracked `baa-test.ini` and `baa-aggressive-test` references both mapped to the published `BAA-Aggressive-Test`. Parent and spawned workers use the same CWD, passed catalog scope and resolved file key. But the proposed `casefold()` can collapse two different resolved sections in the *same* file. I exercised the real store resolver with an in-memory section listing containing `Straße` and `Strasse`. It resolved each independently because its index uses `lower()`. Both D13 keys were `strasse`, while their report filenames were distinct (`Stra-e.html` and `Strasse.html`). A sleeve can therefore link to or pin the wrong model. Use the exact canonical section name on both sides of the published lookup; the store has already resolved input case. Test both identities in one file. The existing constituent result cache also folds the name; a publish lookup does not need to reuse that part of the cache key or change the cache in this issue.

The remaining folds check out:

- **Ownership and retry.** The destination-marker gap from v2 is closed. Before marker creation the destination is absent or empty. Once created, a regular marker survives every reconciliation and pruning step, including file/directory type changes. With the volume and source available again, an interrupted destination copy can be retried at each of those points. An interrupted first marker write may leave partial marker text; under D4's metadata-only ownership test that still permits retry. The claim is about destination copy, not interruption during local build preparation. Stale-only directory pruning and the drive/UNC ancestor stop are consistent.
- **Windows device names.** The completed-basename check catches dotted device forms after sanitization. A trailing space becomes a hyphen that is stripped, trailing dots are stripped and the final extension is fixed. The dollar sign in `CONIN$`/`CONOUT$` and superscript digits in `COM¹`/`LPT³` cannot survive the report sanitizer or the wrapped-page ASCII allowlist. The documented device forms are covered. [Windows filename rules](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file#naming-conventions).
- **Orchestrator wiring.** Constituent resolution belongs in the orchestrator. Frozen records of scalars and tuples cross spawn, and ordinary runs have no existing consumer of the new, default-empty field. Radon reports complexity 4 for `_execute_loaded_run`; one site branch calling the helper fits the limit of 10. A `MODEL|file.ini:SECTION` token indeed cannot load. The first rejection actually happens in `_parse_model_reference` on the colon, before the later Excel-name validator. The filename-only form remains valid.
- **Display and scope.** D2 now accurately explains the engine windows. D10 emits a canonical lowercase index. D9 retains an available partial terminal ME row, with its value tested against the period table. D12 covers all three missing sentinels; handle missingness before calling date formatting on `pd.NaT`. The owner checks missing Score in both sort directions over a file URL. These changes fit the existing layer boundaries and require no browser dependency.

NO-GO

## Spec-review request #4 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

This is a RE-REVIEW of draft v4, to confirm that review #3 folded cleanly. The
spec's "Review log" section lists the disposition of each of your three
findings. Check each fold against the code, and check that the fixes did not
open new gaps:

1. **Finding 1, order and the pages walk.** D3 step 4 now discovers the pages
   inside the pages-folder check, after the root checks. The root link test
   comes before any `exists()` test. D10 defines one no-follow walk, used by
   the pre-run check and again when the pages are written, and D3 step 7 writes
   the pages into the build BEFORE the run. Confirm that nothing lists a folder
   before its root is checked, that the second walk closes the
   changed-after-check case, and that moving the pages ahead of `run_batch`
   conflicts with nothing in D6 (workers write only under `models/`).
2. **Finding 1, the parent path: settled by the alternative you offered.** You
   gave two fixes: check each existing path component, or define a trusted
   ancestor boundary. D4 "Where link checking starts" takes the second: the
   folders above a root are trusted, and link checking applies to the root and
   everything beneath it. The reason is that the marker inside the folder
   actually reached is what permits deleting, the overlap check compares
   resolved paths, and refusing a linked parent would break ordinary setups (an
   output folder junctioned to another disk). So your requested test (an intact
   sentinel under a linked build parent) is replaced by one that pins the
   intended behaviour: a marked `site` folder under a linked `output` is owned
   and is cleared. Say whether the boundary as written leaves any case where
   publish deletes from a folder that carries no marker.
3. **Finding 2, the zero link count.** D5 now has a four-row table. A count of
   0 is overwritten in place only when a volume helper answers "no" to "does
   this volume support hard links" (`GetVolumeInformationW` through `ctypes`,
   `FILE_SUPPORTS_HARD_LINKS`); "yes" and "unknown" remove the entry and write
   a new file. Confirm the helper is implementable with the standard library
   under mypy strict on any host, and that the volume root of a UNC or
   subst-mapped destination is handled.
4. **Finding 2, the marker.** The marker's link-count condition from v3 is
   REMOVED rather than refined: D4 says a marker is a regular file that is not
   a link, and D4/D5 say publish never writes to, replaces or removes an
   existing marker (the build folder now keeps its marker when it is cleared).
   Confirm no path writes through an existing marker.
5. **Finding 3, the section key.** D13 uses the section name exactly as the
   store returned it, on both sides. Confirm `_resolve_targets` in the parent
   and `resolve_reference` in a worker return the same spelling for the same
   section.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #4 (Codex, 2026-12-14)

Reviewed draft v4 at `c5b519b` on `feat/publish-html-site`. The three v3 findings are addressed for the intended Windows layout. One case remains under the cross-platform ownership guarantee.

1. **Blocking - a mounted directory below a marked root can expose unmarked data to deletion (D4/D5).** The trusted-parent rule works as written: a linked `output` may lead to a real `site`, and ownership is checked inside the directory reached. An empty or absent root has no existing contents to delete. The remaining case is below the root. On Linux a stale subdirectory of a marked build or destination can be a bind mount of another directory. Both specified link predicates are false. Clearing the build or recursively pruning the stale directory can remove files in the mounted directory before removal of the mount point itself fails. A marker in the surrounding site therefore does not establish ownership of all the data reached. Keep linked parents supported. For destructive walks, specify refusal before descending across a nested mount; on Linux, a device-number check alone misses same-filesystem bind mounts. A regression test can supply mount information and check an outside sentinel without requiring mount privileges in CI. If mounted descendants are deliberately trusted, state that limitation in the ownership guarantee and usage docs. [Python mount-point semantics](https://docs.python.org/3.12/library/os.path.html#os.path.ismount) and [Linux mount information](https://man7.org/linux/man-pages/man5/proc_pid_mountinfo.5.html).

2. **Page discovery and timing pass (D3/D6/D10).** Among the three site roots, link checks now precede existence checks and directory listings. Catalog discovery earlier in D3 is separate. The second walk addresses the requested case of an entry replaced by a link between preflight and copying. It should start by checking the pages root itself, enforce the same top-level reserved names on both walks, and use the validated page list when wrapping. For example, an index newly added between walks must not silently change a navigation plan already built without Home. Writing caller pages before the batch has no worker dependency. The reserved top-level names keep these outputs separate from worker reports, parent-written assets, and the marker.

3. **Zero-count rule passes (D5).** A guarded, standard-library `ctypes` probe passed strict mypy for both Linux and Windows targets. Read-only calls on this host reported hard-link support on the checkout volume and no support on `G:\` (flags `0x106`). For a UNC path, pass the share root including its trailing backslash. For a SUBST path, use the actual volume root of the resolved path, including mounted-folder resolution where applicable. If the backing volume cannot be established, use the specified unknown branch. The capability applies only to zero counts; counts above one always require replacing the entry, whether the other name is inside or outside the site. UNC and SUBST were checked against API semantics; neither was exercised on a live mapping. [Windows volume-path lookup](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getvolumepathnamew) and [volume-information arguments](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getvolumeinformationw).

4. **Preserving the marker passes (D4/D5).** Build cleanup keeps an existing top-level marker. Destination copy omits it from both reconciliation and pruning. D10 reserves the same name for caller pages. Those rules leave an existing marker untouched even when it is hard-linked. A stronger assertion than unchanged bytes is to use a hard-linked witness and verify that the marker and witness still identify the same file after build preparation and after copy. Create a missing marker exclusively so a marker that appears during creation is never truncated.

5. **Published identity passes (D13).** The parent keeps the section spelling from the store's parsed section list. The worker's bare-name lookup returns the stored pair and single-file expansion returns the parsed spelling as well. I checked a real spawned process against the parent's `_resolve_targets` set: both `baa-test.ini` and `baa-aggressive-test` selected `BAA-Aggressive-Test` using the exact (resolved file, section) key. This also preserves the distinction between `Straße` and `Strasse`. Use two separate blends for that regression fixture: putting both reference spellings in one portfolio's ticker list would trigger the existing case-folded duplicate-ticker check. The publish change requires no modification to the constituent result cache or to Model Store validation.

NO-GO

## Spec-review request #5 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

This is a RE-REVIEW of draft v5, to confirm that review #4 folded cleanly. It
is a narrow round: review #4 had one blocking finding and four passes with
small tightenings. The spec's "Review log" lists each disposition. Please keep
this round to those five items and anything they broke.

1. **Finding 1 (a filesystem mounted inside a marked root): settled by the
   alternative you offered.** You wrote that if mounted descendants are
   deliberately trusted, the limitation should be stated in the ownership
   guarantee and the usage docs. D4 "Known limit" does that, restates the
   guarantee as "publish deletes only inside a marked folder, and never follows
   a symlink or junction", and the Docs section requires `docs/USAGE.md` to
   carry it. No mount detection is added. The reasons are in D4 and the Review
   log: such a mount needs administrator rights, the enclosing folder already
   carries the marker, Windows mounted folders are already caught as junctions,
   and same-filesystem bind-mount detection means parsing Linux mount tables.
   Check that the claim about Windows mounted folders is right
   (`Path.is_junction()` is true for a volume mount point), and that no other
   sentence in the spec still promises more than the restated guarantee.
2. **Finding 2 (second pages walk).** D10: both walks test the pages root
   first and apply the same top-level rules, and the second walk must find
   exactly the wrapped-page list the navigation was built from; a page added
   or removed stops publish before any model runs.
3. **Finding 3 (volume root).** D5: `GetVolumePathNameW` on the resolved
   destination, then `GetVolumeInformationW` on its result, "unknown" on any
   failure; a count above 1 replaces the entry on every volume.
4. **Finding 4 (marker).** D4: a missing marker is created exclusively and an
   existing one is never truncated; the test uses a hard-linked witness and
   `os.path.samefile`.
5. **Finding 5 (fixture).** The case-fold regression uses two separate blends.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #5 (Codex, 2026-12-14)

Reviewed draft v5 at `80e193e` on `feat/publish-html-site`. Two ownership cases need a decision before implementation.

1. **Mounted descendants (D4).** The Linux bind-mount limitation and the required usage text address review #4. The Constraints section points back to D4. Qualify the short guarantee with “at or below the checked root” so it also reads correctly alongside the explicitly trusted linked parents. The Windows claim checks out in source: CPython 3.12 tests the same reparse tag Microsoft assigns to a volume mounted on a folder. One rationale needs a wording correction: Linux allows bind mounts with the relevant capability in a user namespace, which can be available to an ordinary user. The documented limitation applies regardless of who established the mount. [CPython 3.12 junction check](https://github.com/python/cpython/blob/3.12/Lib/ntpath.py#L255-L269), [Microsoft mounted-folder identification](https://learn.microsoft.com/en-us/windows/win32/fileio/determining-whether-a-directory-is-a-volume-mount-point), [Linux user namespaces](https://man7.org/linux/man-pages/man7/user_namespaces.7.html).

2. **Second pages walk passes (D3/D10).** Both walks start with the pages root and apply identical top-level rules. The second compares exact source filenames, including the spelling of the caller's index, against the set used for navigation. The added and removed page tests stop at the observable boundary, before `run_batch`. This fits the existing parent/worker split.

3. **Blocking - a successful UNC lookup can describe the wrong volume (D5, lines 419-426).** Microsoft documents that `GetVolumePathNameW` ignores remote mounted folders and junctions when reporting the share root. A destination reached through a trusted parent on a share can therefore produce two successful API calls without establishing the hard-link capabilities of the filesystem holding the destination. For a zero link count, use “unknown” whenever the backing volume cannot be established, including a remote path for which only the share root is known. Pin this with a mocked remote lookup: a successful share-root query reporting no hard-link support must still take the replacement path when the backing volume is unverified. The local resolved-path lookup and the count-above-one rule can stand. This is an API-contract finding, without a live remote mount test. [Microsoft volume-path lookup, Junction Points and Mounted Folders](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getvolumepathnamew#junction-points-and-mounted-folders).

4. **Blocking - an exclusive-create collision does not establish ownership (D4, lines 362-365).** A directory or link named `.tassall-site` can appear after the ownership check. Ignoring `FileExistsError` then lets D5 copy and prune a destination that fails D4's own marker rule. On collision, leave the entry untouched and continue only after verifying that it is a regular file and passes the no-link check, or abort the publish on every collision. Apply the same rule to build preparation. Keep the hard-linked witness test, which checks both identity and content. Extend the collision test to cover an invalid entry and assert that publish stops before copying or pruning and preserves a destination sentinel.

5. **Two-blend fixture passes (D13).** Model Store checks for duplicate tickers within each model's list. Giving each blend one sleeve lets both spellings reach the orchestrator's published-identity lookup. The link and pin assertions exercise the intended behavior without changing Model Store validation or the constituent result cache.

NO-GO

## Spec-review request #6 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

This is a RE-REVIEW of draft v6, to confirm that review #5 folded cleanly. It
is a narrow round: all three of your open items were accepted as written. The
spec's "Review log" lists each disposition. Please keep this round to these
three items and anything they broke.

1. **Item 1 (guarantee wording).** D4 "Known limit" now ends "never follows a
   symlink or junction at or below a checked root", says the limit holds
   "whoever made the mount", and no longer argues from administrator rights.
2. **Item 3 (remote volume).** D5: the volume helper answers "unknown" when
   the resolved destination is a UNC path or when `GetDriveTypeW` on the volume
   root returns `DRIVE_REMOTE`, whatever the two lookups report. The owner's
   Drive volume was checked read-only: `GetVolumePathNameW` gives `G:\` and
   `GetDriveTypeW` gives 3 (fixed), so it still answers "no" and is overwritten
   in place. The Tests section pins the mocked remote case you asked for.
3. **Item 4 (marker collision).** D4: on `FileExistsError` the entry is left
   untouched and tested with the marker rule; a valid marker carries on, an
   invalid entry stops publish before anything is deleted, copied or pruned.
   D5 adds a "Copy refused" outcome (nothing copied or pruned,
   `Site NOT published: <reason>`, local site kept, exit 1) that also covers a
   failed root recheck in copy step 1. Confirm the build-folder case stops
   before `run_batch`, and that "copy refused" and "copy failure" cannot be
   confused by an implementer.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #6 (Codex, 2026-12-14)

Reviewed the three requested changes in draft v6 at `9489bcb` on `feat/publish-html-site` against the current CLI batch entry point and Presentation guardrails.

1. **The mount wording passes (D4).** The guarantee starts at the checked root, consistent with trusting its parents. D4 explains what happens to content on a mounted descendant regardless of who created the mount, and the Docs section carries that limitation into the usage guide.

2. **The UNC and mapped-drive cases pass (D5, lines 425-441).** The tests cover successful lookups that report no hard-link support for both remote forms. A read-only query on this machine also confirmed that `G:\` reports drive type 3 and lacks the hard-link flag, preserving the intended in-place overwrite there. Tighten the new drive-type check to return "unknown" for `DRIVE_UNKNOWN` (0) and `DRIVE_NO_ROOT_DIR` (1) as well. Those results establish no local drive type, even if the separate flag query succeeds. Include them in the mocked failure cases. [Microsoft drive-type return values](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getdrivetypew#return-value).

3. **Blocking - build cleanup precedes marker validation (D4, lines 358-372).** D3 puts build preparation before `run_batch`, so the requested stop before model execution is clear. D4 still directs the implementation to clear the build and create `models/` and `assets/` before attempting exclusive marker creation. An initially empty build can gain an invalid marker and a sibling file after the recheck. Following that order can delete the sibling before detecting the collision. Create the root if needed, establish the valid marker first, then clear other entries and create the site directories. Pin that order by introducing the collision and a sentinel after the recheck and asserting both survive, neither site directory is created, and `run_batch` is never called.

4. **Blocking - one failure qualifies for two console outcomes (D5, lines 463-469).** A `PermissionError` while creating the destination marker prevents step 2 from establishing ownership and also satisfies the copy-failure rule for an `OSError` "at any point". The two rules prescribe different messages. Give refusal precedence for root rechecks and marker establishment in steps 1-2, then use copy failure for I/O errors during reconciliation or pruning in steps 3-4. Assert the exact refusal message for a marker creation error and the distinct partial-copy message for the existing injected mid-copy error. Both should retain the local site, request its open once, and exit 1.

NO-GO

## Spec-review request #7 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

This is a RE-REVIEW of draft v7, to confirm that review #6 folded cleanly. It
is a narrow round: your three open items were accepted exactly as you wrote
them. The spec's "Review log" lists each disposition. Please keep this round to
these three items and anything they broke.

1. **Item 2 (drive types).** D5: the volume helper also answers "unknown" for
   `DRIVE_UNKNOWN` (0) and `DRIVE_NO_ROOT_DIR` (1), and the Tests section adds
   both to the mocked cases.
2. **Item 3 (build preparation order).** D4 "Preparing the build folder" is now
   three ordered steps: root recheck, then create the folder and establish the
   marker, then delete the other entries and create `models/` and `assets/`. A
   failure in the first two steps, including an `OSError`, stops publish before
   any model runs with nothing deleted and neither site directory created. The
   Tests section pins the order with the collision-plus-sentinel case you
   described. Confirm D3 step 6 and the marker paragraph that follows agree
   with this order.
3. **Item 4 (refused versus failed).** D5: "Copy refused" covers copy steps 1
   and 2, including any `OSError` raised there; "Copy failure" covers steps 3
   and 4. Both keep the local site, request the front page open once and exit
   1. The Tests section asserts the two distinct messages. Confirm no error can
   now qualify for both outcomes, or for neither.

Since review #2 the findings have all been inside the folder-safety rules of
D3-D5 and D10, and several came from the previous round's fix. If you see a
further interaction of that kind, please also say whether it is a blocker for
implementation or something the implementation's tests would settle.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #7 (Codex, 2026-12-14)

Reviewed draft v7 (`0305ec7`) on `feat/publish-html-site` against review #6, the CLI batch entry point, and the Presentation guardrails. All three requested changes pass.

1. **Drive types (D5).** Both `DRIVE_UNKNOWN` and `DRIVE_NO_ROOT_DIR` now yield "unknown" regardless of the hard-link flag. For a zero link count, the table therefore requires replacing the destination entry. The mocked volume-helper cases cover both return values, and the existing zero-count tests cover the resulting file operation. The fixed-drive case still permits an in-place overwrite when the volume reports no hard-link support.

2. **Build preparation (D3/D4).** D3 step 6 completes D4 before caller pages are written in step 7 or `run_batch` starts in step 8. D4 rechecks the roots, creates the build root if needed, and establishes a valid marker before clearing entries or creating `models/` and `assets/`. The exclusive-create collision rule agrees with that order. The specified test inserts the invalid marker and sentinel after the recheck and verifies that both survive, both site directories are absent, and the batch never starts.

3. **Copy refusal and failure (D5).** The step where the error occurs determines the outcome. Failure to recheck the roots or establish the marker in steps 1-2 produces `Site NOT published`. An I/O error during reconciliation, copying or pruning in steps 3-4 produces `Site NOT fully published`. A valid marker collision is handled within step 2 and copying continues. Every specified copy error has one outcome. The two injected-error cases check the distinct messages and the shared behavior of retaining the local site, opening its front page once, and exiting 1.

These changes fit the existing CLI and Presentation boundaries. The acceptance tests specify the remaining implementation checks. No further spec decision is needed.

GO

## Implement request (Claude, 2026-12-14)

Repo access assumed. The spec at issues/346-feat-publish-html-site/spec.md is the source of truth.
The spec is GO v7 (your review #7). Emphasis for this implementation:

- **Tiers.** Land the five tiers in the spec's Implementation section in order,
  one commit each, with the full suite green after every tier.
- **Design sections win.** The "Review log" at the end of the spec is history.
  Where it and a D-section read differently, follow the D-section.
- **Complexity budget.** `main` and `_validate_main_args` in
  `presentation/cli.py` are at cyclomatic complexity 9 today. Publish flag
  validation and the publish flow go in their own functions; `main` gains one
  dispatch branch. Site assembly, the root checks, the pages walk, the volume
  helper and the copy live in `presentation/web.py`, not `cli.py`.
- **Display rule (D7).** No sums, products, means, compounding, counts of
  periods or displayed ranks in `web.py` or `site.js`. Tables come from the
  `excel.py` builders the spec names; the one new shared period-table builder
  must leave every existing Excel test passing unmodified.
- **Folder safety (D3-D5, D10).** Follow the stated orders exactly: root checks
  before anything lists a folder; marker established before anything is
  deleted, in the build folder and in the destination; "copy refused" for
  copy steps 1-2 and "copy failure" for steps 3-4. Every test in the "Site
  assembly and copy" list is required, on `tmp_path` only.
- **Never write to a real destination.** Do not create or modify anything under
  `G:\`. The engine root has no `[publish]` table, so the acceptance run builds
  locally only.
- **Prototype is reference only.** Nothing under
  `issues/346-feat-publish-html-site/prototype/` is imported, edited or
  shipped from there; the shipped assets are copies placed in
  `src/tassall/presentation/site_assets/`.
- **Real CLI run.** From the engine root: `tassall --publish --dry-run`, then
  `tassall --publish` (the resolved example set, 11 models at the time of
  writing, exit 0, a report per record), then a second `tassall --publish` to
  confirm no stale files. Also run one ordinary command (for example
  `tassall TDM`) to confirm nothing changes without `--publish`. Report the
  outputs.
- **Package check.** Do the wheel check in the spec's Acceptance section once
  and report it in your entry.
- **Not yours.** The owner's browser pass, and all lab-side work listed under
  Deferred.
- **Leave alone.** `docs/CHEATSHEET.md` has an uncommitted change by the owner
  in the working tree. Do not stage, edit or revert it.
- Plain hyphens only in prose, console and log text; no em-dashes.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch feat/publish-html-site (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2026-12-14)

Implemented GO v7 on `feat/publish-html-site`. Run `tassall --publish` from the engine root to rebuild and open `output/site/index.html`.

| Tier | Delivery | Full application suite |
|---|---|---|
| 1 | `2f7e740` - publish contracts, config validation and inherited INI titles | 2,683 passed |
| 2 | `187f48a` - shared workbook period table, static report renderer, packaged assets | 2,695 passed |
| 3 | `0da89ce` - serial and spawned worker rendering, exact published sleeve identity | 2,700 passed |
| 4 | `02534cb` - CLI mode, caller pages, scored catalog, placeholders, owned-folder copy and recovery | 2,781 passed |
| 5 | This commit - usage, layer and architecture docs, decision log and hand-off | 2,781 passed |

One POSIX file-mode test skipped on Windows in every tier. The final utility suite passed all 28 tests. The application suite emitted six pandas deprecation warnings.

**CLI acceptance**

- `tassall --publish --dry-run` exited 0, listed 11 models and printed the build folder as `output\site`. Destination, overrides, pages and trading were unconfigured.
- `tassall --publish` exited 0 and printed `Site built: output\site (11 reports)`. The second run also exited 0 and removed a stale file planted in the marked local build. A final verification parsed every linked report and confirmed exact agreement between the catalog and the 11 report files. The lede lists 1998, 2000 and 2008. The runs reported terminal signal-data and historical BAA coverage warnings.
- Ordinary `tassall TDM` exited 0 with its single console summary row. The start was 2008-05-01, the end was 2026-12-14, the final balance was 4599 and CAGR was 0.0852.
- Destination-copy, marker, link and retry checks ran under pytest temporary folders. A real CSV-backed publish also exercised both case-fold-equivalent sections, different-case and filename references, an excluded sleeve and ordered trading pins.

**Local gates and wheel**

- Ruff format and lint passed, strict mypy passed on 49 source files, and Xenon passed the B/B/A limits. The locked requirements audit reported no known vulnerabilities.
- Built `tassall-0.1.0-py3-none-any.whl`, checked all nine packaged assets against the source bytes, installed it in a fresh virtual environment outside the checkout, and verified all nine resource hashes through the installed package.
- The generated JavaScript passed a syntax check. The owner's light/dark browser pass over the Drive copy remains pending.
- A separate `git diff --check` flags one trailing space in the copied font licence. Its SHA-256 matches the prototype licence byte for byte. The rest of the issue diff passed that check.

Ready for implementation review.
