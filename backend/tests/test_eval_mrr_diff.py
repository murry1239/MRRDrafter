"""Tests for scripts/eval_mrr_diff.py SAE -> PV08B-V03 MRR 95% evaluator."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from docx import Document

PROJECT_ROOT = Path(__file__).resolve().parents[2]
EVAL_SCRIPT = PROJECT_ROOT / "scripts" / "eval_mrr_diff.py"


def _load_eval_module():
    spec = importlib.util.spec_from_file_location("eval_mrr_diff", EVAL_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_eval_demo_pair_produces_report_and_docx(tmp_path: Path):
    mod = _load_eval_module()
    assert mod.DEFAULT_DEMO_SAE.exists()
    assert mod.DEFAULT_DEMO_MRR.exists()

    summary = mod.run_evaluation(
        cases_dir=tmp_path,
        output_dir=tmp_path / "out",
        demo=True,
        target_pct=95.0,
    )
    assert summary["case_count"] == 1
    assert len(summary["results"]) == 1

    res = summary["results"][0]
    assert res["status"] in ("PASS", "NEEDS_WORK")
    assert 0.0 <= res["overall_score"] <= 100.0
    assert set(res["section_scores"].keys()) == {
        "header",
        "section_a_meta",
        "subject_and_ae_info",
        "clinical_course_and_labs",
    }
    assert isinstance(res["mismatches"], list)
    assert Path(res["generated_file"]).is_file()
    assert (tmp_path / "out" / "eval_report.json").is_file()
    assert (tmp_path / "out" / "eval_report.md").is_file()


def test_eval_excludes_literature_survey_expectedness_and_section_b(tmp_path: Path):
    """Verify Expectedness, [문헌조사]/[인과관계/예측성 평가], and Section B are excluded from scoring."""
    mod = _load_eval_module()

    baseline = mod.evaluate_pair(
        "base",
        mod.DEFAULT_DEMO_SAE,
        mod.DEFAULT_DEMO_MRR,
        output_dir=tmp_path / "base_out",
    )

    # Mutate excluded sections inside a copy of expected MRR docx
    mutated_expected = tmp_path / "mutated_expected.docx"
    doc = Document(str(mod.DEFAULT_DEMO_MRR))
    t0 = doc.tables[0]
    t0.rows[9].cells[2].text = "COMPLETELY DIFFERENT EXPECTEDNESS"
    t0.rows[16].cells[1].text = "[문헌조사]\nCompletely custom literature & causality text"
    if len(doc.tables) > 2:
        doc.tables[2].rows[1].cells[1].text = "MUTATED SECTION B"
    doc.save(str(mutated_expected))

    mutated = mod.evaluate_pair(
        "mutated",
        mod.DEFAULT_DEMO_SAE,
        mutated_expected,
        output_dir=tmp_path / "mut_out",
    )
    assert mutated["overall_score"] == baseline["overall_score"]
    assert mutated["section_scores"] == baseline["section_scores"]
