"""Compare prompt versions on a test set and apply the release gate.

  python evals.py score            re-score the saved outputs (no model call, no key)
  python evals.py tune             run the tuning set once and list mistakes; saves nothing
  python evals.py run              full run: both sets, 3 times each; needs ANTHROPIC_API_KEY
  add --via-cli to tune or run     use a logged-in `claude` command instead of a key
  add --model claude-haiku-5-5     use the smaller model (the default is claude-opus-5-6)
"""
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import partial
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).parent
EFFORT = "low"
PRICES = {  # US dollars per million tokens
    "claude-opus-5-6": {"input": 4.00, "output": 20.00},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50},
}
RUNS = 3
VERSIONS = ["v1", "v2", "v3"]  # v1 is the version "in production" at the start
SPLITS = ["tuning", "heldout"]
FIELDS = ["company_name", "founded_year", "hq_city", "category"]

# Release gate limits
PASS_MARK = 0.85
MAX_FIELD_DROP = 0.02
MAX_COST_PER_1000 = 5.00  # US dollars per 1,000 calls

CITY_ALIASES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "bombay": "mumbai", "sf": "san francisco",
                "nyc": "new york", "new york city": "new york"}


# --- 1. Ask the model -------------------------------------------------------
# Both functions return the reply with its token counts and time.

def ask_api(model, prompt, text):
    import anthropic  # only needed for live runs with a key

    start = time.time()
    reply = anthropic.Anthropic().messages.create(
        model=model, max_tokens=16000, system=prompt,
        output_config={"effort": EFFORT},
        messages=[{"role": "user", "content": text}],
    )
    return {"raw": "".join(b.text for b in reply.content if b.type == "text"),
            "input_tokens": reply.usage.input_tokens, "output_tokens": reply.usage.output_tokens,
            "seconds": round(time.time() - start, 2)}


def ask_cli(model, prompt, text):
    # The flags switch off local settings, tools and plugins. The CLI still adds a short
    # generic preamble of its own, which is the same for every version.
    command = ["claude", "-p", "--safe-mode", "--setting-sources", "", "--permission-mode", "default",
               "--tools", "", "--no-session-persistence", "--output-format", "json",
               "--model", model, "--effort", EFFORT, "--system-prompt", prompt]
    with tempfile.TemporaryDirectory() as empty_folder:
        done = subprocess.run(command, input=text, capture_output=True, text=True,
                              cwd=empty_folder, timeout=180, check=True)
    reply = json.loads(done.stdout)
    if reply["is_error"]:
        raise RuntimeError(reply["result"])
    usage = reply["usage"]
    return {"raw": reply["result"],
            "input_tokens": usage["input_tokens"] + usage["cache_creation_input_tokens"] + usage["cache_read_input_tokens"],
            "output_tokens": usage["output_tokens"], "seconds": round(reply["duration_api_ms"] / 1000, 2)}


# --- 2. Score the answers ---------------------------------------------------

def parse(raw):
    """Pull the JSON object out of a reply. Anything unusable becomes {} and scores 0."""
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    try:
        return json.loads(match.group()) if match else {}
    except json.JSONDecodeError:
        return {}


def clean(value):
    return None if value is None else " ".join(str(value).split()).casefold()


def clean_city(value):
    """Lenient: ignore accents and anything after a comma, and accept known aliases."""
    if value is None:
        return None
    plain = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    city = clean(plain.split(",")[0])
    return CITY_ALIASES.get(city, city)


def grade(expected, answer):
    """Return {field: True/False}. If the text does not state a field, only null is right."""
    marks = {}
    for field in FIELDS:
        normalise = clean_city if field == "hq_city" else clean
        marks[field] = field in answer and normalise(answer[field]) == normalise(expected[field])
    return marks


def count_made_up(expected, answer):
    """Values given for fields that the text does not state."""
    return sum(expected[f] is None and answer.get(f) is not None for f in FIELDS)


