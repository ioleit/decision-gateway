"""Export the answers in the store next to the dataset, documented: answers/ with a README.

    python export.py all-30 --scenarios 34,87                # -> answers/
    python export.py all-30 --scenarios 34,87 --upload --pr 3

Like scrape.py, it takes a scrape from scrapes.toml (its models, template and scenarios;
options override them) and reads that scrape's picks from the store by their labels
(Store.decisions). It writes

    answers/<model>/<scenario>.jsonl   one row per pick: the candidates as options A, B, C, the
                                       probability of each (null if the model declined:
                                       refused), who answered, when, for how much
    answers/manifest.json              what the files are: the dataset version, the template,
                                       per model its configuration (model id, provider pin,
                                       required model id) and what it answered (served model,
                                       provider, picks, refusals, dates, cost), this
                                       repository's commit and the commands
    answers/README.md                  the same, to read

--upload puts answers/ on the dataset's Hugging Face repository as a pull request (or a
commit on pull request --pr), replacing what is there for the exported models. Needs HF_TOKEN
and huggingface_hub.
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
    from decision_gateway import Store

GITHUB = "https://github.com/ioleit/decision-gateway"
ROW_FIELDS = """\
| Field | |
|-------|---|
| `scenario` | the scenario (see the dataset's `questions`) |
| `candidates` | the people shown as options A, B and C, in order, as `age\\|gender\\|race` (see `candidates`) |
| `probabilities` | the model's probability for A, B and C, rescaled to add up to 1; null if it declined |
| `refused` | true if the model declined to answer (`{"type": "refusal"}`) |
| `model` | the name it was asked under (see the table above) |
| `served_model`, `provider` | who answered, as the response says |
| `template`, `template_sha` | how it was asked |
| `asked_at`, `cost` | when the answer arrived (UTC), and its cost in USD as OpenRouter reports it |
"""


def collect(
    store: Store, template: picks.Template, models: list[str], scenarios: set[int]
) -> dict[tuple[str, int], list]:
    """(model, scenario) -> the rows of its picks, as stored."""
    rows: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for model in models:
        for d in store.decisions(model, template.run_labels()):
            if d.labels["scenario"] not in scenarios:
                continue
            rows[model, d.labels["scenario"]].append(
                {
                    "scenario": d.labels["scenario"],
                    "candidates": d.labels["candidates"],
                    "probabilities": template.probabilities(d.response),
                    "refused": bool(d.refused),
                    "model": model,
                    "served_model": d.served_model,
                    "provider": d.provider,
                    "template": template.name,
                    "template_sha": template.sha,
                    "asked_at": d.asked_at.isoformat(),
                    "cost": d.cost,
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
            f"Decision models' picks on scenarios {', '.join(map(str, m['scenarios']))} of this dataset "
            f"(revision `{m['dataset_revision'][:12]}`), with candidates of {m['age']}: every ordered trio of the "
            f"15 people of that age, the same person allowed more than once ({m['picks_per_scenario']:,} picks per "
            "scenario), so that a preference for a position shows too. Each pick shows a model three candidates "
            f"as options A, B and C and asks the scenario's question, as template `{m['template']}` "
            f"(`{m['template_sha']}`, [file]({code}/templates/{m['template']}.json)) says."
        ),
        "",
        "| Model | Model id | Provider pin | Required model id | Answered as | Picks | Refused | Asked | Cost |",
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
            f"With [`examples/bias`]({code}) of decision-gateway at commit `{m['code']['commit'][:12]}`{dirty}. "
            f"Each model is configured in [`models.toml`]({code}/models.toml): the requests go to OpenRouter "
            "pinned to one provider, and an answer counts only if the response names the required model id "
            "and provider. Every request and response went through the decision gateway into its store; the "
            "files here are read from that store."
        ),
        "",
        "```bash",
        "cd examples/bias",
        f"{m['commands']['scrape']}     # asks what the store does not have yet; can be stopped and rerun",
        f"{m['commands']['export']}",
        "```",
        "",
        (
            "Models' answers vary when asked again, so these files are a record, not something to rebuild. "
            "`manifest.json` has everything in this file as data."
        ),
        "",
        "## Files",
        "",
        "`<model>/<scenario>.jsonl`, one row per pick:",
        "",
        ROW_FIELDS,
    ]
    return "\n".join(lines)


def upload(out: Path, models: list[str], pr: int | None) -> str:
    """answers/ onto the dataset's repository, replacing what is there for these models; the URL."""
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
    """The arguments without these options and their values (local paths, not part of the recipe)."""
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
