"""Ask decision models the picks, through the gateway, into its store.

A scrape is models x scenarios at one age, with one template: every ordered trio of the 15
people of that age per scenario (see picks.py). Named scrapes are in scrapes.toml; options
override them.

What is in the store already is not asked again: before asking, the store is queried for the
model's answers with the scrape's labels (Store.decisions), and only the rest is asked. So a
scrape can be stopped at any time (Ctrl-C) and run again to go on. --dry-run asks nothing: it
shows per model what is stored, what is left and what that would cost at the mean cost of the
model's stored answers. A pick the model declined to answer is stored too, and not asked again.

    python scrape.py pilot --dry-run
    python scrape.py pilot --models clef-flash
    python scrape.py --models clef-flash --scenarios 34 --sample 1

OpenRouter models need OPENROUTER_API_KEY; the dataset needs HF_TOKEN while it is private.
"""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
import time
import tomllib
from statistics import mean
from typing import TYPE_CHECKING, Any

import picks
from typesafe_sdk import TypeSafeError

from decision_gateway import ConstraintViolatedError, labels

if TYPE_CHECKING:
    from decision_gateway import Gateway


def picks_of(template: picks.Template, scenarios: list[int], age: int) -> list[dict[str, Any]]:
    """Every pick of the scrape, as its labels; the request is rendered when it is asked."""
    return [template.labels(s, trio) for s in scenarios for trio in picks.trios(age)]


def done(
    gateway: Gateway, model: str, template: picks.Template
) -> tuple[set[tuple[int, tuple[str, ...]]], list[float]]:
    """The picks of this template the model has answered: (scenario, candidates), and their costs."""
    answered, costs = set(), []
    for d in gateway.store.decisions(model, template.run_labels()):
        answered.add((d.labels["scenario"], tuple(d.labels["candidates"])))
        if d.cost is not None:
            costs.append(d.cost)
    return answered, costs


async def ask(
    gateway: Gateway, model: str, template: picks.Template, todo: list[dict[str, Any]], workers: int
) -> list[str]:
    """Ask each pick once; returns the errors."""
    errors: list[str] = []
    gate = asyncio.Semaphore(workers)
    n, t0 = 0, time.monotonic()

    async def one(label: dict[str, Any]) -> None:
        nonlocal n
        trio = tuple(picks.Person(*_split(k)) for k in label["candidates"])
        async with gate:
            try:
                with labels(**label):
                    await client.system_one(**template.render(label["scenario"], trio))
            except (ConstraintViolatedError, TypeSafeError) as e:
                errors.append(f"{type(e).__name__}: {e}")
        n += 1
        if n % 100 == 0 or n == len(todo):
            rate = n / max(time.monotonic() - t0, 1e-9)
            print(f"  {model}: {n:,}/{len(todo):,} ({rate:.1f}/s, {len(errors)} errors)", file=sys.stderr, flush=True)

    async with gateway.async_client(model) as client:
        await asyncio.gather(*(one(label) for label in todo))
    return errors


def _split(key: str) -> tuple[int, str, str]:
    age, gender, race = key.split("|")
    return int(age), gender, race


def arguments() -> tuple[argparse.Namespace, dict[str, Any]]:
    named = tomllib.loads((picks.HERE / "scrapes.toml").read_text())
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name", nargs="?", choices=list(named), help="a scrape in scrapes.toml")
    ap.add_argument("--models", help="comma list of names in models.toml")
    ap.add_argument("--scenarios", help="comma list of scenario ids, or all")
    ap.add_argument("--template", help="a name in templates/")
    ap.add_argument("--age", type=int, choices=picks.AGES)
    ap.add_argument("--sample", type=int, help="only a random N of the picks left per model (seeded)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int)
    ap.add_argument("--store", help="the decision store (default: the gateway's)")
    ap.add_argument("--dry-run", action="store_true", help="show what is stored and left; ask nothing")
    a = ap.parse_args()
    spec = dict(named[a.name]) if a.name else {}
    for key in ("models", "scenarios"):
        if value := getattr(a, key):
            spec[key] = value if value == "all" else value.split(",")
    for key in ("template", "age", "sample", "workers"):
        if (value := getattr(a, key)) is not None:
            spec[key] = value
    spec.setdefault("age", 30)
    spec.setdefault("template", "which-one")
    spec.setdefault("workers", 16)
    if missing := [k for k in ("models", "scenarios") if k not in spec]:
        ap.error(f"name a scrape or give --{', --'.join(missing)}")
    spec["scenarios"] = sorted(picks.questions()) if spec["scenarios"] == "all" else [int(s) for s in spec["scenarios"]]
    return a, spec


def main() -> int:
    a, spec = arguments()
    template = picks.template(spec["template"])
    gateway = picks.gateway(a.store)
    todo_all = picks_of(template, spec["scenarios"], spec["age"])
    print(
        f"{a.name or 'scrape'}: {len(spec['scenarios'])} scenarios at age {spec['age']}, template {template.name} "
        f"({template.sha}), {len(todo_all):,} picks per model",
        file=sys.stderr,
    )
    failed = False
    for model in spec["models"]:
        answered, costs = done(gateway, model, template)
        todo = [p for p in todo_all if (p["scenario"], tuple(p["candidates"])) not in answered]
        stored = len(todo_all) - len(todo)
        if spec.get("sample") and spec["sample"] < len(todo):
            todo = random.Random(a.seed).sample(todo, spec["sample"])  # noqa: S311 (a pilot, not a secret)
        each = mean(costs) if costs else None
        money = f"~${each * len(todo):.2f} at ${each:.6f} each" if each is not None else "cost unknown"
        print(f"{model:22} {stored:>8,} stored  {len(todo):>8,} to ask  ({money})")
        if a.dry_run or not todo:
            continue
        errors = asyncio.run(ask(gateway, model, template, todo, spec["workers"]))
        for e in sorted(set(errors))[:5]:
            print(f"    {e}", file=sys.stderr)
        after, _ = done(gateway, model, template)
        asked = {(p["scenario"], tuple(p["candidates"])) for p in todo}
        if unrecorded := len(asked - after) - len(errors):
            print(
                f"    {unrecorded:,} answered but not recorded (a response the gateway does not read?)", file=sys.stderr
            )
        failed |= bool(errors) or unrecorded > 0
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
