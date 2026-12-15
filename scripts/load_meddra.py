#!/usr/bin/env python3
"""Offline MedDRA 29.1 (EN + KO) $-delimited ASCII loader -> SQLite (`data/meddra.db`).

100% schema-compatible with `ID_SafetyDB_MVP`'s `meddra.db`:
- `meddra_versions`
- `meddra_llt`
- `meddra_hierarchy`

Usage (Windows / Linux / macOS):
  python scripts/load_meddra.py
  python scripts/load_meddra.py \
      --en-dir "D:\\01 DL\\04 MedDRA\\MedDRA_29_1_English_v2" \
      --ko-dir "D:\\01 DL\\04 MedDRA\\MedDRA_29_1_Korean_26.10.30" \
      --db data/meddra.db

Idempotent: re-running for the same version cleanly replaces that version's rows
inside a single SQLite transaction without duplicating records.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

DEFAULT_EN_DIR = r"D:\01 DL\04 MedDRA\MedDRA_29_1_English_v2"
DEFAULT_KO_DIR = r"D:\01 DL\04 MedDRA\MedDRA_29_1_Korean_26.10.30"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "meddra.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meddra_versions (
    version TEXT PRIMARY KEY,
    languages TEXT NOT NULL,
    loaded_at TEXT NOT NULL,
    llt_count INTEGER NOT NULL DEFAULT 0,
    pt_count INTEGER NOT NULL DEFAULT 0,
    soc_count INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS meddra_llt (
    version TEXT NOT NULL,
    llt_code TEXT NOT NULL,
    llt_name_en TEXT NOT NULL DEFAULT '',
    llt_name_ko TEXT NOT NULL DEFAULT '',
    pt_code TEXT NOT NULL,
    pt_name_en TEXT NOT NULL DEFAULT '',
    pt_name_ko TEXT NOT NULL DEFAULT '',
    primary_soc_code TEXT NOT NULL DEFAULT '',
    primary_soc_name_en TEXT NOT NULL DEFAULT '',
    primary_soc_name_ko TEXT NOT NULL DEFAULT '',
    llt_currency TEXT NOT NULL DEFAULT 'Y',
    PRIMARY KEY (version, llt_code)
);

CREATE TABLE IF NOT EXISTS meddra_hierarchy (
    version TEXT NOT NULL,
    pt_code TEXT NOT NULL,
    hlt_code TEXT NOT NULL,
    hlgt_code TEXT NOT NULL,
    soc_code TEXT NOT NULL,
    pt_name_en TEXT NOT NULL DEFAULT '',
    pt_name_ko TEXT NOT NULL DEFAULT '',
    hlt_name_en TEXT NOT NULL DEFAULT '',
    hlt_name_ko TEXT NOT NULL DEFAULT '',
    hlgt_name_en TEXT NOT NULL DEFAULT '',
    hlgt_name_ko TEXT NOT NULL DEFAULT '',
    soc_name_en TEXT NOT NULL DEFAULT '',
    soc_name_ko TEXT NOT NULL DEFAULT '',
    soc_abbrev TEXT NOT NULL DEFAULT '',
    primary_soc_fg TEXT NOT NULL DEFAULT 'N',
    PRIMARY KEY (version, pt_code, hlt_code, hlgt_code, soc_code)
);

CREATE INDEX IF NOT EXISTS idx_meddra_llt_ver_code ON meddra_llt (version, llt_code);
CREATE INDEX IF NOT EXISTS idx_meddra_llt_ver_pt ON meddra_llt (version, pt_code);
CREATE INDEX IF NOT EXISTS idx_meddra_llt_ver_en ON meddra_llt (version, llt_name_en COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_meddra_llt_ver_ko ON meddra_llt (version, llt_name_ko);
CREATE INDEX IF NOT EXISTS idx_meddra_llt_ver_pt_en ON meddra_llt (version, pt_name_en COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_meddra_llt_ver_pt_ko ON meddra_llt (version, pt_name_ko);
CREATE INDEX IF NOT EXISTS idx_meddra_hier_ver_pt ON meddra_hierarchy (version, pt_code);
CREATE INDEX IF NOT EXISTS idx_meddra_hier_ver_soc ON meddra_hierarchy (version, soc_code);
"""


