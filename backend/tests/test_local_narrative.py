import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.schemas.case import CaseRecord, SourceDocumentMeta
from app.services import local_narrative as ln
from app.services.local_narrative import LocalAIError, build_input, check_settings, readiness, verify_draft


def _cfg(**kw):
    return Settings(**kw)


def test_only_loopback_allowed():
    with pytest.raises(LocalAIError):
        check_settings(_cfg(OLLAMA_BASE_URL="http://10.1.2.3:11434"))
    assert check_settings(_cfg(OLLAMA_BASE_URL="http://127.0.0.1:11434/"))[0] == "http://127.0.0.1:11434"


@pytest.mark.parametrize("model", ["qwen3:4b-cloud", "gpt-oss:120b:cloud", ""])
def test_cloud_tag_blocked(model):
    with pytest.raises(LocalAIError):
        check_settings(_cfg(OLLAMA_MODEL=model))


def test_default_model_is_non_thinking_qwen3_4b():
    assert _cfg().ollama_model == "qwen3:4b-instruct"


def test_verify_draft_flags_new_numbers_and_cjk():
    assert verify_draft("2026-05-21 입원 38.5", "2026-05-21 입원 38.5") == []
    assert verify_draft("2026-05-21", "2026-05-22")
    assert verify_draft("abc", "abc 患者")


def _empty_case():
    return CaseRecord(case_id="t1", source_document=SourceDocumentMeta(filename="x.pdf", source_format="pdf"))


def test_readiness_lists_missing_steps():
    miss = readiness(_empty_case())
    assert any("중대성" in m for m in miss) and any("문헌" in m for m in miss)


def test_build_input_respects_budget():
    case = _empty_case()
    assert len(build_input(case)) <= ln.MAX_INPUT_CHARS + 500


def test_stream_endpoint_blocked_until_ready():
    client = TestClient(app)
    assert client.post("/api/cases/nope/narrative/stream").status_code == 404


def test_reasoning_leak_pattern():
    assert ln._REASONING_START.match("Okay, let's see. The user wants")
    assert not ln._REASONING_START.match("환자는 2026-05-21 입원하였다.")
