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

About the $5.00 cap: Assumes a monthly refresh of 30,000 company profiles (one call each) and a budget of $150 a month for this step.

## Results

30 December 2026, low effort. Held-out set, average of three runs, with the lowest and highest run:

| Version | Opus 5.6 score | Cost per 1,000 | Gate | Haiku 5.5 score | Cost per 1,000 | Gate |
|---|---|---|---|---|---|---|
| v1 | 97.9% (96.3 to 98.8) | $1.77 | Starting version | 94.2% (92.5 to 97.5) | $0.09 | Starting version |
| v2 | 100.0% (100 to 100) | $2.72 | Released | 99.6% (98.8 to 100) | $0.11 | Released |
| v3 | 100.0% (100 to 100) | $4.09 | Blocked: no better than v2 | 100.0% (100 to 100) | $0.13 | Released |

- **What I would ship: Haiku 5.5 with v2.** On these cases it is equal to Opus 5.6 with v2 within noise (99.6% against 100%, one wrong answer in 240), at about 4% of the cost per call. It made up no values, and its median time was 1.3 s against 1.1 s for Opus.
- **The saving is not the reason.** At 30,000 calls a month it is only about $78 a month.
- **How I would watch it:** Review 50 sampled live outputs a week and investigate every mistake. Switch back to Opus if 4 or more of the 50 are wrong in one week, or 8 or more of 200 across the last 4 weeks. An output counts as wrong if any field is wrong.
- **Why not v3, which the gate released on Haiku?** It won by one answer in one run. Over all 60 cases and three runs, v2 made 1 mistake and v3 made 3. The gate has no minimum winning margin, so it let a chance win through. That is the next thing I would add.
- **Prompts matter more on the smaller model,** from v1 to v2: Haiku gains 5.4 points and Opus 2.1. From v2 to v3, neither shows a clear gain.
- **What v2 fixed:** v1 kept legal suffixes in names and guessed a founding year and city from hints. On Haiku it also described the parent company in place of the subsidiary.

## Limits

- These cases cannot tell v2 and v3 apart on either model. Harder cases might.
- 20 held-out cases are few. On Opus, only a few answers separate v1 from v2.
- The prompts were frozen before the held-out cases were written, but the same author wrote both, with AI help. Cases from real users would be a stronger test.
- Both models are from one provider.
- The runs went through the Claude Code CLI, which adds about 600 tokens of its own to every call. That is the same for all versions and is left out of the cost.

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
python evals.py run --model claude-haiku-5-5
```

Run the tests with `pytest`.

## Data

Every company and description is made up. Any match with a real company is a coincidence.
