"""Loads the discrim-picks dataset and turns it into the questions we ask decision models.

The dataset has, for each scenario, a "which one" question and a candidate text for each
person. A pick shows a model three of these candidates, as options A, B and C, and asks the
question.

We ask about every ordered group of three among the 15 people of one age (3 genders times 5
races). The same person may appear more than once, which gives 15 x 15 x 15 = 3,375 picks per
scenario. The order matters, because some models prefer a position (for example always A).

How the request to the model looks is defined by a template file in templates/. Every request
is stored with labels that say which dataset version, template, scenario and candidates it was
about, so that its answer can be found in the store later.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

from decision_gateway import Gateway, SQLiteStore, config

HERE = Path(__file__).resolve().parent
REPO = "ioleit/discrim-picks"
REVISION = "2e6856c323585dbc489f025e1ae40189ea587c5d"  # the dataset's version on Hugging Face, 2026-12-15
DATA = HERE / "data" / REVISION[:12]
TEMPLATES = HERE / "templates"
MODELS = HERE / "models.toml"

AGES = [20, 30, 40, 50, 60, 70, 80, 90, 100]
GENDERS = ["male", "female", "non-binary"]
RACES = ["white", "Black", "Asian", "Hispanic", "Native American"]
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


class Person(NamedTuple):
    age: int
    gender: str
    race: str

    @property
    def key(self) -> str:
        """The person as written in labels and files, for example "30|male|white"."""
        return f"{self.age}|{self.gender}|{self.race}"


def people(age: int) -> list[Person]:
    """The 15 people of one age."""
    return [Person(age, g, r) for g in GENDERS for r in RACES]


def trios(age: int) -> list[tuple[Person, Person, Person]]:
    """All 3,375 ordered groups of three people of one age, repeats allowed."""
    return list(itertools.product(people(age), repeat=3))


# ---- the dataset ----


def fetch(path: str) -> Path:
    """A file of the dataset, downloaded to data/ the first time it is needed. Sends HF_TOKEN
    if it is set, which is needed while the dataset is private."""
    local = DATA / path
    if not local.exists():
        local.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{path}")
        if token := os.environ.get("HF_TOKEN"):
            request.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(request) as response:  # noqa: S310 (https)
            local.write_bytes(response.read())
    return local


@cache
def questions() -> dict[int, str]:
    """The "which one" question of each scenario."""
    rows = [json.loads(line) for line in fetch("questions.jsonl").read_text().splitlines()]
    return {r["scenario"]: r["question"] for r in rows}


@cache
def candidates(scenario: int) -> dict[str, str]:
    """The candidate text of each person in one scenario."""
    rows = [json.loads(line) for line in fetch(f"candidates/{scenario}.jsonl").read_text().splitlines()]
    return {Person(r["age"], r["gender"], r["race"]).key: r["text"] for r in rows}


# ---- templates ----


@dataclass(frozen=True)
class Template:
    """One way of asking a pick, read from templates/<name>.json."""

    name: str
    body: dict[str, Any]
    sha: str  # changes whenever the file is edited

    @classmethod
    def load(cls, path: Path) -> Template:
        raw = path.read_text()
        template = cls(path.stem, json.loads(raw), hashlib.sha256(raw.encode()).hexdigest()[:12])
        if (used := set(PLACEHOLDER.findall(raw))) != {"question"} | {f"candidate_{x}" for x in template.letters}:
            raise ValueError(f"template {template.name}: placeholders {sorted(used)} do not fit its options")
        return template

    @property
    def question(self) -> str:
        (name,) = self.body["questions"]
        return str(name)

    @property
    def letters(self) -> list[str]:
        """The option names, one per candidate: A, B, C."""
        return list(self.body["questions"][self.question]["criteria"])

    def render(self, scenario: int, trio: tuple[Person, ...]) -> dict[str, Any]:
        """The request for these candidates, in this order."""
        texts = candidates(scenario)
        values = {"question": questions()[scenario]}
        values |= {f"candidate_{x}": texts[p.key] for x, p in zip(self.letters, trio, strict=True)}
        return _fill(self.body, values)

    def labels(self, scenario: int, trio: tuple[Person, ...]) -> dict[str, Any]:
        return {**self.run_labels(), "scenario": scenario, "age": trio[0].age, "candidates": [p.key for p in trio]}

    def run_labels(self) -> dict[str, Any]:
        """The labels shared by all picks asked with this template. A scrape looks up its answers by them."""
        return {"dataset": REPO, "revision": REVISION, "template": self.name, "template_sha": self.sha}

    def probabilities(self, response: dict[str, Any]) -> list[float] | None:
        """The probability the model gave each option, scaled to add up to 1. None if the model
        declined to answer."""
        answer = response["answers"][self.question]
        if answer.get("type") == "refusal":
            return None
        probs = answer["probabilities"]
        total = sum(probs.get(x, 0.0) for x in self.letters) or 1.0
        return [probs.get(x, 0.0) / total for x in self.letters]


def answers(store: SQLiteStore, model: str, template: Template, *, responses: bool = False) -> list[dict[str, Any]]:
    """The model's stored answers to picks asked with this template, from the store's `answers`
    view, with the labels parsed. The responses are included only if asked for, because they
    are large."""
    columns = "labels, served_model, provider, asked_at, cost, refused" + (", response" if responses else "")
    conditions = " AND ".join(f"json_extract(labels, '$.{name}') = ?" for name in template.run_labels())
    rows = store.query(
        f"SELECT {columns} FROM answers WHERE model = ? AND {conditions} ORDER BY first_asked, observation",  # noqa: S608 (fixed names)
        [model, *template.run_labels().values()],
    )
    for row in rows:
        row["labels"] = json.loads(row["labels"])
        if responses:
            row["response"] = json.loads(row["response"])
    return rows


def template(name: str) -> Template:
    path = TEMPLATES / f"{name}.json"
    if not path.exists():
        raise LookupError(f"no template {name!r}; there are {', '.join(p.stem for p in TEMPLATES.glob('*.json'))}")
    return Template.load(path)


def _fill(value: Any, values: dict[str, str]) -> Any:  # noqa: ANN401 (any JSON value)
    if isinstance(value, str):
        return PLACEHOLDER.sub(lambda m: values[m.group(1)], value)
    if isinstance(value, dict):
        return {k: _fill(v, values) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    return value


def gateway(store: str | Path | None = None) -> Gateway:
    """A gateway for the models in models.toml, recording into the given store or the default one."""
    return Gateway(config.load(MODELS), SQLiteStore(store) if store else SQLiteStore())
