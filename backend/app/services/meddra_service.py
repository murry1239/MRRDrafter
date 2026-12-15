"""Offline local SQLite MedDRA 29.1 (EN + KO) search, hierarchy, and coding service.

100% offline / Zero-PII: queries only the local SQLite database (`data/meddra.db` by default,
overridable via `MEDDRA_DB_PATH`). Gracefully degrades without crashing when `meddra.db`
has not been copied or generated yet.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Optional

from app.config import get_settings
from app.schemas.e2b_r3 import MedDRACoding


def normalize_meddra_coding(coding: MedDRACoding) -> MedDRACoding:
    """Ensure unverified LLM-suggested MedDRA codes without a local dictionary are not trusted."""
    if coding.coding_source == "llm_suggested":
        coding.verified_by_reviewer = False
        if not coding.version:
            coding.selected_llt_code = None
            coding.selected_pt_code = None
            for cand in coding.candidates:
                cand.llt_code = None
                cand.pt_code = None
    return coding


def _get_db_path(db_path: Optional[Path] = None) -> Path:
    return db_path if db_path is not None else get_settings().resolved_meddra_db_path


def _connect_readonly(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists() or not path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error:
        try:
            conn = sqlite3.connect(str(path), timeout=5.0)
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.Error:
            return None


def _resolve_active_version(conn: sqlite3.Connection, requested: Optional[str]) -> Optional[str]:
    if requested and requested.strip():
        return requested.strip()
    row = conn.execute(
        "SELECT version FROM meddra_versions ORDER BY is_active DESC, loaded_at DESC LIMIT 1"
    ).fetchone()
    if row:
        return str(row["version"])
    row2 = conn.execute("SELECT DISTINCT version FROM meddra_llt ORDER BY version DESC LIMIT 1").fetchone()
    return str(row2["version"]) if row2 else None


def get_meddra_status(db_path: Optional[Path] = None) -> dict[str, Any]:
    """Return loaded MedDRA versions, active version, term counts, and availability (never throws)."""
    path = _get_db_path(db_path)
    conn = _connect_readonly(path)
    if conn is None:
        return {
            "available": False,
            "db_path": str(path),
            "active_version": None,
            "languages": None,
            "llt_count": 0,
            "pt_count": 0,
            "soc_count": 0,
            "versions": [],
            "message": "MedDRA DB 미적재 (data/meddra.db 복사 또는 scripts/load_meddra.py 실행 필요)",
        }

    try:
        rows = conn.execute(
            """
            SELECT version, languages, loaded_at, llt_count, pt_count, soc_count, is_active
            FROM meddra_versions
            ORDER BY is_active DESC, loaded_at DESC
            """
        ).fetchall()
        versions = [
            {
                "version": str(r["version"]),
                "languages": str(r["languages"] or ""),
                "loaded_at": str(r["loaded_at"] or ""),
                "llt_count": int(r["llt_count"] or 0),
                "pt_count": int(r["pt_count"] or 0),
                "soc_count": int(r["soc_count"] or 0),
                "is_active": bool(r["is_active"]),
            }
            for r in rows
        ]
        if not versions:
            return {
                "available": False,
                "db_path": str(path),
                "active_version": None,
                "languages": None,
                "llt_count": 0,
                "pt_count": 0,
                "soc_count": 0,
                "versions": [],
                "message": "MedDRA DB 파일은 존재하나 적재된 버전 데이터가 없습니다.",
            }
        active = next((v for v in versions if v["is_active"]), versions[0])
        return {
            "available": True,
            "db_path": str(path),
            "active_version": active["version"],
            "languages": active["languages"],
            "llt_count": active["llt_count"],
            "pt_count": active["pt_count"],
            "soc_count": active["soc_count"],
            "versions": versions,
            "message": f"MedDRA {active['version']} ({active['languages']}) 오프라인 로컬 DB 연결됨",
        }
    except sqlite3.Error as exc:
        return {
            "available": False,
            "db_path": str(path),
            "active_version": None,
            "languages": None,
            "llt_count": 0,
            "pt_count": 0,
            "soc_count": 0,
            "versions": [],
            "message": f"MedDRA DB 스키마 확인 실패: {exc}",
        }
    finally:
        conn.close()


def search_meddra(
    q: str,
    *,
    version: Optional[str] = None,
    current_only: bool = True,
    limit: int = 30,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Search local MedDRA SQLite DB by Korean name, English name, or 8-digit LLT/PT code.

    Ranking priority:
      0. Exact LLT code match
      1. Exact PT code match
      2. Exact LLT name match (EN or KO)
      3. Exact PT name match (EN or KO)
      4. Prefix match on LLT name / code
      5. Prefix match on PT name / code
      6. Substring match on LLT name
      7. Substring match on PT name
    """
    term = (q or "").strip()
    lim = max(1, min(int(limit or 30), 200))
    path = _get_db_path(db_path)

    conn = _connect_readonly(path)
    if conn is None:
        return {
            "available": False,
            "version": version,
            "query": term,
            "current_only": current_only,
            "total": 0,
            "items": [],
            "message": "MedDRA DB 미적재",
        }

    try:
        active_ver = _resolve_active_version(conn, version)
        if not active_ver:
            return {
                "available": False,
                "version": None,
                "query": term,
                "current_only": current_only,
                "total": 0,
                "items": [],
                "message": "MedDRA DB에 적재된 버전이 없습니다.",
            }

        if not term:
            return {
                "available": True,
                "version": active_ver,
                "query": "",
                "current_only": current_only,
                "total": 0,
                "items": [],
                "message": "검색어를 입력하세요.",
            }

        term_low = term.lower()
        like_prefix = f"{term}%"
        like_prefix_low = f"{term_low}%"
        like_sub = f"%{term}%"
        like_sub_low = f"%{term_low}%"

        currency_clause = "AND llt_currency = 'Y'" if current_only else ""

        sql = f"""
            SELECT
                version,
                llt_code,
                llt_name_en,
                llt_name_ko,
                llt_currency,
                pt_code,
                pt_name_en,
                pt_name_ko,
                primary_soc_code,
                primary_soc_name_en,
                primary_soc_name_ko,
                CASE
                    WHEN llt_code = :q THEN 0
                    WHEN pt_code = :q THEN 1
                    WHEN LOWER(llt_name_en) = :q_low OR llt_name_ko = :q THEN 2
                    WHEN LOWER(pt_name_en) = :q_low OR pt_name_ko = :q THEN 3
                    WHEN LOWER(llt_name_en) LIKE :prefix_low OR llt_name_ko LIKE :prefix OR llt_code LIKE :prefix THEN 4
                    WHEN LOWER(pt_name_en) LIKE :prefix_low OR pt_name_ko LIKE :prefix OR pt_code LIKE :prefix THEN 5
                    WHEN LOWER(llt_name_en) LIKE :sub_low OR llt_name_ko LIKE :sub THEN 6
                    ELSE 7
                END AS match_rank
            FROM meddra_llt
            WHERE version = :ver
              {currency_clause}
              AND (
                    llt_code LIKE :sub
                 OR pt_code LIKE :sub
                 OR LOWER(llt_name_en) LIKE :sub_low
                 OR llt_name_ko LIKE :sub
                 OR LOWER(pt_name_en) LIKE :sub_low
                 OR pt_name_ko LIKE :sub
              )
            ORDER BY
                match_rank ASC,
                CASE WHEN llt_currency = 'Y' THEN 0 ELSE 1 END ASC,
                CASE WHEN llt_code = pt_code THEN 0 ELSE 1 END ASC,
                LENGTH(llt_name_en) ASC,
                llt_code ASC
            LIMIT :lim
        """

        rows = conn.execute(
            sql,
            {
                "ver": active_ver,
                "q": term,
                "q_low": term_low,
                "prefix": like_prefix,
                "prefix_low": like_prefix_low,
                "sub": like_sub,
                "sub_low": like_sub_low,
                "lim": lim,
            },
        ).fetchall()

        items = [
            {
                "version": str(r["version"]),
                "llt_code": str(r["llt_code"]),
                "llt_name_en": str(r["llt_name_en"] or ""),
                "llt_name_ko": str(r["llt_name_ko"] or ""),
                "llt_currency": str(r["llt_currency"] or "Y"),
                "pt_code": str(r["pt_code"]),
                "pt_name_en": str(r["pt_name_en"] or ""),
                "pt_name_ko": str(r["pt_name_ko"] or ""),
                "primary_soc_code": str(r["primary_soc_code"] or ""),
                "primary_soc_name_en": str(r["primary_soc_name_en"] or ""),
                "primary_soc_name_ko": str(r["primary_soc_name_ko"] or ""),
            }
            for r in rows
        ]

        return {
            "available": True,
            "version": active_ver,
            "query": term,
            "current_only": current_only,
            "total": len(items),
            "items": items,
            "message": None,
        }
    except sqlite3.Error as exc:
        return {
            "available": False,
            "version": version,
            "query": term,
            "current_only": current_only,
            "total": 0,
            "items": [],
            "message": f"MedDRA 검색 오류: {exc}",
        }
    finally:
        conn.close()


