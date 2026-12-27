"""Replay location recovery and its controls using one fixed model run per notice."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter_ns

from harvard_action_location import recover_frame
from harvard_indexed_comparison import compare
from harvard_indexed_evidence import compile_frame
from harvard_indexed_trial import packet
from harvard_scope_evidence import refine_scope


METHODS = {
    "original": "Predicate binding with limited reference",
    "proximity": "Repeated location by proximity",
    "predicate": "Repeated location by action role",
}


def read(path):
    return json.loads(path.read_bytes())


def replay(sources, directory):
    receipts = read(directory / "receipt.json")
    if [row["id"] for row in receipts] != [item["id"] for item in sources["documents"]]:
        raise ValueError("Model receipt differs from the frozen source list")
    runs = []
    for baseline, item in zip(receipts, sources["documents"], strict=True):
        lines, tokens, payload = packet(item)
        if baseline["packet_sha256"] != sha256(payload.encode("utf-8")).hexdigest():
            raise ValueError(f"Frozen model input changed for {item['id']}")
        failed = baseline.get("error") or baseline["exit_code"] != 0
        raw = [] if failed else read(directory / f"{item['id']}_raw.json")["claims"]
        frames = []
        for frame in raw:
            try:
                compiled, reason = compile_frame(item, lines, tokens, frame)
            except (KeyError, TypeError, ValueError) as error:
                compiled, reason = None, f"invalid_frame_{type(error).__name__}"
            frames.append((frame, compiled, reason))
        if [value for _, value, _ in frames if value is not None] != baseline["output"]:
            raise ValueError(f"Archived baseline did not reproduce for {item['id']}")
        for key, name in METHODS.items():
            t0 = perf_counter_ns()
            output, trace = [], []
            for index, (frame, value, reason) in enumerate(frames):
                origin = "baseline"
                if value is None and key != "original" and reason == "unbound_object_or_action":
                    value, reason = recover_frame(item, lines, tokens, frame, policy=key)
                    origin = key
                if value is not None:
                    value = refine_scope(lines, frame, value, method="limited_reference")
                    if value["usable_as_live_update"]:
                        raise ValueError("Offline recovery authorized routing")
                    trace.append({"frame_index": index, "prediction": len(output), "origin": origin})
                    output.append(value)
                else:
                    trace.append({"frame_index": index, "prediction": None, "origin": origin, "reason": reason})
            local_ns = perf_counter_ns() - t0
            common = baseline["preparation_ns"] + baseline["model_ns"] + baseline["verification_ns"]
            runs.append({**baseline, "method": name, "output": output, "recovery_trace": trace,
                         "verification_ns": baseline["verification_ns"] + local_ns,
                         "elapsed_ns": common + local_ns,
                         "shared_model_invocation": baseline["packet_sha256"]})
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--labels", type=Path)
    options = parser.parse_args()
    sources = read(options.sources)
    result = (compare(read(options.input), read(options.labels), sources) if options.labels else
              replay(sources, options.input))
    options.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
