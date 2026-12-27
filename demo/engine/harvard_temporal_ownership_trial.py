"""Compare time verification arms using the same archived model output."""
import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import json
from time import perf_counter_ns

from harvard_field_scoring import canonical
from harvard_indexed_comparison import compare
from harvard_indexed_evidence import compile_frame
from harvard_indexed_ownership_check import MUTATIONS
from harvard_indexed_trial import METHOD, packet
from harvard_temporal_ownership import compile_owned_frame


CONFLICTS = "Indexed evidence with conflicting owners withheld"
EXPLICIT = "Indexed evidence with explicit ownership only"


def json_file(path):
    return json.loads(path.read_bytes())


def paired_receipts(sources, directory):
    source_by_id = {item["id"]: item for item in sources["documents"]}
    records = json_file(directory / "receipt.json")
    if {row["id"] for row in records} != set(source_by_id) or len(records) != len(source_by_id):
        raise ValueError("Model receipt does not cover the exact source manifest")
    matched = []
    for baseline in records:
        item = source_by_id[baseline["id"]]
        lines, tokens, text = packet(item)
        if sha256(text.encode("utf-8")).hexdigest() != baseline["packet_sha256"]:
            raise ValueError(f"Input packet changed for {item['id']}")
        failed = baseline.get("error") or baseline.get("exit_code") != 0
        raw = [] if failed else json_file(directory / (item["id"] + "_raw.json"))["claims"]
        known_frames = []
        for frame in raw:
            try:
                value, _ = compile_frame(item, lines, tokens, frame)
            except (KeyError, TypeError, ValueError):
                continue
            if value is not None:
                known_frames.append((frame, value))
        if [value for _, value in known_frames] != baseline["output"]:
            raise ValueError(f"Rebuilt baseline differs from the model receipt for {item['id']}")
        matched.append(baseline)
        for strict, method in ((False, CONFLICTS), (True, EXPLICIT)):
            start = perf_counter_ns()
            output = [compile_owned_frame(item, lines, tokens, frame, explicit_only=strict)[0]
                      for frame, _ in known_frames]
            local_ns = perf_counter_ns() - start
            if any(row is None or row["usable_as_live_update"] for row in output):
                raise ValueError("Timing verification changed the offline object set")
            cost = baseline["preparation_ns"] + baseline["model_ns"] + local_ns
            matched.append({**baseline, "method": method, "output": output, "verification_ns": local_ns,
                            "elapsed_ns": cost, "shared_model_invocation": baseline["packet_sha256"]})
    return matched


def endpoint_score(records, labels, exact):
    """Fix endpoint comparisons to the baseline's object pairing."""
    reference = {(doc["id"], claim.get("id", i)): canonical(claim, reference=True)
                 for doc in labels["documents"] for i, claim in enumerate(doc["claims"])}
    pairs = [entry for entry in exact["pairs"] if entry["method"] == METHOD]
    outputs = {(row["id"], row["method"]): row["output"] for row in records}
    methods = list(dict.fromkeys(row["method"] for row in records))
    summary = {}
    changes = []
    for method in methods:
        counts = defaultdict(int)
        for pair in pairs:
            source, index = pair["source"], pair["prediction"]
            gold = reference[(source, pair["reference"])]
            shadow = outputs[source, method]
            prediction = canonical(shadow[index]) if index is not None else {}
            for key in ("start", "end"):
                if gold[key] is not None:
                    counts["known_reference_endpoints"] += 1
                    guess = prediction.get(key)
                    kind = ("unpaired_object" if index is None else "missing" if guess is None else
                            "correct" if guess == gold[key] else "incorrect_concrete_value")
                    counts[kind] += 1
                    if method != METHOD and index is not None and guess != outputs[source, METHOD][index].get(key):
                        changes.append({"source": source, "method": method, "reference": pair["reference"],
                                        "endpoint": key, "expected": gold[key], "found": guess, "classification": kind})
                elif key in gold.get("required_unknown", []):
                    counts["required_unknown_endpoints"] += 1
                    counts["filled_required_unknown"] += int(prediction.get(key) is not None)
        summary[method] = {key: counts[key] for key in ("known_reference_endpoints", "unpaired_object", "missing",
                                                        "correct", "incorrect_concrete_value",
                                                        "required_unknown_endpoints", "filled_required_unknown")}
    return {"baseline_object_assignment": METHOD, "summary": summary, "changed_known_endpoints": changes}


def ownership_mutations(evidence):
    sources = json_file(evidence / "fifth_confirmation_sealed" / "source_units.json")
    lookup = {entry["id"]: entry for entry in sources["documents"]}
    run = evidence / "fifth_confirmation_indexed" / "indexed"
    results = []
    for key, index, mutations, category in MUTATIONS:
        item = lookup[key]
        lines, tokens, _ = packet(item)
        frame = json_file(run / f"{key}_raw.json")["claims"][index]
        alternate = dict(frame)
        for field, value in mutations.items():
            kind = "date" if field.endswith("_date") else "clock"
            alternate[field], = [token_id for token_id, token in tokens.items()
                                 if token["kind"] == kind and token["value"] == value]
        for method, compiler in ((METHOD, compile_frame), (CONFLICTS, compile_owned_frame),
                                 (EXPLICIT, lambda *args: compile_owned_frame(*args, explicit_only=True))):
            result, _ = compiler(item, lines, tokens, alternate)
            observed, _ = compiler(item, lines, tokens, frame)
            before, _ = compile_frame(item, lines, tokens, frame)
            accepted = result and all(result["anchors"].get(field, {}).get("id") == alternate[field]
                                      for field in mutations)
            results.append({"source": key, "frame_index": index, "method": method, "category": category,
                            "retains_all_wrong_token_ids": bool(accepted),
                            "unchanged_original_time": all(observed[field] == before[field] for field in ("start", "end")),
                            "mutated_start": result["start"], "mutated_end": result["end"]})
    return {"scope": "Counterfactual replacements in previously opened material.", "cases": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("model_run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--development-fifth", type=Path)
    args = parser.parse_args()
    if args.development_fifth:
        result = ownership_mutations(args.development_fifth)
    else:
        sources = json_file(args.sources)
        if args.labels:
            records = json_file(args.model_run)
            labels = json_file(args.labels)
            result = compare(records, labels, sources)
            result["endpoint_diagnostic"] = endpoint_score(records, labels, result["exact"])
        else:
            result = paired_receipts(sources, args.model_run)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
