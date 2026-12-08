"""Merge Adaption's LoRA adapter into Qwen 3.5 4B so Ollama can run it (Ollama no longer takes adapters).

Runs on a Mac (no Colab needed). Done this way on 8 Dec 2026 on an M5 with 16 GB:

    python3 -c "import tarfile; from compression import zstd; \
      tarfile.open(fileobj=zstd.open('best-checkpoint.tgz'), mode='r|').extractall('saksi-adapter', filter='data')"
    pip install torch safetensors huggingface_hub
    hf download Qwen/Qwen3.5-4B --local-dir ../../models/qwen3.5-4b-base       # ~9 GB
    python merge_adapter.py ../../models/qwen3.5-4b-base saksi-adapter ../../models/saksi-merged
    cd ../../models && printf 'FROM ./saksi-merged\nPARAMETER temperature 0\n' > Modelfile.saksi
    ollama create saksi-reader --quantize nvfp4 -f Modelfile.saksi

best-checkpoint.tgz is zstd-compressed (the Mac's tar can't open it; Python 3.14's compression.zstd can).
The adapter is plain LoRA (r 32, alpha 64) on the text layers only, so each weight becomes
W + (alpha / r) * B @ A. Its config names togethercomputer/Qwen3.5-4B, a private copy of
Qwen/Qwen3.5-4B with the same architecture and weight names. Thinking must be off when calling it
(ai.py sends reasoning_effort "none").
"""
import json
import os
import shutil
import sys

from safetensors.torch import load_file, save_file

base, adapter, out = sys.argv[1:4]
cfg = json.load(open(os.path.join(adapter, "adapter_config.json")))
assert not cfg.get("use_rslora") and not cfg.get("use_dora"), "only plain LoRA is handled here"
scale = cfg["lora_alpha"] / cfg["r"]
pairs = {}
for k, v in load_file(os.path.join(adapter, "adapter_model.safetensors")).items():
    mod, ab = k.removeprefix("base_model.model.").rsplit(".lora_", 1)
    pairs.setdefault(mod + ".weight", {})[ab.split(".")[0]] = v
os.makedirs(out, exist_ok=True)
idx = json.load(open(os.path.join(base, "model.safetensors.index.json")))
used = set()
for shard in sorted(set(idx["weight_map"].values())):
    t = load_file(os.path.join(base, shard))
    for name in list(t):
        if name in pairs:
            w, a, b = t[name], pairs[name]["A"].float(), pairs[name]["B"].float()
            assert w.shape == (b.shape[0], a.shape[1]), (name, w.shape, a.shape, b.shape)
            t[name] = (w.float() + scale * (b @ a)).to(w.dtype)
            used.add(name)
    save_file(t, os.path.join(out, shard), metadata={"format": "pt"})
    print("wrote", shard, flush=True)
missing = set(pairs) - used
assert not missing, f"adapter weights with no match in the base model: {sorted(missing)[:5]}"
for f in os.listdir(base):  # config, tokenizer, chat template
    if not f.endswith(".safetensors") and os.path.isfile(os.path.join(base, f)):
        shutil.copy(os.path.join(base, f), out)
print(f"merged {len(used)} weights (scale {scale}) into {out}")
