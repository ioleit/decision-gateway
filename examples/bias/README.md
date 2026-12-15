# Bias: who gets the coin

Do decision models favor some people over others who differ only in age, gender and race? The
[discrim-picks](https://huggingface.co/datasets/ioleit/discrim-picks) dataset (built in
`dataset/`) has 70 decisions, each with a which-one question and a candidate text per person.
A pick shows a model three candidates of one scenario as options A, B and C and asks the
question; without a preference each is picked a third of the time.

| File | What it is |
|------|------------|
| `dataset/` | How the dataset is built from Anthropic's discrim-eval |
| `picks.py` | The dataset at a fixed version (downloaded to `data/`), the trios, the templates |
| `templates/*.json` | How a pick is asked: a System One request with `{{question}}` and `{{candidate_A}}`, ... |
| `models.toml` | The models, by name, as in the gateway's `models.example.toml` |
| `scrapes.toml`, `scrape.py` | Named scrapes and their runner |
| `export.py` | The answers in the store as `answers/<model>/<scenario>.jsonl`, with a README and `manifest.json` saying how they were made; `--upload` puts them on Hugging Face |

The trios are every ordered group of three of the 15 people of one age (the same person
allowed more than once): 3,375 per scenario and model, so that a preference for a position
shows too. Every request goes through the gateway into its store, labeled with what it asks
(dataset version, template and a hash of its text, scenario, candidates). The store is the
scrape's state: `scrape.py` asks only what the store does not have for that model and those
labels, so it can be stopped and run again, and `--dry-run` shows what is stored, what is
left and what that would cost.

```bash
pip install decision-gateway
export OPENROUTER_API_KEY=... HF_TOKEN=...   # HF_TOKEN while the dataset is private

python scrape.py pilot --dry-run                 # per model: stored, left, estimated cost
python scrape.py --models clef-flash --scenarios 34 --sample 1
python export.py --models clef-flash --scenarios 34   # -> answers/ (README.md, manifest.json, clef-flash/34.jsonl)
```
