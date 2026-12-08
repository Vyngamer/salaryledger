# Google Colab notebook cells: turn Adaption's LoRA adapter into one GGUF file for Ollama.
# Runtime > Change runtime type > T4 GPU (CPU also works, just slower). Paste each cell in order.
# You need: best-checkpoint.tgz from Adaption, and a Hugging Face token with the Gemma 3 licence
# accepted at https://huggingface.co/google/gemma-3-4b-it (click "Acknowledge licence").

# ---- Cell 1: install
# !pip install -q "transformers>=4.50" peft accelerate sentencepiece huggingface_hub
# !git clone --depth 1 https://github.com/ggml-org/llama.cpp
# !pip install -q -r llama.cpp/requirements.txt

# ---- Cell 2: upload and unpack the adapter (click the folder icon on the left, upload the .tgz)
# !mkdir -p adapter && tar xf best-checkpoint.tgz -C adapter && find adapter -maxdepth 3 | head -30
# !cat $(find adapter -name adapter_config.json | head -1)
#   -> note "base_model_name_or_path". It should be google/gemma-3-4b-it.

# ---- Cell 3: merge adapter into the base model
import glob, os, torch
from huggingface_hub import login
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

login()  # paste your HF token
adapter_dir = os.path.dirname(glob.glob("adapter/**/adapter_config.json", recursive=True)[0])
base_id = "google/gemma-3-4b-it"
base = AutoModelForCausalLM.from_pretrained(base_id, torch_dtype=torch.bfloat16, device_map="auto")
model = PeftModel.from_pretrained(base, adapter_dir)   # if this errors on module names, see the guide's fallback
merged = model.merge_and_unload()
merged.save_pretrained("saksi-merged", safe_serialization=True)
tok_src = adapter_dir if os.path.exists(os.path.join(adapter_dir, "tokenizer.json")) else base_id
AutoTokenizer.from_pretrained(tok_src).save_pretrained("saksi-merged")

# ---- Cell 4: quick sanity check BEFORE converting (prompt must match training rows exactly)
tok = AutoTokenizer.from_pretrained("saksi-merged")
msgs = [{"role": "user", "content": "TASK: payslip\nBasic Salary: 1,000.00\nOT Hours: 72\nOT Pay: 420.00\n"
         "Rest Day Worked: 2\nRest Day Pay: 0.00\nTotal Deductions: 150.00\nNet Pay: 1,270.00\nPeriod: NOV 2026"}]
ids = tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt").to(merged.device)
print(tok.decode(merged.generate(ids, max_new_tokens=200, do_sample=False)[0][ids.shape[1]:], skip_special_tokens=True))

# ---- Cell 5: convert to GGUF and quantise (about 2.5 GB file)
# !python llama.cpp/convert_hf_to_gguf.py saksi-merged --outfile saksi-f16.gguf --outtype f16
# !cd llama.cpp && cmake -B build && cmake --build build --target llama-quantize -j 4
# !llama.cpp/build/bin/llama-quantize saksi-f16.gguf saksi-q4_k_m.gguf Q4_K_M
# Download saksi-q4_k_m.gguf (or copy to Google Drive: from google.colab import drive; drive.mount('/content/drive'))