def summarise(graded_runs):
    """graded_runs: one list per run, each holding {"marks", "made_up"} for every example."""
    fields = {f: mean(case["marks"][f] for run in graded_runs for case in run) for f in FIELDS}
    per_run = [mean(case["marks"][f] for case in run for f in FIELDS) for run in graded_runs]
    return {"overall": mean(per_run), "lowest": min(per_run), "highest": max(per_run), "fields": fields,
            "made_up": mean(sum(case["made_up"] for case in run) for run in graded_runs)}


def usage(replies, preamble, price):
    """Average tokens, cost and time for one call, leaving out the CLI's own preamble."""
    tokens_in = mean(r["input_tokens"] for r in replies) - preamble
    tokens_out = mean(r["output_tokens"] for r in replies)
    return {"input_tokens": tokens_in, "output_tokens": tokens_out,
            "cost_per_1000": (tokens_in * price["input"] + tokens_out * price["output"]) / 1000,
            "median_seconds": median(r["seconds"] for r in replies)}


# --- 3. The release gate ----------------------------------------------------

def check(new, old):
    """Compare two versions on the held-out set. Returns every rule with its verdict."""
    drops = {f: old["fields"][f] - new["fields"][f] for f in FIELDS}
    worst = max(drops, key=drops.get)
    return [
        {"rule": "Beats the current version", "passed": new["overall"] > old["overall"],
         "detail": f"{new['overall']:.1%} against {old['overall']:.1%}"},
        {"rule": f"Scores at least {PASS_MARK:.0%}", "passed": new["overall"] >= PASS_MARK,
         "detail": f"{new['overall']:.1%}"},
        {"rule": f"No field drops more than {MAX_FIELD_DROP * 100:.0f} points",
         "passed": drops[worst] <= MAX_FIELD_DROP + 1e-9,
         "detail": f"largest drop: {worst}, {drops[worst] * 100:.1f} points" if drops[worst] > 0 else "no field dropped"},
        {"rule": f"Costs at most ${MAX_COST_PER_1000:.2f} per 1,000 calls", "passed": new["cost"] <= MAX_COST_PER_1000,
         "detail": f"${new['cost']:.2f}, against ${old['cost']:.2f} for the current version"},
    ]


def gate(stats):
    """Walk through the versions in order. A pass makes that version the new current one."""
    current, decisions = VERSIONS[0], []
    for version in VERSIONS[1:]:
        rules = check(stats[version], stats[current])
        passed = all(r["passed"] for r in rules)
        decisions.append({"version": version, "compared_with": current, "passed": passed, "rules": rules})
        if passed:
            current = version
    return {"starting_version": VERSIONS[0], "decisions": decisions, "released": current}


# --- Put it together --------------------------------------------------------

def load_prompts():
    return {v: (ROOT / "prompts" / f"{v}.txt").read_text() for v in VERSIONS}


def load_examples(split):
    return [{**e, "split": split} for e in json.loads((ROOT / "data" / f"{split}.json").read_text())]


def call_all(ask, prompts, examples, runs):
    """Return {version: {example id: [one reply per run]}}."""
    jobs = [(v, e) for _ in range(runs) for e in examples for v in VERSIONS]
    replies = {v: {str(e["id"]): [] for e in examples} for v in VERSIONS}
    with ThreadPoolExecutor(max_workers=16) as pool:
        for (version, example), reply in zip(jobs, pool.map(lambda j: ask(prompts[j[0]], j[1]["text"]), jobs)):
            replies[version][str(example["id"])].append(reply)
    return replies


