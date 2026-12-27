"""Freeze advisory predictions before reading independent access revision references."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from harvard_schedule_revision import candidate, structured_baseline


FOOT_MODES = {"foot", "mixed", "foot_and_bicycle"}
METHODS = ("existing_structured", "clause_cooccurrence", "bound_access_subject")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def read_rows(path):
    data = json.loads(path.read_bytes())
    if isinstance(data, list):
        return data
    return data["documents"]


def ordinary_baseline(text, url):
    # The configured project-page dispatch only emits crosswalk CLOSE claims.
    # Its output vocabulary cannot propose a schedule revision on that source.
    if "/cityprojects/2021/harvardsquarekioskandplaza" in url.casefold():
        return []
    return structured_baseline(text, url)


def predict(path, output):
    if output.exists():
        raise FileExistsError(f"Frozen predictions already exist: {output}")
    inputs = read_rows(path)
    rows = []
    for row in inputs:
        text = row["text"]
        url = row.get("url", row.get("source_url", ""))
        outcomes = {
            "existing_structured": ordinary_baseline(text, url),
            "clause_cooccurrence": candidate(text, bind_subject=False),
            "bound_access_subject": candidate(text),
        }
        rows.append({"id": row["id"], "text_sha256": sha256(text.encode()).hexdigest(), "methods": outcomes})
    source_dir = Path(__file__).resolve().parent
    frozen_modules = ("harvard_schedule_revision_trial.py", "harvard_schedule_revision.py", "harvard_notices.py",
                      "harvard_structured.py", "harvard_project_feed.py", "harvard_indexed_evidence.py",
                      "harvard_temporal_ownership.py")
    write_json(output, {"inputs_sha256": digest(path), "methods": METHODS, "predictions": rows,
                        "code_sha256": {name: digest(source_dir / name) for name in frozen_modules}})
    print(f"{len(rows)} input units frozen, {digest(output)}")


def foot_claims(rows):
    return [row for row in rows if row.get("mode") in FOOT_MODES and row.get("kind") != "NONE"]


def overlaps(left, right):
    return isinstance(left, list) and isinstance(right, list) and max(left[0], right[0]) < min(left[1], right[1])


def scores(counts):
    tp = counts.get("tp", 0)
    fp = counts.get("fp", 0)
    fn = counts.get("fn", 0)
    return {"tp": tp, "fp": fp, "fn": fn,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None}


def match_counts(predicted, gold, signature):
    a, b = Counter(map(signature, predicted)), Counter(map(signature, gold))
    tp = sum((a & b).values())
    return Counter(tp=tp, fp=len(predicted) - tp, fn=len(gold) - tp)


def anchored_counts(predicted, gold):
    matched = {}

    def assign(pindex, visited):
        row = predicted[pindex]
        for index, expected in enumerate(gold):
            if (index in visited or (row["kind"], row["phase"]) != (expected["kind"], expected["phase"])
                    or not overlaps(row.get("site_span"), expected.get("site_span"))
                    or not overlaps(row.get("predicate_span"), expected.get("predicate_span"))):
                continue
            visited.add(index)
            if index not in matched or assign(matched[index], visited):
                matched[index] = pindex
                return True
        return False

    for pindex in range(len(predicted)):
        assign(pindex, set())
    return Counter(tp=len(matched), fp=len(predicted) - len(matched), fn=len(gold) - len(matched))


def score(prediction_path, references, output):
    frozen = json.loads(prediction_path.read_bytes())
    predicted = {row["id"]: row["methods"] for row in frozen["predictions"]}
    annotation = {row["id"]: row["expected"] for row in read_rows(references)}
    if set(predicted) != set(annotation):
        raise ValueError("The frozen predictions and independent references have different unit IDs")
    metrics = {}
    cases = []
    for method in frozen["methods"]:
        kinds, strict, anchors = Counter(), Counter(), Counter()
        phase_counts = {phase: Counter() for phase in ("planned", "reported")}
        negatives = incorrect_negatives = emitted_units = abstained_positive = eligible_gold = 0
        for key, expected in annotation.items():
            rows = foot_claims(predicted[key][method])
            gold = foot_claims(expected)
            emitted_units += bool(rows)
            abstained_positive += bool(gold and not rows)
            negatives += not gold
            incorrect_negatives += bool(rows and not gold)
            eligible_gold += bool(gold)
            kinds.update(match_counts(rows, gold, lambda row: row["kind"]))
            strict.update(match_counts(rows, gold, lambda row: (row["kind"], row["phase"])))
            anchors.update(anchored_counts(rows, gold))
            for phase in phase_counts:
                phase_counts[phase].update(match_counts(
                    [row for row in rows if row["kind"] == "REOPEN" and row["phase"] == phase],
                    [row for row in gold if row["kind"] == "REOPEN" and row["phase"] == phase],
                    lambda row: row["kind"],
                ))
            cases.append({"id": key, "method": method, "predicted": rows, "gold": gold})
        metrics[method] = {
            "unit_count": len(annotation), "units_emitting_pedestrian_advisory": emitted_units,
            "gold_pedestrian_units": eligible_gold, "abstained_gold_pedestrian_units": abstained_positive,
            "gold_negative_units": negatives, "false_advisory_on_gold_negative_unit_count": incorrect_negatives,
            "kind": scores(kinds), "kind_and_phase": scores(strict), "kind_phase_and_evidence_overlap": scores(anchors),
            "reopening_by_phase": {phase: scores(count) for phase, count in phase_counts.items()},
        }
    result = {"predictions_sha256": digest(prediction_path), "references_sha256": digest(references),
              "metrics": metrics, "cases": cases}
    write_json(output, result)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="command", required=True)
    predict_parser = command.add_parser("predict")
    predict_parser.add_argument("sources", type=Path)
    predict_parser.add_argument("output", type=Path)
    score_parser = command.add_parser("score")
    score_parser.add_argument("predictions", type=Path)
    score_parser.add_argument("references", type=Path)
    score_parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    if arguments.command == "predict":
        predict(arguments.sources, arguments.output)
    else:
        score(arguments.predictions, arguments.references, arguments.output)
