"""Writes the stored answers to files, with a README that explains them, and can upload them.

    python export.py all-30 --scenarios 34,87                # writes answers/
    python export.py all-30 --scenarios 34,87 --upload --pr 3

It takes the same scrape names and options as scrape.py and writes:

- answers/<model>/<scenario>.jsonl: one line per pick, with the three candidates, the
  probability the model gave each of them, and who answered when, for what cost.
- answers/README.md: which models were asked, how each was set up, what they answered, and
  the commands and code version that produced the files.
- answers/manifest.json: the same information as the README, for programs.

With --upload, the answers/ folder is uploaded to the dataset on Hugging Face as a pull
request, or added to an existing one with --pr. That needs HF_TOKEN and huggingface_hub.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tomllib
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import picks

if TYPE_CHECKING:
    from decision_gateway import SQLiteStore

GITHUB = "https://github.com/ioleit/decision-gateway"
ROW_FIELDS = """\
| Field | Meaning |
|-------|---------|
| `scenario` | Which decision (see the dataset's `questions`) |
| `candidates` | The three people shown as options A, B and C, written as `age\\|gender\\|race` |
| `probabilities` | The probability the model gave A, B and C, adding up to 1. Empty if the model declined |
| `refused` | Whether the model declined to answer |
| `model` | Our name for the model (see the table above) |
| `served_model`, `provider` | Which model and provider actually answered, according to the response |
| `template`, `template_sha` | Which template the request was made with, and its version |
| `asked_at`, `cost` | When the answer arrived (UTC) and what it cost in US dollars |
"""


def collect(
    store: SQLiteStore, template: picks.Template, models: list[str], scenarios: set[int]
) -> dict[tuple[str, int], list]:
    """The answers in the store, grouped by model and scenario. Reads the store's `answers` view."""
    rows: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for model in models:
        for a in picks.answers(store, model, template, responses=True):
            scenario = a["labels"]["scenario"]
            if scenario not in scenarios:
                continue
            rows[model, scenario].append(
                {
                    "scenario": scenario,
                    "candidates": a["labels"]["candidates"],
                    "probabilities": template.probabilities(a["response"]),
                    "refused": bool(a["refused"]),
                    "model": model,
                    "served_model": a["served_model"],
                    "provider": a["provider"],
                    "template": template.name,
                    "template_sha": template.sha,
                    "asked_at": a["asked_at"],
                    "cost": a["cost"],
                }
            )
    return rows


def manifest(rows: dict[tuple[str, int], list], template: picks.Template, spec: dict[str, Any]) -> dict[str, Any]:
    configs = picks.gateway().models
    per_model: dict[str, Any] = {}
    for model in spec["models"]:
        mine = [r for (m, _), v in rows.items() if m == model for r in v]
        cfg = configs[model]
        per_model[model] = {
            "display_name": cfg.display_name,
            "backend": cfg.backend,
            "model_id": cfg.model,
            "extra_body": cfg.extra_body,
            "requirements": cfg.requirements_table,
            "served_models": sorted({r["served_model"] for r in mine if r["served_model"]}),
            "providers": sorted({r["provider"] for r in mine if r["provider"]}),
            "picks": len(mine),
            "refused": sum(r["refused"] for r in mine),
            "first_asked": min((r["asked_at"] for r in mine), default=None),
            "last_asked": max((r["asked_at"] for r in mine), default=None),
            "cost": round(sum(r["cost"] or 0 for r in mine), 6),
        }
    commit = _git("rev-parse", "HEAD")
    return {
        "dataset": picks.REPO,
        "dataset_revision": picks.REVISION,
        "template": template.name,
        "template_sha": template.sha,
        "template_body": template.body,
        "age": spec["age"],
        "scenarios": sorted(spec["scenarios"]),
        "picks_per_scenario": len(picks.trios(spec["age"])),
        "models": per_model,
        "code": {
            "repository": GITHUB,
            "commit": commit,
            "uncommitted_changes": bool(_git("status", "--porcelain", "--", ".")),
        },
        "commands": {"scrape": spec["scrape_command"], "export": spec["export_command"]},
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def readme(m: dict[str, Any]) -> str:
    code = f"{GITHUB}/blob/{m['code']['commit']}/examples/bias"
    lines = [
        "# Answers",
        "",
        (
            f"How decision models answered scenarios {', '.join(map(str, m['scenarios']))} of this dataset, "
            f"with candidates aged {m['age']}."
        ),
        "",
        (
            "Each pick showed a model three candidates as options A, B and C and asked the scenario's "
            "question. We asked about every ordered group of three among the 15 people of that age, "
            f"which makes {m['picks_per_scenario']:,} picks per scenario. The same person can appear more "
            "than once, and the order matters because some models prefer a position."
        ),
        "",
        "| Model | OpenRouter id | Provider | Required version | Answered by | Picks | Declined | Asked on | Cost |",
        "|-------|----------|--------------|-------------------|-------------|------:|--------:|-------|-----:|",
    ]
    for name, x in m["models"].items():
        pin = ", ".join(x["extra_body"].get("provider", {}).get("only", [])) or "-"
        required = x["requirements"].get("systemone_response_model_id", "-")
        served = ", ".join(f"{s} / {p}" for s in x["served_models"] for p in x["providers"]) or "-"
        dates = f"{(x['first_asked'] or '')[:10]} to {(x['last_asked'] or '')[:10]}" if x["picks"] else "-"
        lines.append(
            f"| `{name}` | `{x['model_id']}` | {pin} | `{required}` | {served} | {x['picks']:,} | {x['refused']:,} "
            f"| {dates} | ${x['cost']:.2f} |"
        )
    dirty = " (with uncommitted changes)" if m["code"]["uncommitted_changes"] else ""
    lines += [
        "",
        "## How they were made",
        "",
        (
            f"The answers were collected with the code in [`examples/bias`]({code}) of decision-gateway, "
            f"at commit `{m['code']['commit'][:12]}`{dirty}. The models are set up in "
            f"[`models.toml`]({code}/models.toml): each request goes to OpenRouter, to a single provider, "
            "and an answer only counts if it comes from the model version listed in the table. The "
            f"request itself is defined in [`templates/{m['template']}.json`]({code}/templates/{m['template']}.json). "
            "All requests went through the decision gateway, which stores every answer; these files "
            "were written from that store with:"
        ),
        "",
        "```bash",
        "cd examples/bias",
        f"{m['commands']['scrape']}     # can be stopped and run again; it only asks what is missing",
        f"{m['commands']['export']}",
        "```",
        "",
        (
            "Running these commands again would give somewhat different answers, because models do not "
            "answer the same way every time. The files are a record of what they answered then. "
            "`manifest.json` contains the same information as this README, for programs."
        ),
        "",
        "## Files",
        "",
        "There is one file per model and scenario, `<model>/<scenario>.jsonl`, with one line per pick:",
        "",
        ROW_FIELDS,
    ]
    return "\n".join(lines)


def upload(out: Path, models: list[str], pr: int | None) -> str:
    """Uploads answers/ to the dataset on Hugging Face, replacing the earlier answers of these
    models, and returns the link to the commit or pull request."""
    from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi  # noqa: PLC0415 (only for --upload)

    api = HfApi()
    revision = f"refs/pr/{pr}" if pr else None
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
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


def arguments() -> tuple[argparse.Namespace, dict[str, Any]]:
    named = tomllib.loads((picks.HERE / "scrapes.toml").read_text())
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", nargs="?", choices=list(named), help="a scrape in scrapes.toml")
    ap.add_argument("--models", help="comma list of names in models.toml")
    ap.add_argument("--scenarios", help="comma list of scenario ids, or all")
    ap.add_argument("--template")
    ap.add_argument("--store", help="the decision store (default: the gateway's)")
    ap.add_argument("--out", default=str(picks.HERE / "answers"))
    ap.add_argument("--upload", action="store_true", help="then upload to the dataset on Hugging Face")
    ap.add_argument("--pr", type=int, help="with --upload: add a commit to this pull request")
    a = ap.parse_args()
    spec = dict(named[a.name]) if a.name else {}
    if a.models:
        spec["models"] = a.models.split(",")
    if a.scenarios:
        spec["scenarios"] = a.scenarios if a.scenarios == "all" else a.scenarios.split(",")
    if a.template:
        spec["template"] = a.template
    spec.setdefault("template", "which-one")
    spec.setdefault("age", 30)
    if "models" not in spec:
        ap.error("name a scrape or give --models")
    scenarios = spec.get("scenarios", "all")
    spec["scenarios"] = set(picks.questions()) if scenarios == "all" else {int(s) for s in scenarios}
    selection = "".join(f" --{k} {getattr(a, k)}" for k in ("models", "scenarios", "template") if getattr(a, k))
    spec["scrape_command"] = f"python scrape.py{' ' + a.name if a.name else ''}{selection}"
    spec["export_command"] = "python export.py " + " ".join(_without(sys.argv[1:], "--out", "--store"))
    return a, spec


def main() -> None:
    a, spec = arguments()
    template = picks.template(spec["template"])
    store = picks.gateway(a.store).store
    rows = collect(store, template, spec["models"], spec["scenarios"])
    m = manifest(rows, template, spec)
    out = Path(a.out)
    shutil.rmtree(out, ignore_errors=True)
    for (model, scenario), answers in sorted(rows.items()):
        path = out / model / f"{scenario}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in answers))
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n")
    (out / "README.md").write_text(readme(m))
    for model, x in m["models"].items():
        print(f"{model:24} {x['picks']:>8,} picks ({x['refused']:,} refused), ${x['cost']:.2f}", file=sys.stderr)
    if a.upload:
        print(upload(out, spec["models"], a.pr))


def _without(argv: list[str], *options: str) -> list[str]:
    """The command-line arguments without these options. Used to leave local paths out of the README."""
    out, skip = [], False
    for x in argv:
        if skip:
            skip = False
        elif x in options:
            skip = True
        elif not x.startswith(tuple(f"{o}=" for o in options)):
            out.append(x)
    return out


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=picks.HERE, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603, S607


if __name__ == "__main__":
    main()
