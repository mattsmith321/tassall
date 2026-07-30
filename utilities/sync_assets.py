"""Synchronize ordinary config tickers into configs/assets.ini."""

from __future__ import annotations

import argparse
import configparser
import re
import sys
from dataclasses import dataclass
from pathlib import Path

TICKER_FIELDS = frozenset(
    {
        "ticker",  # ASSET-only singular alias
        "tickers",
        "possession_tickers",
        "offensive_tickers",
        "defensive_tickers",
        "risk_free_ticker",
        "benchmark_ticker",
        "inflation_ticker",
    }
)
PUBLIC_SOURCES = frozenset({"YF", "TIINGO"})
CASH_PLACEHOLDERS = frozenset({"CASHX", "RISKFREE"})
SUPPORT_FILENAMES = frozenset({"backfills.ini", "riskfree.ini"})
ORDINARY_TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.-]*$")
SECTION_RE = re.compile(r"(?m)^\[([^]\r\n]+)]\s*$")


class SyncAssetsError(Exception):
    """Raised for invalid input or an unsafe synchronization request."""


@dataclass(frozen=True)
class TickerOccurrence:
    """One bare ticker together with its resolved source provenance."""

    ticker: str
    source: str


def _parse_token(token: str, default_source: str | None) -> TickerOccurrence:
    """Parse only the configured token's primary ticker, not its backfills."""
    primary = token.split(">", 1)[0].strip()

    if "|" in primary:
        source_part, ticker_part = primary.split("|", 1)
        source = source_part.strip().upper()
        if not source:
            raise SyncAssetsError(f"Ticker token {token!r} has an empty source")
    else:
        if default_source is None:
            raise SyncAssetsError(
                f"Ticker token {token!r} has no explicit source and no non-empty "
                f"source resolves from the section, file-local [DEFAULT], or "
                f"defaults.ini"
            )
        source = default_source
        ticker_part = primary

    ticker = ticker_part.split(":", 1)[0].strip().upper()
    if not ticker:
        raise SyncAssetsError(f"Ticker token {token!r} has an empty ticker")
    return TickerOccurrence(ticker=ticker, source=source)


