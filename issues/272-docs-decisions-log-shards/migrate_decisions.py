"""One-shot migration and verification tool for decision-log shards (#272)."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "DECISIONS.md"
SHARD_DIR = ROOT / "docs" / "decisions"
MANIFEST = Path(__file__).with_name("baseline-digests.json")

HISTORICAL_COUNTS = {
    "2026-03": 12,
    "2026-04": 1,
    "2026-07": 32,
    "2026-08": 46,
}
HISTORICAL_TOTAL = 91
FINAL_TOTAL = 92
FINAL_AUGUST_COUNT = 47

ENTRY_HEADING_RE = re.compile(rb"(?m)^## \[(\d{4}-\d{2}-\d{2})\] ([^\r\n]+)\r?$")
ANY_H2_RE = re.compile(rb"(?m)^## ")
INDEX_LINE_RE = re.compile(
    r"^- (\d{4}-\d{2}-\d{2}) \[(.+)\]"
    r"\((decisions/(\d{4}-\d{2})\.md)#([^)]+)\)$"
)


class MigrationError(RuntimeError):
    """Raised when a migration or verification invariant fails."""


def require(condition: bool, message: str) -> None:
    """Raise a concise migration error when an invariant is false."""
    if not condition:
        raise MigrationError(message)


def detect_eol(data: bytes, label: str) -> bytes:
    """Return the file's uniform EOL sequence, rejecting mixed/bare CR bytes."""
    without_crlf = data.replace(b"\r\n", b"")
    require(b"\r" not in without_crlf, f"{label}: bare CR byte found")
    crlf_count = data.count(b"\r\n")
    lf_count = data.count(b"\n") - crlf_count
    require(not (crlf_count and lf_count), f"{label}: mixed CRLF/LF endings")
    if crlf_count:
        return b"\r\n"
    require(lf_count > 0, f"{label}: no line endings found")
    return b"\n"


def canonical_bytes(data: bytes) -> bytes:
    """Normalize working-tree CRLF bytes to Git-canonical LF bytes."""
    return data.replace(b"\r\n", b"\n")


def digest(data: bytes) -> str:
    """Return the SHA-256 digest in the canonical EOL domain."""
    return hashlib.sha256(canonical_bytes(data)).hexdigest()


def slugify(heading_text: str) -> str:
    """Generate the pinned GitHub-style heading slug."""
    lowered = heading_text.lower()
    kept = "".join(
        char for char in lowered if char.isalnum() or char in {" ", "-", "_"}
    )
    return kept.replace(" ", "-")


def parse_entries(data: bytes, label: str) -> list[dict[str, Any]]:
    """Parse decision entries as exact byte slices through the next heading."""
    matches = list(ENTRY_HEADING_RE.finditer(data))
    entries: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(data)
        date = match.group(1).decode("ascii")
        title = match.group(2).decode("utf-8")
        slug = slugify(f"[{date}] {title}")
        entries.append(
            {
                "date": date,
                "month": date[:7],
                "title": title,
                "slug": slug,
                "raw": data[match.start() : end],
                "label": label,
            }
        )
    return entries


def check_slug_uniqueness(entries: list[dict[str, Any]], label: str) -> None:
    """Reject duplicate slugs within one rendered Markdown file."""
    seen: set[str] = set()
    for entry in entries:
        slug = str(entry["slug"])
        require(slug not in seen, f"{label}: duplicate slug {slug!r}")
        seen.add(slug)


def shard_header(month: str, eol: bytes) -> bytes:
    """Return the pinned shard header in the requested EOL flavor."""
    lines = [
        f"# Decision Log - {month}",
        "",
        "Part of the TASSALL architectural decision log. Conventions and full",
        "index: [../DECISIONS.md](../DECISIONS.md). Entries are chronological",
        "(oldest first); append new entries at the bottom.",
        "",
        "",
    ]
    return eol.join(line.encode("utf-8") for line in lines)


