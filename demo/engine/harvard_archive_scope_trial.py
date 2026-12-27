"""Replay two calendar filters on the same indexed model extraction."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
import shutil
from time import perf_counter_ns

from harvard_archive_scope import compile_structural, verified_page
from harvard_calendar_context import compile_with_calendar_context, enriched_packet
from harvard_calendar_context_trial import enriched_call, read, write
from harvard_field_scoring import canonical
from harvard_indexed_trial import PROMPT, SCHEMA
from harvard_indexed_comparison import compare


CONTROL = "Calendar context with same-month heading rule"
STRUCTURAL = "Calendar context with structural archive evidence"


def collect(sources, directory, workers):
    executable = shutil.which("codex")
    if not executable:
        raise RuntimeError("Codex CLI is unavailable")
    ids = [item["id"] for item in sources["documents"]]
    if len(ids) != len(set(ids)) or not all(re.fullmatch(r"[A-Za-z0-9_-]+", value) for value in ids):
        raise ValueError("Invalid or duplicate source IDs")
    directory.mkdir(parents=True, exist_ok=False)
    schema = directory / "schema.json"
    write(schema, SCHEMA)
    (directory / "prompt.txt").write_text(PROMPT, encoding="utf-8")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(lambda item: enriched_call(item, directory, schema, executable), sources["documents"]))
    write(directory / "receipt.json", rows)


def manifest(path):
    data = read(path)
    entries = data if isinstance(data, list) else data["documents"]
    by_id = {row["id"]: row for row in entries}
    if len(by_id) != len(entries):
        raise ValueError("Duplicate source HTML evidence IDs")
    return by_id


def replay(sources, directory, structure):
    receipts = read(directory / "receipt.json")
    items = sources["documents"]
    if [row["id"] for row in receipts] != [item["id"] for item in items]:
        raise ValueError("Input manifests and model receipts disagree")
    entries = manifest(structure)
    result = []
    for item, receipt in zip(items, receipts, strict=True):
        lines, legacy, broad, supported, proposals, rebuilt = enriched_packet(item)
        if receipt["packet_sha256"] != sha256(rebuilt.encode("utf-8")).hexdigest():
            raise ValueError(f"Recipe did not reproduce the frozen packet for {item['id']}")
        proposal_map = {proposal["token"]: proposal for proposal in proposals}
        build_started = perf_counter_ns()
        regions, proof = verified_page(item, entries.get(item["id"]), structure.parent)
        structural_ns = perf_counter_ns() - build_started
        failed = receipt.get("error") or receipt.get("exit_code") != 0
        raw = [] if failed else read(directory / f"{item['id']}_raw.json")["claims"]
        for method in (CONTROL, STRUCTURAL):
            outputs, rejected = [], []
            start = perf_counter_ns()
            for frame in raw:
                try:
                    if method == CONTROL:
                        value, reason = compile_with_calendar_context(item, lines, legacy, broad, supported, frame, "supported")
                    else:
                        value, reason = compile_structural(item, lines, legacy, broad, supported, proposal_map, frame, regions)
                except (KeyError, TypeError, ValueError) as error:
                    value, reason = None, f"invalid_frame_{type(error).__name__}"
                if value is not None:
                    if value["usable_as_live_update"]:
                        raise ValueError("Archive study attempted to authorize live navigation")
                    outputs.append(value)
                else:
                    rejected.append({"candidate": frame, "reason": reason})
            elapsed = perf_counter_ns() - start + (structural_ns if method == STRUCTURAL else 0)
            result.append({**receipt, "method": method, "output": outputs, "rejected": rejected,
                           "source_structure": proof, "source_structure_processing_ns": structural_ns if method == STRUCTURAL else 0,
                           "elapsed_ns": receipt["preparation_ns"] + receipt["model_ns"] + elapsed,
                           "verification_ns": elapsed})
    return result


def score(sources, rows, references):
    summary = compare(rows, references, sources)
    ref = {(group["id"], claim.get("id", index)): canonical(claim, reference=True)
           for group in references["documents"] for index, claim in enumerate(group["claims"])}
    outputs = {(row["method"], row["id"]): row["output"] for row in rows}
    fields = ("known", "correct", "wrong", "missing", "unpaired_known", "required_unknown", "overclaimed_unknown", "unpaired_unknown")
    counts = {method: Counter(dict.fromkeys(fields, 0)) for method in (CONTROL, STRUCTURAL)}
    for pair in summary["exact"]["pairs"]:
        method, source, index = pair["method"], pair["source"], pair["prediction"]
        truth = ref[(source, pair["reference"])]
        prediction = canonical(outputs[(method, source)][index]) if index is not None else None
        for field in ("start", "end"):
            if truth[field] is not None:
                counts[method]["known"] += 1
                if prediction is None:
                    outcome = "unpaired_known"
                elif prediction[field] is None:
                    outcome = "missing"
                else:
                    outcome = "correct" if prediction[field] == truth[field] else "wrong"
                counts[method][outcome] += 1
            elif field in truth.get("required_unknown", []):
                counts[method]["required_unknown"] += 1
                if prediction is None:
                    counts[method]["unpaired_unknown"] += 1
                elif prediction[field] is not None:
                    counts[method]["overclaimed_unknown"] += 1
    summary["endpoints"] = counts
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
    if args.collect:
        collect(sources, args.input.resolve(), args.workers)
    elif args.labels:
        write(args.output, score(sources, read(args.input), read(args.labels)))
    elif args.structure:
        write(args.output, replay(sources, args.input, args.structure))
    else:
        parser.error("--structure is required to replay the experiments")


if __name__ == "__main__":
    main()
