"""Confirm explicit mode enumeration with fixed upstream reopening predictions."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from harvard_reopening_mode_list import explicit_modes
from harvard_schedule_revision import candidate
from harvard_schedule_revision_trial import digest, overlaps, read_rows, score, write_json


METHODS = ("bound_access_subject", "bound_subject_with_mode_list")
SINGLE = frozenset({"foot", "motor_vehicle", "bicycle"})


def predict(source, output):
    if output.exists():
        raise FileExistsError(output)
    records = []
    for item in read_rows(source):
        text = item["text"]
        existing = candidate(text)
        amended = [explicit_modes(text, row) for row in existing]
        records.append({
            "id": item["id"], "text_sha256": sha256(text.encode()).hexdigest(),
            "methods": {METHODS[0]: existing, METHODS[1]: amended},
        })
    modules = ("harvard_mode_list_trial.py", "harvard_reopening_mode_list.py", "harvard_schedule_revision.py",
               "harvard_schedule_revision_trial.py", "harvard_indexed_evidence.py", "harvard_temporal_ownership.py")
    write_json(output, {"inputs_sha256": digest(source), "methods": METHODS, "predictions": records,
                        "code_sha256": {name: digest(Path(__file__).with_name(name)) for name in modules}})
    print(f"{len(records)} input units frozen, {digest(output)}")


def represented_modes(event):
    if event is None:
        return frozenset()
    if spans := event.get("explicit_mode_spans"):
        return frozenset(spans)
    mode = event.get("mode")
    if mode == "mixed":
        # The original scalar only entails that foot is present.
        return frozenset({"foot"})
    if mode == "motor_vehicle_and_bicycle":
        return frozenset({"motor_vehicle", "bicycle"})
    return frozenset({mode}) if mode in SINGLE else frozenset()


def same_event(predicted, reference):
    return (predicted["kind"] == reference["kind"] and predicted["phase"] == reference["phase"]
            and overlaps(predicted.get("site_span"), reference.get("site_span"))
            and overlaps(predicted.get("predicate_span"), reference.get("predicate_span")))


def match_events(predictions, gold):
    matches = {}

    def assign(index, seen):
        for p_index, event in enumerate(predictions):
            if p_index in seen or not same_event(event, gold[index]):
                continue
            seen.add(p_index)
            if p_index not in matches or assign(matches[p_index], seen):
                matches[p_index] = index
                return True
        return False

    for index in range(len(gold)):
        assign(index, set())
    return {g_index: predictions[p_index] for p_index, g_index in matches.items()}


def audit_modes(prediction, reference, output):
    score(prediction, reference, output)
    result = json.loads(output.read_bytes())
    raw = json.loads(prediction.read_bytes())
    annotations = {item["id"]: item["expected"] for item in read_rows(reference)}
    diagnostics = {}
    detailed = []
    for method in raw["methods"]:
        count = matched = exact = anchored = true_mode = extra_mode = missing_mode = 0
        for record in raw["predictions"]:
            gold = [item for item in annotations[record["id"]] if item["kind"] == "REOPEN" and item.get("explicit_modes")]
            pairs = match_events(record["methods"][method], gold)
            for index, expected in enumerate(gold):
                found = pairs.get(index)
                observed = represented_modes(found)
                target = frozenset(expected["explicit_modes"])
                need_anchors = expected.get("mode_spans") or {}
                has_anchors = (bool(need_anchors) and bool(found) and observed == target
                               and all(overlaps(found.get("explicit_mode_spans", {}).get(mode), span)
                                       for mode, span in need_anchors.items()))
                count += 1
                matched += found is not None
                exact += observed == target
                anchored += has_anchors
                true_mode += len(observed & target)
                extra_mode += len(observed - target)
                missing_mode += len(target - observed)
                detailed.append({"id": record["id"], "method": method, "matched_event": found is not None,
                                 "expected_modes": sorted(target), "observed_modes": sorted(observed),
                                 "mode_anchors_overlap_reference": has_anchors})
        diagnostics[method] = {"gold_reopenings_with_literal_modes": count, "matched_upstream_events": matched,
                               "exact_mode_sets": exact, "exact_sets_with_literal_anchor_overlap": anchored,
                               "matched_event_mode_tp": true_mode, "matched_event_mode_fp": extra_mode,
                               "gold_event_mode_fn_including_missing_event": missing_mode}
    result.update({"literal_mode_diagnostics": diagnostics, "literal_mode_cases": detailed})
    write_json(output, result)
    print(json.dumps(diagnostics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    finder = commands.add_parser("predict")
    finder.add_argument("source", type=Path)
    finder.add_argument("output", type=Path)
    grader = commands.add_parser("score")
    grader.add_argument("prediction", type=Path)
    grader.add_argument("reference", type=Path)
    grader.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "predict":
        predict(args.source, args.output)
    else:
        audit_modes(args.prediction, args.reference, args.output)