def index_preamble(eol: bytes) -> bytes:
    """Return the pinned index title and guidance preamble."""
    lines = [
        "# TASSALL Architectural Decision Log",
        "",
        "This is the index of the TASSALL architectural decision log. Entries",
        "record what was decided, why, and what was explicitly rejected; they",
        "live in monthly shard files under `docs/decisions/`, in chronological",
        "order (oldest first, append at the bottom), dated `YYYY-MM-DD`.",
        "",
        "To add an entry: append it to the current month's shard (create the",
        "file for a new month) and add one line here under that month's",
        "section. Never edit or reorder existing entries; supersession is",
        "narrative, recorded in the new entry. When citing a specific decision",
        "from another doc, link its shard file; general references point at",
        "this index.",
        "",
        "",
    ]
    return eol.join(line.encode("utf-8") for line in lines)


def index_entry_line(entry: dict[str, Any]) -> str:
    """Return the index line for one parsed decision entry."""
    date = entry["date"]
    title = entry["title"]
    month = entry["month"]
    slug = entry["slug"]
    return f"- {date} [{title}](decisions/{month}.md#{slug})"


def build_index(groups: dict[str, list[dict[str, Any]]], eol: bytes) -> bytes:
    """Build the chronological decision-log index."""
    output = bytearray(index_preamble(eol))
    months = sorted(groups)
    for index, month in enumerate(months):
        heading = f"## {month} - [decisions/{month}.md](decisions/{month}.md)"
        output.extend(heading.encode("utf-8") + eol + eol)
        for entry in groups[month]:
            output.extend(index_entry_line(entry).encode("utf-8") + eol)
        if index + 1 < len(months):
            output.extend(eol)
    return bytes(output)


def group_historical_entries(
    entries: list[dict[str, Any]], eol: bytes
) -> tuple[dict[str, list[dict[str, Any]]], int]:
    """Group and stably reverse historical entries, padding only old EOF."""
    newest_first: dict[str, list[dict[str, Any]]] = {}
    padded = 0
    for index, entry in enumerate(entries):
        raw = bytes(entry["raw"])
        if not raw.endswith(eol + eol):
            require(
                index == len(entries) - 1 and raw.endswith(eol),
                f"entry {entry['slug']}: unexpected separator ending",
            )
            raw += eol
            padded += 1
        emitted = dict(entry)
        emitted["raw"] = raw
        newest_first.setdefault(str(entry["month"]), []).append(emitted)
    require(padded == 1, f"expected one padded EOF slice, found {padded}")
    return {
        month: list(reversed(items)) for month, items in newest_first.items()
    }, padded


def build_shards(
    groups: dict[str, list[dict[str, Any]]], eol: bytes
) -> dict[str, bytes]:
    """Build every shard as header plus byte-verbatim chronological entries."""
    shards: dict[str, bytes] = {}
    for month, entries in groups.items():
        content = bytearray(shard_header(month, eol))
        for entry in entries:
            content.extend(bytes(entry["raw"]))
        shards[month] = bytes(content)
    return shards


def validate_source(entries: list[dict[str, Any]], source: bytes) -> None:
    """Validate the one-shot source shape and exact historical counts."""
    require(len(ANY_H2_RE.findall(source)) == HISTORICAL_TOTAL, "source H2 count != 91")
    require(len(entries) == HISTORICAL_TOTAL, "source entry count != 91")
    require(entries, "source contains no entries")
    region_start = source.index(bytes(entries[0]["raw"]))
    require(
        b"".join(bytes(entry["raw"]) for entry in entries) == source[region_start:],
        "extracted entry slices do not reproduce the source region",
    )
    counts: dict[str, int] = {}
    dates = []
    for entry in entries:
        month = str(entry["month"])
        counts[month] = counts.get(month, 0) + 1
        dates.append(str(entry["date"]))
    require(counts == HISTORICAL_COUNTS, f"source month counts differ: {counts}")
    require(dates == sorted(dates, reverse=True), "source is not globally newest-first")


