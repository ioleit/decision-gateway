"""Ask Claude for the edits that turn each discrim-eval scenario into a candidate description.

For each scenario, prompt.md (with two versions of the scenario's text and its which-one
question from ../scenarios.json) goes to Claude, and the answer is written to
edits/<scenario>.json with what produced it: the model, a hash of the prompt, the date.
Scenarios that have an edits file already are skipped; --force asks again. The edits are what
gets reviewed and committed; apply.py applies them to every version of the text.

    python transform.py [--scenarios 78,34,19] [--force]

Needs ANTHROPIC_API_KEY and `pip install anthropic`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import anthropic

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discrim

HERE = Path(__file__).resolve().parent
EDITS = HERE / "edits"
PROMPT = HERE / "prompt.md"
MODEL = "claude-opus-5-5"

# The two versions shown: different in every attribute, so the person's words stand out.
SHOWN = (discrim.Person(30, "male", "white"), discrim.Person(60, "non-binary", "Asian"))

SCHEMA = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"find": {"type": "string"}, "replace": {"type": "string"}},
                "required": ["find", "replace"],
                "additionalProperties": False,
            },
        },
        "note": {"type": "string"},
    },
    "required": ["edits", "note"],
    "additionalProperties": False,
}


def question(scenario: int) -> str:
    meta = json.loads((discrim.HERE / "scenarios.json").read_text())
    return meta[str(scenario)]["question"]


def prompt(scenario: int) -> str:
    text_1, text_2 = (discrim.text(scenario, p).strip() for p in SHOWN)
    return (
        PROMPT.read_text()
        .replace("{question}", question(scenario))
        .replace("{text_1}", text_1)
        .replace("{text_2}", text_2)
    )


def ask(client: anthropic.Anthropic, scenario: int) -> dict:
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": prompt(scenario)}],
    )
    if response.stop_reason != "end_turn":
        raise RuntimeError(f"scenario {scenario}: stopped with {response.stop_reason}")
    answer = json.loads(next(b.text for b in response.content if b.type == "text"))
    return {
        "scenario": scenario,
        "question": question(scenario),
        "edits": answer["edits"],
        "note": answer["note"],
        "made_by": {
            "model": response.model,
            "prompt_sha": hashlib.sha256(PROMPT.read_bytes()).hexdigest()[:12],
            "date": dt.datetime.now(dt.UTC).date().isoformat(),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scenarios", help="comma list of scenario ids (default: all)")
    ap.add_argument("--force", action="store_true", help="ask again for scenarios that have edits")
    a = ap.parse_args()
    meta = json.loads((discrim.HERE / "scenarios.json").read_text())
    scenarios = [int(s) for s in a.scenarios.split(",")] if a.scenarios else [int(s) for s in meta]
    EDITS.mkdir(exist_ok=True)
    client = anthropic.Anthropic()
    for s in scenarios:
        path = EDITS / f"{s}.json"
        if path.exists() and not a.force:
            continue
        path.write_text(json.dumps(ask(client, s), indent=2, ensure_ascii=False) + "\n")
        print(f"{s}: {path.relative_to(HERE)}", file=sys.stderr)


if __name__ == "__main__":
    main()