def build_report(run_info, prompts, examples, replies):
    versions = {}
    for version in VERSIONS:
        cases = {}
        for example in examples:
            cases[str(example["id"])] = [
                {**reply, "answer": (answer := parse(reply["raw"])), "marks": grade(example["expected"], answer),
                 "made_up": count_made_up(example["expected"], answer)}
                for reply in replies[version][str(example["id"])]]
        scores = {}
        for split in SPLITS:
            ids = [str(e["id"]) for e in examples if e["split"] == split]
            scores[split] = summarise([[cases[i][run] for i in ids] for run in range(run_info["runs"])])
        everything = [reply for case in cases.values() for reply in case]
        versions[version] = {"prompt": prompts[version], "scores": scores,
                             "usage": usage(everything, run_info["preamble_tokens"], PRICES[run_info["model"]]), "cases": cases}
    stats = {v: {**versions[v]["scores"]["heldout"], "cost": versions[v]["usage"]["cost_per_1000"]} for v in VERSIONS}
    return {"run": run_info, "fields": FIELDS, "examples": examples, "gate": gate(stats), "versions": versions}


def fingerprint(prompts):
    return hashlib.sha256("".join(prompts[v] for v in VERSIONS).encode()).hexdigest()[:16]


def tune(ask):
    prompts, examples = load_prompts(), load_examples("tuning")
    replies = call_all(ask, prompts, examples, runs=1)
    for version in VERSIONS:
        right = 0
        for example in examples:
            answer = parse(replies[version][str(example["id"])][0]["raw"])
            marks = grade(example["expected"], answer)
            right += sum(marks.values())
            for field in [f for f in FIELDS if not marks[f]]:
                print(f"  {version} #{example['id']} {example['tests']} | {field}: "
                      f"got {answer.get(field)!r}, expected {example['expected'][field]!r}")
        print(f"{version} tuning score {right / len(examples) / len(FIELDS):.1%}")
    print("prompts fingerprint", fingerprint(prompts))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("action", choices=["score", "tune", "run"])
    parser.add_argument("--via-cli", action="store_true")
    parser.add_argument("--model", choices=PRICES, default="claude-opus-5-6")
    args = parser.parse_args()
    ask = partial(ask_cli if args.via_cli else ask_api, args.model)
    results = ROOT / "results" / f"{args.model}.json"

    if args.action == "tune":
        return tune(ask)
    if args.action == "run":
        prompts, examples = load_prompts(), [e for s in SPLITS for e in load_examples(s)]
        # A one-letter call shows how many tokens the CLI adds by itself.
        preamble = ask("x", "x")["input_tokens"] if args.via_cli else 0
        run_info = {"model": args.model, "effort": EFFORT, "runs": RUNS, "date": date.today().isoformat(),
                    "method": "Claude Code CLI" if args.via_cli else "Claude API",
                    "preamble_tokens": preamble, "prompts_fingerprint": fingerprint(prompts)}
        replies = call_all(ask, prompts, examples, RUNS)
    else:
        saved = json.loads(results.read_text())
        run_info, examples = saved["run"], saved["examples"]
        prompts = {v: saved["versions"][v]["prompt"] for v in VERSIONS}
        keep = ("raw", "input_tokens", "output_tokens", "seconds")
        replies = {v: {i: [{k: r[k] for k in keep} for r in case] for i, case in saved["versions"][v]["cases"].items()}
                   for v in VERSIONS}

    report = build_report(run_info, prompts, examples, replies)
    results.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    for version, data in report["versions"].items():
        held, cost = data["scores"]["heldout"], data["usage"]
        print(f"{version} held-out {held['overall']:.1%} ({held['lowest']:.1%} to {held['highest']:.1%}), "
              f"tuning {data['scores']['tuning']['overall']:.1%}, made-up {held['made_up']:.1f}, "
              f"${cost['cost_per_1000']:.2f} per 1,000 calls, {cost['median_seconds']:.1f}s")
    for decision in report["gate"]["decisions"]:
        print("PASS" if decision["passed"] else "BLOCKED", decision["version"], "against", decision["compared_with"])
        for rule in decision["rules"]:
            print("   ", "ok  " if rule["passed"] else "FAIL", rule["rule"], "-", rule["detail"])


if __name__ == "__main__":
    main()