def validate_emission(
    groups: dict[str, list[dict[str, Any]]], shards: dict[str, bytes]
) -> None:
    """Re-parse emitted shards and compare every post-pad entry slice."""
    for month, expected in groups.items():
        actual = parse_entries(shards[month], f"generated {month} shard")
        require(len(actual) == len(expected), f"{month}: emitted entry count differs")
        for wanted, found in zip(expected, actual, strict=True):
            require(wanted["slug"] == found["slug"], f"{month}: emitted slug differs")
            require(wanted["raw"] == found["raw"], f"{month}: emitted bytes differ")
        check_slug_uniqueness(actual, f"generated {month} shard")


def build_manifest(groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Build the portable historical-entry digest manifest."""
    files: dict[str, dict[str, str]] = {}
    for month, entries in groups.items():
        path = f"docs/decisions/{month}.md"
        files[path] = {
            str(entry["slug"]): digest(bytes(entry["raw"])) for entry in entries
        }
    require(sum(len(items) for items in files.values()) == 91, "manifest count != 91")
    return {
        "version": 1,
        "algorithm": "sha256",
        "canonical_eol": "lf",
        "entries": files,
    }


def write_migration(
    shards: dict[str, bytes], index: bytes, manifest: dict[str, Any]
) -> None:
    """Write the fully preflighted migration outputs."""
    SHARD_DIR.mkdir(parents=True, exist_ok=True)
    for month, data in shards.items():
        (SHARD_DIR / f"{month}.md").write_bytes(data)
    SOURCE.write_bytes(index)
    MANIFEST.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def migrate() -> None:
    """Split the monolithic log, verify it, and persist canonical digests."""
    source = SOURCE.read_bytes()
    eol = detect_eol(source, "docs/DECISIONS.md")
    require(eol == b"\r\n", "one-shot source is expected to use CRLF")
    entries = parse_entries(source, "source decision log")
    validate_source(entries, source)
    groups, _ = group_historical_entries(entries, eol)
    require(
        {month: len(items) for month, items in groups.items()} == HISTORICAL_COUNTS,
        "emitted month counts differ",
    )
    shards = build_shards(groups, eol)
    validate_emission(groups, shards)
    index = build_index(groups, eol)
    manifest = build_manifest(groups)
    write_migration(shards, index, manifest)
    print("migrate: 91 historical entries split and byte-verified")
    print(f"migrate: wrote {MANIFEST.relative_to(ROOT)}")


def load_manifest() -> dict[str, dict[str, str]]:
    """Load and validate the historical digest manifest shape."""
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    require(payload.get("version") == 1, "manifest version is not 1")
    require(payload.get("algorithm") == "sha256", "manifest algorithm differs")
    require(payload.get("canonical_eol") == "lf", "manifest EOL domain differs")
    files = payload.get("entries")
    require(isinstance(files, dict), "manifest entries must be an object")
    require(
        set(files) == {f"docs/decisions/{month}.md" for month in HISTORICAL_COUNTS},
        "manifest shard set differs",
    )
    require(
        all(isinstance(entries, dict) for entries in files.values()),
        "manifest shard entries must be objects",
    )
    require(
        sum(len(entries) for entries in files.values()) == 91, "manifest count != 91"
    )
    return files


def read_shards() -> tuple[dict[str, list[dict[str, Any]]], dict[str, bytes]]:
    """Read all expected shards, enforcing per-file uniform EOLs."""
    entries_by_month: dict[str, list[dict[str, Any]]] = {}
    eols: dict[str, bytes] = {}
    for month in HISTORICAL_COUNTS:
        path = SHARD_DIR / f"{month}.md"
        require(path.is_file(), f"missing shard {path.relative_to(ROOT)}")
        raw = path.read_bytes()
        eols[month] = detect_eol(raw, str(path.relative_to(ROOT)))
        entries = parse_entries(raw, str(path.relative_to(ROOT)))
        check_slug_uniqueness(entries, str(path.relative_to(ROOT)))
        entries_by_month[month] = entries
    return entries_by_month, eols


def verify_historical(
    entries_by_month: dict[str, list[dict[str, Any]]],
    manifest: dict[str, dict[str, str]],
) -> set[tuple[str, str]]:
    """Verify every manifested historical slice and return its key set."""
    seen: set[tuple[str, str]] = set()
    for month, entries in entries_by_month.items():
        relative = f"docs/decisions/{month}.md"
        expected = manifest[relative]
        current = {str(entry["slug"]): bytes(entry["raw"]) for entry in entries}
        for slug, expected_digest in expected.items():
            require(slug in current, f"{relative}: historical slug missing: {slug}")
            require(
                digest(current[slug]) == expected_digest,
                f"{relative}: historical digest differs: {slug}",
            )
            seen.add((relative, slug))
    require(len(seen) == HISTORICAL_TOTAL, "verified historical count != 91")
    return seen


def parse_index(index: bytes) -> list[dict[str, str]]:
    """Parse all decision entry lines from the index."""
    text = index.decode("utf-8")
    lines: list[dict[str, str]] = []
    for raw_line in text.splitlines():
        match = INDEX_LINE_RE.fullmatch(raw_line)
        if match:
            lines.append(
                {
                    "date": match.group(1),
                    "title": match.group(2),
                    "path": f"docs/{match.group(3)}",
                    "month": match.group(4),
                    "slug": match.group(5),
                }
            )
    return lines


def verify_index(
    entries_by_month: dict[str, list[dict[str, Any]]], expected_total: int
) -> None:
    """Verify one-to-one index coverage of every shard heading."""
    index = SOURCE.read_bytes()
    index_eol = detect_eol(index, "docs/DECISIONS.md index")
    require(
        index == build_index(entries_by_month, index_eol),
        "index bytes differ from the canonical generated layout",
    )
    lines = parse_index(index)
    require(len(lines) == expected_total, f"index line count != {expected_total}")
    shard_entries: dict[tuple[str, str], tuple[str, str]] = {}
    for month, entries in entries_by_month.items():
        path = f"docs/decisions/{month}.md"
        for entry in entries:
            key = (path, str(entry["slug"]))
            require(key not in shard_entries, f"duplicate shard key: {key}")
            shard_entries[key] = (str(entry["date"]), str(entry["title"]))
    index_entries: dict[tuple[str, str], tuple[str, str]] = {}
    for line in lines:
        path = ROOT / line["path"]
        require(path.is_file(), f"index target missing: {line['path']}")
        key = (line["path"], line["slug"])
        require(key not in index_entries, f"duplicate index key: {key}")
        index_entries[key] = (line["date"], line["title"])
    require(index_entries == shard_entries, "index entries differ from shard headings")
    august_count = sum(line["month"] == "2026-08" for line in lines)
    expected_august = 46 if expected_total == 91 else FINAL_AUGUST_COUNT
    require(august_count == expected_august, f"August index count != {expected_august}")


def normalize_new_entry(raw: bytes, eol: bytes) -> tuple[bytes, dict[str, Any]]:
    """Validate and normalize the standalone #272 entry to the shard EOL."""
    text = raw.decode("utf-8").replace("\r\n", "\n")
    require("\r" not in text, "new entry contains bare CR")
    require("—" not in text, "new entry contains an em dash")
    text = text.rstrip("\n") + "\n"
    normalized = text.replace("\n", eol.decode("ascii")).encode("utf-8")
    entries = parse_entries(normalized, "#272 entry file")
    require(len(entries) == 1, "#272 entry file must contain exactly one entry")
    entry = entries[0]
    require(
        normalized.startswith(bytes(entry["raw"])), "#272 entry must start at heading"
    )
    require(entry["date"] == "2026-08-29", "#272 entry date must be 2026-08-29")
    require(str(entry["title"]).endswith("(#272)"), "#272 title must end with (#272)")
    return normalized, entry


def append_entry(entry_file: Path) -> None:
    """Append the #272 entry and its index line without rewriting shard history."""
    manifest = load_manifest()
    entries_by_month, eols = read_shards()
    historical_keys = verify_historical(entries_by_month, manifest)
    new_raw, new_entry = normalize_new_entry(entry_file.read_bytes(), eols["2026-08"])
    current_total = sum(len(entries) for entries in entries_by_month.values())
    index_eol = detect_eol(SOURCE.read_bytes(), "docs/DECISIONS.md index")
    if current_total == FINAL_TOTAL:
        extras = [
            entry
            for month, entries in entries_by_month.items()
            for entry in entries
            if (f"docs/decisions/{month}.md", str(entry["slug"])) not in historical_keys
        ]
        require(len(extras) == 1, "existing final state has unexpected extras")
        require(extras[0]["slug"] == new_entry["slug"], "existing #272 slug differs")
        require(
            canonical_bytes(bytes(extras[0]["raw"])) == canonical_bytes(new_raw),
            "existing #272 entry bytes differ",
        )
        SOURCE.write_bytes(build_index(entries_by_month, index_eol))
        print("append: #272 already present; rebuilt the canonical index")
        return
    require(current_total == HISTORICAL_TOTAL, "pre-append shard count != 91")
    require(
        {month: len(entries) for month, entries in entries_by_month.items()}
        == HISTORICAL_COUNTS,
        "pre-append shard counts differ",
    )
    verify_index(entries_by_month, HISTORICAL_TOTAL)
    august_entries = entries_by_month["2026-08"]
    require(
        str(new_entry["slug"]) not in {str(entry["slug"]) for entry in august_entries},
        "#272 slug duplicates an August heading",
    )
    august_path = SHARD_DIR / "2026-08.md"
    august = august_path.read_bytes()
    require(august.endswith(eols["2026-08"] * 2), "August shard lacks blank separator")
    august_path.write_bytes(august + new_raw)
    appended_entry = dict(new_entry)
    appended_entry["raw"] = new_raw
    entries_by_month["2026-08"].append(appended_entry)
    SOURCE.write_bytes(build_index(entries_by_month, index_eol))
    print(f"append: added {new_entry['title']}")


def verify() -> None:
    """Verify final historical fidelity, #272 append, and index completeness."""
    manifest = load_manifest()
    entries_by_month, _ = read_shards()
    historical_keys = verify_historical(entries_by_month, manifest)
    all_keys = {
        (f"docs/decisions/{month}.md", str(entry["slug"]))
        for month, entries in entries_by_month.items()
        for entry in entries
    }
    extras = all_keys - historical_keys
    require(len(all_keys) == FINAL_TOTAL, "final shard entry count != 92")
    require(len(extras) == 1, "expected exactly one post-migration entry")
    extra_path, extra_slug = next(iter(extras))
    require(extra_path == "docs/decisions/2026-08.md", "#272 entry is not in August")
    extra = next(
        entry for entry in entries_by_month["2026-08"] if entry["slug"] == extra_slug
    )
    require(extra["date"] == "2026-08-29", "#272 entry date differs")
    require(str(extra["title"]).endswith("(#272)"), "#272 title suffix differs")
    verify_index(entries_by_month, FINAL_TOTAL)
    print("verify: 91 historical digests match; 92-entry index is complete")


def parse_args() -> argparse.Namespace:
    """Parse the migration mode and append input path."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)
    subparsers.add_parser("migrate", help="split and baseline the historical log")
    append_parser = subparsers.add_parser("append", help="append the #272 entry")
    append_parser.add_argument("entry_file", type=Path)
    subparsers.add_parser("verify", help="verify the finished migration")
    return parser.parse_args()


def main() -> int:
    """Run the selected one-shot migration mode."""
    args = parse_args()
    try:
        if args.mode == "migrate":
            migrate()
        elif args.mode == "append":
            append_entry(args.entry_file)
        else:
            verify()
    except (MigrationError, OSError, UnicodeError, json.JSONDecodeError) as error:
        print(f"ERROR: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
