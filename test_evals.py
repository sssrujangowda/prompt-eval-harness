from evals import gate, grade, parse

EXPECTED = {"company_name": "Acme", "founded_year": 2015, "hq_city": "Bengaluru", "category": "Fintech"}


def scores(**overall):
    return {version: {"overall": value} for version, value in overall.items()}


def test_city_is_lenient_but_other_fields_are_exact():
    marks = grade(EXPECTED, {"company_name": "acme ", "founded_year": "2015",
                             "hq_city": "Bangalore, India", "category": "Financial technology"})
    assert marks == {"company_name": True, "founded_year": True, "hq_city": True, "category": False}


def test_null_must_be_stated_not_missing():
    expected = {**EXPECTED, "hq_city": None}
    assert grade(expected, {"hq_city": None})["hq_city"]
    assert not grade(expected, {})["hq_city"]
    assert not grade(expected, {"hq_city": "Unknown"})["hq_city"]


def test_parse_handles_fences_and_rubbish():
    assert parse('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse("Sorry, I cannot help.") == {}
    assert parse("{not json}") == {}


def test_gate_needs_both_conditions():
    # v2 improves but is under 85%; v3 clears both checks.
    result = gate(scores(v1=0.60, v2=0.80, v3=0.90))
    assert [d["passed"] for d in result["decisions"]] == [False, True]
    assert result["released"] == "v3"


def test_gate_blocks_a_tie_and_compares_with_last_release():
    result = gate(scores(v1=0.60, v2=0.90, v3=0.90))
    assert [d["passed"] for d in result["decisions"]] == [True, False]
    assert result["decisions"][1]["compared_with"] == "v2"
    assert result["released"] == "v2"


def test_exactly_85_passes():
    assert gate(scores(v1=0.60, v2=0.85, v3=0.10))["released"] == "v2"
