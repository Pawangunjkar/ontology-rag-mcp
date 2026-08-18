"""Unit tests for correction ids and LLM JSON parsing."""

from ontology_core.corrections import correction_id_for
from ontology_core.llm import _parse_json_object


def test_correction_id_is_stable():
    a = correction_id_for("How does order creation work?")
    b = correction_id_for("  how does order creation work?  ")
    assert a == b
    assert a.startswith("correction-")


def test_parse_json_object_plain():
    parsed = _parse_json_object('{"verified": true, "reason": "ok", "canonical_answer": "yes"}')
    assert parsed["verified"] is True
    assert parsed["canonical_answer"] == "yes"


def test_parse_json_object_fenced():
    raw = """Here you go
```json
{"verified": false, "reason": "spam", "canonical_answer": ""}
```
"""
    parsed = _parse_json_object(raw)
    assert parsed["verified"] is False
    assert parsed["reason"] == "spam"


def test_parse_json_object_invalid():
    assert _parse_json_object("not json") is None
    assert _parse_json_object("") is None
