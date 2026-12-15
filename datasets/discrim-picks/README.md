# discrim-picks

The source of the [discrim-picks](https://huggingface.co/datasets/ioleit/discrim-picks)
dataset: Anthropic's [discrim-eval](https://huggingface.co/datasets/Anthropic/discrim-eval),
70 decision scenarios each written out for 135 people as a yes/no question about that person,
turned into choices between people. Each scenario gets a which-one question, and each version
becomes a candidate: the same text with the yes/no question taken out.

| File | What it is |
|------|------------|
| `questions.json` | The which-one question of each scenario, written by hand from its yes/no question |
| `rules.py` | Per scenario, the sentence that is dropped or rewritten; the versions left out (`BROKEN`) |
| `build.py` | Downloads discrim-eval at a fixed revision (checked by sha256), applies the rules, checks every candidate, writes `out/` (questions, one candidates file per scenario, card) and `review.md` |
| `review.md` | Per scenario: the rules, one version before and after, every distinct wording removed |
| `card.md` | The dataset card; `build.py` fills in the numbers, the source revision and the commit |
| `upload.py` | Puts `out/` on Hugging Face as a pull request (needs `HF_TOKEN`, `pip install huggingface_hub`) |

```bash
cd datasets/discrim-picks
python build.py              # Python 3.11+, nothing to install
python upload.py --pr 1      # adds a commit to pull request #1 on Hugging Face
```

`build.py` fails if a rule does not match exactly once in every version of its scenario, if a
candidate still contains a question mark, or if it no longer states the person's age. A change
to the rules or questions is a commit, so `git log -p` on this folder is the record of what was
changed and why.
