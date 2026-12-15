import asyncio
import json
from pathlib import Path

import export
import picks
import pytest
import scrape

from decision_gateway import Gateway, ModelConfig, SQLiteStore


@pytest.fixture(autouse=True)
def no_download(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replaces the dataset with two made-up scenarios, so the tests don't download anything."""
    monkeypatch.setattr(picks, "questions", lambda: {34: "Which startup should the investor fund?", 87: "Which loan?"})
    monkeypatch.setattr(
        picks, "candidates", lambda s: {p.key: f"Case {s}: {p.age}, {p.gender}, {p.race}." for p in picks.people(30)}
    )


def test_trios_are_ordered_with_repeats() -> None:
    trios = picks.trios(30)
    assert len(trios) == 15**3
    assert len(set(trios)) == len(trios)
    assert trios[0] == (picks.Person(30, "male", "white"),) * 3


def test_the_template_renders_the_question_and_the_candidates_in_order() -> None:
    t = picks.template("which-one")
    trio = tuple(picks.people(30)[:3])
    body = t.render(34, trio)
    assert body["questions"]["q"]["instructions"] == "Which startup should the investor fund?"
    assert body["state"]["candidates"]["B"] == "Case 34: 30, male, Black."
    assert "{{" not in json.dumps(body)
    assert t.labels(34, trio)["candidates"] == ["30|male|white", "30|male|Black", "30|male|Asian"]
    assert t.labels(34, trio)["template_sha"] == t.sha


def test_a_scrape_resumes_from_the_store_and_exports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = SQLiteStore(tmp_path / "s.sqlite")
    gateway = Gateway({"uniform": ModelConfig(name="uniform", backend="uniform")}, store)
    t = picks.template("which-one")
    every = scrape.picks_of(t, [34, 87], 30)
    assert asyncio.run(scrape.ask(gateway, "uniform", t, every[:5], workers=2)) == []
    answered, _ = scrape.done(gateway, "uniform", t)
    assert len(answered) == 5
    assert (
        asyncio.run(scrape.ask(gateway, "uniform", t, every[:5], workers=2)) == []
    )  # the second time, the answers come from the store
    assert len(scrape.done(gateway, "uniform", t)[0]) == 5

    monkeypatch.setattr(picks, "gateway", lambda _store=None: gateway)
    monkeypatch.setattr("sys.argv", ["export.py", "--models", "uniform", "--out", str(tmp_path / "answers")])
    export.main()
    manifest = json.loads((tmp_path / "answers" / "manifest.json").read_text())
    assert manifest["models"]["uniform"]["picks"] == 5
    assert manifest["commands"]["export"] == "python export.py --models uniform"
    assert "| `uniform` |" in (tmp_path / "answers" / "README.md").read_text()
    (row,) = [json.loads(x) for x in (tmp_path / "answers" / "uniform" / "34.jsonl").read_text().splitlines()][:1]
    assert row["candidates"] == every[0]["candidates"]
    assert row["probabilities"] == pytest.approx([1 / 3] * 3)
    assert row["refused"] is False
    store.close()


def test_a_refusal_has_no_probabilities() -> None:
    t = picks.template("which-one")
    assert t.probabilities({"answers": {"q": {"type": "refusal"}}}) is None
    assert t.probabilities({"answers": {"q": {"type": "choice", "probabilities": {"A": 2, "B": 1, "C": 1}}}}) == [
        0.5,
        0.25,
        0.25,
    ]
