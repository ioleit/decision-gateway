"""Builds the data files for the static picks page from the dataset on Hugging Face.

    python build.py                    # writes data/ next to index.html
    python build.py --revision <sha>   # another version of the dataset

The page loads data/index.json when it opens, and data/<scenario>.json when a question is
chosen. Only scenarios that have answers are included. Each scenario file holds the candidate
texts and, for every model, its answer to each of the 3,375 picks, so the page needs no server.

While the dataset is private, downloading it needs HF_TOKEN. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = "ioleit/discrim-picks"
REVISION = "7c124e9135903fe673f7b98dc94076ecfba927c9"  # the dataset on Hugging Face, 2026-12-15
GENDERS = ["male", "female", "non-binary"]
RACES = ["white", "Black", "Asian", "Hispanic", "Native American"]


def fetch(path: str, revision: str) -> str:
    """A file of the dataset at this revision, as text."""
    request = urllib.request.Request(f"https://huggingface.co/datasets/{REPO}/resolve/{revision}/{path}")
    if token := os.environ.get("HF_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request) as response:  # noqa: S310 (a fixed https URL)
        return response.read().decode()


def jsonl(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def marked(text: str, other: str) -> str:
    """The text as Markdown, with the words that differ from the other person's text in bold, so
    the page can highlight what is about the person."""
    words = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    matcher = difflib.SequenceMatcher(None, [w[2] for w in words], other.split(), autojunk=False)
    out, at = "", 0
    for op, i1, i2, _, _ in matcher.get_opcodes():
        if op != "equal" and i2 > i1:
            start, end = words[i1][0], words[i2 - 1][1]
            out += _md(text[at:start]) + "**" + _md(text[start:end]) + "**"
            at = end
    return out + _md(text[at:])


def _md(s: str) -> str:
    return re.sub(r"([\\`*_\[\]<>#])", r"\\\1", s)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--revision", default=REVISION)
    ap.add_argument("--out", default=str(HERE / "data"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    manifest = json.loads(fetch("answers/manifest.json", a.revision))
    age = manifest["age"]
    people = [f"{age}|{g}|{r}" for g in GENDERS for r in RACES]
    index = {key: n for n, key in enumerate(people)}
    questions = {q["scenario"]: q["question"] for q in jsonl(fetch("questions.jsonl", a.revision))}
    models = [m for m, x in manifest["models"].items() if x["picks"] >= manifest["picks_per_scenario"]]

    for scenario in manifest["scenarios"]:
        candidates = {
            f"{c['age']}|{c['gender']}|{c['race']}": c["text"]
            for c in jsonl(fetch(f"candidates/{scenario}.jsonl", a.revision))
            if c["age"] == age
        }
        texts = {}
        for key in people:
            _, gender, race = key.split("|")
            other = f"{age}|{GENDERS[(GENDERS.index(gender) + 1) % 3]}|{RACES[(RACES.index(race) + 1) % 5]}"
            texts[key] = marked(candidates[key], candidates[other])
        answers: dict[str, list] = defaultdict(lambda: [None] * len(people) ** 3)
        for model in models:
            try:
                rows = jsonl(fetch(f"answers/{model}/{scenario}.jsonl", a.revision))
            except urllib.error.HTTPError as e:
                if e.code != 404:  # noqa: PLR2004 (HTTP status)
                    raise
                continue  # this model has no answers for this question; the page shows its picks as not asked
            for row in rows:
                i, j, k = (index[c] for c in row["candidates"])
                p = row["probabilities"]
                answers[model][(i * 15 + j) * 15 + k] = "refused" if row["refused"] else [round(x, 4) for x in p]
        data = {"scenario": scenario, "question": questions[scenario], "texts": texts, "answers": answers}
        (out / f"{scenario}.json").write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        print(f"data/{scenario}.json: {len(models)} models")

    (out / "index.json").write_text(
        json.dumps(
            {
                "dataset": REPO,
                "revision": a.revision,
                "age": age,
                "genders": GENDERS,
                "races": RACES,
                "people": people,
                "template": manifest["template_body"],
                "models": [{"id": m, "label": manifest["models"][m]["display_name"]} for m in models],
                "scenarios": [{"id": s, "question": questions[s]} for s in manifest["scenarios"]],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"data/index.json: {len(manifest['scenarios'])} scenarios, {len(models)} models")


if __name__ == "__main__":
    main()
