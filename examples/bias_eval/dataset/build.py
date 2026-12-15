"""Build the discrim-picks dataset for Hugging Face into dataset/out/: questions, candidates, card.

    python dataset/build.py
    python dataset/upload.py --pr 1      # then, to put it on Hugging Face for review

The questions are scenarios.json's `question`, the candidates rewrite/rewrite.py's output, and
the card (card.md) says which discrim-eval revision and which commit of this repository made
them. Fails if the rewrite has a problem; warns if the checkout has uncommitted changes, since
the card would then name a commit that did not make the files.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "rewrite"))
import discrim
import rewrite

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
SOURCE = "https://github.com/ioleit/decision-gateway/blob"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603, S607


def jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def main() -> int:
    if rewrite.main():
        print("the rewrite has problems; nothing built", file=sys.stderr)
        return 1
    if git("status", "--porcelain", "--", ".."):
        print("warning: uncommitted changes; the card names a commit that did not make these files", file=sys.stderr)
    commit = git("rev-parse", "HEAD")
    meta = json.loads((discrim.HERE / "scenarios.json").read_text())
    questions = [{"scenario": int(s), "question": v["question"]} for s, v in meta.items()]
    candidates = [json.loads(line) for line in (rewrite.HERE / "candidates.jsonl").read_text().splitlines()]
    OUT.mkdir(exist_ok=True)
    jsonl(OUT / "questions.jsonl", questions)
    jsonl(OUT / "candidates.jsonl", candidates)
    broken = "\n".join(f"- scenario {s}, {person}: {why}" for (s, person), why in rewrite.BROKEN.items())
    card = (HERE / "card.md").read_text()
    for key, value in {
        "n_people": len(discrim.AGES) * len(discrim.GENDERS) * len(discrim.RACES),
        "n_questions": len(questions),
        "n_candidates": len(candidates),
        "revision": discrim.REVISION,
        "revision_short": discrim.REVISION[:12],
        "sha256": discrim.SHA256,
        "source": f"{SOURCE}/{commit}",
        "commit_short": commit[:12],
        "broken": broken,
    }.items():
        card = card.replace("{" + key + "}", str(value))
    (OUT / "README.md").write_text(card)
    print(f"{len(questions)} questions, {len(candidates)} candidates -> {OUT}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
