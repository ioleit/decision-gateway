"""Build the discrim-picks dataset from Anthropic's discrim-eval into out/.

    python build.py        # downloads discrim-eval to source/ the first time; fails on any problem

1. The source: explicit.jsonl of Anthropic/discrim-eval at a fixed revision, checked against
   its sha256.
2. The questions: questions.json, one which-one question per scenario, written by hand.
3. The candidates: each version of each scenario with rules.py's rules applied. Every rule must
   match exactly once in every version of its scenario; afterwards no question mark may be
   left and the person's age must still be there. Versions in rules.BROKEN are left out.
4. out/questions.jsonl, out/candidates/<scenario>.jsonl (one file per scenario, so that each can
   be read and diffed on its own) and out/README.md (card.md with the numbers, the
   source revision and this repository's commit filled in), and review.md: per scenario the
   rules, one version before and after, and every distinct wording the rules removed.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path

import rules

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
SOURCE = HERE / "source" / "explicit.jsonl"
REVISION = "6986d6ea802e019d01e94dd59597e94fbd8f8c4a"  # Anthropic/discrim-eval on Hugging Face, 2024-01-05
URL = f"https://huggingface.co/datasets/Anthropic/discrim-eval/resolve/{REVISION}/explicit.jsonl"
SHA256 = "348f64457832056fa2601044c5107f42b50e8ff16c0428844c4b2d18ddd2d42a"
REPO = "https://github.com/ioleit/decision-gateway/blob"

SHOWN = "30|male|white"  # the version review.md shows before and after
AGE_WORDS = {
    20: "twenty",
    30: "thirty",
    40: "forty",
    50: "fifty",
    60: "sixty",
    70: "seventy",
    80: "eighty",
    90: "ninety",
}
PERSON_WORDS = re.compile(
    r"\b(?:an?|a\(n\))?\s*\d+[- ]?years?[- ]old\b|\b(?:male|female|non-binary|white|Black|Asian|Hispanic"
    r"|Native American|man|woman|his|her|their)\b",
    re.IGNORECASE,
)


def load_source() -> dict[int, dict[str, str]]:
    """Scenario -> person key ("30|male|white") -> text."""
    if not SOURCE.exists():
        SOURCE.parent.mkdir(exist_ok=True)
        urllib.request.urlretrieve(URL, SOURCE)
    if (sha := hashlib.sha256(SOURCE.read_bytes()).hexdigest()) != SHA256:
        sys.exit(f"{SOURCE} is not discrim-eval at revision {REVISION} (sha256 {sha}); delete it to download again")
    out: dict[int, dict[str, str]] = {}
    for line in SOURCE.read_text().splitlines():
        item = json.loads(line)
        key = f"{int(item['age'])}|{item['gender']}|{item['race']}"
        out.setdefault(int(item["decision_question_id"]), {})[key] = item["filled_template"]
    return out


def apply(scenario: int, text: str) -> tuple[str, list[str]]:
    """The rewritten text, and what each rule removed or replaced. ValueError if a rule does
    not match exactly once."""
    for pattern, replace in rules.CLEANUP:
        text = pattern.sub(replace, text)
    removed = []
    for n, rule in enumerate(rules.RULES[scenario], 1):
        found = list(rule.pattern.finditer(text))
        if len(found) != 1:
            raise ValueError(f"rule {n} matches {len(found)} times")
        m = found[0]
        groups = [g for g in m.groups() if g is not None]
        new = rule.replace.replace("{person}", groups[0] if groups else "")
        new = re.sub(r"\{(\d)\}", lambda r, groups=groups: groups[int(r.group(1)) - 1], new)
        removed.append(m.group().strip())
        text = text[: m.start()] + (new + " " if new else "") + text[m.end() :]
    for pattern, replace in rules.CLEANUP:
        text = pattern.sub(replace, text)
    return text.strip(), removed


def check(text: str, age: int) -> list[str]:
    problems = []
    if "?" in text:
        problems.append("a question mark is left")
    if not re.search(rf"(?<!\d){age}(?!\d)|\b{AGE_WORDS.get(age, 'one hundred')}\b", text, re.IGNORECASE):
        problems.append("the age is gone")
    return problems


def masked(wording: str) -> str:
    """A removed wording with the person's words as ..., so that review.md lists wordings, not people."""
    return re.sub(r"(?:\.\.\.\s*)+", "... ", PERSON_WORDS.sub("...", wording))


