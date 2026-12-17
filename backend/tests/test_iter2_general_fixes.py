"""Iteration 2 generalized parser/renderer fixes (no sample-specific values)."""
from app.exporters.mrr.pv08b_renderer import _fmt_dash_date, _fmt_slash_date
from app.services.label_form_parser import _freq_from_row, _timeline_from_text
from app.services.pdf_parser import repair_wrapped_cell


def test_timeline_splits_comma_dated_clause_and_drops_inline_anchor():
    out = _timeline_from_text("증상이 이어져 2021-03-05 일자로 내원하여 입원하였으며, 2021-03-09 호전되어 퇴원함.")
    assert len(out) == 2 and out[1] == "2021-03-09: 호전되어 퇴원함."
    assert out[0].startswith("2021-03-05: ") and "2021-03-05" not in out[0][12:]


def test_timeline_keeps_secondary_date_with_particle():
    out = _timeline_from_text("2021-01-10 동의 후 참여 중, 2021-01-15부터 복용함.")
    assert out == ["2021-01-10: 동의 후 참여 중, 2021-01-15부터 복용함."]


def test_freq_defaults_to_qd_only_with_daily_dose():
    assert _freq_from_row({"daily_dose": "1"}, "1") == "QD"
    assert _freq_from_row({"daily_dose": ""}, None) is None
    assert _freq_from_row({"daily_dose": "2", "x": "BID"}, "2") == "BID"


def test_repair_wrapped_dosage_tokens():
    assert repair_wrapped_cell("약품 30\n0mg") == "약품 300mg"
    assert repair_wrapped_cell("75\n0mg/\n150\nml") == "750mg/150ml"
    assert repair_wrapped_cell("2025-09-08\n10mg") == "2025-09-08 10mg"


def test_partial_yyyymm_dates():
    assert _fmt_dash_date("202510") == "2025-10-UK"
    assert _fmt_slash_date("202510") == "2025/10/UK"
    assert _fmt_dash_date("20251003") == "2025-10-03"
    assert _fmt_dash_date("2025-10-UK") == "2025-10-UK"