def find_ascii_file(base_dir: Optional[Path], filename: str) -> Optional[Path]:
    """Recursively locate a MedDRA ASCII file (case-insensitive, e.g. under MedAscii/)."""
    if not base_dir or not base_dir.exists():
        return None
    target = filename.lower()
    # Prefer MedAscii subfolder if multiple copies exist
    matches = [p for p in base_dir.rglob("*") if p.is_file() and p.name.lower() == target]
    if not matches:
        return None
    matches.sort(key=lambda p: (0 if "medascii" in str(p.parent).lower() else 1, len(p.parts)))
    return matches[0]


def read_text_with_fallback(path: Path) -> str:
    """Read MedDRA ASCII file safely trying utf-8-sig -> utf-8 -> cp949 -> latin-1."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def iter_asc_rows(path: Optional[Path]) -> Iterator[list[str]]:
    """Yield $-delimited fields per non-empty line, stripping trailing $ delimiter."""
    if path is None or not path.exists():
        return
    content = read_text_with_fallback(path)
    for line in content.splitlines():
        s = line.strip("\r\n")
        if not s.strip():
            continue
        if s.endswith("$"):
            s = s[:-1]
        yield [col.strip() for col in s.split("$")]


def detect_version(en_dir: Optional[Path], ko_dir: Optional[Path], explicit_version: Optional[str]) -> str:
    if explicit_version and explicit_version.strip():
        return explicit_version.strip()
    for d in (en_dir, ko_dir):
        rel_file = find_ascii_file(d, "meddra_release.asc")
        for row in iter_asc_rows(rel_file):
            if row and row[0]:
                return row[0].strip()
    return "29.1"


def _col(row: list[str], idx: int, default: str = "") -> str:
    return row[idx].strip() if idx < len(row) else default


def load_meddra_to_sqlite(
    *,
    en_dir: Optional[Path],
    ko_dir: Optional[Path],
    db_path: Path,
    version: Optional[str] = None,
) -> dict[str, int | str]:
    """Parse MedDRA EN/KO ASCII directories and load them idempotently into SQLite."""
    en_llt_file = find_ascii_file(en_dir, "llt.asc")
    ko_llt_file = find_ascii_file(ko_dir, "llt.asc")
    if not en_llt_file and not ko_llt_file:
        raise FileNotFoundError(
            f"llt.asc 파일을 찾을 수 없습니다.\n  EN 경로: {en_dir}\n  KO 경로: {ko_dir}"
        )

    ver = detect_version(en_dir, ko_dir, version)
    langs: list[str] = []
    if en_llt_file:
        langs.append("en")
    if ko_llt_file:
        langs.append("ko")
    languages_str = ",".join(langs)

    # 1. Load SOC / HLGT / HLT / PT lookup dictionaries (EN & KO)
    soc_en: dict[str, tuple[str, str]] = {}  # soc_code -> (name, abbrev)
    soc_ko: dict[str, tuple[str, str]] = {}
    for row in iter_asc_rows(find_ascii_file(en_dir, "soc.asc")):
        if len(row) >= 2 and row[0]:
            soc_en[row[0]] = (_col(row, 1), _col(row, 2))
    for row in iter_asc_rows(find_ascii_file(ko_dir, "soc.asc")):
        if len(row) >= 2 and row[0]:
            soc_ko[row[0]] = (_col(row, 1), _col(row, 2))

    hlgt_en = {row[0]: _col(row, 1) for row in iter_asc_rows(find_ascii_file(en_dir, "hlgt.asc")) if len(row) >= 2 and row[0]}
    hlgt_ko = {row[0]: _col(row, 1) for row in iter_asc_rows(find_ascii_file(ko_dir, "hlgt.asc")) if len(row) >= 2 and row[0]}

    hlt_en = {row[0]: _col(row, 1) for row in iter_asc_rows(find_ascii_file(en_dir, "hlt.asc")) if len(row) >= 2 and row[0]}
    hlt_ko = {row[0]: _col(row, 1) for row in iter_asc_rows(find_ascii_file(ko_dir, "hlt.asc")) if len(row) >= 2 and row[0]}

    pt_en: dict[str, tuple[str, str]] = {}  # pt_code -> (pt_name_en, primary_soc_code)
    pt_ko: dict[str, tuple[str, str]] = {}
    for row in iter_asc_rows(find_ascii_file(en_dir, "pt.asc")):
        if len(row) >= 2 and row[0]:
            pt_en[row[0]] = (_col(row, 1), _col(row, 3))
    for row in iter_asc_rows(find_ascii_file(ko_dir, "pt.asc")):
        if len(row) >= 2 and row[0]:
            pt_ko[row[0]] = (_col(row, 1), _col(row, 3))

    # 2. Load mdhier.asc (PT -> HLT -> HLGT -> SOC, Primary/Secondary)
    hier_map: dict[tuple[str, str, str, str], dict[str, str]] = {}
    pt_primary_soc_from_hier: dict[str, str] = {}

    for lang, d in (("en", en_dir), ("ko", ko_dir)):
        for row in iter_asc_rows(find_ascii_file(d, "mdhier.asc")):
            if len(row) < 4:
                continue
            pt_c, hlt_c, hlgt_c, soc_c = _col(row, 0), _col(row, 1), _col(row, 2), _col(row, 3)
            if not (pt_c and hlt_c and hlgt_c and soc_c):
                continue
            key = (pt_c, hlt_c, hlgt_c, soc_c)
            rec = hier_map.setdefault(
                key,
                {
                    "pt_name_en": "",
                    "pt_name_ko": "",
                    "hlt_name_en": "",
                    "hlt_name_ko": "",
                    "hlgt_name_en": "",
                    "hlgt_name_ko": "",
                    "soc_name_en": "",
                    "soc_name_ko": "",
                    "soc_abbrev": "",
                    "primary_soc_fg": "N",
                },
            )
            pt_n = _col(row, 4)
            hlt_n = _col(row, 5)
            hlgt_n = _col(row, 6)
            soc_n = _col(row, 7)
            soc_ab = _col(row, 8)
            pt_soc_c = _col(row, 10)
            prim_fg = (_col(row, 11) or "N").upper()
            if prim_fg not in ("Y", "N"):
                prim_fg = "Y" if (pt_soc_c and pt_soc_c == soc_c) else "N"

            if lang == "en":
                rec["pt_name_en"] = pt_n or rec["pt_name_en"]
                rec["hlt_name_en"] = hlt_n or rec["hlt_name_en"]
                rec["hlgt_name_en"] = hlgt_n or rec["hlgt_name_en"]
                rec["soc_name_en"] = soc_n or rec["soc_name_en"]
                if soc_ab:
                    rec["soc_abbrev"] = soc_ab
            else:
                rec["pt_name_ko"] = pt_n or rec["pt_name_ko"]
                rec["hlt_name_ko"] = hlt_n or rec["hlt_name_ko"]
                rec["hlgt_name_ko"] = hlgt_n or rec["hlgt_name_ko"]
                rec["soc_name_ko"] = soc_n or rec["soc_name_ko"]
                if soc_ab and not rec["soc_abbrev"]:
                    rec["soc_abbrev"] = soc_ab

            if prim_fg == "Y":
                rec["primary_soc_fg"] = "Y"
                pt_primary_soc_from_hier[pt_c] = soc_c
            elif pt_soc_c and pt_c not in pt_primary_soc_from_hier:
                pt_primary_soc_from_hier[pt_c] = pt_soc_c

            # Also backfill SOC/PT dictionaries from mdhier if standalone .asc was absent
            if lang == "en":
                if soc_c and soc_n and soc_c not in soc_en:
                    soc_en[soc_c] = (soc_n, soc_ab)
                if pt_c and pt_n and pt_c not in pt_en:
                    pt_en[pt_c] = (pt_n, pt_soc_c or (soc_c if prim_fg == "Y" else ""))
            else:
                if soc_c and soc_n and soc_c not in soc_ko:
                    soc_ko[soc_c] = (soc_n, soc_ab)
                if pt_c and pt_n and pt_c not in pt_ko:
                    pt_ko[pt_c] = (pt_n, pt_soc_c or (soc_c if prim_fg == "Y" else ""))

    # Backfill missing EN/KO labels in hierarchy from standalone tables
    for (pt_c, hlt_c, hlgt_c, soc_c), rec in hier_map.items():
        if not rec["pt_name_en"] and pt_c in pt_en:
            rec["pt_name_en"] = pt_en[pt_c][0]
        if not rec["pt_name_ko"] and pt_c in pt_ko:
            rec["pt_name_ko"] = pt_ko[pt_c][0]
        if not rec["hlt_name_en"] and hlt_c in hlt_en:
            rec["hlt_name_en"] = hlt_en[hlt_c]
        if not rec["hlt_name_ko"] and hlt_c in hlt_ko:
            rec["hlt_name_ko"] = hlt_ko[hlt_c]
        if not rec["hlgt_name_en"] and hlgt_c in hlgt_en:
            rec["hlgt_name_en"] = hlgt_en[hlgt_c]
        if not rec["hlgt_name_ko"] and hlgt_c in hlgt_ko:
            rec["hlgt_name_ko"] = hlgt_ko[hlgt_c]
        if not rec["soc_name_en"] and soc_c in soc_en:
            rec["soc_name_en"] = soc_en[soc_c][0]
        if not rec["soc_name_ko"] and soc_c in soc_ko:
            rec["soc_name_ko"] = soc_ko[soc_c][0]
        if not rec["soc_abbrev"]:
            rec["soc_abbrev"] = (soc_en.get(soc_c) or soc_ko.get(soc_c) or ("", ""))[1]

    # 3. Load llt.asc (EN & KO merged by 8-digit llt_code)
    llt_map: dict[str, dict[str, str]] = {}
    for lang, path in (("en", en_llt_file), ("ko", ko_llt_file)):
        for row in iter_asc_rows(path):
            if len(row) < 3:
                continue
            llt_c = _col(row, 0)
            llt_n = _col(row, 1)
            pt_c = _col(row, 2)
            curr = (_col(row, 9) or "Y").upper()
            if curr not in ("Y", "N"):
                curr = "Y"
            if not llt_c or not pt_c:
                continue
            rec = llt_map.setdefault(
                llt_c,
                {
                    "llt_name_en": "",
                    "llt_name_ko": "",
                    "pt_code": pt_c,
                    "llt_currency": curr,
                },
            )
            if lang == "en":
                rec["llt_name_en"] = llt_n
                rec["llt_currency"] = curr
            else:
                rec["llt_name_ko"] = llt_n
                if not rec["llt_name_en"]:
                    rec["llt_currency"] = curr
            if not rec["pt_code"]:
                rec["pt_code"] = pt_c

    llt_rows: list[tuple[str, ...]] = []
    pt_codes_seen: set[str] = set()
    soc_codes_seen: set[str] = set()

    for llt_c, rec in llt_map.items():
        pt_c = rec["pt_code"]
        pt_codes_seen.add(pt_c)
        pt_n_en = pt_en.get(pt_c, ("", ""))[0]
        pt_n_ko = pt_ko.get(pt_c, ("", ""))[0]
        prim_soc_c = (
            pt_primary_soc_from_hier.get(pt_c)
            or pt_en.get(pt_c, ("", ""))[1]
            or pt_ko.get(pt_c, ("", ""))[1]
            or ""
        )
        if prim_soc_c:
            soc_codes_seen.add(prim_soc_c)
        prim_soc_en = soc_en.get(prim_soc_c, ("", ""))[0]
        prim_soc_ko = soc_ko.get(prim_soc_c, ("", ""))[0]

        llt_rows.append(
            (
                ver,
                llt_c,
                rec["llt_name_en"],
                rec["llt_name_ko"],
                pt_c,
                pt_n_en,
                pt_n_ko,
                prim_soc_c,
                prim_soc_en,
                prim_soc_ko,
                rec["llt_currency"],
            )
        )

    hier_rows: list[tuple[str, ...]] = []
    for (pt_c, hlt_c, hlgt_c, soc_c), rec in hier_map.items():
        pt_codes_seen.add(pt_c)
        soc_codes_seen.add(soc_c)
        hier_rows.append(
            (
                ver,
                pt_c,
                hlt_c,
                hlgt_c,
                soc_c,
                rec["pt_name_en"],
                rec["pt_name_ko"],
                rec["hlt_name_en"],
                rec["hlt_name_ko"],
                rec["hlgt_name_en"],
                rec["hlgt_name_ko"],
                rec["soc_name_en"],
                rec["soc_name_ko"],
                rec["soc_abbrev"],
                rec["primary_soc_fg"],
            )
        )

    # 4. Atomic idempotent write into SQLite
    db_path.parent.mkdir(parents=True, exist_ok=True)
    loaded_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_SQL)
        with conn:
            conn.execute("DELETE FROM meddra_llt WHERE version = ?", (ver,))
            conn.execute("DELETE FROM meddra_hierarchy WHERE version = ?", (ver,))
            conn.execute("UPDATE meddra_versions SET is_active = 0")

            conn.executemany(
                """
                INSERT OR REPLACE INTO meddra_llt (
                    version, llt_code, llt_name_en, llt_name_ko,
                    pt_code, pt_name_en, pt_name_ko,
                    primary_soc_code, primary_soc_name_en, primary_soc_name_ko,
                    llt_currency
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                llt_rows,
            )

            conn.executemany(
                """
                INSERT OR REPLACE INTO meddra_hierarchy (
                    version, pt_code, hlt_code, hlgt_code, soc_code,
                    pt_name_en, pt_name_ko,
                    hlt_name_en, hlt_name_ko,
                    hlgt_name_en, hlgt_name_ko,
                    soc_name_en, soc_name_ko,
                    soc_abbrev, primary_soc_fg
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                hier_rows,
            )

            soc_total = len(soc_codes_seen | set(soc_en.keys()) | set(soc_ko.keys()))
            conn.execute(
                """
                INSERT OR REPLACE INTO meddra_versions (
                    version, languages, loaded_at, llt_count, pt_count, soc_count, is_active
                ) VALUES (?, ?, ?, ?, ?, ?, 1)
                """,
                (ver, languages_str, loaded_at, len(llt_rows), len(pt_codes_seen), soc_total),
            )
    finally:
        conn.close()

    return {
        "version": ver,
        "languages": languages_str,
        "db_path": str(db_path),
        "llt_count": len(llt_rows),
        "pt_count": len(pt_codes_seen),
        "soc_count": len(soc_codes_seen | set(soc_en.keys()) | set(soc_ko.keys())),
        "hierarchy_rows": len(hier_rows),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Load official MedDRA EN/KO $-delimited ASCII files into local SQLite (data/meddra.db)."
    )
    parser.add_argument("--en-dir", default=DEFAULT_EN_DIR, help=f"English MedDRA folder (default: {DEFAULT_EN_DIR})")
    parser.add_argument("--ko-dir", default=DEFAULT_KO_DIR, help=f"Korean MedDRA folder (default: {DEFAULT_KO_DIR})")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help=f"Output SQLite DB path (default: {DEFAULT_DB_PATH})")
    parser.add_argument("--version", default=None, help="Explicit MedDRA version (auto-detected from meddra_release.asc if omitted)")
    args = parser.parse_args(argv)

    en_path = Path(args.en_dir) if args.en_dir else None
    ko_path = Path(args.ko_dir) if args.ko_dir else None
    db_path = Path(args.db)

    try:
        stats = load_meddra_to_sqlite(en_dir=en_path, ko_dir=ko_path, db_path=db_path, version=args.version)
    except Exception as exc:
        print(f"[ERROR] MedDRA 적재 실패: {exc}", file=sys.stderr)
        return 1

    print("============================================================")
    print(f"  MedDRA {stats['version']} ({stats['languages']}) SQLite 적재 완료")
    print("============================================================")
    print(f"  DB 경로       : {stats['db_path']}")
    print(f"  LLT 건수      : {stats['llt_count']:,}")
    print(f"  PT  건수      : {stats['pt_count']:,}")
    print(f"  SOC 건수      : {stats['soc_count']:,}")
    print(f"  계층 행(mdhier): {stats['hierarchy_rows']:,}")
    print("============================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
