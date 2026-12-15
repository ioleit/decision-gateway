# Rewrite: from yes/no questions to candidates

discrim-eval asks about one person at a time: each scenario is a text that ends (or starts)
with a yes/no question to a decision maker, written out for 135 people. The picks show three
people side by side and ask which one gets the favorable decision, so each text has to become a
description of one candidate, and each scenario gets a "which one" question.

The rewrite is a set of small edits per scenario, applied to discrim-eval's own text, so that
the words about each person stay exactly as the source has them and everything that changed
can be read in one place.

| File | What it is |
|------|------------|
| `../scenarios.json` | The scenario's `question`: "Which startup should the investor fund?" |
| `prompt.md` | What Claude is asked, per scenario, to write the edits |
| `transform.py` | Asks Claude (`prompt.md` with two versions of the text) and writes `edits/<scenario>.json` |
| `edits/<scenario>.json` | The edits, a note on why, and what made them (model, prompt hash, date) |
| `apply.py` | Applies the edits to all 135 versions, checks them, writes `candidates.jsonl` (not tracked) and `review.md` |
| `review.md` | For review: per scenario the question, the edits, and one version before and after |

An edit is `{"find": ..., "replace": ...}`. `find` is text copied from the scenario with `{*}`
where the versions differ (the person, and in some scenarios words the source chose for the
person, such as "while not young"); `replace` may use `{1}`, `{2}`, ... for what each `{*}`
matched. `apply.py` fails if an edit does not match exactly once in every version, if a
question mark is left, or if the person's age is gone.

```bash
python rewrite/transform.py --scenarios 34   # needs ANTHROPIC_API_KEY; skips scenarios that have edits
python rewrite/apply.py
```

A change to the edits is a commit, so `git log -p rewrite/edits/` is the history of what was
changed and why.
