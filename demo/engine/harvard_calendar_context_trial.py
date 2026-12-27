"""Compare frozen calendar packets and replay all controls before reading labels."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
from time import perf_counter_ns

from harvard_calendar_context import compile_with_calendar_context, enriched_packet
from harvard_field_scoring import canonical
from harvard_indexed_comparison import compare
from harvard_indexed_trial import MODEL, PROMPT, SCHEMA, packet, run


BASELINE = "Original indexed dates"
METHODS = {
    "legacy": "Shared extraction with original dates",
    "broad": "Shared extraction with document year",
    "supported": "Shared extraction with verified calendar context",
}


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def enriched_call(item, stage, schema, executable):
    key = item["id"]
    start = perf_counter_ns()
    _, _, _, _, candidates, payload = enriched_packet(item)
    prepared = perf_counter_ns()
    (stage / f"{key}_packet.json").write_text(payload, encoding="utf-8")
    write(stage / f"{key}_calendar_candidates.json", candidates)
    raw_output = stage / f"{key}_raw.json"
    command = [executable, "exec", "--model", MODEL, "-c", 'model_reasoning_effort="high"',
               "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
               "--output-schema", str(schema), "--output-last-message", str(raw_output), "-"]
    receipt = {"id": key, "url": item["url"], "model": MODEL, "effort": "high",
               "input_sha256": sha256(item["text"].encode("utf-8")).hexdigest(),
               "packet_sha256": sha256(payload.encode("utf-8")).hexdigest(), "preparation_ns": prepared - start}
    launched = perf_counter_ns()
    try:
        with (stage / f"{key}.log").open("wb") as log:
            completed = subprocess.run(command, cwd=stage, input=(PROMPT + "\nSource evidence packet\n" + payload).encode("utf-8"),
                                       stdout=log, stderr=log, timeout=210, check=False)
        receipt["exit_code"] = completed.returncode
        if completed.returncode == 0:
            receipt["frames"] = len(read(raw_output)["claims"])
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        receipt["error"] = type(error).__name__
    receipt["model_ns"] = perf_counter_ns() - launched
    return receipt


def collect(sources, directory, workers):
    executable = shutil.which("codex")
    if not executable:
        raise RuntimeError("Codex CLI is unavailable")
    ids = [item["id"] for item in sources["documents"]]
    if len(ids) != len(set(ids)) or not all(re.fullmatch(r"[A-Za-z0-9_-]+", key) for key in ids):
        raise ValueError("Invalid or duplicate source IDs")
    directory.mkdir(parents=True, exist_ok=False)
    schema = directory / "schema.json"
    write(schema, SCHEMA)
    (directory / "prompt.txt").write_text(PROMPT, encoding="utf-8")
    original, enriched = directory / "original", directory / "enriched"
    original.mkdir()
    enriched.mkdir()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        original_calls, enriched_calls = [], []
        for item in sources["documents"]:
            original_calls.append(pool.submit(run, item, original, schema, executable, "high"))
            enriched_calls.append(pool.submit(enriched_call, item, enriched, schema, executable))
        write(original / "receipt.json", [future.result() for future in original_calls])
        write(enriched / "receipt.json", [future.result() for future in enriched_calls])


def replay(sources, directory):
    original, enriched = directory / "original", directory / "enriched"
    definitions = sources["documents"]
    baseline = read(original / "receipt.json")
    supplemented = read(enriched / "receipt.json")
    ids = [item["id"] for item in definitions]
    if any([record["id"] for record in arm] != ids for arm in (baseline, supplemented)):
        raise ValueError("Input manifests and model receipts disagree")
    result = []
    for item, before, run_record in zip(definitions, baseline, supplemented, strict=True):
        lines, legacy, broad, admissible, proposals, rebuilt = enriched_packet(item)
        for payload, row in ((packet(item)[2], before), (rebuilt, run_record)):
            if row["packet_sha256"] != sha256(payload.encode("utf-8")).hexdigest():
                raise ValueError(f"Recipe did not reproduce the frozen packet for {item['id']}")
        result.append({**before, "method": BASELINE})
        failed = run_record.get("error") or run_record.get("exit_code") != 0
        raw = [] if failed else read(enriched / f"{item['id']}_raw.json")["claims"]
        for policy, method in METHODS.items():
            outputs, rejected = [], []
            start = perf_counter_ns()
            for frame in raw:
                try:
                    value, reason = compile_with_calendar_context(item, lines, legacy, broad, admissible, frame, policy)
                except (KeyError, TypeError, ValueError) as error:
                    value, reason = None, f"invalid_frame_{type(error).__name__}"
                if value is not None:
                    if value["usable_as_live_update"]:
                        raise ValueError("Calendar study attempted to authorize live navigation")
                    outputs.append(value)
                else:
                    rejected.append({"candidate": frame, "reason": reason})
            elapsed = perf_counter_ns() - start
            result.append({**run_record, "method": method, "output": outputs, "rejected": rejected,
                           "elapsed_ns": run_record["preparation_ns"] + run_record["model_ns"] + elapsed,
                           "verification_ns": elapsed, "calendar_proposals": proposals})
    return result


def endpoint_breakdown(scores, runs, references):
    outputs = {(row["method"], row["id"]): row["output"] for row in runs}
    truth = {(row["id"], claim.get("id", index)): canonical(claim, reference=True)
             for row in references["documents"] for index, claim in enumerate(row["claims"])}
    by_method = {method: {key: 0 for key in ("known", "correct", "wrong", "missing", "unpaired_known",
                                            "required_unknown", "overclaimed_unknown", "unpaired_unknown")}
                 for method in dict.fromkeys((BASELINE, *METHODS.values()))}
    for entry in scores["exact"]["pairs"]:
        ref = truth[(entry["source"], entry["reference"])]
        output = outputs[(entry["method"], entry["source"])]
        row = canonical(output[entry["prediction"]]) if entry["prediction"] is not None else None
        audit = by_method[entry["method"]]
        for field in ("start", "end"):
            if ref.get(field) is not None:
                audit["known"] += 1
                outcome = ("unpaired_known" if row is None else "missing" if row[field] is None else
                           "correct" if row[field] == ref[field] else "wrong")
                audit[outcome] += 1
            elif field in ref.get("required_unknown", []):
                audit["required_unknown"] += 1
                if row is None:
                    audit["unpaired_unknown"] += 1
                elif row[field] is not None:
                    audit["overclaimed_unknown"] += 1
    return by_method


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("input", type=Path)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--labels", type=Path)
    arguments = parser.parse_args()
    sources = read(arguments.sources)
    if arguments.collect:
        collect(sources, arguments.input.resolve(), arguments.workers)
    elif arguments.labels:
        runs, labels = read(arguments.input), read(arguments.labels)
        scores = compare(runs, labels, sources)
        scores["endpoints"] = endpoint_breakdown(scores, runs, labels)
        write(arguments.output, scores)
    else:
        write(arguments.output, replay(sources, arguments.input))


if __name__ == "__main__":
    main()