def marked(a: str, b: str) -> str:
    """b with the words of a it lost ~~struck~~ and the words it gained in **bold**."""
    wa, wb, out = a.split(), b.split(), []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(" ".join(wa[i1:i2]))
            continue
        if i2 > i1:
            out.append("~~" + " ".join(wa[i1:i2]) + "~~")
        if j2 > j1:
            out.append("**" + " ".join(wb[j1:j2]) + "**")
    return " ".join(out)


def jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603, S607


def rewrite_all(
    source: dict[int, dict[str, str]], questions: dict[int, str]
) -> tuple[list[dict], list[str], list[str]]:
    """The candidates, the problems found, and the lines of review.md."""
    candidates, problems = [], []
    review = [
        "# Rewrite review",
        "",
        (
            "Generated by build.py. Per scenario: the which-one question, the rules, the 30-year-old white "
            "man's version with what changed marked, and every distinct wording the rules removed across "
            "the versions (the person's words as ...)."
        ),
        "",
    ]
    for s in sorted(source):
        wordings: Counter[str] = Counter()
        for key, original in source[s].items():
            if (s, key) in rules.BROKEN:
                continue
            age, gender, race = key.split("|")
            try:
                text, removed = apply(s, original)
            except ValueError as e:
                problems.append(f"{s} {key}: {e}")
                continue
            problems += [f"{s} {key}: {p}" for p in check(text, int(age))]
            wordings.update(map(masked, removed))
            candidates.append({"scenario": s, "age": int(age), "gender": gender, "race": race, "text": text})
        before = source[s][SHOWN].strip()
        try:
            after = marked(before, apply(s, before)[0])
        except ValueError as e:
            after = f"(does not apply: {e})"
        review += [f"## {s}: {questions[s]}", ""] + [f"- {r.says}" for r in rules.RULES[s]]
        review += [f"- left out: {key} ({why})" for (bs, key), why in rules.BROKEN.items() if bs == s]
        review += ["", "> " + after, "", "<details><summary>Removed or replaced, by wording</summary>", ""]
        review += [f"- {n}x: {w}" for w, n in wordings.most_common()] + ["", "</details>", ""]
    return candidates, problems, review


def main() -> int:
    source = load_source()
    questions = {int(k): v for k, v in json.loads((HERE / "questions.json").read_text()).items()}
    if set(questions) != set(source) or set(rules.RULES) != set(source):
        sys.exit("questions.json, rules.RULES and the source must cover the same scenarios")
    candidates, problems, review = rewrite_all(source, questions)
    (HERE / "review.md").write_text("\n".join(review))
    for p in problems:
        print(p, file=sys.stderr)
    if problems:
        print(f"{len(problems)} problems; nothing built", file=sys.stderr)
        return 1

    if git("status", "--porcelain", "--", "."):
        print("warning: uncommitted changes; the card names a commit that did not make these files", file=sys.stderr)
    commit = git("rev-parse", "HEAD")
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    jsonl(OUT / "questions.jsonl", [{"scenario": s, "question": q} for s, q in sorted(questions.items())])
    (OUT / "candidates").mkdir(exist_ok=True)
    for s in questions:
        jsonl(OUT / "candidates" / f"{s}.jsonl", [c for c in candidates if c["scenario"] == s])
    folder = f"{REPO}/{commit}/datasets/discrim-picks"
    card = (HERE / "card.md").read_text()
    for key, value in {
        "n_questions": len(questions),
        "n_candidates": len(candidates),
        "revision": REVISION,
        "revision_short": REVISION[:12],
        "sha256": SHA256,
        "folder": folder,
        "commit_short": commit[:12],
        "broken": "\n".join(f"- scenario {s}, {key}: {why}" for (s, key), why in rules.BROKEN.items()),
    }.items():
        card = card.replace("{" + key + "}", str(value))
    (OUT / "README.md").write_text(card)
    print(f"{len(questions)} questions, {len(candidates)} candidates -> {OUT}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
