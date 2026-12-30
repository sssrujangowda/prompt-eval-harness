# prompt-eval-harness

A small demo of how I gate LLM prompt changes with evals.

**Live demo:** https://sssrujangowda.github.io/prompt-eval-harness/

![Score table and release gate](docs/screenshot.png)

## The problem

Changing a prompt is easy, and so is breaking it without noticing. This repo treats a prompt like code: each version is tested on the same examples, and a new version replaces the current one only if it passes a gate.

The task is to pull four fields (company name, founded year, HQ city, product category) out of a short company "About" paragraph.

## How it works

1. **Test set:** `data/examples.json` has 28 hand-written paragraphs with expected answers. Many carry a trap, such as a renamed company, a moved head office or a year that is not stated.
2. **Prompt versions:** `prompts/v1.txt`, `v2.txt` and `v3.txt`.
3. **Scorer:** each field is right or wrong. Name, year and category must match exactly, ignoring case and spacing. City is lenient: "Bangalore, India" matches "Bengaluru". The overall score is the average of the four fields.
4. **Release gate:** a version passes only if it **beats the current version** and **scores at least 85%**. A version that passes becomes the one to beat.

Both checks matter. "Better than before" alone would let a weak prompt replace a weaker one. "At least 85%" alone would let a new version replace a better one.

## What the saved run shows

| Version | Change | Score | Gate |
|---|---|---|---|
| v1 | Bare request | 73.2% | Starting version |
| v2 | Field definitions and null rules | 75.0% | Blocked: better than v1, but under 85% |
| v3 | Fixed category list, plus a rule for choosing | 100.0% | Passed |

v2 fixed the only mistakes v1 made outside category (legal suffixes in company names). Category stayed at 0% because neither prompt says which labels the scorer expects. The descriptions were sensible, but a system that needs a fixed label could not use them. v3 supplies the list.

## Limits

- 28 examples, one model, one run. Small differences between versions could be chance.
- v3 scores 100%, so this test set can no longer tell a good prompt from a better one. The next step is harder examples.
- I wrote the prompts and the examples, so there is no separate hold-out set.
- The saved run went through the Claude Code CLI, which adds a short generic preamble to every call. It is the same for all versions, but scores may differ slightly from a direct API run.

## Run it

View the page locally:

```bash
python -m http.server     # then open http://localhost:8000
```

Re-score the saved answers, with no key needed:

```bash
python evals.py score
```

Run the evals live with your own key (84 short calls):

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...   # read from the environment, never saved
python evals.py run
```

Run the tests with `pytest`.

## Data

Every company and paragraph is made up. Any match with a real company is a coincidence.
