# Google Colab notebook cells: turn Adaption's LoRA adapter into one GGUF file for Ollama.
# Runtime > Change runtime type > T4 GPU (CPU also works, just slower). Paste each cell in order.
# You need: best-checkpoint.tgz from Adaption. Base model: Qwen/Qwen3.5-4B (Apache 2.0, no licence
# click needed; a Hugging Face token is optional and only speeds up the download).

# ---- Cell 1: install (Qwen 3.5 needs a very recent transformers)
# !pip install -q -U "git+https://github.com/huggingface/transformers" peft accelerate huggingface_hub
# !git clone --depth 1 https://github.com/ggml-org/llama.cpp
# !pip install -q -r llama.cpp/requirements.txt

# ---- Cell 2: upload and unpack the adapter (click the folder icon on the left, upload the .tgz)
# !mkdir -p adapter && tar xf best-checkpoint.tgz -C adapter && find adapter -maxdepth 3 | head -30
# !cat $(find adapter -name adapter_config.json | head -1)
#   -> note "base_model_name_or_path". It should be Qwen/Qwen3.5-4B. If it names another model,
#      change base_id in Cell 3 to that name.

# ---- Cell 3: merge adapter into the base model
import glob, os, torch
from peft import PeftModel
from transformers import AutoProcessor, AutoTokenizer
try:  # Qwen 3.5 is a text + vision model; load the full model so the adapter's layer names match
    from transformers import AutoModelForImageTextToText as AutoBase
except ImportError:
    from transformers import AutoModelForCausalLM as AutoBase

adapter_dir = os.path.dirname(glob.glob("adapter/**/adapter_config.json", recursive=True)[0])
base_id = "Qwen/Qwen3.5-4B"
base = AutoBase.from_pretrained(base_id, torch_dtype=torch.bfloat16, device_map="auto")
model = PeftModel.from_pretrained(base, adapter_dir)   # if this errors on module names, see the note below
merged = model.merge_and_unload()
merged.save_pretrained("saksi-merged", safe_serialization=True)
# Always take the tokenizer, chat template and image settings from the base model.
AutoTokenizer.from_pretrained(base_id).save_pretrained("saksi-merged")
try:
    AutoProcessor.from_pretrained(base_id).save_pretrained("saksi-merged")
except Exception as e:
    print("processor not saved (fine for text-only use):", e)
# Note: if PeftModel errors with missing/unexpected module names, swap AutoBase for
# AutoModelForCausalLM (text-only) and run Cell 3 again.

# ---- Cell 4: quick sanity check BEFORE converting (prompt must match training rows exactly)
tok = AutoTokenizer.from_pretrained("saksi-merged")
msgs = [{"role": "user", "content": "TASK: payslip\nBasic Salary: 1,000.00\nOT Hours: 72\nOT Pay: 420.00\n"
         "Rest Day Worked: 2\nRest Day Pay: 0.00\nTotal Deductions: 150.00\nNet Pay: 1,270.00\nPeriod: NOV 2026"}]
for thinking in (False, True):
    ids = tok.apply_chat_template(msgs, add_generation_prompt=True, enable_thinking=thinking,
                                  return_tensors="pt").to(merged.device)
    out = merged.generate(ids, max_new_tokens=300, do_sample=False)[0][ids.shape[1]:]
    print(f"--- enable_thinking={thinking}\n", tok.decode(out, skip_special_tokens=True))
# Expected: JSON with basic 1000, ot_hours 72, ot_pay 420 for enable_thinking=False.
# The Modelfile uses thinking OFF. If only the True run gives clean JSON, tell Claude before Cell 5.

# ---- Cell 5: convert to GGUF and quantise (about 2.5 to 3 GB file)
# !python llama.cpp/convert_hf_to_gguf.py saksi-merged --outfile saksi-f16.gguf --outtype f16
# !cd llama.cpp && cmake -B build && cmake --build build --target llama-quantize -j 4
# !llama.cpp/build/bin/llama-quantize saksi-f16.gguf saksi-q4_k_m.gguf Q4_K_M
# Download saksi-q4_k_m.gguf (or copy to Google Drive: from google.colab import drive; drive.mount('/content/drive'))
# On the laptop, install the latest Ollama (older versions do not know Qwen 3.5).