def _read_parser(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str.lower
    try:
        with path.open(encoding="utf-8-sig") as handle:
            parser.read_file(handle)
    except (OSError, configparser.Error) as exc:
        raise SyncAssetsError(f"Could not parse {path}: {exc}") from exc
    return parser


def _scan_model_file(
    path: Path,
    global_defaults: dict[str, str],
) -> list[TickerOccurrence]:
    parser = _read_parser(path)
    occurrences: list[TickerOccurrence] = []

    raw_defaults = {**global_defaults, **parser.defaults()}
    mappings: list[dict[str, str] | configparser.SectionProxy] = [raw_defaults]
    mappings.extend(parser[section] for section in parser.sections())

    # Source cascade: an explicit SOURCE| prefix on the token, else the
    # section / file-local [DEFAULT] value, else the global defaults.ini
    # baseline. A bare token that resolves no non-empty source in any tier
    # fails loud in _parse_token rather than assuming a divergent literal.
    fallback_source = raw_defaults.get("source")

    for values in mappings:
        raw_source = values.get("source")
        if raw_source is None:
            raw_source = fallback_source
        normalized = raw_source.strip().upper() if raw_source is not None else ""
        default_source = normalized or None
        for field in TICKER_FIELDS:
            value = values.get(field, "").strip()
            for token in value.split():
                occurrences.append(_parse_token(token, default_source))
    return occurrences


def collect_occurrences(config_dir: Path, assets_file: Path) -> list[TickerOccurrence]:
    """Collect ticker occurrences from the configured scan scope."""
    if not config_dir.is_dir():
        raise SyncAssetsError(f"Config directory does not exist: {config_dir}")

    defaults_path = config_dir / "defaults.ini"
    global_defaults = (
        dict(_read_parser(defaults_path).defaults()) if defaults_path.exists() else {}
    )
    assets_resolved = assets_file.resolve()
    occurrences: list[TickerOccurrence] = []

    for path in sorted(config_dir.rglob("*.ini")):
        if "private" in {
            part.lower() for part in path.relative_to(config_dir).parts[:-1]
        }:
            continue
        if path.resolve() == assets_resolved:
            continue
        if path.name.lower() in SUPPORT_FILENAMES:
            continue
        occurrences.extend(_scan_model_file(path, global_defaults))
    return occurrences


def ordinary_tickers(occurrences: list[TickerOccurrence]) -> set[str]:
    """Return de-duplicated ordinary tickers from collected provenance."""
    qualifying: set[str] = set()
    for occurrence in occurrences:
        ticker = occurrence.ticker
        if ticker in CASH_PLACEHOLDERS:
            continue
        if not ORDINARY_TICKER_RE.fullmatch(ticker):
            continue
        if occurrence.source in PUBLIC_SOURCES:
            qualifying.add(ticker)
    return qualifying


def read_asset_sections(path: Path) -> set[str]:
    if not path.is_file():
        raise SyncAssetsError(f"Assets file does not exist: {path}")
    text = path.read_text(encoding="utf-8-sig")
    return {
        match.group(1).strip().upper()
        for match in SECTION_RE.finditer(text)
        if match.group(1).strip().upper() != "DEFAULT"
    }


def _split_asset_file(text: str) -> tuple[str, list[tuple[str, str]], str]:
    newline = "\r\n" if "\r\n" in text else "\n"
    matches = list(SECTION_RE.finditer(text))
    asset_matches = [
        match for match in matches if match.group(1).strip().upper() != "DEFAULT"
    ]
    if not asset_matches:
        return text.rstrip(), [], newline

    prefix = text[: asset_matches[0].start()].rstrip()
    blocks: list[tuple[str, str]] = []
    for index, match in enumerate(asset_matches):
        end = (
            asset_matches[index + 1].start()
            if index + 1 < len(asset_matches)
            else len(text)
        )
        blocks.append(
            (match.group(1).strip().upper(), text[match.start() : end].strip())
        )
    return prefix, blocks, newline


def write_missing_assets(path: Path, missing: list[str]) -> bool:
    """Insert missing minimal sections and sort all asset sections."""
    if not missing:
        return False

    had_bom = path.read_bytes().startswith(b"\xef\xbb\xbf")
    # newline="" disables universal-newline translation — without it,
    # read_text() folds \r\n to \n and the CRLF detection below can never
    # trigger, so a --write would rewrite a CRLF file with LF endings.
    with path.open(encoding="utf-8-sig", newline="") as handle:
        original = handle.read()
    prefix, blocks, newline = _split_asset_file(original)
    existing_names = {name for name, _ in blocks}
    for ticker in missing:
        if ticker not in existing_names:
            blocks.append((ticker, f"[{ticker}]{newline}ticker: {ticker}"))
    blocks.sort(key=lambda item: item[0])

    parts = [prefix, *(block for _, block in blocks)]
    updated = (newline * 2).join(part for part in parts if part) + newline
    if updated == original:
        return False
    # Round-trip the original encoding: a BOM'd file stays BOM'd.
    path.write_text(updated, encoding="utf-8-sig" if had_bom else "utf-8", newline="")
    return True


def build_parser() -> argparse.ArgumentParser:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Find ordinary config tickers missing from assets.ini.",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=repo_root / "configs",
        help="config tree to scan (default: repository configs/)",
    )
    parser.add_argument(
        "--assets-file",
        type=Path,
        default=repo_root / "configs" / "assets.ini",
        help="assets INI to compare/update",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="write missing sections; without this flag the utility is read-only",
    )
    return parser


def run(config_dir: Path, assets_file: Path, write: bool = False) -> list[str]:
    occurrences = collect_occurrences(config_dir, assets_file)
    used = ordinary_tickers(occurrences)
    existing = read_asset_sections(assets_file)
    missing = sorted(used - existing)
    only_in_assets = sorted(existing - used)
    tracked_and_used = sorted(existing & used)

    print(f"Config directory: {config_dir}")
    print(f"Assets file: {assets_file}")
    _print_inventory_section("Missing from assets.ini", missing)
    _print_inventory_section("Only in assets.ini", only_in_assets)
    _print_inventory_section(
        "Tracked in assets.ini and used in model configs", tracked_and_used
    )

    if write:
        changed = write_missing_assets(assets_file, missing)
        print(f"Updated assets file with {len(missing) if changed else 0} section(s).")
    else:
        print("Dry run only; pass --write to update the assets file.")
    return missing


def _print_inventory_section(label: str, tickers: list[str]) -> None:
    print(f"{label} ({len(tickers)}):")
    print(" ".join(tickers) if tickers else "(none)")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run(args.config_dir, args.assets_file, write=args.write)
    except SyncAssetsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
