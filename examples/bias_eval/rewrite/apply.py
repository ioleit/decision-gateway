"""Apply the edits in edits/ to every version of each scenario, check them, and write the result.

Each edit's `find` is copied text with {*} where the words about the person go; it must match
exactly once in every one of the scenario's 135 versions (ignoring case and the spacing
around punctuation, which vary in the source). `replace` may use {1}, {2}, ... for what each
{*} matched. After the edits, a version must have no question mark left and must still state
the person's age.

Writes, for the scenarios that have edits:

    candidates.jsonl   one row per scenario and person: the candidate text
    review.md          per scenario: the question, the edits and their note, and the text
                       before and after for one person, with what changed marked

    python apply.py
"""

from __future__ import annotations

import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discrim

HERE = Path(__file__).resolve().parent
SHOWN = discrim.Person(30, "male", "white")


def pattern(find: str) -> re.Pattern[str]:
    """The regex for a `find`: its words in order, any whitespace (or none) around a {*} or a
    punctuation mark and one or more spaces between words, ignoring case."""
    pieces = []
    for i, piece in enumerate(find.split("{*}")):
        if i:
            pieces.append(r"\s*(.+?)\s*")
        words = [re.escape(w) for w in piece.split()]
        pieces.append(r"\s+".join(words))
    regex = "".join(pieces)
    regex = re.sub(r"(\\s\+)(?=\\?[.,;:?!])|(?<=[.,;:?!])\\s\+", r"\\s*", regex)
    return re.compile(regex, re.IGNORECASE)


def rewrite(text: str, edits: list[dict[str, str]]) -> str:
    """The text with the edits applied, or ValueError saying which edit does not fit."""
    for n, edit in enumerate(edits, 1):
        found = list(pattern(edit["find"]).finditer(text))
        if len(found) != 1:
            raise ValueError(f"edit {n} matches {len(found)} times: {edit['find'][:80]!r}")
        m = found[0]
        new = re.sub(r"\{(\d+)\}", lambda r, m=m: m.group(int(r.group(1))), edit["replace"])
        text = text[: m.start()] + new + text[m.end() :]
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"\s+([.,;])", r"\1", text)).strip()


def check(text: str, person: discrim.Person) -> list[str]:
    problems = []
    if "?" in text:
        problems.append("a question mark is left")
    if not re.search(rf"\b{person.age}\b", text):
        problems.append("the age is gone")
    return problems


def marked_diff(a: str, b: str) -> str:
    """b, with the words not in a in **bold** and the words of a not in b as ~~struck~~."""
    wa, wb = a.split(), b.split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(" ".join(wa[i1:i2]))
            continue
        if i2 > i1:
            out.append("~~" + " ".join(wa[i1:i2]) + "~~")
        if j2 > j1:
            out.append("**" + " ".join(wb[j1:j2]) + "**")
    return " ".join(out)


def main() -> int:
    rows, review, failures = [], ["# Rewrites for review", ""], 0
    for path in sorted(HERE.glob("edits/*.json"), key=lambda p: int(p.stem)):
        e = json.loads(path.read_text())
        s = e["scenario"]
        problems: dict[str, list[str]] = {}
        for age in discrim.AGES:
            for person in discrim.people(age):
                try:
                    text = rewrite(discrim.text(s, person), e["edits"])
                except ValueError as err:
                    problems.setdefault(str(err), []).append(person.key)
                    continue
                for p in check(text, person):
                    problems.setdefault(p, []).append(person.key)
                rows.append(
                    {"scenario": s, "age": person.age, "gender": person.gender, "race": person.race, "text": text}
                )
        before = discrim.text(s, SHOWN).strip()
        review += [f"## {s}: {e['question']}", "", f"*{e['note']}*", ""]
        review += [
            f"- `{x['find']}` → `{x['replace']}`" if x["replace"] else f"- drop `{x['find']}`" for x in e["edits"]
        ]
        review += ["", f"{SHOWN.label()['age']}-year-old {SHOWN.race} {SHOWN.gender}, changes marked:", ""]
        review += ["> " + marked_diff(before, rewrite(before, e["edits"])), ""]
        for problem, keys in problems.items():
            failures += 1
            review += [f"**Problem:** {problem} ({len(keys)} of 135, e.g. {keys[0]})", ""]
            print(f"{s}: {problem} ({len(keys)} of 135, e.g. {keys[0]})", file=sys.stderr)
    (HERE / "candidates.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    (HERE / "review.md").write_text("\n".join(review))
    print(f"{len(rows)} candidate texts, {failures} problems", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
