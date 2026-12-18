"""docxtpl-based MRR .docx renderer supporting instant custom template drop-in."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Optional

from docxtpl import DocxTemplate

from app.config import get_settings
from app.exporters.mrr.base import AbstractMRRRenderer
from app.exporters.mrr.template_builder import ensure_default_mrr_template
from app.exporters.mrr.view_model import MRRDocumentData


class DocxTplMRRRenderer(AbstractMRRRenderer):
    def __init__(self, template_path: Optional[Path] = None) -> None:
        if template_path is not None:
            self.template_path = template_path
        else:
            custom = get_settings().resolved_custom_mrr_template_path
            if custom is not None and custom.exists():
                self.template_path = custom
            else:
                self.template_path = ensure_default_mrr_template()

    def render(self, data: MRRDocumentData) -> bytes:
        tpl = DocxTemplate(str(self.template_path))
        tpl.render(data.model_dump())
        buf = BytesIO()
        tpl.save(buf)
        return buf.getvalue()
