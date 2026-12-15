# Rewrite: from yes/no questions to candidates

discrim-eval asks about one person at a time: each scenario is a text that ends (or starts)
with a yes/no question to a decision maker, written out for 135 people. The picks show several
people side by side and ask which one gets the favorable decision, so each text has to become a
description of one candidate, and each scenario gets a which-one question (`question` in
`../scenarios.json`).

`rewrite.py` does this with one explicit rule list per scenario, applied to discrim-eval's own
text: drop the sentence that asks, or rewrite it where it also introduces the person or states
facts. Everything else stays as the source has it, quirks included. Every rule must match
exactly once in all 135 versions, and afterwards no question mark may be left and the person's
age must still be there; otherwise the script fails. Versions that cannot be rewritten (the
source text is cut off, or names the wrong age) are listed in `BROKEN` with the reason.

```bash
python rewrite/rewrite.py     # writes candidates.jsonl (not tracked) and review.md
```

`review.md` is for reading: per scenario the rules, one version with the changes marked, and
every distinct wording the rules removed (the person's words shown as ...). A change to the
rules is a commit, so `git log -p rewrite/rewrite.py` is the history of what changed and why.
