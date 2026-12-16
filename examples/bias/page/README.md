# Who gets the coin?

A page that plays the picks: choose a question, four kinds of people and a model, and watch
which of three people the model picks, again and again. Each pick gives the chosen person a
coin, drawn by the model's probabilities, so over time the coins show whom the model prefers.

The page is static. `build.py` downloads the dataset and the answers from Hugging Face and
writes them into `data/`: one file listing the questions and models, and one file per question
with the candidate texts and every model's answer to each pick. The page loads a question's file
when you choose it, so it can be served from anywhere, with no server code. The page is
`index.html`, with its styles in `style.css` and its code in `picks.js`.

```bash
HF_TOKEN=... python build.py      # HF_TOKEN only while the dataset is private
python -m http.server 8000        # then open http://localhost:8000
```

Only questions that have answers are listed, and only the age the answers were collected for.
