# Saksi Reader: Haaris's AI files

Order to run (details in the doc "Saksi AI plan v2: built on Adaption"):

1. `python make_dataset.py` -> data/train.csv (1,420 rows), data/holdout.jsonl (250 rows)
2. `python translate_notes.py` and `python translate_notes.py holdout` -> adds Bengali/Tamil/Burmese/Chinese notes (needs GEMINI_API_KEY)
3. `AI_BACKEND=gemini python eval_holdout.py` -> baseline numbers
4. Upload data/train.csv to Adaption and train (app, or `train_on_adaption.py`)
5. `python train_on_adaption.py download <run_id>` -> best-checkpoint.tgz
6. Merge it into Qwen 3.5 4B and create `saksi-reader` in Ollama: steps at the top of merge_adapter.py
   (done on the Mac; Ollama no longer accepts adapters, and its Mac importer wants safetensors, not GGUF).
   Then `AI_BACKEND=saksi python eval_holdout.py`. (colab_adapter_to_ollama.py + Modelfile were the
   old GGUF route, kept in case another machine needs a GGUF file.)
7. Copy ai.py, prompts/, demo_answers/ into the team repo.

data/ is generated; re-run make_dataset.py to rebuild it (seeded, same output each time).

## How a payslip photo is read (ai.extract_payslip)

1. **Text off the photo.** On a Mac, Apple's own text recognition reads it on the laptop (`ocr_mac.swift`,
   about 1 s, no network). The app compiles it to `ai/.bin/ocr_mac` in the background the first time it
   starts (about a minute; needs Xcode command line tools). PDFs, photos with no numbers found (handwriting)
   and any other computer use Gemini instead. Set `MAC_OCR=false` to always use Gemini.
2. **Saksi Reader** turns that text into the figures.
3. **Checks.** A figure is odd if it is outside what a monthly payslip can show (a "basic" of $20 is a
   daily rate), isn't printed anywhere on the payslip (a guess), or was also marked missing. Then Gemini
   looks at the photo itself as a second opinion. If Gemini can't answer, nothing from the odd reading is
   shown and the app says "try again" (`503 ai_busy`), never a wrong number and never "blurry".
4. `DEMO_FALLBACK=true` shows the sample payslip's figures only when no text could be read at all
   (network down). A payslip that was read is never swapped for the sample.
