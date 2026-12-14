# `tassall --publish`: a static site of linked HTML reports (#346)

**Type:** feat - a publish mode that runs every non-excluded model and builds
one static site (a models page plus a tabbed report per model), then copies it
to a configured folder
**Files:** `src/tassall/contracts.py`, `src/tassall/config.py`,
`src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/web.py`, `src/tassall/presentation/cli.py`,
`src/tassall/presentation/excel.py` (one shared builder, D7),
`src/tassall/presentation/site_assets/` (new), `pyproject.toml`, tests, docs
(see Docs)
**Branch:** feat/publish-html-site  (this PR closes #346)
**Status:** draft v7 (review #6 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Excel workbooks are the only way to look at a run, and they are hard to
browse. The owner is moving off PortfolioVisualizer, and two family members
need to open results without installing anything or learning workbook layouts.

This change adds one command, `tassall --publish`, that:

1. runs every non-excluded model in the run root, with the overrides the run
   root's app config names,
2. builds a folder of linked static HTML pages from that one run (a sortable
   models page, one tabbed report per model, and any caller-owned extra pages),
3. copies the folder to a configured destination, but only when every model
   ran.

The whole site is always rebuilt together. There is no way to regenerate one
page, because Score is ranked across the whole list and a page rebuilt alone
could not agree with the rest.

It must work from both run roots: the engine root (frozen example configs, no
`[publish]` table at all) and the maintainer's lab root (`../tassall-lab`, with
a destination on Google Drive, a common start date, extra pages and a trading
list).

**This lifts static HTML pages off the deferred list, on the owner's explicit
instruction (#346).** A hosted or interactive web application (REST API,
browser client, running backtests from the browser) stays deferred.

Without `--publish`, nothing changes: every existing command, workbook and
console output is identical.

### Visual spec

A working prototype is snapshotted in this issue folder under `prototype/`:

- `prototype/site.css`, `prototype/site.js` - the style and page script. These
  are the starting point for the engine's shipped assets (D12).
- `prototype/brand/` - the logo kit (light and dark header logo, mark, favicon
  as SVG and ICO, the font licence, a README).
- `prototype/build.py.txt` - the prototype builder, stored as text so the
  repo's lint gate does not pick it up. It reads Excel workbooks and is
  reference only for the page shell and the shape of the embedded data. It is
  NOT the implementation: the engine renders from results, not workbooks.

Layout, wording of headings, colours and interactions follow the prototype
unless this spec says otherwise. Where the prototype calculates a figure in the
browser, this spec removes it (D7).

## Scope

In scope:

- The `--publish` CLI mode and its flag rules (D1).
- A `[publish]` table in `tassall.toml` and its contract (D2).
- Pre-run checks, the local build, the owned-folder copy, the failure rule, the
  exit status and the auto-open (D3-D5).
- `WebPresenter`: the report page per model, the models page, placeholder pages
  for failed models, extra-page wrapping, and the shipped style / script / brand
  assets (D6, D8-D10, D12).
- `Model.title`, read from the INI `name:` key (D11).
- Three defaulted `RunSummaryRecord` fields and the `SiteRequest` and
  `Constituent` contracts (D13).
- Docs (see Docs).

Out of scope (see Deferred): a hosted web application; worst-drawdown tables,
rolling returns, the up-and-down-market table and the running total of active
return (#347); trade log and current signal for non-monthly models; the signal
score history; Excel output changes; a model family concept; link checking in
extra pages; all lab-side work.

## Design

### D1. `--publish` is a mode

`--publish` is a boolean flag that selects a mode, as `--verify` does. It
resolves its own run set: exactly what `--all` resolves
(`store.resolve_all(config_dir=..., with_excluded=False)`).

Accepted with `--publish`:

- `--all` (redundant, no error), `--force-refresh`, `--workers`,
  `--config-dir`, `--debug`, `--info`
- `--dry-run` (see D3)
- `--excel-summary`, `--excel-results`, `--excel-results-with-assets`,
  `--excel-dump`: the same run also writes the workbooks. Publish uses the
  all-target workbook behaviour that `--all` has today: per-model workbooks are
  not auto-opened (`open_per_model=False`), and a summary workbook is opened
  when one is written (`open_summary=True`).

Rejected with `--publish`, each with its own `parser.error` message naming the
conflict:

- positional model targets
- `--sweep`
- `--set` (the message points at `[publish] set` in `tassall.toml`)
- `--verify`
- `--with-excluded`

Publish flag validation lives in its own function, called from
`_validate_main_args` (which is at cyclomatic complexity 9 today; see
Constraints). With `--publish`, the existing "specify a target or use --all"
error does not fire.

### D2. App config: the `[publish]` table

```toml
[publish]
dir = "G:/My Drive/Tassall/Reports"
set = ["start_date=1996-01-01"]
pages = "site-pages"
trading = ["MJS-Superfecta"]
```

All four keys are optional, and so is the table.

| Key | Type | Meaning |
|-----|------|---------|
| `dir` | non-empty string | Destination folder. Absent = build locally only. |
| `set` | list of strings | Overrides in the exact `--set` grammar (`param=value`), applied to every model in a publish. |
| `pages` | non-empty string | Folder of caller-owned extra pages (D10). |
| `trading` | list of non-empty strings | Model names to mark as traded on the models page (D8). |

Contract (in `contracts.py`):

```python
@dataclass(frozen=True)
class PublishConfig:
    destination: Path | None = None
    set_overrides: tuple[str, ...] = ()
    pages_dir: Path | None = None
    trading: tuple[str, ...] = ()
```

`AppConfig` gains `publish: PublishConfig`. The only direct `AppConfig(...)`
constructions are the two in `config.py` (`_DEFAULTS` and the loader's return);
both are updated. No test constructs `AppConfig` directly.

Loader rules in `config.py`, following the file's existing conventions:

- `"publish"` joins `_KNOWN_KEYS` with its four keys; unknown keys warn as
  today.
- `[publish]` not a table, `dir` / `pages` not a non-empty string, `set` /
  `trading` not a list of non-empty strings, a duplicate name in `trading`:
  `AppConfigError`, with the offending key named as `publish.<key>`.
- Relative `dir` and `pages` stay CWD-relative, like every other path.
- `set` entries are NOT parsed as model overrides at load time. The loader does
  not know model fields, and a publish-only setting must not break ordinary
  runs. An ordinary run with a well-typed `set` list containing a bad override
  runs normally.

How `set` entries fail at publish time:

- **Grammar, unknown field or uncoercible value:** caught before any model runs
  by `_collect_base_overrides` (which reports `_parse_set_arg`'s `ValueError`
  through `parser.error`). That helper takes a `list[str]`; pass
  `list(app_config.publish.set_overrides)`.
- **A field that can never be overridden** (`name`, `title`, `open_run`,
  `warmup_days`): also rejected before any model runs, with a message naming the
  key and `[publish] set`.
- **A value that is valid in general but wrong for a particular model** (for
  example an LBP override on an `ASSET` model): surfaces when that model's
  overrides are applied, as an ordinary failed run under the failure rule (D5).

**The engine's own `tassall.toml` gets no `[publish]` table.** No single start
date suits the example catalog. The universe demos run from 2000-01-01 to
2003-12-31, so the 2008 start considered earlier falls after they end and would
leave them with no periods; an earlier common start would override the 2008
starts that `ADM` and `TDM` pin on purpose. At the engine root each example
model publishes over its own window, and the models page says the start dates
differ (D8).

### D3. The publish flow and its pre-run checks

A new CLI function (suggested `_run_publish_mode`, dispatched from `main()` the
way `_run_verify_mode` is) does, in order:

1. Parse `app_config.publish.set_overrides` with `_collect_base_overrides` and
   reject the never-overridable keys (D2).
2. Resolve the run set and build `RunSpec`s with the existing
   `_resolve_targets` / `_build_run_specs` (no sweep). No resolved models is
   the existing `parser.error`, raised before anything else.
3. Fix each spec's **summary name** and store it in `RunSpec.display_name`:
   `"{section} ({file})"` when the section name occurs in more than one file
   (today's folding), otherwise the section name. Today an unambiguous spec
   leaves `display_name` empty, and a model that fails to load is then reported
   under the encoded `file.ini:SECTION` lookup token. Setting it on every
   publish spec makes `RunSummaryRecord.model_name` equal the summary name on
   the success path and the failure path alike. Successful names are unchanged,
   because the resolved section name is the canonical spelling `Model.name`
   carries. The `RunSpec.display_name` docstring is updated to say publish sets
   it on every spec.

   In the same pass, record each spec's **published identity** for the site
   request (D13): the resolved config file path, the section name and the
   summary name, taken from the `(file_path, section_name)` pair that
   `_resolve_targets` returned.
4. Run every pre-run check below, in the order listed. The extra pages are
   discovered and the site navigation is computed (D10) inside the pages-folder
   check, which comes after the root checks: nothing lists a folder before its
   root has been checked. Any failure is a `parser.error` before a single model
   runs. **Every check is read-only:** none creates, deletes or modifies
   anything.
5. With `--dry-run`: print the existing dry-run list, then the publish plan
   (build folder, destination or "none configured", overrides, pages folder
   with its page count or "none", trading list or "none"), and return. A dry
   run writes nothing, runs nothing and opens nothing.
6. Prepare the build folder (D4).
7. Write the caller's pages into the build folder (D10): wrap the pages and
   copy the other entries. This happens **before** the run, straight after the
   checks, so minutes do not pass between checking the pages folder and reading
   it. It needs nothing from the run. A failure here (D10) stops publish before
   any model runs.
8. `orchestrator.run_batch(...)` with the site request (D6), then
   `_print_summary_block(records)` as today.
9. Assemble the rest of the site in the build folder (D6): the assets, the
   models page and the placeholder pages.
10. If no record failed and a destination is configured, copy (D5).
11. Open the local front page, then set the exit status (D5).

The batch itself behaves as any batch does today, including the existing
big-batch mode at 50 or more runs (rolling progress, automatic summary
workbook, inline summary suppressed). Publish adds nothing to and removes
nothing from that behaviour.

Pre-run checks, in this order (the root checks come before anything lists a
folder's contents):

- **No root is a link.** The build folder, the destination (when configured)
  and the pages folder (when configured) are the three roots. A root that is
  itself a link (D4) stops publish and names the root. The link test comes
  before any `exists()` test, because `exists()` follows a link and reports a
  dangling one as missing. Without this check, a build folder that is a
  junction to some other marked folder would pass the ownership check and that
  other folder would be cleared.
- **The three roots do not overlap.** Resolve each root (`Path.resolve()`), and
  compare with `os.path.normcase` so Windows case and existing aliases do not
  hide an overlap. No two may be equal, and none may be an ancestor of another.
  Because the build folder is `<output_dir>/site`, a destination equal to
  `output_dir` or to the run root fails this check even when it carries a
  marker.
- **The build folder is owned** (D4).
- **The destination is owned and reachable,** when configured. If it exists it
  must be owned (D4). If it does not exist, walk up its parents to the nearest
  one that exists: that ancestor must be a directory. If nothing exists all the
  way up to and including the drive or UNC anchor, the destination is not
  reachable (an unmounted drive). The check never creates the destination. It
  establishes that the location is there and nothing more: write access, free
  space and the drive staying available are left to the copy's own error
  handling (D5).
- **The pages folder is usable and holds no links** (D10), when configured.
- **Report file names are valid and unique.** `report_file_name(summary_name)`
  (D4) is computed for every spec. An invalid name stops publish and names the
  model. Two specs with the same file name, compared case-insensitively, stop
  publish and name both models.
- **Trading names exist.** Every name in `trading` must equal a spec's summary
  name exactly (case-sensitive). Otherwise publish stops and names the missing
  model.

The three root checks (no root is a link, no overlap, ownership) are written as
one function over the three paths, because they run three times: here, again
immediately before the build folder is cleared (D4), and again immediately
before the copy (D5).

### D4. Site layout, file names and owned folders

The build folder is `<output_dir>/site`.

```
site/
  .tassall-site          marker (see below)
  index.html             the caller's index page, or the models page when the
                         pages folder has no index.html
  models.html            the models page, only when a caller index.html exists
  <name>.html            wrapped extra pages
  <other entries>        copied from the pages folder as they are
  assets/                site.css, site.js, logo kit, DM-Sans-OFL.txt
  models/<file>.html     one report per model, or a placeholder for a model
                         that failed
```

**Report file name.** `report_file_name(summary_name)` returns the summary name
with every run of characters outside `[A-Za-z0-9._-]` replaced by one hyphen,
leading and trailing hyphens and dots stripped, plus `.html`. Example:
`LifeStrategy Growth (80/20)` gives `LifeStrategy-Growth-80-20.html`.

The name is invalid, and a pre-run error, when:

- the stem (the name without `.html`) is empty or longer than 100 characters;
  or
- the part of the completed file name before its **first** dot is a Windows
  device name, compared case-insensitively: `CON`, `PRN`, `AUX`, `NUL`,
  `COM1`-`COM9`, `LPT1`-`LPT9`. Windows reserves a device name whatever
  follows the first dot, so `CON.html`, `CON.notes.html` and
  `LPT1.returns.html` are all invalid, while `CONSOLE.notes.html` is fine.

The rule is written out here and applied on every host, not delegated to a
platform call, so a site built on another system still opens on Windows. The
same device-name rule applies to the file name of a wrapped extra page (D10).

**Link.** Throughout this spec a link means a symlink or a directory junction:
an entry for which `Path.is_symlink()` or `Path.is_junction()` is true. Both
calls inspect the entry itself and do not follow it. (Cloud-storage placeholder
files are neither, and are ordinary files here.)

**Where link checking starts.** The folders above a root are the user's own
choice of location and are trusted: a root may be reached through a parent
that is a link (an `output` folder junctioned to another disk, a Drive folder
mounted through one). Link checking applies to the root itself and to
everything beneath it. This is safe because what permits deleting is the
marker inside the folder that is actually reached, and the overlap check
compares fully resolved paths. A marked `site` folder under a linked `output`
folder is therefore owned and is cleared.

**Known limit: a filesystem mounted inside a site folder.** The link test sees
symlinks and junctions, which on Windows includes a volume mounted on a folder
(it carries the same reparse tag as a junction). It does not see a filesystem
mounted on a subfolder by other means, such as a Linux bind mount, which looks
like an ordinary directory. If someone mounts another directory inside the
build folder or the destination, publish treats it as part of the site and can
delete what it holds, whoever made the mount. This is a deliberate limit, not a
check to add: the folder already carries a marker that says everything in it
is replaced, and detecting bind mounts means parsing Linux mount tables for a
tool that runs on the owner's Windows machine. The ownership guarantee is
therefore: **publish deletes only inside a marked folder, and never follows a
symlink or junction at or below a checked root.** `docs/USAGE.md` states the
limit in the same words.

**Owned folder.** A folder is owned when it does not exist, or is empty, or has
a top-level entry named `.tassall-site` that is a regular file and not a link.
A folder that is itself a link is never owned. The marker's hard-link count
does not matter: publish only tests that the marker is there, and never writes
to, replaces or removes one that exists (D5).
Publish never deletes anything in a folder that is not owned. The marker is a
one-line text file:

```
Generated by tassall --publish. Everything in this folder is replaced on every publish.
```

**Preparing the build folder.** In this order, the same order the copy uses
(D5):

1. Run the three root checks again (D3).
2. Create the folder if it does not exist, and establish the marker (below).
   Nothing has been deleted yet.
3. Only then delete every other entry in the folder, and create `models/` and
   `assets/`.

If step 1 or step 2 fails, including an `OSError` while creating the folder or
the marker, publish stops with the error before any model runs. Nothing has
been deleted and neither site directory has been created.

**Writing a missing marker,** here and in the copy (D5), uses exclusive
creation (open mode `"x"`), so an entry that appeared in the meantime is never
truncated. If the call fails with `FileExistsError`, the entry that is there is
left untouched and tested with the marker rule above (a regular file, not a
link):

- It passes: carry on. Someone else wrote a valid marker.
- It fails (a directory or a link named `.tassall-site`): the folder is not
  owned. Publish stops before deleting, copying or pruning anything. For the
  build folder that is before any model runs; for the destination it is a
  refused copy (D5).

**Links are never followed.**

- Where publish deletes or overwrites (the build folder and the destination), a
  link is an entry to be removed itself. Publish never descends into one and
  never writes through one.
- Where publish reads caller content (the pages folder), a link at any depth is
  refused, both when the folder is checked and again when it is read (D10).
  Publish never copies through one.

### D5. Copy, failure rule, exit status, auto-open

**Copy** (`publish_site(build_dir, destination, pages_dir)`; `pages_dir` is
passed only so the root checks can be repeated):

1. Immediately before any change, run the three root checks again (D3). A run
   can take minutes, and the folders may have changed.
2. Create the destination if it does not exist, and write the marker if it is
   absent, before anything else. **A marker that already exists is never
   rewritten, replaced or removed.** The build's own marker is left out of
   steps 3 and 4.
3. For each other entry in the build, reconcile the destination entry first.
   Remove the destination entry when it has a different type at that path (a
   file where the build has a directory, or the reverse), when it is a link, or
   when it is a regular file whose hard-link count calls for it (the table
   below). Then create the directory or copy the file. Any other regular file
   is overwritten in place.
4. Remove every destination entry that is not in the build, except the marker.
   A stale directory is removed with its contents (a link inside it is removed
   itself, not followed). A directory that is in the build is kept even when it
   is empty, so an empty folder the caller supplied survives.

**The hard-link count** is read with a fresh `os.lstat(path).st_nlink` on the
destination path. It is never read from an `os.scandir` entry: on Windows,
`DirEntry.stat(follow_symlinks=False).st_nlink` is 0 for a file whose real
count is 1. What the count means:

| Count | Action |
|-------|--------|
| 1 | Overwrite in place. |
| Greater than 1 | The file has another name, inside or outside the site. Remove the entry, then write a new file. This holds on every volume. |
| 0, on a volume known not to support hard links | Overwrite in place. |
| 0, on any other volume | The count is not trustworthy. Remove the entry, then write a new file. |

A count of 0 has two causes. The Google Drive volume is FAT32, cannot hold hard
links and reports 0 for every file (checked on the owner's machine with
`GetVolumeInformationW`): there, overwriting in place is right and is the whole
point of this design. But on a volume that does support hard links, CPython's
Windows `lstat` can also return 0 when it falls back to directory attributes
after an access or sharing failure, and that 0 can hide a second link.

So one helper answers "does the destination's volume support hard links?" with
yes, no or unknown, asked once per copy:

- On Windows it finds the volume root of the resolved destination with
  `GetVolumePathNameW` (which returns the real backing volume for a SUBST
  drive or a locally mounted folder), then calls `GetVolumeInformationW` on
  that root and tests `FILE_SUPPORTS_HARD_LINKS` (`0x00400000`). All through
  `ctypes`. If either call fails, the answer is "unknown".
- **A remote destination is always "unknown".** For a network path,
  `GetVolumePathNameW` reports the share root and ignores junctions and mounted
  folders on the server, so two successful calls can describe a different
  filesystem from the one that holds the destination. The helper answers
  "unknown" when the resolved destination is a UNC path, or when
  `GetDriveTypeW` on the volume root returns `DRIVE_REMOTE` (4, a mapped
  network drive), `DRIVE_UNKNOWN` (0) or `DRIVE_NO_ROOT_DIR` (1), whatever the
  flags say. The last two establish no local drive at all. The owner's Drive
  volume is a local fixed drive (`G:\`, type 3) and is not affected.
- On every other platform it is "unknown" (a count of 0 does not occur there).
- Only "no" permits overwriting a zero-count file in place.

The `ctypes.windll` use sits behind a `sys.platform == "win32"` test so mypy
passes on any host. The link-count read and the volume helper are two small
functions, so tests can replace either. Removing an entry and writing a new
file never writes through the old file, so the outside path keeps its content.

Overwriting in place, not delete-then-recreate, is deliberate: Google Drive for
desktop treats an overwritten file as the same file, which avoids duplicate
"(1)" copies.

The copy is not atomic and cannot be made so over a synced folder. What this
design guarantees instead is a clean retry: the marker exists before the first
file lands and is never touched again, so a copy interrupted at any point
leaves an owned folder, and the next publish completes it.

**Failure rule.** The local build always completes. If any record has
`failed=True`, the copy is skipped, the destination is left untouched, and the
console names the failed models and says the destination was not updated. A run
that completes with a start shortfall, a coverage warning or a flagged date is
a success.

The two ways a copy can go wrong are separated by step, so one error never
qualifies for both:

**Copy refused (steps 1 and 2).** If the root checks in step 1 fail, or step 2
cannot establish a valid marker (D4), publish copies and prunes nothing. This
includes any `OSError` raised in steps 1 and 2, such as a `PermissionError`
while creating the destination or its marker. It prints
`Site NOT published: <reason>`, keeps the completed local site, and exits 1.

**Copy failure (steps 3 and 4).** If reconciling, copying or pruning raises
`OSError`, publish stops copying, reports it, and keeps the completed local
site. The destination may be partly updated; it is not described as untouched.

Both outcomes request the local front page open once.

**Exit status.** 0 when every model ran and the copy, if one was due,
completed. 1 when any model failed, or the copy was refused or failed. The
status is set with
`sys.exit(1)`, as verify mode does, after the site is built, the result is
reported and the open has been requested.

**Console lines** (plain hyphens, no em-dashes), after the summary block:

```
Site built: output\site (26 reports)
Site published: G:\My Drive\Tassall\Reports
```

on a model failure:

```
Site built: output\site (23 reports, 3 failed: MJS-SP-100, MJS-Nasdaq-100, MJS-Russell-200)
Site NOT published: the destination was left untouched because 3 model(s) failed.
```

on a copy failure:

```
Site built: output\site (26 reports)
Site NOT fully published: copying to G:\My Drive\Tassall\Reports failed (<error>).
The local site is complete. Run publish again to finish the copy.
```

**Auto-open.** After the build (and the copy attempt, if any), the local
`site/index.html` is opened once with the existing `_open_file` helper, on
success and on failure alike. Tests patch it the way
`tests/presentation/test_cli_open.py` patches workbook opening.

### D6. Where pages are rendered

Batches may run in spawned worker processes that return only a
`RunSummaryRecord`, so:

- **Report pages are rendered per run, inside `_execute_loaded_run`,** next to
  the existing `excel_presenter.render(...)` call, when a site request is
  present. `WebPresenter.render_report(result, metrics, model, site,
  summary_name, constituents)` (the constituents are resolved by the
  orchestrator, D13) writes the page to a temporary name in `site.build_dir /
  "models"` and moves it to `report_file_name(summary_name)` with `os.replace`
  only when it is complete, so a final file name never holds a partial page.
  The orchestrator stores the site-relative path (`models/<file>.html`) on the
  record as `report_file`.
- **HTML paths stay out of the workbook path list.** `written_paths` and the
  "N workbook(s) written" line keep counting workbooks only.
- **Everything else is assembled in the parent by the CLI.** The caller's
  pages go in before the run (D3 step 7, D10). After `run_batch` returns, from
  the scored records: copy the assets, write the models page, and write a
  placeholder page for each failed model.

`run_batch` gains one keyword argument, `site: SiteRequest | None = None`. It
travels through every seam that carries a run: the `RunTask` alias (one more
element), the task list built in `_run_batch_parallel`, the unpack and forward
in `_run_spec_in_worker`, the serial call in `_run_batch_serial`, and
`_run_one_spec` to `_execute_loaded_run`. The tests in
`tests/test_orchestrator.py` that build the old tuple are updated. `run_batch`
does nothing else new: it does not prepare the folder, assemble the site or
copy.

A render failure inside a run is an ordinary run failure: the existing handler
in `_run_one_spec` turns it into a failure record, the temporary file is
removed, and sibling reports are unaffected. Report names are unique by the
pre-run check and the shared assets are written by the parent, so workers
cannot collide.

**Placeholder pages.** For every failed record the parent writes
`models/<report_file_name(record.model_name)>` as a short page in the site
shell: the model's title or name, "This model did not run in the publish of
<run label>.", and the record's `error_msg`. Every link to a published model
therefore resolves on the local site, including a blend's link to a sleeve that
failed. `report_file` on a failed record stays empty.

### D7. Display only

The rule, which reviewers should apply literally:

> Any number a reader can read comes from the run's results unchanged. The page
> may arrange, format, colour and scale, and nothing else.

Allowed: sorting, filtering, laying period returns out as a grid, heat-map
colours by rank within a column (the rank only picks a colour and is never
shown), chart axes, log or linear scale, tooltips that repeat a plotted value,
shortening a long value for display, and counting the rows the page itself
displays (the model count in the lede, the count on a filter chip).

Not allowed anywhere in `web.py` or `site.js`: sums, products, means, ranks
shown as figures, annualising, compounding, counting periods, or deriving a
count by parsing a value.

How `web.py` gets its tables: through the existing builders in `excel.py`,
which are the sanctioned presentational grouping already used by the workbook
and are callable without a workbook: `format_effective_window`,
`build_summary_row`, `build_annual_hub_table`, `build_monthly_hub_table`,
`build_metrics_table`, `build_allocation_table`, `build_parameters_table`.
Everything else is read straight from contract fields
(`MetricsResult.trades_report`, `universe_metrics`, `RunSummaryRecord`).

How the builders are called:

- The model series use `COL_KEY_MODEL`. The benchmark series use the bare
  benchmark ticker (`model.benchmark_ticker.ticker`).
- `annual_inflation`, `active_annual_returns` and `active_period_returns` are
  passed explicitly from `MetricsResult`, as the Model tab passes them.
- Model and benchmark rows are matched by index label (year, period date),
  never by position. A label one side lacks is blank on that side.
- Active returns come from Analytics' shared-observation frame and can cover
  fewer periods or years than either return series. A missing active value is
  blank; it is never filled by subtracting.

One shared builder is added to `excel.py`: today the Model tab's period table
gets its held-label and stance columns through private helpers
(`_resolve_ticker_series`, `_resolve_possession_series`) inside
`_build_monthly_hub_layout`. Add one public function that wraps those resolvers
and `build_monthly_hub_table` and returns the Model period table (or None),
have `_build_monthly_hub_layout` call it for the Model column, and have
`web.py` call the same function. `_build_monthly_hub_layout` keeps its spoke
handling, its optional columns, its None case, its column coordinates and its
reserved chart spacing. No workbook output changes: every existing Excel test
passes unmodified.

Prototype calculations that are removed, not ported:

| Prototype code | Disposition |
|----------------|-------------|
| Score computed from ranks (`renderModels`) | Use `RunSummaryRecord.score`. |
| `episodes()` / worst-drawdowns tables | Removed (#347). |
| Rolling Returns tab | Removed (#347). |
| Running total of active return chart | Removed (#347). |
| Up and down markets table | Removed (#347). |
| Compounding periods into a month cell | Removed; the grid is monthly-only (D9). |
| Year-total fallback that compounds months | Removed; a year the annual table lacks is blank. |
| `years` count in the header tag | Removed; the tag shows start and end only. |
| Item count on a long Settings value | Removed; the value is shortened, with no count. |

### D8. The models page

One row per successful record, built from `list[RunSummaryRecord]` after
scoring.

Columns, in order: Model, Type, Score, CAGR, Max drawdown, Sortino, UPI,
Std dev, Best year, Worst year, Sharpe, Market correlation, Final balance.
Final balance is the record's `end_balance`; Score is its nullable `score`.

- **Model cell:** the title (D11) linking to `report_file`, with the record's
  `notes` under it.
- **Type:** derived by a pure function in `web.py` from facts on the record:

  | Type | Rule (first match wins) |
  |------|-------------------------|
  | Benchmark | `status == "benchmark"` |
  | Tactical | `strategy` is `XDM` or `BAA` |
  | Blend | `strategy == "PORTFOLIO"` and `constituents` is non-empty |
  | Portfolio | `strategy == "PORTFOLIO"` |
  | Asset | `strategy == "ASSET"` |

  Any other strategy key shows the key itself.
- **Sorting:** any column; default Score, best first (lower is better). Missing
  values sort last in both directions.
- **Heat map:** Score, CAGR, Max drawdown, Sortino, UPI, Std dev, Best year,
  Worst year, Sharpe, Final balance; red (worse) to green (better) by rank
  within the column across the whole list. For Score and Std dev lower is
  better. Missing values get no colour. Filtering never repaints a row.
- **Filters:** a chip per type present, with its count, and a search box over
  title, name and notes.
- **Lede:** the model count, and whether start dates differ. The start year of
  a row is the four digits of its `start_date` after removing a leading `*`
  (the shortfall decoration); the displayed date keeps the asterisk. Only
  successful rows count. One distinct year: the text says every model starts in
  that year. More than one: it lists the distinct years and says to compare
  rows with care. No successful rows: the text says no model ran, and the table
  is omitted.
- **Trading pins.** For each name in `trading`, in list order: that model's row
  with a "Trading" tag, then the rows of its `constituents` that are in the
  published set, heaviest weight first (ties in configured order), each tagged
  `Sleeve of <title>, <weight>%`. A constituent's row is the record whose
  `model_name` equals the constituent's `published_name` (D13); a constituent
  with an empty `published_name` has no row to pin. A model already pinned is
  not pinned again. Pinned rows
  always sit at the top in pin order, whatever the sort; the remaining rows
  sort beneath them. Filters and search apply to pinned rows too. With an empty
  `trading` list nothing is pinned. Trading and sleeve tags appear on the
  models page only.
- **Failed models** are listed under the table with their `error_msg`, each
  linking to its placeholder page (D6).

The page is `index.html`, or `models.html` when a caller index page exists
(D10).

### D9. The report page

One page per model, tabbed. A tab appears only when it has content. The open
tab is the URL fragment (`#metrics`), so a link can target a tab. Tab order:
Summary, Active Returns, Metrics, Annual Returns, period returns, Drawdowns,
Model Trades, Settings.

Terms used below:

- **Compared** is true when `metrics.benchmark_metrics` is not None and the
  model is not its own benchmark. A model is its own benchmark when its
  strategy is `ASSET` and its single traded ticker equals the benchmark ticker
  (Simulation writes the `model` column separately and inserts the benchmark
  under its ticker, so the two series are the same data). The test is ticker
  equality, not the section name. When not compared, every benchmark column,
  series and tile comparison is omitted, and there is no Active Returns tab.
- **Period label** comes from `model.trading_frequency`: `ME` is "Monthly", any
  `W-*` alias is "Weekly", `D` and `B` are "Daily", anything else is "Period".
- **Monthly model** means `model.trading_frequency == "ME"`.

**Header:** title (D11); `model.description`; tags for type, strategy, the
window from `format_effective_window`, "Compared with <benchmark>" when
compared, and "Data: <source>"; `model.notes`. The "All models" breadcrumb uses
the models page link from the site navigation (D10), not a fixed file name.

**Summary**

- Six tiles: CAGR, Max drawdown, Sortino, UPI, Worst year, Final balance, each
  with the benchmark's value beside it when compared. Values come from
  `build_summary_row` for the model and for `benchmark_metrics`.
- For a **fixed-weight** `PORTFOLIO` model (`portfolio_config.weights` is
  non-empty and as long as `model.tickers`): a "What it holds" card with a
  weights bar. Parts are `model.tickers` paired with those weights; the caption
  states the rebalance frequency (`portfolio_config.rebalance_frequency`). A
  part whose source is `MODEL` is shown with the reference as the INI spells
  it, and links to `report_file_name(published_name)` when its constituent
  (D13) has a `published_name`. A part is matched to its constituent by the
  reference text; a ticker cannot repeat within a model.
- A `PORTFOLIO` model **without fixed weights** (a point-in-time membership
  universe, where `weights` is empty by design) gets no card. Presentation does
  not work out weights and does not present every historical member as a
  current holding.
- Otherwise, when `metrics.trades_report` is not None and has a
  `current_signal`: a "Where it stands now" card with the signal date, the open
  holding, the next signal, and the score tables behind it.
  - The open holding is the trade with `is_open`. A signal can exist without an
    open trade (the signal comes from terminal decisions, the open episode from
    terminal held allocations); the holding line is then omitted.
  - The wording of the next signal follows `_write_current_model_signal` in
    `excel.py` for all its cases: awaiting data, several assets with weights,
    one asset, and "no eligible asset".
  - Context table headings follow `_signal_context_heading`.
  - Score tables are collapsed by default and show the first ten rows with the
    rest behind "show all".
- Performance summary table (model row, and benchmark row when compared).
- Portfolio growth chart, log or linear, from the `Balance` column of the
  period tables.
- Annual returns bar chart.

**Active Returns** (compared, and the annual table has an `Active Return`
column): the annual active return bar chart and a year table (year, model
return, benchmark return, difference).

**Metrics**

- "Offense and defense" (when the allocation table has universe rows): share
  of time, periods held, average return, average gain, average loss from the
  universe rows of `build_allocation_table`. That table also holds marker and
  separator rows, which are skipped. CAGR and max drawdown of the always-held
  hypothetical come from `metrics.universe_metrics`, keyed by
  `COL_KEY_OFFENSIVE` / `COL_KEY_DEFENSIVE` (the table's display labels are
  "Offensive" / "Defensive"). Analytics omits a hypothetical with too few
  observations; those two cells are then blank and the held-period figures
  still show.
- "Risk and return metrics": every row of `build_metrics_table`, with its
  `-- Group --` rows rendered as group headings, and the benchmark column when
  compared. Text cells such as `N/A` are shown as text.

**Annual Returns:** the bar chart and the table (year, inflation, return,
year-end balance, and when compared the benchmark's return and balance and the
difference), from `build_annual_hub_table` for the model and the benchmark.

**Period returns** (tab labelled "<Period label> Returns")

- For a monthly model: a year-by-month heat grid with one cell per available
  period label, placed by the label's year and month. Every label the period
  table has gets its cell, including a last label that stands for a partial
  month. A month with no label at all (before a clipped start, after the end)
  is blank. The year column is `Return` from
  the annual table. Colours scale to the grid's own values (display scaling).
- For every model: the period table, collapsed, newest first: period end,
  stance, held, return, balance, drawdown, and when compared the benchmark
  return and the active return.
- A non-monthly model has no grid.

**Drawdowns:** the drawdown chart from the `Drawdown` column of the model and
benchmark period tables. No tables (#347).

**Model Trades** (when the allocation table has asset rows or
`metrics.trades_report` is not None)

- "What it held": the asset rows of `build_allocation_table`, sorted by periods
  held, most first, across both universes with the ticker as tiebreak (the
  builder groups them by universe first). The first twelve show and the rest
  sit behind "show all".
- The trade log from `trades_report.trades`, newest first, using the trade's
  own fields: number, start, end, duration, stance, asset(s), return, benchmark
  return, excess return. An open partial trade (`is_open and is_partial`) shows
  "open" as its end, with the note `partial - includes returns through
  <as_of>`. Multi-asset holdings are formatted as `_format_holding_cell` does.
- `trades_report` exists only for monthly tactical models (Analytics requires a
  TAA config, non-empty indicator universes and `ME`; unchanged here). Other
  models have no trade log and no "Where it stands now" card.

**Settings:** the rows of `build_parameters_table`, grouped by its section
headers. A value over 260 characters is shortened to its first 200 characters
and an ellipsis, with the full value reachable (expander or `title`).

**No per-asset tabs or tables.** The report never renders `asset_metrics`
tabs, the same default as the workbook without `--excel-results-with-assets`.

### D10. Extra pages and site navigation

When `pages` is configured:

- Each regular file directly in the folder whose name ends in `.html`
  (case-insensitive) is the body of one page. Its content is inserted verbatim
  (UTF-8) inside the page shell's `<main>`. The file is caller-owned and
  trusted: it is not escaped or sanitised.
- A wrapped page's file name must match `[A-Za-z0-9._-]+`, so it is safe as a
  link without encoding, and must pass the device-name rule of D4. Any other
  name is a pre-run error naming the file.
- The navigation label is the file stem with hyphens and underscores turned
  into spaces and each word capitalised (`questions.html` gives "Questions").
  `index.html` is labelled "Home".
- `index.html`, if present, is the front page, and the models page moves to
  `models.html`. Otherwise the models page is `index.html`. A caller index
  spelled in another case (`INDEX.HTML`) is written to the site as lowercase
  `index.html`, so the front page opens on a case-sensitive filesystem too.
  Every other wrapped page keeps its file name as spelled.
- Every other top-level entry in the folder (files that are not `.html`, and
  subfolders with all their contents) is copied into the site as it is.
- Hyperlinks written inside extra pages are not checked.

Pre-run errors for the pages folder (D3): the folder is missing or not a
directory; two top-level entries have names that differ only by case; a
top-level entry is named `assets`, `models`, `models.html` or `.tassall-site`
(case-insensitive); an entry named `index.html` (case-insensitive) is not a
regular file; **any entry at any depth is a link** (D4). A subfolder that is a
junction into the build folder or the destination would otherwise pass the
root overlap check and be copied back into the site being built.

**One walk, used twice.** A single function walks the pages folder without
ever descending into a link, testing each entry for a link before anything
else is done with it, and raises on the first link it finds, naming it.

- The pre-run check uses it to validate the folder and to collect the page
  list for the navigation. It reads no file content.
- Writing the pages into the build (D3 step 7) uses the same walk again, so
  every entry is tested for a link immediately before it is read or copied.
  The copy does not use a library call that walks the tree on its own.

Both uses start by testing the pages root itself for a link, and both apply
the same top-level rules (reserved names, case-only duplicates, the index
rule, page file names).

**The checked page list is the plan.** The navigation was built from the first
walk, so the second walk must find exactly the same wrapped pages at the top
level: the same file names, no more and no fewer. A page that has gone, or a
new one (for example an `index.html` added after the check, which would need a
Home entry the navigation does not have), means the folder changed.

If the second walk finds a link, breaks a top-level rule, or finds a different
set of pages, publish stops with an error naming the entry, before any model
runs, and nothing is copied through a link.

**Navigation is computed once, in the parent, before the run.** It is an
ordered tuple of `(label, site-relative href)`: Home (if a caller index
exists), Models, then the other wrapped pages alphabetically by file name. With
no pages folder it holds only "Models". It travels to the workers on the
`SiteRequest` (D13), so a report page builds exactly the same navigation bar as
every other page, with `../` in front of each href.

**Wrapped pages and the page script.** A wrapped page carries embedded data
`{"kind": "page"}`. For that kind the shared script leaves `<main>` alone. (The
prototype script falls back to drawing the models page for an unknown kind;
that fallback is removed.)

**The offline guarantee covers what the engine generates and ships.** Extra
pages are inserted as written; if the caller's HTML references the network,
that is the caller's choice and is not checked.

### D11. `Model.title` from the INI `name:` key

- `Model` gains `title: str = ""`, hydrated from the `name` key, stripped. The
  key already appears on asset sections in `configs/assets.ini` and is ignored
  today.
- **Inheritance:** `name` is read like `notes`: through the section, the
  file-local `[DEFAULT]`, then the configured global `defaults.ini`. A section
  that sets `name:` to nothing overrides an inherited value with an empty
  title.
- The section key stays the model's identity. `Model.name`, lookups,
  `MODEL|` references, file names, run ids and every Excel surface are
  unchanged. `_model_display` in `excel.py` keeps returning `model.name`.
- `title` is annotation, not a parameter. `--set title=...` is rejected with
  its own message (for example: "Model field 'title' is display annotation read
  from the INI 'name' key and cannot be overridden; edit the INI instead."),
  beside the existing checks in `orchestrator.py`. The existing `name` message
  is unchanged. `title` also joins `non_overridable_fields`.
- Verify baselines are raw metadata plus fixed comparison fields and need no
  title.
- No validation beyond stripping; the pages escape it.
- Pages show the title when it is non-empty and the summary name otherwise.
- The field is named `title`, not `display_name`, because
  `RunSpec.display_name` already means something else.

### D12. Page shell, assets and embedded data

**Shipped assets** live in `src/tassall/presentation/site_assets/`:
`site.css`, `site.js`, the five SVG files and the ICO from `prototype/brand/`,
and `DM-Sans-OFL.txt`. `pyproject.toml` declares them as package data on
`tassall.presentation` (`site_assets/*`). `web.py` reads each one with
`importlib.resources.files("tassall.presentation").joinpath("site_assets",
name).read_bytes()` and writes the bytes out. It never treats the resource as a
filesystem path, so an installed (non-editable) engine works too.

`site.css` is the prototype's file. `site.js` starts from the prototype's file
with these changes:

- remove `renderHome`, `renderFamilies`, `renderFaq`, `staleNote` and every use
  of `DATA.content` and `DATA.deployed`;
- remove every calculation listed in D7;
- read the data shapes this spec defines instead of the workbook-derived ones;
- take every link from the embedded data (navigation, models page, report
  files); no file name is hard-coded in the script;
- handle `kind` values `models`, `report`, `failed` and `page`, with no
  fallback for an unknown kind;
- add the trading pins and the tags of D8;
- tolerate `null` everywhere a figure can be missing: chart series, heat-map
  inputs, sorting, formatting.

**Text safety in the script.** Every string from the embedded data is put on
the page as text (`textContent`, which is what the prototype's `h()` helper
does for its `text` option), never as HTML.

**Page shell.** Follows `PAGE` in `prototype/build.py.txt`: favicon links, the
stylesheet, the header with the logo (light and dark sources), the navigation,
"Run of <run label>", `<main>`, the footer, the embedded data, the script. The
footer reads "Backtested results, not a record of money actually invested."

**No outside resources.** Nothing the engine generates or ships may reference a
network URL for a script, style, font or image. XML namespace URIs inside SVG
files are not fetches and are fine.

**Embedded data.** Each generated page carries its data as JSON in
`<script id="data" type="application/json">`.

- Before encoding, the payload is normalised recursively: numpy and pandas
  scalars become plain Python values, dates and timestamps become ISO strings,
  and every missing value becomes `null`: non-finite floats (`NaN`, `inf`),
  `None`, `pd.NA` and `pd.NaT`. Missing values are tested first, before any
  date formatting, because `pd.NaT` is also a timestamp.
- Strings pass through unchanged. A placeholder such as `N/A` or an empty
  string stays that string; nothing is coerced to zero.
- Encoding uses `allow_nan=False`, so a non-finite value that escaped
  normalisation fails the build instead of producing a page that cannot parse.
- `<`, `>` and `&` in the JSON text are written as `\u003c`, `\u003e` and
  `\u0026`, so no model note or ticker can close the script element.

Text placed in HTML by Python (titles, navigation labels) is escaped with
`html.escape`.

**Run label.** One string for the whole site, made once by the CLI from the
publish start time, in the form `December 14, 2026`.

### D13. Contract additions

All in `contracts.py`.

```python
@dataclass(frozen=True)
class SiteRequest:
    """Picklable per-batch inputs for rendering report pages."""
    build_dir: Path
    run_label: str
    published: tuple[tuple[str, str, str], ...]   # (file key, section key, summary name)
    navigation: tuple[tuple[str, str], ...]       # (label, site-relative href)
    models_href: str                              # "index.html" or "models.html"


@dataclass(frozen=True)
class Constituent:
    """One MODEL-sourced part of a fixed-weight portfolio, for the site."""
    reference: str             # the reference as the INI spells it
    weight: int
    published_name: str = ""   # summary name of the published model, or ""
```

Both hold only paths, strings, integers and tuples, so they pickle under spawn.

`published` has one entry per publish spec. The **file key** is
`str(file_path.resolve())`. The **section key** is the section name exactly as
the model store returned it, with no case folding. The store has already
turned whatever case the user typed into the section's own spelling, on both
sides of the lookup, so an exact comparison is correct. Folding would be
wrong: `casefold()` maps `Straße` and `Strasse` to the same key, and the store
treats those as two different sections of one file. (The orchestrator's
constituent cache folds its key; that cache is not reused here and is not
changed by this issue.)

`RunSummaryRecord` gains three defaulted fields, so existing constructions are
unaffected:

- `title: str = ""` - `Model.title`.
- `constituents: tuple[Constituent, ...] = ()` - filled only in a publish (see
  below). Empty in every ordinary run.
- `report_file: str = ""` - the site-relative path of the report page written
  for this run, empty when none was written.

`_build_summary_record` fills `title`, and `constituents` from what it is
given; `_build_failure_record` fills `title` when a model was loaded.

**Resolving constituents is the orchestrator's job, through the model store.**
A `MODEL|` reference is not always a section name. The store resolves it with
the full target grammar, so `MODEL|core` (another letter case) and
`MODEL|blend.ini` (a file with one section) both load today. (The
`file.ini:SECTION` form cannot: `_parse_model_reference` rejects the colon.)
Comparing the reference text with published names
would miss the file-name form. So:

- One orchestrator helper, called from `_execute_loaded_run` only when a site
  request is present, builds the constituents of a fixed-weight `PORTFOLIO`
  model (the D9 test). For each `model.tickers` entry whose source is `MODEL`,
  in configured order, it calls
  `self.model_store.resolve_reference(reference, config_dir=config_dir)` - the
  same call that ran the constituent - takes the file key and section key from
  the `(file_path, section_name)` it returns, and looks them up in
  `site.published`. A hit gives
  `published_name`; a miss (an excluded model, or one outside the scan) leaves
  it empty.
- Every other model, including a `PORTFOLIO` without fixed weights, has no
  constituents.
- The same tuple goes to `render_report` (the weights bar) and to
  `_build_summary_record` (the models page pins and the Blend type).

`web.py` does no reference matching of its own. It shows `reference` as text
and uses `published_name` for the link and the pin. Because the link is built
from the summary name, it reaches the placeholder page when the constituent
failed, and it works for a constituent whose summary name carries its file
name.

`WebPresenter` replaces the stub in `web.py`. Its docstring's "Never receives:
Model" line is removed; like `ExcelPresenter` it receives the hydrated `Model`
(see the "Superseded rule" note in `docs/layers/presentation.md`).

## Implementation

Land in tiers, one commit each, suite green after every tier:

1. **Contracts and config.** `PublishConfig`, `AppConfig.publish`,
   `SiteRequest`, the `RunSummaryRecord` fields, `Model.title` and its
   hydration, the `[publish]` loader, the `title` override rejection.
2. **Report rendering.** `web.py` report payload and page writer, the shared
   period-table builder in `excel.py`, the shipped assets and package data.
3. **Orchestrator hook.** The `site` argument through serial and parallel
   paths, `report_file` on the record.
4. **Publish mode.** Flag validation, summary names, navigation, pre-run
   checks, dry-run plan, build folder preparation, models page, extra pages,
   placeholders, copy, exit status, auto-open.
5. **Docs.**

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. New presentation tests go in
`tests/presentation/test_web.py` and `tests/presentation/test_cli_publish.py`;
config tests extend `tests/test_config.py`. Tests read the embedded JSON back
out of the written HTML and assert on it; they do not execute JavaScript.

Config and contracts:

- Missing `[publish]` gives `PublishConfig()`; a full table round-trips; each
  wrong type raises `AppConfigError` naming `publish.<key>`; a duplicate
  trading name raises; an unknown key warns.
- An ordinary (non-publish) run with a well-typed `set` list holding a bad
  override runs normally.
- `Model.title`: hydrated from `name:` and stripped; empty by default;
  inherited from a file `[DEFAULT]`; a section value overrides the inherited
  one; an explicit blank in a section gives an empty title.
- `--set title=x` is rejected with the title message, and `--set name=x` still
  gives the existing name message.

Report page (using existing fixtures such as `TDM_TEST`):

- Every figure in the embedded payload equals the corresponding builder or
  contract value (summary rows, annual rows, period rows, metrics rows, trade
  rows). `np.allclose` for float arrays.
- A NaN in the results becomes `null`; an `N/A` cell stays the string `N/A`;
  the page's JSON parses with a strict parser.
- A model note containing `</script>` and `&` cannot break out: the written
  file has exactly one data script element and its JSON round-trips the note.
- Fixed-weight `PORTFOLIO` of plain assets: parts with weights and rebalance
  frequency, no links.
- Fixed-weight blend, one case per way a reference can be spelled: the section
  name, the section name in another letter case, and a single-section file
  name (`MODEL|file.ini`). Each part shows the reference as spelled and links
  to the published model's report. A part whose
  constituent is excluded has no link. A part whose constituent failed links to
  its placeholder page.
- A `PORTFOLIO` without fixed weights (a membership universe) has no parts and
  renders.
- An `ASSET` model whose section name differs from its ticker but whose ticker
  equals the benchmark ticker is not compared; a `status: benchmark` model with
  a different benchmark ticker is compared.
- A monthly model whose window starts mid-year and ends mid-year: the grid has
  one cell per available period, blanks elsewhere, and year totals equal the
  annual table.
- A monthly model whose window ends mid-month: the last period label keeps its
  cell and its value equals the period table's last row.
- Payload normalisation: `None`, `pd.NA` and `pd.NaT` each become `null`.
- A non-monthly model has no grid and no trades, the tab is labelled for its
  period, and the page renders.
- Current signal cases: no signal, a signal with no open trade, awaiting data,
  several assets.
- A universe hypothetical missing from `universe_metrics` leaves its two cells
  blank and keeps the held-period figures.
- Navigation and breadcrumb hrefs written into a report for three site shapes:
  no pages, extra pages without an index, a caller index plus extra pages.
- A report is written under a temporary name and only appears under its final
  name when complete; a render failure leaves no file under the final name.
- The Excel workbook for the same run is unchanged by the shared builder
  (existing Excel tests pass unmodified).

Models page:

- Rows, Score and the type derivation for each of the five types.
- Missing Score: the row's score is `null` in the payload. Sorting it last and
  leaving it uncoloured happen in the page script, so they are checked on the
  owner's browser pass.
- Lede: two rows in the same start year, one with a decorated date, read as one
  year; two different years are both listed; the all-failed case.
- Pins: listed model first, sleeves beneath in weight order, a sleeve
  referenced in another letter case and one referenced by file name both
  pinned, a sleeve outside the published set not pinned, no double pin.
- An ordinary (non-publish) run of a blend leaves `constituents` empty.
- Two sections in one file whose names differ but case-fold alike (`Straße`
  and `Strasse`), each the sleeve of a **different** blend (one portfolio
  cannot hold both: the duplicate-ticker check folds case). Each blend links
  to and pins its own sleeve.
- Failed records are listed with their message, have no row, and link to a
  placeholder page that exists.
- The page is `index.html` without a caller index and `models.html` with one.

Site assembly and copy (all on `tmp_path`):

Link tests make a directory junction on Windows (`_winapi.CreateJunction`,
which needs no privilege) and a symlink elsewhere, and skip only where neither
can be made. They all run on local `tmp_path` folders; none needs a Drive.

- `report_file_name`: the slash-and-parentheses example, an all-punctuation
  name, an over-long name; `CON`, `CON.notes` and `LPT1.returns` refused in
  mixed case; `CONSOLE.notes` accepted.
- Owned-folder rule: missing, empty and marked folders are accepted; a
  non-empty unmarked folder is refused; a directory named `.tassall-site` does
  not count as a marker.
- Root overlap: every refused pairing (build and destination, build and pages,
  destination and pages; equal, parent, child), a pair differing only by case
  on Windows, and the destination equal to the output folder. In each case a
  sentinel file outside the site is still present afterwards.
- A root that is a link: a build folder that is a link to a marked folder
  elsewhere is refused before the run, and a sentinel inside that other folder
  is still present. The same for the destination. A root that is a dangling
  link is refused too, not treated as a missing folder.
- A pages root that is a link is refused by the root check, and the pages walk
  is never called for it (assert on a patched walk function).
- A build folder reached through a linked parent (`output` is a link, `site`
  inside it is a real marked folder) is owned: publish proceeds and clears it.
  This pins the trusted-parent rule of D4.
- A link inside the pages folder, nested two levels down and pointing into the
  build folder, is refused before the run and names the entry.
- A pages subfolder swapped for a link after the pre-run check and before the
  pages are written: publish stops before `run_batch` is called, and nothing
  from the link's target appears in the build.
- The root checks run again before the build is cleared and before the copy: a
  root swapped for a link after the pre-run checks is refused at that point and
  its target is untouched.
- Reachability: a missing destination under an existing folder is accepted and
  not created; one whose nearest existing ancestor is a file is refused.
- Preparing the build folder removes a stale report from a previous build.
- Copy: files overwritten in place; a stale destination file removed; a stale
  directory removed with its contents; an empty directory that is in the build
  kept; a path that was a file and is now a directory, and the reverse; the
  marker written first; an unowned destination refused.
- Marker: a marker hard-linked to a witness file outside the folder is still
  the same file as its witness (`os.path.samefile`) and has the same bytes
  after preparing the build folder and after a copy.
- Marker collision (an entry named `.tassall-site` appears after the ownership
  check, while a missing marker is being written): a valid marker file is left
  untouched and publish carries on; a directory or a link of that name stops
  publish before anything is copied or pruned, a sentinel file in the
  destination is still present, and the exit status is 1.
- Build preparation order: an invalid `.tassall-site` entry and a sentinel file
  are both put into an initially empty build folder after the root recheck.
  Both survive, neither `models/` nor `assets/` is created, and `run_batch` is
  never called.
- Refused versus failed: a `PermissionError` while creating the destination
  marker prints the exact `Site NOT published: <reason>` line; an `OSError`
  injected mid-copy prints the distinct `Site NOT fully published` lines. Each
  keeps the local site, requests the front page open once, and exits 1.
- Pages changed after the check: a page added (including a new `index.html`)
  or removed between the two walks stops publish before `run_batch` is called.
- Hard link: a destination file hard-linked to a sibling outside the site
  receives the new content, and the outside sibling keeps its original bytes.
- Zero link count, with the count read and the volume helper replaced: on a
  volume answering "no" the file is overwritten in place (the same file, not a
  new one); on a volume answering "yes" and on one answering "unknown", a
  destination file that really is hard-linked to an outside sibling gets the
  new content and the sibling keeps its original bytes.
- Volume helper, with the Windows calls replaced: a local volume without the
  hard-link flag answers "no"; a UNC destination and a `DRIVE_REMOTE` volume
  answer "unknown" even when both lookups succeed and report no hard-link
  support; drive types `DRIVE_UNKNOWN` and `DRIVE_NO_ROOT_DIR` answer
  "unknown"; a failed lookup answers "unknown".
- A destination that does not exist is not created by the pre-run checks, by a
  dry run, or by a publish with a failed model.
- Links: a link in the destination is removed itself and its target is
  untouched, both at the top level and inside a stale directory.
- An interrupted copy (an injected `OSError` partway) reports the copy failure,
  exits 1 and keeps the local site; the next publish completes the copy.
- Extra pages: wrapping, labels, order, the index rule, verbatim copy of other
  entries; a caller `INDEX.HTML` is written as `index.html`; each reserved name
  in mixed case, a case-only duplicate, an unsafe page file name, a device-name
  page (`aux.html`, checked on the name alone) and a directory named
  `index.html` are each refused.
- A wrapped page's embedded data is `{"kind": "page"}`.
- No file the engine generates or ships references `http://` or `https://` in
  a `src` or `href` attribute.
- Every shipped asset, including the binary ICO, is readable through
  `importlib.resources` and arrives in the built site byte for byte.

Batch wiring:

- The `tests/test_orchestrator.py` tests that build a `RunTask` are updated for
  the new element, and a `SiteRequest` survives a pickle round trip.
- A real two-worker batch over CSV-backed test models: every parent record's
  `report_file` names a readable report; with one run forced to fail in
  rendering, its record is a failure and the sibling pages are intact.
- HTML reports are not counted in the workbook path list.

CLI:

- Each rejected flag combination produces its error; each accepted one
  proceeds.
- Publish passes `open_per_model=False` and `open_summary=True` to `run_batch`.
- No resolved models gives the existing error.
- `--publish --dry-run` prints the run list and the plan; nothing is written,
  run or opened.
- Each pre-run check fails before `run_batch` is called.
- A model that fails to load appears in the failed list under its section name,
  not the `file.ini:SECTION` token.
- A failing model: the build completes, the copy is skipped, the destination is
  untouched, the front page open is requested once, the exit status is 1.
- A clean run: copy performed, exit status 0, the front page open requested
  once.
- Serial and parallel (`--workers 2`) publishes produce the same set of report
  files.
- Without `--publish`, `run_batch` receives no site request and no `site`
  folder is created.

Acceptance:

- From the engine root, `tassall --publish` runs the resolved example set
  (11 models at the time of writing), exits 0, and writes `output/site` with a
  report for every record and a models page whose lede lists the differing
  start years. A second run leaves no stale files.
- **Package check, once, reported in the implementation entry:** build a wheel
  (`python -m pip wheel . --no-deps -w <tmp>`), confirm every file under
  `site_assets/` is inside it, install it into a scratch environment outside
  the checkout, and confirm the assets load there.
- **The owner's browser pass,** after implementation, from the Google Drive
  folder over `file://`, in light and dark mode. It covers what payload tests
  cannot: every tab opens and a tab link (`#metrics`) lands on its tab; the
  models table sorts on each column with the pinned rows staying on top in pin
  order; a row with no Score sorts last in both directions and has no heat
  colour; filters and search work; links from a report back to the models page
  and to a sleeve's report work; and one monthly tactical model, one blend and
  one asset agree with their workbooks.

## Constraints

- **No new runtime or development dependency.** `web.py` uses the standard
  library only (`json`, `html`, `shutil`, `os`, `sys`, `ctypes`,
  `importlib.resources`, `pathlib`). No template engine, no chart library, no Markdown library, no
  browser-test tooling. `requirements.txt` is unchanged.
- **xenon:** `--max-absolute B --max-modules B --max-average A` on `src/`
  (cyclomatic complexity <= 10 per function). Today `main` and
  `_validate_main_args` are at 9, `run_batch` and the parallel dispatcher at 7,
  `_execute_loaded_run` at 4. So: publish flag validation and the publish flow
  are their own functions, `main` gains one dispatch branch and nothing else,
  and site assembly and the copy live in `web.py`, not `cli.py`.
- **mypy strict** on everything in `src/`.
- **All dataclasses in `contracts.py`.**
- **Presentation does zero computation** (D7). `web.py` must not import numpy
  for arithmetic or call pandas aggregation, cumulative or resampling methods.
- **Layer boundaries.** `web.py` reads `BacktestResult`, `MetricsResult`,
  `Model` and `RunSummaryRecord`. It never reads an INI file, never fetches
  prices, and never touches `IndicatorData` or `SignalData` directly.
- **`excel.py` has no import dependency on `cli.py`,** and `web.py` must not
  either. `presentation/__init__.py` keeps exporting `ExcelPresenter` only.
- **Never delete outside an owned folder, and never follow a link** (D4).
- **`output/` stays gitignored.** No generated site is committed. Test output
  goes to `tmp_path`.
- **Plain hyphens** in all prose, console and log text; no em-dashes.
- **Naming:** `snake_case` Python; the shipped JavaScript keeps the prototype's
  own style and is not subject to the Python naming rule.

## Docs

- `docs/layers/presentation.md`: status line, Responsibility (the display rule
  as stated in D7), Files, Contracts -> Input, a new "Product 3 - Static site"
  section, the CLI section, and the Deferred entry (static pages landed; the
  hosted application remains).
- `docs/ARCHITECTURE.md`: the layer-stack line for Presentation and the
  "Presentation Phase 2 - Web UI" entry under "Deferred / Future".
- `CLAUDE.md`: the deferred-features bullet (static HTML publish landed via
  #346; the hosted Web UI stays deferred) and the app-config line (`[publish]`).
- `docs/AGENTS.md`: the Presentation row in Build Status.
- `docs/USAGE.md`: `[publish]` under "Application Config", a "Publishing the
  site" section (including that the engine root has no `[publish]` table, what
  the owned-folder rule means for choosing a destination, and the known limit
  for a filesystem mounted inside a site folder, D4), and "Flags at a Glance".
- `docs/MODEL-CONFIG.md`: the `name` key under "Identity and annotation".
- `docs/layers/model-store.md`: `title` hydration and inheritance.
- `docs/decisions/2026-12.md` plus its `docs/DECISIONS.md` index line: one
  entry recording the static-site decision, the display rule, the owned-folder
  rule and the engine/lab split for extra pages. It narrows the Web UI
  deferral; no older entry is edited.

## Files

New:

- `src/tassall/presentation/site_assets/` (`site.css`, `site.js`, five SVG
  files, one ICO, `DM-Sans-OFL.txt`)
- `tests/presentation/test_web.py`, `tests/presentation/test_cli_publish.py`

Changed:

- `src/tassall/contracts.py`, `src/tassall/config.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/web.py`, `cli.py`, `excel.py`
- `pyproject.toml`
- `tests/test_config.py`, `tests/test_orchestrator.py`
- the docs listed above

Not changed: `tassall.toml`, `requirements.txt`, `configs/*.ini`, everything
under `issues/346-feat-publish-html-site/prototype/` (reference only).

## Deferred

- **A hosted or interactive web application.** Still deferred.
- **Worst-drawdown tables, rolling returns, the up-and-down-market table and
  the running total of active return.** Analytics work, tracked in #347. Their
  tabs and sections switch on when it lands.
- **Trade log and current signal for non-monthly models.** An Analytics limit
  today; no issue filed.
- **Signal score history** (the workbook's three signal tabs).
- **Per-asset report pages.**
- **Using `title` in Excel output.**
- **A weights view for point-in-time membership portfolios.**
- **A model family concept or an INI `type:` field.** The Type column is
  derived for now and is expected to follow families once they are defined.
- **Link checking in extra pages.**
- **Automated browser tests.** They need new tooling; the interaction checks
  are on the owner's browser pass.
- **Moving the shared table builders out of `excel.py`** into a neutral module.
- **Lab-side work:** converting the lab's content into files in a pages folder,
  adding `[publish]` to the lab's `tassall.toml`, creating the dedicated Drive
  subfolder, renaming section keys that contain special characters.

## Review log

### Review #1 (Codex, 2026-12-14): NO-GO, folded in v2

| # | Finding | Disposition |
|---|---------|-------------|
| 1 | The engine-wide `2008-07-01` start leaves the universe demos (2000-2003) with no periods | Accepted; owner decision: no `[publish]` table at the engine root (D2, Acceptance). |
| 2 | The copy could destroy caller inputs; links; odd names | Accepted: three-root overlap check, regular-file marker, recheck before destructive work, links never followed, name rules (D3, D4, D5, D10). |
| 3 | First-copy and retry semantics | Accepted: read-only pre-run checks, type reconciliation, copy-failure status and message (D3, D5). |
| 4 | Workers cannot build the report shell | Accepted: navigation computed in the parent and carried on `SiteRequest`; `kind: "page"`; offline guarantee scoped (D10, D12, D13). |
| 5 | Resolved, named and published sets differ | Accepted: summary name set on every publish spec, case-insensitive reference lookup, placeholder pages for failed models, temp-then-rename writes (D3, D6, D13). |
| 6 | Membership portfolios have no fixed weights | Accepted: weights card and `constituents` only for fixed-weight portfolios (D9, D13). |
| 7 | Missing and mixed display values | Accepted throughout D7-D9 and D12; the Settings item count is removed. |
| 8 | Title inheritance and override failure timing | Accepted: inherits like `notes`, its own `--set` message, `set` failure stages stated (D2, D11). |
| 9 | Batch wiring, gates and acceptance | Accepted, with two parts declined (below). |

Declined:

- **A 49-versus-50-run threshold test.** Big-batch mode is existing `run_batch`
  behaviour that publish passes through unchanged and existing tests already
  cover. The spec tests what publish controls: the open flags it passes.
- **An automated browser smoke test.** It needs browser tooling, a new
  development dependency, for one feature. The interactions it would cover are
  listed explicitly on the owner's browser pass, and the logic they depend on
  (pin order, links, navigation) is asserted in the embedded data.

### Review #2 (Codex, 2026-12-14): NO-GO, folded in v3

| # | Finding | Disposition |
|---|---------|-------------|
| 1 | Roots and the pages source can be links | Accepted: a root that is a link is refused; a link at any depth in the pages folder is refused; the three root checks run before the run, before the build is cleared and before the copy; `publish_site` receives the pages folder (D3, D4, D5, D10). |
| 2 | Windows ownership and retry rules | Accepted, with one part declined (below): reachability stops at the drive or UNC anchor; the link count comes from a fresh `os.lstat`; an existing marker is never touched; only stale directories are removed (D3, D4, D5). The v3 rule that a multiply linked marker is not a marker was dropped in v4 as unnecessary. |
| 3 | Device names with further dots (`CON.notes.html`) | Accepted: the rule tests the part before the first dot of the completed file name, on every host, for report files and wrapped pages (D4, D10). |
| 4 | A `MODEL|` reference is not always a section name | Accepted: the orchestrator resolves each constituent through the model store and carries the published name on a `Constituent`; `web.py` does no matching (D8, D9, D13). |

Smaller points accepted: the engine-window wording (D2); a caller `INDEX.HTML`
is written as `index.html` (D10); a partial last month keeps its grid cell
(D9); `None`, `pd.NA` and `pd.NaT` become `null` (D12); the override tuple is
passed as a list (D2); a missing Score's sort order is on the browser pass.

Declined:

- **In-place overwrite only for a confirmed single hard link, failing when the
  count cannot be established.** On the owner's Google Drive volume (FAT32, no
  hard-link support) `os.lstat(path).st_nlink` is 0 for every file. That rule
  would either refuse the real destination or delete and recreate every file
  there, which is exactly what overwriting in place exists to avoid. The spec
  removes before writing only when the count is greater than 1, which is the
  one case where another path shares the file (D5). (Review #3 refined this:
  see below.)

### Review #3 (Codex, 2026-12-14): NO-GO, folded in v4

| # | Finding | Disposition |
|---|---------|-------------|
| 1 | Pages were discovered before the roots were checked; dangling links; a link in a root's parent path; the pages folder can change after the check | Accepted, with the parent-path part settled by the alternative the review offered (below): discovery moved inside the pages check after the root checks; link test before `exists()`; one no-follow walk used for the check and again for the copy; the pages are written before the run (D3, D4, D10). |
| 2 | A zero link count can hide a second link on a volume that supports hard links | Accepted: zero is overwritten in place only on a volume known not to support hard links; otherwise the entry is removed and rewritten (D5). |
| 3 | `casefold()` on the section key can merge two sections of one file | Accepted: the section key is the store's exact spelling (D13). |

Smaller points accepted: `_parse_model_reference` is what rejects the colon
form (D13); missing values are tested before date formatting (D12).

Settled differently from the review's first suggestion:

- **Checking every existing parent of a root for links.** The review offered
  two fixes: check each path component, or define where trust starts. The spec
  takes the second (D4, "Where link checking starts"). Parents are the user's
  choice of location, and refusing a linked parent would break ordinary setups
  such as an output folder junctioned to another disk. The marker inside the
  folder actually reached is what permits deleting. The test the review asked
  for (an intact sentinel under a linked build parent) is therefore replaced by
  one that pins the opposite, intended behaviour.
- **Applying the link-count distinction to the marker.** Not needed: the marker
  no longer has a link-count condition at all, because publish never writes to,
  replaces or removes an existing marker (D4, D5).

### Review #4 (Codex, 2026-12-14): NO-GO, folded in v5

One blocking finding; the other four items were passes with small tightenings.

| # | Finding | Disposition |
|---|---------|-------------|
| 1 | A filesystem mounted on a subfolder of a marked root (a Linux bind mount) is not a link, so a destructive walk can delete what it holds | Settled by the alternative the review offered: stated as a known limit in the ownership guarantee and in `docs/USAGE.md` (D4). No mount detection is added. |
| 2 | The second pages walk | Accepted: it tests the pages root first, applies the same top-level rules, and must find the same page list the navigation was built from (D10). |
| 3 | Volume root for UNC and SUBST paths | Accepted: `GetVolumePathNameW` first, "unknown" on any failure; a count above 1 always replaces the entry (D5). |
| 4 | Marker | Accepted: exclusive creation of a missing marker; the test uses a hard-linked witness (D4, Tests). |
| 5 | Case-fold fixture | Accepted: two separate blends (Tests). |

Why finding 1 is a stated limit and not a check: the folder the mount would sit
in already carries a marker saying everything in it is replaced; Windows
mounted folders are already caught as junctions; and detecting a
same-filesystem bind mount means parsing Linux mount tables, in a tool whose
one publishing machine is the owner's Windows PC. (v5 also argued that such a
mount needs administrator rights. Review #5 corrected that: a user namespace
can allow it. The argument was removed in v6.)

### Review #5 (Codex, 2026-12-14): NO-GO, folded in v6

| # | Finding | Disposition |
|---|---------|-------------|
| 1 | Guarantee wording; the administrator-rights rationale is wrong | Accepted: "at or below a checked root"; the rationale is removed (D4). |
| 3 | A successful lookup on a network path can describe the wrong volume | Accepted: a UNC destination or a `DRIVE_REMOTE` volume is always "unknown" (D5). |
| 4 | Ignoring an exclusive-create collision lets an invalid `.tassall-site` entry stand in for a marker | Accepted: on collision the entry is tested with the marker rule; an invalid one stops publish before anything is deleted, copied or pruned. A "copy refused" outcome is defined (D4, D5). |

Items 2 and 5 were passes.

### Review #6 (Codex, 2026-12-14): NO-GO, folded in v7

Items 1 and 2 were passes. All three changes below are accepted as written.

| # | Finding | Disposition |
|---|---------|-------------|
| 2 | Drive types 0 and 1 establish no local drive | Accepted: both answer "unknown" (D5). |
| 3 | Build preparation cleared the folder before establishing the marker | Accepted: recheck, then marker, then clear, the same order as the copy (D4). |
| 4 | An error creating the destination marker matched both "copy refused" and "copy failure" | Accepted: refused covers steps 1 and 2 including any `OSError` there; failure covers steps 3 and 4 (D5). |
