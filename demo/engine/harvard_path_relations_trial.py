"""Freeze a paired comparison of advisory pedestrian path relations."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import re
from statistics import median
from time import perf_counter_ns

from harvard_bound_restrictions_trial import replay as replay_literal
from harvard_calendar_context_trial import read, write
from harvard_clock_role_trial import collect, digest
from harvard_path_access_details import collect_details
from harvard_scoped_path_relations import path_relations


METHODS = ("Stage-18 path detail", "Scoped text relations")
KINDS = ("announced_pedestrian_diversion", "path_excluded_from_this_closure")


def implementation():
    root = Path(__file__).resolve().parent
    names = (Path(__file__).name, "harvard_scoped_path_relations.py", "harvard_path_access_details.py",
             "harvard_bound_restrictions_trial.py", "harvard_literal_atoms.py", "harvard_temporal_ownership.py")
    return {name: digest(root / name) for name in names}


def predict(sources, raw):
    literal = [row for row in replay_literal(sources, raw) if row["method"] == "Stage-13 literal baseline"]
    inputs = {doc["id"]: doc for doc in sources["documents"]}
    results = []
    for row in literal:
        item = inputs[row["id"]]
        receipt = {key: value for key, value in row.items() if key not in {
            "method", "output", "frame_indices", "rejected", "elapsed_ns", "verification_ns"}}
        failure = row.get("error") or row["exit_code"] != 0
        started = perf_counter_ns()
        baseline = collect_details({"documents": [item]}, [row], raw)
        stop = perf_counter_ns()
        candidate = baseline if failure else path_relations(item["text"], baseline, row["output"])
        finished = perf_counter_ns()
        if any(detail["mapped"] or detail["usable_as_live_update"] for detail in candidate):
            raise ValueError("Advisory evidence must not authorize a route")
        for method, details, ns in zip(METHODS, (baseline, candidate), (stop-started, finished-started), strict=True):
            results.append({**receipt, "method": method, "details": details, "failed": bool(failure),
                            "detail_ns": ns, "literal_validation_ns": row["verification_ns"]})
    return results


def normalize(value):
    return " ".join(re.findall(r"[\w]+", (value or "").casefold())).removeprefix("the ")


def visible(text, span):
    if span is None or len(span) != 2 or not 0 <= span[0] < span[1] <= len(text):
        return None
    return text[span[0]:span[1]]


def phrase_equal(left, right):
    return normalize(left) == normalize(right) and bool(normalize(right))


def match_detail(text, candidate, expected):
    if candidate["kind"] != expected["kind"] or candidate["mapped"] or candidate["usable_as_live_update"]:
        return False
    if candidate["kind"] == KINDS[0]:
        actual = visible(text, candidate["destination_span"])
        actor = visible(text, candidate["actor_span"])
        action = visible(text, candidate["diversion_span"])
        return bool(actor and action and candidate["mode"] == expected["mode"] == "foot"
                    and phrase_equal(actual, expected["destination"])
                    and (not expected.get("site") or phrase_equal(candidate.get("site"), expected["site"])))
    actual = visible(text, candidate["exclusion"]["site_span"])
    closure = visible(text, candidate["closure_event_span"])
    return bool(closure and candidate["independent_open_status"] == "UNKNOWN"
                and phrase_equal(actual, expected["excluded_path"])
                and phrase_equal(candidate["closed_area"], expected["closed_area"]))


def score(sources, predictions, labels):
    texts = {item["id"]: item["text"] for item in sources["documents"]}
    reference = {item["id"]: item["details"] for item in labels["documents"]}
    if texts.keys() != reference.keys():
        raise ValueError("Reference and source IDs are not identical")
    out = {}
    for method in METHODS:
        rows = [row for row in predictions if row["method"] == method]
        if [row["id"] for row in rows] != list(texts):
            raise ValueError("Prediction documents are not one-to-one with the source order")
        fields = {kind: Counter(dict.fromkeys(("known", "exact", "missed", "unmatched_output"), 0)) for kind in KINDS}
        cases = []
        for row in rows:
            key = row["id"]
            expected = reference[key]
            seen = set()
            pairs = []
            for ordinal, prediction in enumerate(row["details"]):
                matches = [i for i, detail in enumerate(expected)
                           if i not in seen and match_detail(texts[key], prediction, detail)]
                if len(matches) == 1:
                    seen.add(matches[0])
                    fields[prediction["kind"]]["exact"] += 1
                    pairs.append({"candidate": ordinal, "reference": matches[0]})
                else:
                    fields[prediction["kind"]]["unmatched_output"] += 1
                    pairs.append({"candidate": ordinal, "reference": None})
            for ordinal, label in enumerate(expected):
                fields[label["kind"]]["known"] += 1
                if ordinal not in seen:
                    fields[label["kind"]]["missed"] += 1
            cases.append({"source": key, "pairs": pairs, "reference_count": len(expected),
                          "had_empty_reference": not expected, "failed_model": row["failed"]})
        out[method] = {"by_kind": fields, "cases": cases, "documents": len(rows),
                       "failed_model": sum(row["failed"] for row in rows),
                       "advisory_p50_ms": median(row["detail_ns"] for row in rows)/1e6,
                       "included_pipeline_p50_s": median(row["model_ns"] + row["preparation_ns"] + row["literal_validation_ns"]
                                                         + row["detail_ns"] for row in rows)/1e9}
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous-shared", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--reference-sha256")
    namespace = parser.parse_args()
    source_file, output = namespace.sources.resolve(), namespace.output.resolve()
    prediction, seal = output / "predictions.json", output / "prediction_freeze.json"
    sources = read(source_file)
    if namespace.reference:
        frozen = read(seal)
        if (digest(prediction) != frozen["prediction_sha256"] or digest(source_file) != frozen["source_sha256"]
                or frozen["implementation"] != implementation() or digest(namespace.reference) != namespace.reference_sha256):
            raise ValueError("Frozen predictions, implementation, sources or reference have changed")
        report = score(sources, read(prediction), read(namespace.reference))
        write(output / "scores.json", report)
        print({method: result["by_kind"] for method, result in report.items()})
        return
    if prediction.exists() or seal.exists():
        raise ValueError("Do not overwrite a frozen run")
    output.mkdir(parents=True, exist_ok=True)
    raw = namespace.previous_shared.resolve() if namespace.previous_shared else output / "shared_model"
    if not namespace.previous_shared:
        collect(sources, raw, 3)
    write(prediction, predict(sources, raw))
    proof = {"predicted_utc": datetime.now(timezone.utc).isoformat(), "prediction_sha256": digest(prediction),
             "source_sha256": digest(source_file), "model_receipt_sha256": digest(raw/"receipt.json"),
             "implementation": implementation()}
    write(seal, proof)
    print(proof)


if __name__ == "__main__":
    main()
