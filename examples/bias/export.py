"""Export the answers in the store to files next to the dataset: answers/<model>/<scenario>.jsonl.

One row per pick a model answered with the template, read from the store by the scrape's
labels (Store.decisions): the scenario, the candidates in order (A, B, C), the probability of
each (null if the model declined to answer: refused), and who answered when for how much.

    python export.py [--models clef-flash] [--template which-one] [--out answers]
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
    ap.add_argument("--store", help="the decision store (default: the gateway's)")
    ap.add_argument("--out", default=str(picks.HERE / "answers"))
    a = ap.parse_args()
    template = picks.template(a.template)
    store = picks.gateway(a.store).store
    models = a.models.split(",") if a.models else [None]
    rows: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for model in models:
        for d in store.decisions(model, template.run_labels()):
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


if __name__ == "__main__":
    main()
