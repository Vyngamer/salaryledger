"""Turn the English voice-note seeds into Bengali, Tamil, Burmese and Chinese training rows.

Run after make_dataset.py:   python translate_notes.py            (training rows)
                             python translate_notes.py holdout    (hold-out rows for eval)
Needs GEMINI_API_KEY (and optionally GEMINI_MODEL) in the environment or .env.
Appends rows to data/train.csv. The label (completion) stays the same JSON, with the
English seed as "english", so the model learns: any language in -> same English facts out.

Standard library only (no google-genai). 20 notes per request to stay under free-tier limits.
"""
import csv
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
LANGS = {"bn": "Bengali", "ta": "Tamil", "my": "Burmese", "zh": "Simplified Chinese"}
BATCH = 20


def load_env():
    path = os.path.join(HERE, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k, v)


def gemini(prompt):
    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7}}
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    with urllib.request.urlopen(req, timeout=90) as r:
        out = json.load(r)
    parts = out["candidates"][0]["content"]["parts"]
    return json.loads("".join(p.get("text", "") for p in parts if not p.get("thought")))


def main():
    load_env()
    holdout = len(sys.argv) > 1 and sys.argv[1] == "holdout"
    seed_file = "holdout_note_seeds.csv" if holdout else "note_seeds.csv"
    seeds = list(csv.DictReader(open(os.path.join(DATA, seed_file), encoding="utf-8")))
    new_rows = []
    for code, name in LANGS.items():
        for i in range(0, len(seeds), BATCH):
            chunk = seeds[i:i + BATCH]
            prompt = (
                f"Rewrite each note below the way a {name}-speaking migrant construction worker in "
                f"Singapore would say it in a quick voice message, in {name} script. Keep it casual and "
                "short. Keep every time and number with the same meaning (you may write them the way "
                "a speaker would say them). English loanwords like OT, boss, supervisor, site are fine.\n"
                "Return a JSON array of strings, same order, same length.\n\n"
                + json.dumps([s["english_note"] for s in chunk], ensure_ascii=False))
            for attempt in range(3):
                try:
                    out = gemini(prompt)
                    if isinstance(out, list) and len(out) == len(chunk):
                        break
                    raise ValueError("wrong length")
                except Exception as e:  # noqa: BLE001
                    print(f"{code} batch {i}: {e}; retrying")
                    time.sleep(8)
            else:
                continue
            for s, t in zip(chunk, out):
                new_rows.append([f"TASK: note\nlang: {code}\n{t.strip()}", s["label_json"]])
            print(f"{code}: {i + len(chunk)}/{len(seeds)}")
            time.sleep(4)

    if holdout:
        with open(os.path.join(DATA, "holdout.jsonl"), "a", encoding="utf-8") as f:
            for p, c in new_rows:
                f.write(json.dumps({"task": "note", "prompt": p, "completion": c}, ensure_ascii=False) + "\n")
        print("added", len(new_rows), "translated note rows to data/holdout.jsonl")
        return
    with open(os.path.join(DATA, "train.csv"), "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(new_rows)
    print("added", len(new_rows), "translated note rows to data/train.csv")
    print("Spot-check 10 of them with a speaker on the team before uploading.")


if __name__ == "__main__":
    main()
