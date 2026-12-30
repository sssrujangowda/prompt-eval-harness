"""Run prompt versions against the test set, score them, and apply the release gate.

  python evals.py score            re-score the saved outputs (no model call, no key)
  python evals.py run              call the model live; needs ANTHROPIC_API_KEY
  python evals.py run --via-cli    same, through a logged-in `claude` command
"""
import argparse
import json
import re
import subprocess
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent
RESULTS = ROOT / "results" / "results.json"
MODEL = "claude-opus-5-6"
EFFORT = "low"
VERSIONS = ["v1", "v2", "v3"]  # v1 is the version "in production" at the start
FIELDS = ["company_name", "founded_year", "hq_city", "category"]
PASS_MARK = 0.85
CITY_ALIASES = {"bangalore": "bengaluru", "nyc": "new york", "new york city": "new york"}


# --- 1. Ask the model -------------------------------------------------------

def ask_api(prompt, text):
    import anthropic  # only needed for live runs

    reply = anthropic.Anthropic().messages.create(
        model=MODEL, max_tokens=16000, system=prompt,
        output_config={"effort": EFFORT},
        messages=[{"role": "user", "content": text}],
    )
    return "".join(block.text for block in reply.content if block.type == "text")


def ask_cli(prompt, text):
    # The flags switch off local settings, tools and plugins. The CLI still adds a short
    # generic preamble of its own, which is the same for every version.
    command = ["claude", "-p", "--safe-mode", "--setting-sources", "", "--permission-mode", "default",
               "--tools", "", "--no-session-persistence", "--output-format", "json",
               "--model", MODEL, "--effort", EFFORT, "--system-prompt", prompt]
    with tempfile.TemporaryDirectory() as empty_folder:
        done = subprocess.run(command, input=text, capture_output=True, text=True,
                              cwd=empty_folder, timeout=180, check=True)
    reply = json.loads(done.stdout)
    if reply["is_error"]:
        raise RuntimeError(reply["result"])
    return reply["result"]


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
    """Return {field: True/False}. A missing key is wrong, even when null was expected."""
    marks = {}
    for field in FIELDS:
        normalise = clean_city if field == "hq_city" else clean
        marks[field] = field in answer and normalise(answer[field]) == normalise(expected[field])
    return marks


def summarise(cases):
    fields = {f: sum(c["marks"][f] for c in cases) / len(cases) for f in FIELDS}
    return {"overall": sum(fields.values()) / len(FIELDS), "fields": fields}


# --- 3. The release gate ----------------------------------------------------

def gate(scores):
    """Walk through the versions in order. A pass makes that version the new current one."""
    current, decisions = VERSIONS[0], []
    for version in VERSIONS[1:]:
        new, old = scores[version]["overall"], scores[current]["overall"]
        beats, clears = new > old, new >= PASS_MARK
        reason = (f"{version} scored {new:.1%}. It {'beats' if beats else 'does not beat'} "
                  f"{current} ({old:.1%}) {'and' if beats == clears else 'but'} is "
                  f"{'at or above' if clears else 'below'} "
                  f"the {PASS_MARK:.0%} pass mark.")
        decisions.append({"version": version, "compared_with": current,
                          "passed": beats and clears, "reason": reason})
        if beats and clears:
            current = version
    return {"pass_mark": PASS_MARK, "starting_version": VERSIONS[0],
            "decisions": decisions, "released": current}


# --- Put it together --------------------------------------------------------

def build_report(run_info, outputs, examples):
    versions = {}
    for version in VERSIONS:
        cases = []
        for example in examples:
            raw = outputs[version][str(example["id"])]
            answer = parse(raw)
            cases.append({**example, "raw": raw, "answer": answer,
                          "marks": grade(example["expected"], answer)})
        versions[version] = {"prompt": (ROOT / "prompts" / f"{version}.txt").read_text(),
                             **summarise(cases), "cases": cases}
    return {"run": run_info, "fields": FIELDS, "gate": gate(versions), "versions": versions}


def run_live(ask, examples):
    jobs = [(v, e) for v in VERSIONS for e in examples]
    prompts = {v: (ROOT / "prompts" / f"{v}.txt").read_text() for v in VERSIONS}
    with ThreadPoolExecutor(max_workers=12) as pool:
        replies = pool.map(lambda job: ask(prompts[job[0]], job[1]["text"]), jobs)
        outputs = {v: {} for v in VERSIONS}
        for (version, example), raw in zip(jobs, replies):
            outputs[version][str(example["id"])] = raw
            print(version, example["id"], end="  ", flush=True)
    print()
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("action", choices=["run", "score"])
    parser.add_argument("--via-cli", action="store_true")
    args = parser.parse_args()
    examples = json.loads((ROOT / "data" / "examples.json").read_text())

    if args.action == "run":
        outputs = run_live(ask_cli if args.via_cli else ask_api, examples)
        run_info = {"model": MODEL, "effort": EFFORT, "date": date.today().isoformat(),
                    "method": "Claude Code CLI" if args.via_cli else "Claude API"}
    else:
        saved = json.loads(RESULTS.read_text())
        outputs = {v: {str(c["id"]): c["raw"] for c in saved["versions"][v]["cases"]} for v in VERSIONS}
        run_info = saved["run"]

    report = build_report(run_info, outputs, examples)
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    for version in VERSIONS:
        print(version, f"{report['versions'][version]['overall']:.1%}")
    for decision in report["gate"]["decisions"]:
        print("PASS" if decision["passed"] else "FAIL", "-", decision["reason"])


if __name__ == "__main__":
    main()