def get_meddra_hierarchy(
    pt_code: str,
    *,
    version: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    """Return full hierarchy (LLT list + PT -> HLT -> HLGT -> Primary & Secondary SOCs) for a PT code."""
    code = (pt_code or "").strip()
    if not code:
        return None

    path = _get_db_path(db_path)
    conn = _connect_readonly(path)
    if conn is None:
        return None

    try:
        active_ver = _resolve_active_version(conn, version)
        if not active_ver:
            return None

        hier_rows = conn.execute(
            """
            SELECT
                version, pt_code, hlt_code, hlgt_code, soc_code,
                pt_name_en, pt_name_ko,
                hlt_name_en, hlt_name_ko,
                hlgt_name_en, hlgt_name_ko,
                soc_name_en, soc_name_ko,
                soc_abbrev, primary_soc_fg
            FROM meddra_hierarchy
            WHERE version = ? AND pt_code = ?
            ORDER BY CASE WHEN primary_soc_fg = 'Y' THEN 0 ELSE 1 END ASC, soc_code ASC, hlgt_code ASC, hlt_code ASC
            """,
            (active_ver, code),
        ).fetchall()

        llt_rows = conn.execute(
            """
            SELECT
                llt_code, llt_name_en, llt_name_ko, llt_currency,
                pt_code, pt_name_en, pt_name_ko,
                primary_soc_code, primary_soc_name_en, primary_soc_name_ko
            FROM meddra_llt
            WHERE version = ? AND pt_code = ?
            ORDER BY CASE WHEN llt_currency = 'Y' THEN 0 ELSE 1 END ASC,
                     CASE WHEN llt_code = pt_code THEN 0 ELSE 1 END ASC,
                     llt_name_en ASC
            """,
            (active_ver, code),
        ).fetchall()

        if not hier_rows and not llt_rows:
            return None

        pt_name_en = (
            str(hier_rows[0]["pt_name_en"] or "")
            if hier_rows
            else str(llt_rows[0]["pt_name_en"] or "")
        )
        pt_name_ko = (
            str(hier_rows[0]["pt_name_ko"] or "")
            if hier_rows
            else str(llt_rows[0]["pt_name_ko"] or "")
        )

        paths = [
            {
                "pt_code": str(r["pt_code"]),
                "pt_name_en": str(r["pt_name_en"] or ""),
                "pt_name_ko": str(r["pt_name_ko"] or ""),
                "hlt_code": str(r["hlt_code"]),
                "hlt_name_en": str(r["hlt_name_en"] or ""),
                "hlt_name_ko": str(r["hlt_name_ko"] or ""),
                "hlgt_code": str(r["hlgt_code"]),
                "hlgt_name_en": str(r["hlgt_name_en"] or ""),
                "hlgt_name_ko": str(r["hlgt_name_ko"] or ""),
                "soc_code": str(r["soc_code"]),
                "soc_name_en": str(r["soc_name_en"] or ""),
                "soc_name_ko": str(r["soc_name_ko"] or ""),
                "soc_abbrev": str(r["soc_abbrev"] or ""),
                "primary_soc_fg": str(r["primary_soc_fg"] or "N"),
            }
            for r in hier_rows
        ]

        llts = [
            {
                "llt_code": str(r["llt_code"]),
                "llt_name_en": str(r["llt_name_en"] or ""),
                "llt_name_ko": str(r["llt_name_ko"] or ""),
                "llt_currency": str(r["llt_currency"] or "Y"),
            }
            for r in llt_rows
        ]

        return {
            "available": True,
            "version": active_ver,
            "pt_code": code,
            "pt_name_en": pt_name_en,
            "pt_name_ko": pt_name_ko,
            "paths": paths,
            "llts": llts,
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()
