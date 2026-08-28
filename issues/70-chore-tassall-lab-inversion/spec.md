# Invert to a tassall-lab workspace repo (#70)

**Type:** chore - workspace inversion migration; zero engine code
**Files:** `CLAUDE.md`, `docs/USAGE.md`, `docs/DECISIONS.md`, `configs/*.ini`
(cleanup), `.claude/skills/pv-refresh/` (removed); plus out-of-repo creation of
the `tassall-lab` repo
**Branch:** chore/tassall-lab-inversion  (this PR closes #70)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Create the private sibling repo `tassall-lab` as the owner's research workspace
and run root, and re-scope the public `tassall` repo to be the engine only.
After this lands:

- All personal research assets are version-controlled in `tassall-lab`:
  personal model INIs (today gitignored in `configs/private/`), PV/LZP export
  data (today gitignored in `data/custom/{PV,LZP}`), research spreadsheets,
  notes, and promoted baseline outputs (today uncommitted strays in `docs/`).
- The tassall working tree goes clean: the perpetual uncommitted workbench
  (config edits, scratch docs) is resolved by migrating its content lab-ward
  and re-scoping the public configs to curated frozen examples.
- Running backtests moves to the lab: activate the shared venv,
  `cd tassall-lab`, run `tassall <MODEL>` exactly as today.

Why it works with zero engine code (verified against current source):

- `src/tassall/config.py:112` discovers `tassall.toml` at `Path("tassall.toml")`
  relative to the process CWD, and every `[paths]` value resolves against CWD.
  A `tassall.toml` in the lab makes the lab the run root.
- `src/tassall/model_store/model_store.py:142` guards the private-dir scan with
  `if private_dir.exists()`: a lab with no `configs/private/` is a silent no-op.
- The `tassall` CLI is on PATH from the shared venv (editable install), so it
  runs from any directory.

Two-persona model (design frame, goes in the DECISIONS entry):

- A future user clones `tassall/` and works **in place** - the repo is a
  complete runnable workspace with example configs they edit freely (they never
  push). This persona keeps working unchanged.
- The **lab pattern** is the optional discipline for anyone who also commits to
  the engine repo (currently only the owner): research lives in a sibling
  private repo that is the run root; the engine repo stays clean.

## Scope

**In:**
- Create the private GitHub repo `tassall-lab`, sibling clone at
  `C:\Users\matts\Projects\tassall-lab`, seeded with the layout below.
- Migrate: `configs/private/*` (as-is, no renames), `data/custom/PV`,
  `data/custom/LZP`, the personal items among the workbench files (inventory
  below, adjudicated live with Matt), promoted baselines from
  `output/reference/` and `docs/reference/`.
- Re-scope public `configs/*.ini` to curated frozen examples (with Matt).
- Engine-repo housekeeping: `CLAUDE.md` note, `docs/USAGE.md` workspace
  section, `docs/DECISIONS.md` addendum, remove `.claude/skills/pv-refresh/`.
- Lab bootstrap: `tassall.toml`, `.gitignore`, `CLAUDE.md`, `.claude/`
  (settings, `open-issue` + relocated `pv-refresh` skills).

**Out:**
- Any engine code change. `private_dir`, `pv_dir`, `lzp_dir`,
  `custom_data_dir` stay in `AppConfig` untouched; their cleanup is recorded on
  #246.
- Adapter-code extraction (#246; sequenced after this).
- Entry-points/plugin machinery, config layering, `tassall init` scaffolding,
  git-history scrubbing, engine/cli/web repo split (all recorded as deferred on
  #70).
- `configs/test/` - untouched; the suite depends on it.

## Design

### Lab repo layout (decided)

```
tassall-lab/
  tassall.toml        # run-root app config (below)
  configs/            # living catalog: infrastructure INIs + personal models
  data/PV/            # from tassall data/custom/PV (custom/ level dropped)
  data/LZP/           # from tassall data/custom/LZP
  data/scraped/       # scraped sources, room to grow (created empty)
  docs/               # notes.md, research spreadsheets
  docs/reference/     # promoted baseline outputs (deliberate, by-hand promotion)
  output/             # gitignored - regenerated
  .tassall_cache/     # gitignored - ephemeral
  .gitignore
  CLAUDE.md
  .claude/
```

Lab `tassall.toml` (complete):

```toml
# tassall.toml - lab run-root config. Run tassall from this directory.

[paths]
output_dir = "output"
cache_dir = ".tassall_cache"
config_dir = "configs"
pv_dir = "data/PV"
lzp_dir = "data/LZP"

[cache]
max_age_hours = 12

[logging]
default_level = "quiet"
```

Notes: `private_dir` and `custom_data_dir` are omitted - their engine defaults
point at directories that will not exist in the lab, and both are guarded
(`model_store.py:142`; `CustomSource` only resolves on CUSTOM-source tickers,
which lab configs migrating from the engine repo may use only if the relevant
CSVs are also migrated - migration checks for `CUSTOM|` tokens in migrated
INIs and moves the referenced CSVs if any).

Lab `.gitignore` (complete): `output/`, `.tassall_cache/`, `__pycache__/`,
`.claude/settings.local.json`, `Thumbs.db`, `Desktop.ini`. Everything else is
tracked - version-controlling the PV/LZP workbooks, data, and INIs is the point
of the repo.

Tracking policy: `output/` (ignored) is what runs produce; `docs/reference/`
(tracked) is what Matt deliberately promoted as a baseline. Promotion is
by-hand file moves, never automated.

No lab venv: the shared `tassall/.venv` (editable install) serves both repos.
No submodule, no nested checkout; the repos are linked only by the venv install
and a CLAUDE.md pointer.

### Configs: copy-and-diverge (decided)

Seed `tassall-lab/configs/` from the **working tree** (workbench edits
included), plus all of `configs/private/*.ini` promoted to first-class files,
names unchanged. From then on the lab catalog is the living truth; the public
catalog is frozen examples. Drift between them is accepted and correct:
public = documentation, lab = desk. There is no layering, no sync mechanism,
and no scaffolding; the engine never writes or copies configs, so engine
upgrades cannot touch lab files. Schema changes are caught by engine INI
validation failing fast on stale lab fields; catch-up is a workflow habit.

Migration-time assert: no filename collision between promoted ex-private files
and seeded files (expected clean: `mjs-*` prefix vs `tdm`/`adm`/etc.).

### The workbench sort: the stranger test (decided)

For each uncommitted/untracked file - or section within a file - ask: *would
someone cloning tassall to learn or use the engine expect this content?*
Public-ward content stays (or gets committed) in example quality; content that
encodes Matt's research state (tuned variants, sweep provenance comments,
scratch notes, promoted baselines) goes lab-ward. The lab copy is seeded from
the full working-tree version first, so nothing is lost when the public copy is
then edited down.

**Adjudication guarantee:** the sort is executed interactively with Matt, file
by file. Nothing is reverted, staged, discarded, or committed on the
implementer's judgment alone. This is a hard constraint.

Known inventory as of spec-writing (2026-08-28), with the expected (not
binding) disposition:

| File | State | Expected |
|------|-------|----------|
| `configs/adm.ini` | modified | split: lab gets working-tree copy; public cleaned (paper-lineage ADM variants + EP walkthrough stay) |
| `configs/assets.ini` | modified | split: lab full copy; public cleaned reference catalog |
| `configs/defaults.ini` | modified | split: lab keeps workbench defaults (e.g. open-run end_date); public keeps documented defaults |
| `configs/tdm.ini` | modified | split: lab full copy; public keeps paper-lineage TDM baselines |
| `configs/reference.ini` | untracked | lab-ward (sweep-reference config) |
| `docs/notes.md` | modified (tracked) | lab-ward content; public copy reverted or retired, Matt's call |
| `docs/AssetBackfills.xlsx` | modified (tracked) | Matt's call: backfill-chain documentation (public) vs research workbook (lab) |
| `docs/Top-20-Companies-By-Market-Cap.xlsx` | untracked | lab-ward |
| `docs/reference/Model_Backtest_20260817181916.xlsx` | untracked | lab-ward (`docs/reference/`) |
| `docs/ARCHITECTURE.md` | modified | inspect with Matt: real doc edits get committed normally (separate commit), stale edits dropped |
| `docs/CHEATSHEET.md` | modified | same as ARCHITECTURE.md |
| `output/reference/*.xlsx` (gitignored) | on disk | lab-ward: promoted workbooks to lab `docs/reference/`, rest to lab `output/` or left behind, Matt's call |
| `.tassall_cache/` | on disk | optional copy to lab (saves refetching); never tracked |

### What deliberately does NOT change in the engine repo

- `.gitignore`: verified current content stays correct as-is. `data/`,
  `output/`, `configs/private/` remain ignored - the in-place persona still
  needs all three ignores. No edit.
- Root `tassall.toml`: keeps its current defaults (including
  `data/custom/PV` etc.) so an in-place clone works unchanged. No edit.
- `configs/test/`: untouched.
- All engine source and tests: untouched.
- Registry keys, contracts, layer boundaries: untouched.

### `.claude/` and skills (decided)

- `.claude/skills/pv-refresh/` **moves to the lab** (it operates on PV data,
  which now lives there). Lab copy updates its internal paths
  (`data/custom/PV` -> `data/PV`; `configs/assets.ini` -> lab's copy). The
  tassall copy is deleted on this branch.
- `open-issue` is **copied** (not moved) to the lab: research sessions surface
  engine issues; the skill already targets the tassall repo explicitly and
  works from any CWD.
- All other lifecycle skills stay tassall-only (engine work happens in tassall
  sessions).
- Lab `CLAUDE.md`: short research-desk context - engine is `../tassall` (read
  its docs), lab conventions (variant tracking style, sweep winner selection by
  composite RANK Score, `docs/reference/` = promoted baselines, run root
  mechanics).
- Lab `.claude/settings.json` seeded from tassall's, paths adjusted.
- Claude project memory: split-copy at migration (research-arc memories to the
  lab's project-memory space; engine-process memories stay; user-preference
  memories copied to both). Claude housekeeping, not part of the PR.

### DECISIONS entry

Add a `docs/DECISIONS.md` addendum (newest-first, dated) recording: the
inversion and two-persona model, copy-and-diverge with accepted drift, the
lab as run root via CWD discovery, what deliberately did not change
(`.gitignore`, root `tassall.toml`, `AppConfig` paths - pointer to #246), and
the explicitly deferred items (plugin machinery, config layering, scaffolding,
repo splits).

## Implementation

Recommended implementer: **Claude direct**. The core of the work is live
file-by-file adjudication with Matt, which does not fit the Codex hand-off
model. Codex reviews this spec only.

Sequencing (tiers; the branch only ever contains tassall-side artifacts):

1. **Tier 1 - create and seed the lab (out-of-repo).** Create private GH repo
   `tassall-lab` (`gh repo create`), clone as sibling. Seed layout, lab
   `tassall.toml`, `.gitignore`, `CLAUDE.md`, `.claude/`. Copy configs
   (working tree + private, collision assert), move PV/LZP data, sort the
   workbench inventory with Matt (lab-ward copies land here). Initial commit +
   push in the lab repo.
2. **Tier 2 - verify the lab runs.** Acceptance runs below. Nothing merges in
   tassall until these pass.
3. **Tier 3 - tassall-side cleanup (on this branch).** With Matt: edit public
   `configs/*.ini` down to frozen examples; resolve `docs/` strays per the
   sort; delete `.claude/skills/pv-refresh/`; update `CLAUDE.md`,
   `docs/USAGE.md`, `docs/DECISIONS.md`. Remove now-empty gitignored dirs from
   disk (`configs/private/`, `data/custom/`) - filesystem only, no git impact.
4. **Tier 4 - Claude memory/skills housekeeping** (lab memory split-copy).
   Not part of the PR.

## Tests

No engine code changes, so the suite is unchanged; it must still pass, and the
full CI gate set runs before push (xenon gate trivially unaffected).

Acceptance criteria:

1. **Lab persona:** from `tassall-lab/` (shared venv active), a personal model
   run (e.g. `tassall MJS-Sixth-Sense-Best --excel-results`) succeeds; output
   lands in `tassall-lab/output/`, cache in `tassall-lab/.tassall_cache/`, PV
   source resolves `tassall-lab/data/PV`.
2. **In-place persona:** from `tassall/`, `tassall TDM` still runs against the
   cleaned public configs (fetching via YF; no PV/LZP/private dependency).
3. **Model parity spot-check:** one model run from the lab produces results
   identical to the same model run from tassall pre-migration (same window,
   same config content) - guards against a path/config transcription slip.
4. **Clean tree:** after Tier 3, `git status` in tassall is clean (no modified
   or untracked files) - the workbench is fully resolved.
5. **Suite + gates:** `python -m pytest tests/` green; local CI gate set green.
6. **Privacy check:** the branch diff contains no content from
   `configs/private/` or `data/custom/` (nothing private enters the public
   repo's history via this PR).

## Constraints

- **Zero engine code.** If any step appears to need a source change, stop and
  escalate - that is scope creep into #246 or a new issue.
- **Never read `configs/private/` contents into session context** (CLAUDE.md
  hard rule). Migration moves files by filesystem operation only; Matt
  verifies the lab copies.
- **Adjudication guarantee** (Design): no workbench file is reverted, staged,
  discarded, or committed without Matt's explicit per-file call.
- **Stage by path.** Branch commits add only the issue folder, docs, configs,
  and skill deletion - never `data/`, `output/`, or anything lab-bound.
- Prose in plain hyphens, no em-dashes.

## Docs

- `CLAUDE.md`: one-line note in "What This Project Is" that the maintainer's
  research workspace is a sibling private repo (`tassall-lab`) and personal
  artifacts do not belong here; hard-rule text on `configs/private/` and
  gitignored dirs stays (still true for the in-place persona).
- `docs/USAGE.md`: new short section on the run-root/workspace pattern - any
  directory holding a `tassall.toml` is a valid run root; the two-persona
  model; example of running from a workspace.
- `docs/DECISIONS.md`: addendum per Design.
- No `docs/layers/*.md` changes (no layer behavior changed).

## Files

Engine repo (this branch):
- `issues/70-chore-tassall-lab-inversion/` (spec + hand-off)
- `CLAUDE.md`, `docs/USAGE.md`, `docs/DECISIONS.md`
- `configs/adm.ini`, `configs/assets.ini`, `configs/defaults.ini`,
  `configs/tdm.ini` (cleanup; exact edits from the adjudicated sort)
- `docs/notes.md`, `docs/AssetBackfills.xlsx`, `docs/ARCHITECTURE.md`,
  `docs/CHEATSHEET.md` (disposition from the adjudicated sort)
- `.claude/skills/pv-refresh/` (deleted)

Lab repo (out of scope for this PR, created alongside): full layout per Design.

## Deferred

- `AppConfig` path-entry cleanup (`private_dir`, `pv_dir`, `lzp_dir`,
  `custom_data_dir`) - recorded on #246.
- PV/LZP adapter-code extraction - #246, sequenced after this.
- Entry-points plugin contract, config layering, `tassall init` scaffolding,
  git-history scrubbing, engine/cli/web repo split - recorded on #70.
- Any re-tuning or renaming of the migrated model INIs - Matt, later, in the
  lab.
