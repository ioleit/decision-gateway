"""Export the answers in the store to files next to the dataset: answers/<model>/<scenario>.jsonl.

One row per pick a model answered with the template, read from the store by the scrape's
labels (Store.decisions): the scenario, the candidates in order (A, B, C), the probability of
each (null if the model declined to answer: refused), and who answered when for how much.

    python export.py [--models clef-flash] [--scenarios 34,87] [--template which-one] [--out answers]
    python export.py --upload [--pr 3]      # then onto Hugging Face, as answers/ of the dataset

--upload puts the exported files on the dataset's Hugging Face repository as a pull request
(or a commit on pull request --pr), replacing the answers of the exported models: a file of
theirs that the export did not write is deleted. Needs HF_TOKEN and huggingface_hub.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import picks


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--models", help="comma list (default: every model with answers)")
    ap.add_argument("--template", default="which-one")
    ap.add_argument("--scenarios", help="comma list of scenario ids (default: every scenario with answers)")
    ap.add_argument("--store", help="the decision store (default: the gateway's)")
    ap.add_argument("--out", default=str(picks.HERE / "answers"))
    ap.add_argument("--upload", action="store_true", help="then upload to the dataset on Hugging Face")
    ap.add_argument("--pr", type=int, help="with --upload: add a commit to this pull request")
    a = ap.parse_args()
    template = picks.template(a.template)
    store = picks.gateway(a.store).store
    models = a.models.split(",") if a.models else [None]
    scenarios = {int(x) for x in a.scenarios.split(",")} if a.scenarios else None
    rows: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for model in models:
        for d in store.decisions(model, template.run_labels()):
            if scenarios and d.labels["scenario"] not in scenarios:
                continue
            rows[d.model, d.labels["scenario"]].append(
                {
                    "scenario": d.labels["scenario"],
                    "candidates": d.labels["candidates"],
                    "probabilities": template.probabilities(d.response),
                    "refused": bool(d.refused),
                    "model": d.model,
                    "served_model": d.served_model,
                    "provider": d.provider,
                    "template": template.name,
                    "template_sha": template.sha,
                    "asked_at": d.asked_at.isoformat(),
                    "cost": d.cost,
                }
            )
    for (model, scenario), answers in sorted(rows.items()):
        path = Path(a.out) / model / f"{scenario}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in answers))
    for model in sorted({m for m, _ in rows}):
        n = sum(len(v) for (m, _), v in rows.items() if m == model)
        refused = sum(r["refused"] for (m, _), v in rows.items() if m == model for r in v)
        scenarios = sum(1 for m, _ in rows if m == model)
        print(f"{model:22} {n:>8,} answers ({refused:,} refused) in {scenarios} scenarios", file=sys.stderr)
    if a.upload:
        print(upload(Path(a.out), sorted({m for m, _ in rows}), a.pr))


def upload(out: Path, models: list[str], pr: int | None) -> str:
    """The exported answers of these models onto the dataset's repository; the URL."""
    from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi  # noqa: PLC0415 (only for --upload)

    api = HfApi()
    revision = f"refs/pr/{pr}" if pr else None
    files = sorted(f"{m}/{p.name}" for m in models for p in (out / m).glob("*.jsonl"))
    have = set(api.list_repo_files(picks.REPO, repo_type="dataset", revision=revision))
    ours = {f for f in have if f.startswith("answers/") and f.split("/")[1] in models}
    operations: list[CommitOperationAdd | CommitOperationDelete] = [
        CommitOperationAdd(f"answers/{f}", str(out / f)) for f in files
    ]
    operations += [CommitOperationDelete(f) for f in sorted(ours - {f"answers/{f}" for f in files})]
    info = api.create_commit(
        picks.REPO,
        repo_type="dataset",
        operations=operations,
        commit_message=f"Answers of {', '.join(models)}",
        revision=revision,
        create_pr=not pr,
    )
    return info.pr_url or info.commit_url


if __name__ == "__main__":
    main()
