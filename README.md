# prompt-eval-harness

A small demo of how I gate LLM prompt changes with evals.

**Live demo:** https://sssrujangowda.github.io/prompt-eval-harness/

![Release gate and held-out scores](docs/screenshot.png)

## The problem

Changing a prompt is easy, and so is breaking it without noticing. This repo treats a prompt like code: each version is tested on the same examples, and a new version replaces the current one only if it passes a gate.

The task is to pull four fields (company name, founded year, HQ city, product category) out of a company description.

## How it works

1. **Test cases:** 60 made-up companies. 40 are a tuning set, used while editing prompts. 20 are a held-out set, used only for the final score.
2. **Prompts:** all three give the same list of allowed categories. They differ only in technique:
   - v1: the list only
   - v2: v1 plus definitions and rules, such as founded year versus incorporation year, and null when a field is not stated
   - v3: v2 plus three worked examples
3. **Scorer:** each field is right or wrong. City names are lenient ("Gurgaon" matches "Gurugram"). If the text does not state a field, only null is right, and any other answer is also counted as a made-up value.
4. **Three runs per version**, to show how much scores move by chance.
5. **Release gate:** a new version must pass all four rules on the held-out set:
   - it beats the current version
   - it scores at least 85%
   - no single field drops more than 2 points
   - it costs at most $5.00 per 1,000 calls

## Results

Claude Opus 5.6, low effort, 30 December 2026. Held-out set, average of three runs:

| Version | Score | Lowest to highest run | Made-up values per run | Cost per 1,000 calls | Gate |
|---|---|---|---|---|---|
| v1 | 97.9% | 96.3% to 98.8% | 0.7 | $1.77 | Starting version |
| v2 | 100.0% | 100.0% to 100.0% | 0 | $2.72 | Released |
| v3 | 100.0% | 100.0% to 100.0% | 0 | $4.09 | Blocked: no better than v2 |

- **v2** fixed two kinds of mistake: v1 kept legal suffixes ("Pvt Ltd") in a company name, and in one run it took a founding year from a copyright notice and a city from a phone code.
- **v3** cost 50% more than v2 and scored the same, so the worked examples were not worth shipping.

## Limits

- v2 and v3 both reach 100%, so these cases cannot tell them apart. Harder cases might.
- v1 was already close, and only a few answers separate it from v2.
- The prompts were frozen before the held-out cases were written, but the same author wrote both, with AI help. Cases from real users would be a stronger test.
- One model was tested. A smaller model might gain more from the longer prompts.
- The run went through the Claude Code CLI, which adds about 595 tokens of its own to every call. That is the same for all versions and is left out of the cost.

## An earlier version of this test

In the first version of this demo, v3 scored 100% and v1 and v2 about 75%. That comparison was unfair: only v3 was told which category labels were allowed. All versions now get the list, and the gap is much smaller.

## Run it

View the page locally:

```bash
python -m http.server     # then open http://localhost:8000
```

Re-score the saved answers, with no key needed:

```bash
python evals.py score
```

Run live with your own key:

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...   # read from the environment, never saved
python evals.py tune           # tuning set once, for editing prompts; saves nothing
python evals.py run            # everything, three times (540 calls)
```

Run the tests with `pytest`.

## Data

Every company and description is made up. Any match with a real company is a coincidence.
