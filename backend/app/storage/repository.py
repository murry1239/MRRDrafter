"""Case persistence repository (JSON file store in v0.1, swappable to DB later)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.schemas.case import CaseRecord


class CaseRepository:
    def __init__(self, base_dir: Optional[Path] = None) -> None:
        root = base_dir or get_settings().resolved_data_dir
        self.cases_dir = root / "cases"
        self.uploads_dir = root / "uploads"
        self.exports_dir = root / "exports"
        for d in (self.cases_dir, self.uploads_dir, self.exports_dir):
            d.mkdir(parents=True, exist_ok=True)

    def _case_path(self, case_id: str) -> Path:
        safe_id = "".join(ch for ch in case_id if ch.isalnum() or ch in ("-", "_"))
        return self.cases_dir / f"{safe_id}.json"

    def save(self, case: CaseRecord) -> CaseRecord:
        path = self._case_path(case.case_id)
        path.write_text(case.model_dump_json(indent=2), encoding="utf-8")
        return case

    def get(self, case_id: str) -> Optional[CaseRecord]:
        path = self._case_path(case_id)
        if not path.exists():
            return None
        return CaseRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def list_all(self) -> list[CaseRecord]:
        cases: list[CaseRecord] = []
        for path in sorted(self.cases_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                cases.append(CaseRecord.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return cases

    def delete(self, case_id: str) -> bool:
        path = self._case_path(case_id)
        safe_id = "".join(ch for ch in case_id if ch.isalnum() or ch in ("-", "_"))
        deleted = False
        if path.exists():
            path.unlink()
            deleted = True
        for up in self.uploads_dir.glob(f"{safe_id}_*"):
            if up.is_file():
                up.unlink()
        return deleted

    def delete_all(self) -> int:
        count = 0
        for path in self.cases_dir.glob("*.json"):
            if path.is_file():
                path.unlink()
                count += 1
        for up in self.uploads_dir.iterdir():
            if up.is_file():
                up.unlink()
        return count

    def save_upload(self, case_id: str, filename: str, content: bytes) -> Path:
        import re

        raw_name = Path(filename).name
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(raw_name).stem).strip(". ")[:80] or "upload"
        suffix = Path(raw_name).suffix[:10] or ".pdf"
        dest = self.uploads_dir / f"{case_id}_{stem}{suffix}"
        dest.write_bytes(content)
        return dest
