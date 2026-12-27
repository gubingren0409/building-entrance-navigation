"""Replay a frozen indexed-model run under three spatial verification policies."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter_ns

from harvard_indexed_comparison import compare
from harvard_indexed_trial import METHOD, packet
from harvard_scope_evidence import refine_scope


POLICIES = {
    "lexical": "Spatial words with no predicate guard",
    "governed": "Spatial words with direct predicate binding",
    "limited_reference": "Predicate binding with limited reference",
}


def load(path):
    return json.loads(path.read_bytes())


def paired_receipts(sources, directory):
    items = {item["id"]: item for item in sources["documents"]}
    records = load(directory / "receipt.json")
    if [row["id"] for row in records] != list(items):
        raise ValueError("Model receipt does not cover the exact source manifest in source order")
    results = []
    for baseline in records:
        source_id = baseline["id"]
        lines, _, payload = packet(items[source_id])
        if baseline["method"] != METHOD or sha256(payload.encode("utf-8")).hexdigest() != baseline["packet_sha256"]:
            raise ValueError(f"Receipt does not match source packet for {source_id}")
        if baseline.get("error") or baseline.get("exit_code") != 0:
            if baseline["output"]:
                raise ValueError(f"Failed model receipt contains output for {source_id}")
            raw = []
        else:
            raw = load(directory / f"{source_id}_raw.json")["claims"]
        rejected = [row["candidate"] for row in baseline["rejected"]]
        frames = []
        for frame in raw:
            if frame in rejected:
                rejected.remove(frame)
            else:
                frames.append(frame)
        if rejected or len(frames) != len(baseline["output"]):
            raise ValueError(f"Frame count differs from archived receipt for {source_id}")
        pairs = list(zip(frames, baseline["output"], strict=True))
        results.append(baseline)
        for policy, name in POLICIES.items():
            start = perf_counter_ns()
            output = [refine_scope(lines, frame, claim, method=policy) for frame, claim in pairs]
            refinement_ns = perf_counter_ns() - start
            for after, (_, before) in zip(output, pairs, strict=True):
                preserved = before.keys() - {"scope", "target", "side", "anchors"}
                if any(after[key] != before[key] for key in preserved) or after["usable_as_live_update"]:
                    raise ValueError("Spatial refinement changed a retained field or authorized routing")
            results.append({**baseline, "method": name, "output": output,
                            "refinement_ns": refinement_ns,
                            "verification_ns": baseline["verification_ns"] + refinement_ns,
                            "elapsed_ns": baseline["elapsed_ns"] + refinement_ns,
                            "shared_model_invocation": baseline["packet_sha256"]})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--labels", type=Path)
    options = parser.parse_args()
    sources = load(options.sources)
    result = (compare(load(options.run), load(options.labels), sources) if options.labels else
              paired_receipts(sources, options.run))
    options.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
