"""Abstract MRR .docx renderer interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.exporters.mrr.view_model import MRRDocumentData


class AbstractMRRRenderer(ABC):
    @abstractmethod
    def render(self, data: MRRDocumentData) -> bytes:
        """Render MRRDocumentData into .docx binary bytes."""
