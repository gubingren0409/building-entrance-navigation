"""Capture one extraction per notice, then freeze the two compiler outputs."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
import shutil
from time import perf_counter_ns

from harvard_calendar_context import compile_with_calendar_context, enriched_packet
from harvard_calendar_context_trial import enriched_call, read, write
from harvard_clock_role import compile_clock_frame
from harvard_field_scoring import canonical
from harvard_indexed_comparison import compare
from harvard_indexed_trial import PROMPT, SCHEMA


METHODS = ("Shared calendar compiler", "Shared calendar compiler with clock ownership")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def collect(sources, stage, workers):
    executable = shutil.which("codex")
    if not executable:
        raise RuntimeError("Codex CLI is unavailable")
    documents = sources["documents"]
    ids = [item["id"] for item in documents]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"[A-Za-z0-9_-]+", key) for key in ids):
        raise ValueError("Invalid or duplicate source IDs")
    stage.mkdir(exist_ok=False)
    schema = stage / "schema.json"
    write(schema, SCHEMA)
    (stage / "prompt.txt").write_text(PROMPT, encoding="utf-8")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = list(pool.map(lambda item: enriched_call(item, stage, schema, executable), documents))
    write(stage / "receipt.json", records)


def replay(sources, stage):
    records = read(stage / "receipt.json")
    docs = sources["documents"]
    if [doc["id"] for doc in docs] != [row["id"] for row in records]:
        raise ValueError("Source and model receipt IDs differ")
    rows = []
    for item, record in zip(docs, records, strict=True):
        lines, legacy, broad, admissible, _, packet = enriched_packet(item)
        key = item["id"]
        if not (digest(stage / f"{key}_packet.json") == record["packet_sha256"] == sha256(packet.encode()).hexdigest()):
            raise ValueError(f"Source evidence packet differs for {key}")
        failed = record.get("error") or record.get("exit_code") != 0
        raw_file = stage / f"{key}_raw.json"
        raw = [] if failed else read(raw_file)["claims"]
        for method in METHODS:
            output, rejected = [], []
            begin = perf_counter_ns()
            for frame in raw:
                try:
                    args = (item, lines, legacy, broad, admissible, frame)
                    value, reason = (compile_with_calendar_context(*args, "supported") if method == METHODS[0]
                                     else compile_clock_frame(*args))
                except (KeyError, TypeError, ValueError) as error:
                    value, reason = None, f"invalid_frame_{type(error).__name__}"
                if value is None:
                    rejected.append({"candidate": frame, "reason": reason})
                else:
                    if value["usable_as_live_update"]:
                        raise ValueError("An offline compiler result tried to authorize navigation")
                    output.append(value)
            compiler_ns = perf_counter_ns() - begin
            rows.append({**record, "method": method, "output": output, "rejected": rejected,
                         "raw_sha256": None if failed else digest(raw_file), "verification_ns": compiler_ns,
                         "elapsed_ns": record["preparation_ns"] + record["model_ns"] + compiler_ns})
    return rows


def assess(sources, runs, labels):
    results = compare(runs, labels, sources)
    refs = {(doc["id"], value.get("id", index)): canonical(value, reference=True)
            for doc in labels["documents"] for index, value in enumerate(doc["claims"])}
    rows = {(run["method"], run["id"]): run for run in runs}
    fields = ("known", "correct", "wrong", "missing", "unpaired_known", "required_unknown",
              "overclaimed_unknown", "unpaired_unknown")
    totals = {name: Counter(dict.fromkeys(fields, 0)) for name in METHODS}
    endpoints = []
    for pair in results["exact"]["pairs"]:
        method, source = pair["method"], pair["source"]
        ref = refs[(source, pair["reference"])]
        pred = None if pair["prediction"] is None else rows[(method, source)]["output"][pair["prediction"]]
        for field in ("start", "end"):
            expected = ref.get(field)
            actual = pred.get(field) if pred is not None else None
            counter = totals[method]
            if expected is not None:
                counter["known"] += 1
                key = ("unpaired_known" if pred is None else "missing" if actual is None
                       else "correct" if expected == actual else "wrong")
            elif field in ref.get("required_unknown", []):
                counter["required_unknown"] += 1
                key = "unpaired_unknown" if pred is None else "overclaimed_unknown" if actual is not None else None
            else:
                continue
            if key:
                counter[key] += 1
            endpoints.append({"source": source, "reference": pair["reference"], "method": method,
                              "field": field, "expected": expected, "actual": actual, "outcome": key})
    before = {(r["source"], r["reference"], r["field"]) for r in endpoints
              if r["method"] == METHODS[0] and r["outcome"] == "correct"}
    after = {(r["source"], r["reference"], r["field"]) for r in endpoints
             if r["method"] == METHODS[1] and r["outcome"] == "correct"}
    flags = [run["id"] for run in runs if run["method"] == METHODS[1] and
             any("clock_role" in frame for frame in run["output"])]
    return {**results, "endpoints": totals, "endpoint_values": endpoints, "lost_correct": sorted(before - after),
            "gained_correct": sorted(after - before), "notices_requiring_clock_review": flags}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--score", type=Path)
    args = parser.parse_args()
    sources = read(args.sources)
    model = args.output / "shared_model"
    predictions = args.output / "predictions.json"
    freeze = args.output / "prediction_freeze.json"
    if args.score:
        recorded = read(freeze)
        if recorded["predictions_sha256"] != digest(predictions) or recorded["sources_sha256"] != digest(args.sources):
            raise ValueError("Predictions or sources changed after the blind freeze")
        results = assess(sources, read(predictions), read(args.score))
        write(args.output / "blind_scores.json", results)
        print(results["exact"]["summary"], results["endpoints"], results["lost_correct"])
        return
    if predictions.exists() or freeze.exists():
        raise ValueError("The predictions already exist and must remain frozen")
    if args.collect:
        collect(sources, model, args.workers)
    write(predictions, replay(sources, model))
    write(freeze, {"predictions_sha256": digest(predictions), "sources_sha256": digest(args.sources),
                   "receipt_sha256": digest(model / "receipt.json"), "notice_count": len(sources["documents"])})
    print(read(freeze))


if __name__ == "__main__":
    main()
