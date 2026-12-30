import pytest

from evals import FIELDS, PRICES, check, count_made_up, gate, grade, parse, summarise, usage

EXPECTED = {"company_name": "Acme", "founded_year": 2015, "hq_city": "Bengaluru", "category": "Fintech"}


def stats(overall=0.90, cost=2.0, **fields):
    return {"overall": overall, "cost": cost, "fields": {f: fields.get(f, overall) for f in FIELDS}}


def failed(new, old):
    return [r["rule"] for r in check(new, old) if not r["passed"]]


def test_city_is_lenient_but_other_fields_are_exact():
    marks = grade(EXPECTED, {"company_name": "acme ", "founded_year": "2015",
                             "hq_city": "Bangalore, India", "category": "Financial technology"})
    assert marks == {"company_name": True, "founded_year": True, "hq_city": True, "category": False}


@pytest.mark.parametrize("said, wanted", [("Gurgaon", "Gurugram"), ("Bombay", "Mumbai"), ("SF", "San Francisco"),
                                          ("Malmö", "Malmo"), ("New York City", "New York")])
def test_city_aliases(said, wanted):
    assert grade({**EXPECTED, "hq_city": wanted}, {"hq_city": said})["hq_city"]


def test_a_field_the_text_does_not_state():
    expected = {**EXPECTED, "hq_city": None, "founded_year": None}
    assert grade(expected, {"hq_city": None})["hq_city"]
    assert not grade(expected, {"hq_city": "Pune"})["hq_city"]
    assert not grade(expected, {})["hq_city"]  # the key itself must be there
    assert count_made_up(expected, {"hq_city": "Pune", "founded_year": 2015}) == 2
    assert count_made_up(expected, {"hq_city": None}) == 0
    assert count_made_up(EXPECTED, {"hq_city": "Pune"}) == 0  # wrong, but not made up


def test_parse_handles_fences_and_rubbish():
    assert parse('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse("Sorry, I cannot help.") == {}
    assert parse("{not json}") == {}


def test_summary_gives_mean_and_spread():
    right = {"marks": dict.fromkeys(FIELDS, True), "made_up": 0}
    wrong = {"marks": dict.fromkeys(FIELDS, False), "made_up": 1}
    result = summarise([[right, right], [right, wrong]])
    assert (result["overall"], result["lowest"], result["highest"], result["made_up"]) == (0.75, 0.5, 1.0, 0.5)


def test_cost_uses_list_prices_and_leaves_out_the_preamble():
    reply = {"input_tokens": 1500, "output_tokens": 100, "seconds": 2}
    assert usage([reply], 500, PRICES["claude-opus-5-6"])["cost_per_1000"] == pytest.approx(6.0)  # 1000 x $4/M + 100 x $20/M


def test_each_rule_blocks_on_its_own():
    assert failed(stats(0.95), stats(0.90)) == []
    assert failed(stats(0.90), stats(0.90)) == ["Beats the current version"]
    assert failed(stats(0.84), stats(0.60)) == ["Scores at least 85%"]
    assert failed(stats(0.95, hq_city=0.87), stats(0.90)) == ["No field drops more than 2 points"]
    assert failed(stats(0.95, hq_city=0.88), stats(0.90)) == []
    assert failed(stats(0.95, cost=5.01), stats(0.90)) == ["Costs at most $5.00 per 1,000 calls"]


def test_a_blocked_version_does_not_become_current():
    result = gate({"v1": stats(0.90), "v2": stats(0.95, cost=9), "v3": stats(0.93)})
    assert [d["passed"] for d in result["decisions"]] == [False, True]
    assert result["decisions"][1]["compared_with"] == "v1"
    assert result["released"] == "v3"
