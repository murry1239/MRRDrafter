# CLAUDE.md — MRRDrafter Engineering & Anti-Hardcoding Rules

This repository converts **CDMS SAE Reports** (`.pdf` / `.xlsx`) into **PV08B-V03 Medical Review Reports (`.docx`)**, **ICH E2B(R3) XML**, and literature-backed assessments with strict **Zero-AI / Zero-PII** local parsing.

---

## 1. Key Modules (Where to Fix Parsing & MRR Gaps)

- **Layout Profile Registry & YAML Profiles**
  - `backend/app/services/layout_profiles.py` — detects PDF layout by required/anchor markers and picks parsing engine (`cdms_9block`, `label_form`, `general_english`).
  - `backend/app/profiles/cdms_9block.yaml` — standard 9-block CDMS SAE PDFs.
  - `backend/app/profiles/id_las_p401.yaml` — label-driven EDC form PDFs (add new study YAML profiles here when a new EDC form layout appears).
  - `backend/app/profiles/general_kv_en.yaml` — general English KV PDFs.
- **Parsers (100% Local Zero-AI)**
  - `backend/app/services/cdms_parser.py` — PyMuPDF/pdfplumber 9-block parser (strikethrough + red-shading filter, `[[EN]]` split, partial date normalization, `병력(4^...)` cleanup, timeline extraction).
  - `backend/app/services/label_form_parser.py` — YAML label/box/table-driven PDF parser.
  - `backend/app/services/excel_parser.py` — multi-sheet CDMS Excel (`SAE_PI`, `SAE_RI`, `SAE_SI`, `SAE_AE`, `SAE_IP`, `SAE_CM`, `SAE_LB`, etc.) parser.
  - `backend/app/services/extractor.py` — orchestrates PDF extraction, coverage check, and field flags.
- **MRR `.docx` Renderer**
  - `backend/app/exporters/mrr/pv08b_renderer.py` — renders `CaseRecord` into base template `PV08B-V03`, controlling header 3×4 table, 76 legacy `<w:checkBox>` form fields, `Subject 정보`, `AE 정보`, `AE 발현 경위 및 경과`, nested Lab table (`검사항목 및 검사결과`), and `맑은 고딕` + `Arial` typography.
- **Automated 95% Similarity Evaluator**
  - `scripts/eval_mrr_diff.py` — compares auto-generated MRR `.docx` against ground-truth MRR `.docx` files across `eval_samples/case_01..03`.

---

## 2. Strict Anti-Hardcoding & Integrity Rules (MUST FOLLOW)

1. **NEVER hardcode sample-specific values**:
   - Do NOT hardcode specific drug names, protocol numbers, hospital names, subject IDs, investigator names, dates, adverse event terms, lab values, or narrative sentences to artificially inflate `eval_mrr_diff.py` scores.
   - Every fix MUST be generalizable: table header/column detection, YAML layout profile labels/anchors, regex patterns, date/unit normalization, strikethrough/checkbox detection, or structural rendering fixes in `pv08b_renderer.py`.
2. **Preserve Zero-AI / Zero-PII Policy**:
   - Never add external LLM or network calls inside PDF/Excel parsing (`cdms_parser.py`, `label_form_parser.py`, `excel_parser.py`, `extractor.py`) or MRR rendering (`pv08b_renderer.py`).
   - Do not modify `egress_guard.py` whitelist restrictions without explicit instruction.
3. **Never Modify the Evaluator or Ground-Truth Samples to Cheat**:
   - Do NOT alter `scripts/eval_mrr_diff.py` scoring weights, exclude legitimate mismatches, or edit files inside `eval_samples/case_*/` to pass the 95% threshold unless explicitly asked to fix a bug in the evaluator itself.
4. **Always Verify After Editing**:
   - Run the full backend test suite (`backend\.venv\Scripts\python.exe -m pytest -v` on Windows, or `backend/.venv/bin/pytest -v` on Linux/macOS).
   - Run `scripts/eval_mrr_diff.py` and verify existing tests (`test_pipeline.py`, `test_profiles.py`, `test_egress_policy.py`) have zero regressions.
   - Keep existing unrelated comments, docstrings, and frontend static files intact.
