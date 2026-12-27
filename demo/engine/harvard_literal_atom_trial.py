"""Hold extraction fixed while comparing literal field verification."""
import argparse
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

from harvard_calendar_context import compile_with_calendar_context, enriched_packet
from harvard_calendar_context_trial import read, write
from harvard_clock_role_trial import collect, digest
from harvard_indexed_comparison import compare
from harvard_literal_atoms import compile_atoms


METHODS = ("Shared literal verifier", "Shared literal verifier plus bounded atoms")


def replay(sources, stage):
    records = read(stage / "receipt.json")
    docs = sources["documents"]
    if [row["id"] for row in records] != [doc["id"] for doc in docs]:
        raise ValueError("Receipt IDs differ from the sealed source inputs")
    runs = []
    for item, receipt in zip(docs, records, strict=True):
        lines, legacy, broad, supported, _, packet = enriched_packet(item)
        key = item["id"]
        if not (digest(stage / f"{key}_packet.json") == receipt["packet_sha256"] == sha256(packet.encode()).hexdigest()
                and sha256(item["text"].encode()).hexdigest() == receipt["input_sha256"]):
            raise ValueError(f"Source evidence changed for {key}")
        raw = stage / f"{key}_raw.json"
        failed = receipt.get("error") or receipt["exit_code"] != 0
        frames = read(raw)["claims"] if not failed else []
        for method in METHODS:
            t0 = perf_counter_ns()
            rows, frame_indices, rejected = [], [], []
            for i, frame in enumerate(frames):
                try:
                    args = item, lines, legacy, broad, supported, frame
                    row, reason = compile_atoms(*args) if method == METHODS[1] else compile_with_calendar_context(*args, "supported")
                except (KeyError, TypeError, ValueError) as error:
                    row, reason = None, f"invalid_frame_{type(error).__name__}"
                if row is None:
                    rejected.append({"frame": i, "reason": reason})
                else:
                    if row["usable_as_live_update"]:
                        raise ValueError("Offline atom verifier produced an authorized graph event")
                    rows.append(row)
                    frame_indices.append(i)
            spent = perf_counter_ns() - t0
            runs.append({**receipt, "method": method, "raw_sha256": None if failed else digest(raw),
                         "output": rows, "frame_indices": frame_indices, "rejected": rejected, "verification_ns": spent,
                         "elapsed_ns": receipt["preparation_ns"] + receipt["model_ns"] + spent})
    return runs


def assess(sources, runs, labels):
    summaries = compare(runs, labels, sources)
    changes = []
    by_key = {(row["method"], row["id"]): row for row in runs}
    for doc in sources["documents"]:
        key = doc["id"]
        before, after = (by_key[(method, key)] for method in METHODS)
        if (before["raw_sha256"], before["packet_sha256"]) != (after["raw_sha256"], after["packet_sha256"]):
            raise ValueError("Arms do not share the same model inputs and frames")
        before_rows = dict(zip(before["frame_indices"], before["output"], strict=True))
        for i, output in zip(after["frame_indices"], after["output"], strict=True):
            if not output.get("literal_atoms"):
                continue
            previous = before_rows[i]
            for field, evidence in output["literal_atoms"].items():
                field = "segment" if field == "bounds" else field
                changes.append({"source": key, "frame": i, "field": field, "before": previous[field], "after": output[field],
                                "evidence": evidence})
            assert {k: output[k] for k in ("start", "end", "action", "target", "scope")} == {
                k: previous[k] for k in ("start", "end", "action", "target", "scope")}
    return {**summaries, "changed_atoms": changes}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    source, output = args.sources.resolve(), args.output.resolve()
    inputs = read(source)
    prediction = output / "predictions.json"
    freeze = output / "prediction_freeze.json"
    if args.score:
        frozen = read(freeze)
        if frozen["prediction_sha256"] != digest(prediction) or frozen["sources_sha256"] != digest(source):
            raise ValueError("Frozen prediction or source changed")
        scores = assess(inputs, read(prediction), read(args.score))
        write(output / "blind_scores.json", scores)
        print(scores["exact"]["summary"], scores["changed_atoms"])
    else:
        if prediction.exists() or freeze.exists():
            raise ValueError("Refusing to replace frozen predictions")
        output.mkdir(parents=True, exist_ok=True)
        folder = output / "shared_model"
        collect(inputs, folder, args.workers)
        write(prediction, replay(inputs, folder))
        report = {"prediction_sha256": digest(prediction), "sources_sha256": digest(source),
                  "model_receipt_sha256": digest(folder / "receipt.json")}
        write(freeze, report)
        print(report)
