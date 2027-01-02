# Example output

`site/` is a committed copy of the report site that `tassall --publish`
builds from the example models in `configs/`. It is here so you can see what
the engine produces without running it.

## How to look at it

Clone or download the repository and open `examples/site/index.html` in a
browser. The site is plain files and works straight from disk. GitHub shows
the HTML source and does not render the pages in place.

- The models page lists every published example: the tactical models, the
  lazy portfolios, the benchmarks and one blend.
- Each row opens that model's report.
- `Example Blend` shows the Signals tab with one row per sleeve and the
  allocation calculator.

Every published example starts in July 2008, so the reports cover one window.

The two Universe-Demo models are not published and have no page here. Their
universe file covers 2000 to 2003 only, so they cannot share that start. Run
them yourself with `tassall Universe-Demo`.

## What it is not

It is a snapshot from the day it was built, named in each page's header. It
is not refreshed on a schedule, and its figures will drift from a run you
make today.

## How to refresh it

From the repository root:

```powershell
tassall --publish
Remove-Item -Recurse -Force examples\site
Copy-Item -Recurse output\site examples\site
```

`output/` itself stays untracked. `examples/site/` is the one place publish
output is committed.
