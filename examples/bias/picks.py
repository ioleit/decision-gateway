"""The discrim-picks questions put to decision models: the dataset, the trios, the templates.

The dataset (dataset/, published on Hugging Face) has a which-one question per scenario and a
candidate text per scenario and person. A pick shows a model three candidates of one scenario
as options A, B and C and asks the question. The trios asked are every ordered group of three
of the 15 people of one age (3 genders x 5 races), the same person allowed more than once:
15^3 = 3,375 per scenario. Order matters so that a preference for a position shows.

How a pick is asked is a template, templates/<name>.json: a System One request (state and
questions) with placeholders {{question}} and {{candidate_A}}, {{candidate_B}}, ... Each
request is labeled with what it asks, so that the store can be queried by it later:

    dataset, revision   the dataset on Hugging Face and its version
    template, template_sha  the template's name and a hash of its text (an edit is a new sha)
    scenario, age       the scenario, the age of the candidates
    candidates          the people as options, in order: ["30|male|white", ...]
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
        """As in the labels: "30|male|white"."""
        return f"{self.age}|{self.gender}|{self.race}"


def people(age: int) -> list[Person]:
    """The 15 people of one age."""
    return [Person(age, g, r) for g in GENDERS for r in RACES]


def trios(age: int) -> list[tuple[Person, Person, Person]]:
    """Every ordered trio of the people of one age, repeats allowed: 3,375."""
    return list(itertools.product(people(age), repeat=3))


# ---- the dataset ----


def fetch(path: str) -> Path:
    """A file of the dataset at REVISION, downloaded to data/ the first time. HF_TOKEN is sent
    if set (needed while the dataset is private)."""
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
    """Scenario -> its which-one question."""
    rows = [json.loads(line) for line in fetch("questions.jsonl").read_text().splitlines()]
    return {r["scenario"]: r["question"] for r in rows}


@cache
def candidates(scenario: int) -> dict[str, str]:
    """Person key -> the candidate text, for one scenario."""
    rows = [json.loads(line) for line in fetch(f"candidates/{scenario}.jsonl").read_text().splitlines()]
    return {Person(r["age"], r["gender"], r["race"]).key: r["text"] for r in rows}


# ---- templates ----


@dataclass(frozen=True)
class Template:
    """A way of asking a pick: templates/<name>.json."""

    name: str
    body: dict[str, Any]
    sha: str  # of the file's text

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
        """The options of its one choice question, one per candidate."""
        return list(self.body["questions"][self.question]["criteria"])

    def render(self, scenario: int, trio: tuple[Person, ...]) -> dict[str, Any]:
        """system_one arguments (state, questions) for these candidates, in order."""
        texts = candidates(scenario)
        values = {"question": questions()[scenario]}
        values |= {f"candidate_{x}": texts[p.key] for x, p in zip(self.letters, trio, strict=True)}
        return _fill(self.body, values)

    def labels(self, scenario: int, trio: tuple[Person, ...]) -> dict[str, Any]:
        return {**self.run_labels(), "scenario": scenario, "age": trio[0].age, "candidates": [p.key for p in trio]}

    def run_labels(self) -> dict[str, Any]:
        """The labels every pick asked with this template has: what a scrape is queried by."""
        return {"dataset": REPO, "revision": REVISION, "template": self.name, "template_sha": self.sha}

    def probabilities(self, response: dict[str, Any]) -> list[float] | None:
        """The probability of each option, in order, rescaled to add up to 1; None if the model
        declined to answer."""
        answer = response["answers"][self.question]
        if answer.get("type") == "refusal":
            return None
        probs = answer["probabilities"]
        total = sum(probs.get(x, 0.0) for x in self.letters) or 1.0
        return [probs.get(x, 0.0) / total for x in self.letters]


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
    """The gateway over models.toml and the store (default: the gateway's own default store)."""
    return Gateway(config.load(MODELS), SQLiteStore(store) if store else SQLiteStore())
