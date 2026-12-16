---
name: mrr-claude-loop
description: Orchestrate the Method B MRR 95% accuracy improvement loop: Antigravity (Gemini 4 Neon) runs scripts/eval_mrr_diff.py against 3 SAE+MRR sample pairs, diagnoses gaps, generates focused prompts for local Claude Code CLI (claude -p), audits git diff against hardcoding, and repeats until >= 95% similarity and all pytest tests pass.
---

# MRR 95% Verification Loop (Antigravity + Claude Code CLI)

Use this runbook when the user asks to run the **Method B** SAE → MRR 95% improvement loop on the local workspace (`eval_samples/case_01` ~ `case_03`).

---

## Roles & Guardrails

- **Orchestrator & Verifier (`Gemini 4 Neon` in Antigravity)**:
  - Runs `scripts/eval_mrr_diff.py` and inspects `eval_samples/output/eval_report.md` / `eval_report.json` + generated `.docx`.
  - Diagnoses structural root causes (layout profile YAML, parser column/strikethrough/date/checkbox extraction, or `pv08b_renderer.py` formatting).
  - Writes a concrete, non-hardcoded engineering prompt to `eval_samples/output/next_claude_prompt.md`.
  - Invokes local `Claude Code` CLI (`claude -p`) cleanly.
  - Audits `git diff` after every Claude Code iteration to reject hardcoding and verifies regressions via `pytest`.
- **Implementer (`Claude Code` CLI)**:
  - Edits only parser/profile/renderer/test code following `CLAUDE.md` anti-hardcoding rules.
  - Never modifies `eval_samples/case_*/` or cheats `scripts/eval_mrr_diff.py`.

---

## Step-by-Step Execution Loop

### Iteration Start: Verify Samples & Baseline Score
1. Confirm Python path (`backend\.venv\Scripts\python.exe` on Windows; `backend/.venv/bin/python` on Linux/macOS) and verify `claude --version` works.
2. Check that `eval_samples/case_01`..`case_03` contain non-empty SAE (`.pdf`/`.xlsx`) and expected MRR (`.docx`) pairs.
3. Run the evaluator:
   - Windows:
     ```bat
     backend\.venv\Scripts\python.exe scripts\eval_mrr_diff.py --cases-dir eval_samples
     ```
   - Linux/macOS:
     ```bash
     backend/.venv/bin/python scripts/eval_mrr_diff.py --cases-dir eval_samples
     ```
4. Read `eval_samples/output/eval_report.md` and `eval_samples/output/eval_report.json`.

### Stopping Check
Stop the loop and report results ONLY when ALL 4 conditions hold:
1. Every sample pair in `eval_samples/` scores **`>= 95.0%`** AND the average score is **`>= 95.0%`**.
2. Zero sample-specific hardcoded literals exist in `git diff`.
3. Backend test suite passes 100%:
   - Windows: `backend\.venv\Scripts\python.exe -m pytest -v` (in `backend\`)
   - Linux/macOS: `backend/.venv/bin/pytest -v` (in `backend/`)
4. At least 1 generated MRR `.docx` per modified format opens cleanly and passes PV08B-V03 structure/font/checkbox checks.

*(Safety limit: if score does not improve across 2 consecutive Claude Code iterations or reaches 8 total iterations without crossing 95%, pause and summarize the structural blocker to the user.)*

---

### Diagnosing Gaps & Prompting Claude Code CLI

1. **Prioritize highest-impact mismatches**:
   - Focus each round on 1–2 root causes (e.g., `"Header + Section A checkboxes"` first, then `"Concomitant strikethrough / Lab table"`, then `"Clinical course timeline format"`).
   - Identify whether a failing case needs:
     - A new/updated YAML profile in `backend/app/profiles/*.yaml` (`label_form` vs `cdms_9block`),
     - Parser table/regex improvements (`cdms_parser.py`, `label_form_parser.py`, `excel_parser.py`), or
     - Renderer alignment (`backend/app/exporters/mrr/pv08b_renderer.py`).
2. **Write `eval_samples/output/next_claude_prompt.md`**:
   Include strictly:
   - Current per-case & per-section scores from `eval_report.md`.
   - Exact `expected` vs `actual` mismatch snippets (and which case/file exhibits them).
   - Target files to inspect/modify and specific engineering hypothesis.
   - Explicit reminder: *"Follow CLAUDE.md rules: generalize via YAML profiles, header detection, or parser/renderer logic — NEVER hardcode case strings. Add/update unit tests and run pytest before finishing."*
3. **Invoke Claude Code CLI**:
   - Ensure the command asks Claude Code CLI to read `CLAUDE.md` and `eval_samples/output/next_claude_prompt.md`:
   - Windows PowerShell:
     ```powershell
     $prompt = Get-Content -Raw eval_samples\output\next_claude_prompt.md
     claude -p $prompt --allowedTools "Bash,Read,Edit,Write,Glob,Grep"
     ```
   - bash / sh:
     ```bash
     claude -p "$(cat eval_samples/output/next_claude_prompt.md)" --allowedTools "Bash,Read,Edit,Write,Glob,Grep"
     ```
4. **Post-Edit Audit & Re-Score (Gemini 4 Neon)**:
   - Run `git diff` and check every added line: verify ZERO hardcoded subject IDs, drug names, dates, or sample strings. If Claude added a shortcut/hardcode, revert or explicitly instruct Claude to replace it with general logic on the next iteration.
   - Re-run `scripts/eval_mrr_diff.py --cases-dir eval_samples` and compare new section/overall scores vs previous iteration.
   - Re-run `pytest -v` in `backend/`.
   - Loop back to Diagnosis until all stopping criteria are met.
