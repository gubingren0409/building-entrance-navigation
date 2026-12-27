"""Compare two scope predicates on shared source text and frozen model frames."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

from harvard_bound_restrictions import compile_bound_restriction
from harvard_calendar_context import enriched_packet
from harvard_calendar_context_trial import read, write
from harvard_clock_role_trial import collect, digest
from harvard_field_scoring import canonical
from harvard_indexed_comparison import compare


METHODS = {"Stage-13 literal baseline": (False, False), "Range only": (True, False),
           "Permission only": (False, True), "Range and permission": (True, True)}
FIELDS = ("segment", "permission")
MUTABLE = {*FIELDS, "anchors", "uncertainty", "bound_evidence"}


def implementation_receipt():
    root = Path(__file__).resolve().parent
    return {name: digest(root / name) for name in ("harvard_bound_restrictions.py", Path(__file__).name,
                                                   "harvard_literal_atoms.py", "harvard_indexed_evidence.py",
                                                   "harvard_calendar_context.py", "harvard_field_scoring.py",
                                                   "harvard_indexed_comparison.py")}


def replay(sources, folder):
    docs = sources["documents"]
    receipts = read(folder / "receipt.json")
    if [doc["id"] for doc in docs] != [row["id"] for row in receipts]:
        raise ValueError("Shared model inputs and receipt order disagree")
    runs = []
    for item, receipt in zip(docs, receipts, strict=True):
        key = item["id"]
        lines, legacy, broad, supported, _, packet = enriched_packet(item)
        if (receipt["input_sha256"] != sha256(item["text"].encode()).hexdigest()
                or receipt["packet_sha256"] != digest(folder / f"{key}_packet.json")
                or receipt["packet_sha256"] != sha256(packet.encode()).hexdigest()):
            raise ValueError(f"Frozen model input differs for {key}")
        raw_path = folder / f"{key}_raw.json"
        failure = receipt.get("error") or receipt["exit_code"] != 0
        frames = [] if failure else read(raw_path)["claims"]
        core = None
        for method, (ranges, exceptions) in METHODS.items():
            output, indices, rejected = [], [], []
            t0 = perf_counter_ns()
            for i, frame in enumerate(frames):
                try:
                    row, error = compile_bound_restriction(item, lines, legacy, broad, supported, frame, frames,
                                                           ranges=ranges, exceptions=exceptions)
                except (KeyError, TypeError, ValueError) as invalid:
                    row, error = None, f"invalid_frame_{type(invalid).__name__}"
                if row is None:
                    rejected.append({"frame": i, "reason": error})
                    continue
                if row["usable_as_live_update"]:
                    raise ValueError("An advisory scope binding tried to authorize a graph update")
                output.append(row)
                indices.append(i)
            elapsed = perf_counter_ns() - t0
            immutable = [(i, {k: v for k, v in row.items() if k not in MUTABLE})
                         for i, row in zip(indices, output, strict=True)]
            state = (immutable, rejected)
            if core is None:
                core = state
            elif state != core:
                raise ValueError(f"A scope predicate changed the accepted claims or unrelated fields for {key}")
            runs.append({**receipt, "method": method, "output": output, "frame_indices": indices,
                         "rejected": rejected, "raw_sha256": None if failure else digest(raw_path),
                         "verification_ns": elapsed, "elapsed_ns": receipt["preparation_ns"] + receipt["model_ns"] + elapsed})
    return runs


def score(sources, runs, labels):
    report = compare(runs, labels, sources)
    by_run = {(row["method"], row["id"]): row for row in runs}
    gold = {(doc["id"], row.get("id", i)): canonical(row, reference=True)
            for doc in labels["documents"] for i, row in enumerate(doc["claims"])}
    pairs = {(p["method"], p["source"], p["prediction"]): p["reference"]
             for p in report["exact"]["pairs"] if p["prediction"] is not None}
    count_fields = ("reference_known", "correct", "missing", "incorrect", "unpaired_reference",
                    "new_correct", "new_incorrect", "new_unpaired")
    coverage = {name: {field: Counter(dict.fromkeys(count_fields, 0)) for field in FIELDS} for name in METHODS}
    for pair in report["exact"]["pairs"]:
        key = pair["source"], pair["reference"]
        record = by_run[(pair["method"], key[0])]
        p = canonical(record["output"][pair["prediction"]]) if pair["prediction"] is not None else None
        for field in FIELDS:
            wanted = gold[key].get(field)
            if not wanted:
                continue
            tally = coverage[pair["method"]][field]
            tally["reference_known"] += 1
            category = ("unpaired_reference" if p is None else "missing" if not p.get(field)
                        else "correct" if p[field] == wanted else "incorrect")
            tally[category] += 1
    changes = []
    baseline = next(iter(METHODS))
    for (method, source), run in by_run.items():
        comparison = by_run[(baseline, source)]
        if (run["raw_sha256"], run["packet_sha256"]) != (comparison["raw_sha256"], comparison["packet_sha256"]):
            raise ValueError("Arms disagree on model input or output")
        for i, prediction in enumerate(run["output"]):
            for field, support in prediction.get("bound_evidence", {}).items():
                ref_id = pairs.get((method, source, i))
                expected = gold[(source, ref_id)].get(field) if ref_id is not None else None
                actual = canonical(prediction).get(field)
                kind = "new_unpaired" if ref_id is None else "new_correct" if actual == expected else "new_incorrect"
                coverage[method][field][kind] += 1
                changes.append({"method": method, "source": source, "frame": run["frame_indices"][i],
                                "field": field, "predicted": actual, "expected": expected,
                                "classification": kind, "evidence": support})
    return {**report, "field_coverage": coverage, "changed_bindings": changes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous-shared", type=Path, help="Use an existing openly available or frozen frame bundle")
    parser.add_argument("--score", type=Path, help="Label file after independent release")
    parser.add_argument("--label-sha256", help="Expected hash from the independent seal")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    sources = args.sources.resolve()
    output = args.output.resolve()
    docs = read(sources)
    predictions = output / "predictions.json"
    freeze = output / "prediction_freeze.json"
    implementation = implementation_receipt()
    if args.score:
        proof = read(freeze)
        if (proof["prediction_sha256"] != digest(predictions) or proof["sources_sha256"] != digest(sources)
                or proof["implementation"] != implementation):
            raise ValueError("Code, inputs or predictions changed after freeze")
        if args.label_sha256 is None or digest(args.score) != args.label_sha256:
            raise ValueError("Labels must match the explicitly supplied reference hash")
        scores = score(docs, read(predictions), read(args.score))
        write(output / "scores.json", scores)
        print(scores["exact"]["summary"], scores["changed_bindings"])
        return
    if predictions.exists() or freeze.exists():
        raise ValueError("Refusing to overwrite an existing prediction freeze")
    output.mkdir(parents=True, exist_ok=True)
    raw = args.previous_shared.resolve() if args.previous_shared else output / "shared_model"
    if not args.previous_shared:
        collect(docs, raw, args.workers)
    write(predictions, replay(docs, raw))
    proof = {"predicted_utc": datetime.now(timezone.utc).isoformat(), "prediction_sha256": digest(predictions),
             "sources_sha256": digest(sources), "model_receipt_sha256": digest(raw / "receipt.json"),
             "implementation": implementation}
    write(freeze, proof)
    print(proof)


if __name__ == "__main__":
    main()
