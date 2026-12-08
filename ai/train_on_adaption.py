"""Upload data/train.csv to Adaption and train Saksi Reader with AutoScientist (SDK path).

    pip install "adaption>=0.9.0"
    export ADAPTION_API_KEY=...          # Settings > API keys in the Adaption app
    python train_on_adaption.py models   # 1. list base models your key can train
    python train_on_adaption.py upload   # 2. upload train.csv as a raw prompt/completion dataset
    python train_on_adaption.py train <dataset_id> [model_id]   # 3. launch AutoScientist
    python train_on_adaption.py status <run_id>                 # 4. check progress
    python train_on_adaption.py download <run_id>               # 5. save best-checkpoint.tgz

Training cost is not shown by the API before launch (the docs say training is billed only once
the checkpoint can be served). If you want to see the price first, launch from the app instead:
it shows an order summary with the cost before you confirm.
"""
import json
import os
import sys
import time

from adaption import Adaption

HERE = os.path.dirname(os.path.abspath(__file__))
client = Adaption()  # reads ADAPTION_API_KEY
DEFAULT_MODEL = "Qwen/Qwen3.5-4B"


def models():
    print(client.autoscientist.list_models())


def upload():
    # Raw mode = train on our rows exactly as written (no rewriting of our exact JSON labels).
    # If your SDK version rejects these keyword names, upload train.csv in the app instead
    # (Datasets > New dataset) and pick the ORIGINAL prompt and completion columns.
    ds = client.datasets.upload_file(
        os.path.join(HERE, "data", "train.csv"),
        processing_mode="raw",
        column_mapping={"prompt": "prompt", "completion": "completion"},
    )
    print("dataset_id:", ds.dataset_id)
    while True:
        st = client.datasets.get_status(ds.dataset_id)
        if st.status == "failed":
            raise SystemExit(f"import failed: {st}")
        if st.row_count is not None:
            print("rows:", st.row_count, "status:", st.status)
            break
        time.sleep(5)


def train(dataset_id, model=DEFAULT_MODEL):
    run = client.autoscientist.create(
        dataset_id=dataset_id,
        model=model,                    # Qwen 3.5 4B: multilingual chat model, small enough for a laptop
        training_method="instruction",  # SFT; DPO would need 12,000 preference pairs
        data_format="chat",             # rows become user/assistant chat turns (the default, set explicitly)
        max_iterations=2,               # 1-5; fewer iterations = fewer credits
        target_win_rate=0.7,            # stop early once the trained model wins 70% vs base
        idempotency_key="saksi-reader-run-1",   # change to -run-2 for a second run
        # No augmentation on run 1: our labels are exact, and augmentation costs extra credits.
    )
    print("run_id:", run.id, "status:", run.status, "model:", run.model)


def status(run_id):
    run = client.autoscientist.get(run_id)
    print(json.dumps({"status": run.status, "iterations": f"{run.iterations_completed}/{run.max_iterations}",
                      "best_win_rate": run.best_win_rate, "target": run.target_win_rate,
                      "download_available": run.download_available, "error": run.error}, default=str, indent=2))


def download(run_id):
    run = client.autoscientist.get(run_id)
    if run.status != "succeeded" or not run.download_available:
        raise SystemExit(f"not ready: status={run.status} download_available={run.download_available}")
    with client.autoscientist.with_streaming_response.download(run_id) as r:
        r.stream_to_file(os.path.join(HERE, "best-checkpoint.tgz"))
    print("saved best-checkpoint.tgz  ->  tar xf best-checkpoint.tgz -C saksi-adapter")


if __name__ == "__main__":
    cmd, args = sys.argv[1], sys.argv[2:]
    {"models": models, "upload": upload, "train": train, "status": status, "download": download}[cmd](*args)
