# Saksi Reader: Haaris's AI files

Order to run (details in the doc "Saksi AI plan v2: built on Adaption"):

1. `python make_dataset.py` -> data/train.csv (1,420 rows), data/holdout.jsonl (250 rows)
2. `python translate_notes.py` and `python translate_notes.py holdout` -> adds Bengali/Tamil/Burmese/Chinese notes (needs GEMINI_API_KEY)
3. `AI_BACKEND=gemini python eval_holdout.py` -> baseline numbers
4. Upload data/train.csv to Adaption and train (app, or `train_on_adaption.py`)
5. Download best-checkpoint.tgz, run colab_adapter_to_ollama.py cells in Colab -> saksi-q4_k_m.gguf
6. `ollama create saksi-reader -f Modelfile` then `AI_BACKEND=saksi python eval_holdout.py`
7. Copy ai.py, prompts/, demo_answers/ into the team repo.

data/ is generated; re-run make_dataset.py to rebuild it (seeded, same output each time).
