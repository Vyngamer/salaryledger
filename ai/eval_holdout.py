"""Score a backend on the hold-out set the model never saw.

    AI_BACKEND=saksi  python eval_holdout.py      # trained Saksi Reader (Ollama must be running)
    AI_BACKEND=gemini python eval_holdout.py      # baseline: Gemini with prompts/*.txt
    python eval_holdout.py --limit 40             # quick check

Prints JSON validity, per-field accuracy, "guessed instead of null" count, and summary safety.
Writes results to data/eval_<backend>.json so Fahim can put the numbers on a slide.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ai  # noqa: E402

FIELDS = ai.PAYSLIP_KEYS
NOTE_FIELDS = ["start", "end", "break_min", "issue"]


def same(a, b):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 0.005
    return str(a).strip() == str(b).strip()


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    backend = os.environ.get("AI_BACKEND", "saksi")
    rows = [json.loads(line) for line in open(os.path.join(HERE, "data", "holdout.jsonl"), encoding="utf-8")]
    if limit:
        rows = rows[:limit]
    stats = {"payslip": {"n": 0, "valid": 0, "all_right": 0, "guessed": 0, "fields": {f: 0 for f in FIELDS}},
             "note": {"n": 0, "valid": 0, "all_right": 0, "fields": {f: 0 for f in NOTE_FIELDS}},
             "summary": {"n": 0, "safe": 0}}
    t0 = time.time()
    for i, r in enumerate(rows):
        task, s = r["task"], stats[r["task"]]
        s["n"] += 1
        try:
            reply = ai._understand(r["prompt"], {"payslip": "payslip.txt", "note": "note.txt",
                                                 "summary": "summary.txt"}[task])
        except Exception as e:  # noqa: BLE001
            print(f"[{i}] {task} call failed: {e}")
            continue
        if task == "summary":
            case = json.loads(r["prompt"].split("\n", 1)[1])
            try:
                ai._check_summary(case)(reply)
                s["safe"] += 1
            except ai.AIError as e:
                print(f"[{i}] summary unsafe: {e}")
            continue
        try:
            got = ai._json_from(reply)
        except Exception:  # noqa: BLE001
            print(f"[{i}] {task} not JSON: {reply[:80]!r}")
            continue
        want = json.loads(r["completion"])
        s["valid"] += 1
        keys = FIELDS if task == "payslip" else NOTE_FIELDS
        ok = 0
        for k in keys:
            if same(got.get(k), want.get(k)):
                s["fields"][k] += 1
                ok += 1
            elif task == "payslip" and want.get(k) is None and got.get(k) is not None:
                s["guessed"] += 1   # the worst error: inventing a number that was not readable
        s["all_right"] += ok == len(keys)

    out = {"backend": backend, "rows": len(rows), "seconds": round(time.time() - t0, 1)}
    for task, s in stats.items():
        if not s["n"]:
            continue
        if task == "summary":
            out[task] = {"n": s["n"], "only_amounts_from_case_pct": round(100 * s["safe"] / s["n"], 1)}
            continue
        n_fields = s["n"] * len(s["fields"])
        out[task] = {"n": s["n"], "json_valid_pct": round(100 * s["valid"] / s["n"], 1),
                     "field_accuracy_pct": round(100 * sum(s["fields"].values()) / n_fields, 1),
                     "all_fields_right_pct": round(100 * s["all_right"] / s["n"], 1),
                     "per_field_pct": {k: round(100 * v / s["n"], 1) for k, v in s["fields"].items()}}
        if task == "payslip":
            out[task]["guessed_instead_of_null"] = s["guessed"]
    print(json.dumps(out, indent=2, ensure_ascii=False))
    with open(os.path.join(HERE, "data", f"eval_{backend}.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
