#!/usr/bin/env python3

import argparse
import csv
import sys
from pathlib import Path

import pandas as pd


COMMON_DELIMS = [",", ";", "\t", "|"]


def detect_dialect(path: Path, encoding: str, sample_size: int = 64_000) -> csv.Dialect:
    sample = path.read_bytes()[:sample_size].decode(encoding, errors="replace")
    sniffer = csv.Sniffer()
    try:
        return sniffer.sniff(sample, delimiters="".join(COMMON_DELIMS))
    except Exception:
        class Fallback(csv.Dialect):
            delimiter = ";"
            quotechar = '"'
            escapechar = None
            doublequote = True
            skipinitialspace = False
            lineterminator = "\n"
            quoting = csv.QUOTE_MINIMAL

        return Fallback()


def is_non_empty(series: pd.Series) -> pd.Series:
    s = series.astype("string")
    return s.notna() & (s.str.strip() != "")


def parse_where(expr: str):
    expr = expr.strip()
    if "!=" in expr:
        col, val = expr.split("!=", 1)
        op = "!="
    elif "==" in expr:
        col, val = expr.split("==", 1)
        op = "=="
    elif "=" in expr:
        col, val = expr.split("=", 1)
        op = "=="
    else:
        raise ValueError(f'Invalid --where: {expr!r}. Use "col=val" or "col!=val".')
    return col.strip(), op, val.strip()


def main():
    ap = argparse.ArgumentParser(description="Robust CSV filter (keeps columns aligned).")
    ap.add_argument("input_csv", help="Input CSV")
    ap.add_argument("-o", "--output", default=None, help="Output CSV (default: <input>_filtered.csv)")
    ap.add_argument("--encoding", default="utf-8", help="utf-8 / utf-8-sig / cp1252 ...")
    ap.add_argument("--required", default="", help="Comma-separated columns that must be non-empty")
    ap.add_argument("--where", action="append", default=[], help='Repeatable: "col=val" or "col!=val"')
    ap.add_argument(
        "--force-delim",
        default=None,
        help="Force delimiter if detection fails (one of: , ; \\t |). Example: --force-delim ';'",
    )

    args = ap.parse_args()

    in_path = Path(args.input_csv)
    if not in_path.exists():
        print(f"Input file not found: {in_path}", file=sys.stderr)
        sys.exit(2)

    out_path = Path(args.output) if args.output else in_path.with_name(in_path.stem + "_filtered.csv")

    dialect = detect_dialect(in_path, args.encoding)
    if args.force_delim is not None:
        dialect.delimiter = args.force_delim.encode("utf-8").decode("unicode_escape")

    # Read with the detected delimiter + quote rules
    df = pd.read_csv(
        in_path,
        sep=dialect.delimiter,
        quotechar=getattr(dialect, "quotechar", '"'),
        doublequote=getattr(dialect, "doublequote", True),
        escapechar=getattr(dialect, "escapechar", None),
        engine="python",        # important for weird CSVs
        dtype="string",         # keep as text
        keep_default_na=False,  # keep empty as empty, not NaN
    )

    # Build filter mask
    mask = pd.Series(True, index=df.index)

    required_cols = [c.strip() for c in args.required.split(",") if c.strip()]
    for col in required_cols:
        if col not in df.columns:
            print(f"Missing required column: {col}", file=sys.stderr)
            sys.exit(2)
        mask &= is_non_empty(df[col])

    for expr in args.where:
        col, op, val = parse_where(expr)
        if col not in df.columns:
            print(f"Missing column in --where: {col}", file=sys.stderr)
            sys.exit(2)

        left = df[col].fillna("").astype("string").str.strip()
        right = str(val).strip()

        if right.upper() in {"__EMPTY__", "__VIDE__"}:
            cond = ~is_non_empty(df[col])
        else:
            cond = left.eq(right) if op == "==" else ~left.eq(right)

        mask &= cond

    filtered = df.loc[mask].copy()

    # Write using same delimiter, and strong quoting to preserve structure
    filtered.to_csv(
        out_path,
        index=False,
        sep=dialect.delimiter,
        quotechar=getattr(dialect, "quotechar", '"'),
        quoting=csv.QUOTE_MINIMAL,
        encoding=args.encoding,
        lineterminator="\n",
    )

    print(
        f"Detected delimiter: {repr(dialect.delimiter)} | "
        f"Saved {len(filtered)} / {len(df)} rows -> {out_path}"
    )

if __name__ == "__main__":
    main()

