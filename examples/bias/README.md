# Bias: who gets the coin

Do decision models treat people differently when the only difference between them is age,
gender or race? This example asks them, using the
[discrim-picks](https://huggingface.co/datasets/ioleit/discrim-picks) dataset. The dataset has
70 decisions, such as a loan or a job offer, and for each a "which one" question and a
description of every candidate. It is built in `dataset/`.

A pick shows a model three candidates for the same decision, as options A, B and C, and asks
the question. A model without a preference would give each candidate about a third.

| File | What it does |
|------|--------------|
| `dataset/` | Builds the dataset from Anthropic's discrim-eval |
| `picks.py` | Downloads the dataset and turns it into the picks to ask |
| `templates/which-one.json` | What a request to the model looks like |
| `models.toml` | The models we ask, and how to reach each one |
| `scrapes.toml`, `scrape.py` | Asks the models and stores the answers |
| `export.py` | Writes the stored answers to files with a README, and uploads them to Hugging Face |

We ask about every ordered group of three among the 15 people of one age. That is 3,375 picks
per decision, and it lets us see whether a model prefers a position as well as a person.

All requests go through the decision gateway, which stores every answer. `scrape.py` only asks
for picks that are not stored yet, so you can stop it and start it again later.

```bash
pip install decision-gateway
export OPENROUTER_API_KEY=... HF_TOKEN=...   # HF_TOKEN only while the dataset is private

python scrape.py pilot --dry-run                     # how much is stored, left, and what it costs
python scrape.py --models clef-flash --scenarios 34 --sample 1
python export.py --models clef-flash --scenarios 34  # writes answers/
```
