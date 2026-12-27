"""Compare the same model and prompt with the original and block-derived date indices."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
from time import perf_counter_ns

from harvard_block_dates import compile_supplied_frame, source_blocks, supplied_packet
from harvard_calendar_context import compile_with_calendar_context, enriched_packet
from harvard_calendar_context_trial import read, write
from harvard_field_scoring import canonical
from harvard_indexed_comparison import compare
from harvard_indexed_trial import MODEL, PROMPT, SCHEMA


CONTROL, SUPPLIED = "Original date supply", "Verified notice-block date supply"
METHODS = {"control": CONTROL, "supplied": SUPPLIED}


def manifest(path):
    records = read(path)["documents"]
    by_id = {record["id"]: record for record in records}
    if len(records) != len(by_id):
        raise ValueError("Duplicate archived response IDs")
    return by_id


def prepare(item, arm, source, folder):
    if arm == "control":
        lines, legacy, choices, admitted, _, payload = enriched_packet(item)
        return lines, legacy, choices, admitted, [], {}, [], payload
    blocks, structure = source_blocks(item, source, folder)
    lines, legacy, choices, admitted, evidence, _, payload = supplied_packet(item, blocks)
    return lines, legacy, choices, admitted, evidence, structure, blocks, payload


def call(item, arm, source, archive_folder, target_folder, schema, executable):
    key = item["id"]
    start = perf_counter_ns()
    _, _, _, _, evidence, structure, _, payload = prepare(item, arm, source, archive_folder)
    ready = perf_counter_ns()
    (target_folder / f"{key}_packet.json").write_text(payload, encoding="utf-8")
    write(target_folder / f"{key}_block_evidence.json", {"structure": structure, "candidates": evidence})
    raw = target_folder / f"{key}_raw.json"
    cmd = [executable, "exec", "--model", MODEL, "-c", 'model_reasoning_effort="high"',
           "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--output-schema", str(schema),
           "--output-last-message", str(raw), "-"]
    receipt = {"id": key, "url": item["url"], "model": MODEL, "effort": "high",
               "input_sha256": sha256(item["text"].encode("utf-8")).hexdigest(),
               "packet_sha256": sha256(payload.encode("utf-8")).hexdigest(), "preparation_ns": ready - start}
    launched = perf_counter_ns()
    try:
        with (target_folder / f"{key}.log").open("wb") as log:
            result = subprocess.run(cmd, cwd=target_folder, input=(PROMPT + "\nSource evidence packet\n" + payload).encode("utf-8"),
                                    stdout=log, stderr=log, timeout=210, check=False)
        receipt["exit_code"] = result.returncode
        if result.returncode == 0:
            receipt["frames"] = len(read(raw)["claims"])
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
        receipt["error"] = type(error).__name__
    receipt["model_ns"] = perf_counter_ns() - launched
    return receipt


def collect(sources, directory, structure, workers):
    exe = shutil.which("codex")
    if not exe:
        raise RuntimeError("Codex CLI is unavailable")
    docs = sources["documents"]
    ids = [item["id"] for item in docs]
    if len(set(ids)) != len(ids) or not all(re.fullmatch(r"[A-Za-z0-9_-]+", key) for key in ids):
        raise ValueError("Invalid or duplicate source IDs")
    source_rows = manifest(structure)
    if set(ids) != set(source_rows):
        raise ValueError("Archive manifest must cover the exact frozen notice IDs")
    directory.mkdir(parents=True, exist_ok=False)
    schema = directory / "schema.json"
    write(schema, SCHEMA)
    (directory / "prompt.txt").write_text(PROMPT, encoding="utf-8")
    for arm in METHODS:
        (directory / arm).mkdir()
    tasks = {key: [] for key in METHODS}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for item in docs:
            for arm, futures in tasks.items():
                futures.append(pool.submit(call, item, arm, source_rows[item["id"]], structure.parent,
                                           directory / arm, schema, exe))
        for arm, futures in tasks.items():
            write(directory / arm / "receipt.json", [job.result() for job in futures])


def replay(sources, directory, structure):
    source_rows = manifest(structure)
    result = []
    for arm, name in METHODS.items():
        runs = read(directory / arm / "receipt.json")
        if [row["id"] for row in runs] != [item["id"] for item in sources["documents"]]:
            raise ValueError("Model receipts do not cover exactly the frozen sources")
        for item, receipt in zip(sources["documents"], runs, strict=True):
            lines, legacy, choices, admitted, evidence, proof, blocks, payload = prepare(
                item, arm, source_rows[item["id"]], structure.parent)
            if receipt["packet_sha256"] != sha256(payload.encode("utf-8")).hexdigest():
                raise ValueError(f"Frozen packet changed for {item['id']} in {arm}")
            failed = receipt.get("error") or receipt.get("exit_code") != 0
            raw = [] if failed else read(directory / arm / f"{item['id']}_raw.json")["claims"]
            start = perf_counter_ns()
            output, rejected = [], []
            for frame in raw:
                try:
                    if arm == "supplied":
                        value, reason = compile_supplied_frame(item, lines, legacy, choices, admitted, frame, blocks)
                    else:
                        value, reason = compile_with_calendar_context(item, lines, legacy, choices, admitted, frame, "supported")
                except (KeyError, TypeError, ValueError) as error:
                    value, reason = None, f"invalid_frame_{type(error).__name__}"
                if value is None:
                    rejected.append({"candidate": frame, "reason": reason})
                else:
                    if value["usable_as_live_update"]:
                        raise ValueError("Date supply accidentally authorized live navigation")
                    output.append(value)
            end = perf_counter_ns()
            dated = {key: row["value"] for key, row in choices.items() if row["kind"] == "date"}
            selected = [frame[field] for frame in raw for field in ("start_date", "end_date") if frame[field]]
            result.append({**receipt, "method": name, "output": output, "rejected": rejected,
                           "verification_ns": end - start,
                           "elapsed_ns": receipt["preparation_ns"] + receipt["model_ns"] + end - start,
                           "block_evidence": evidence, "source_structure": proof, "dated_tokens": dated,
                           "selected_date_tokens": selected})
    return result


def assess(sources, runs, labels):
    summary = compare(runs, labels, sources)
    ref = {(row["id"], claim.get("id", index)): canonical(claim, reference=True)
           for row in labels["documents"] for index, claim in enumerate(row["claims"])}
    output = {(row["method"], row["id"]): row for row in runs}
    fields = ("known", "literal_day_available", "literal_day_selected", "correct", "wrong", "missing",
              "unpaired_known", "required_unknown", "overclaimed_unknown", "unpaired_unknown")
    counts = {method: Counter(dict.fromkeys(fields, 0)) for method in METHODS.values()}
    detail = []
    for pair in summary["exact"]["pairs"]:
        source, method, position = pair["source"], pair["method"], pair["prediction"]
        truth = ref[(source, pair["reference"])]
        run = output[(method, source)]
        actual = canonical(run["output"][position]) if position is not None else None
        for field in ("start", "end"):
            if truth[field] is not None:
                calendar_day = truth[field].split("T", 1)[0]
                choices = {key for key, day in run["dated_tokens"].items() if day == calendar_day}
                selected = bool(choices.intersection(run["selected_date_tokens"]))
                counts[method]["known"] += 1
                counts[method]["literal_day_available"] += int(bool(choices))
                counts[method]["literal_day_selected"] += int(selected)
                if actual is None:
                    outcome = "unpaired_known"
                elif not actual[field]:
                    outcome = "missing"
                else:
                    outcome = "correct" if actual[field] == truth[field] else "wrong"
                counts[method][outcome] += 1
                detail.append({"source": source, "reference": pair["reference"], "method": method, "field": field,
                               "expected": truth[field], "literal_day_available": sorted(choices),
                               "literal_day_selected_in_any_frame": selected, "outcome": outcome})
            elif field in truth.get("required_unknown", []):
                counts[method]["required_unknown"] += 1
                if actual is None:
                    counts[method]["unpaired_unknown"] += 1
                elif actual[field] is not None:
                    counts[method]["overclaimed_unknown"] += 1
                    detail.append({"source": source, "reference": pair["reference"], "method": method, "field": field,
                                   "expected": None, "observed": actual[field], "outcome": "overclaimed_unknown"})
    summary["endpoints"] = counts
    summary["endpoint_diagnostics"] = detail
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("input", type=Path)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--structure", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--labels", type=Path)
    args = parser.parse_args()
    sources = read(args.sources)
    if args.labels:
        write(args.output, assess(sources, read(args.input), read(args.labels)))
    elif not args.structure:
        parser.error("--structure is required for model collection and replay")
    elif args.collect:
        collect(sources, args.input.resolve(), args.structure, args.workers)
    else:
        write(args.output, replay(sources, args.input, args.structure))


if __name__ == "__main__":
    main()
