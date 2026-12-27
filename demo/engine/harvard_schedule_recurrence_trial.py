"""Freeze a recurrence ablation without rewriting the first confirmation."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from harvard_schedule_recurrence import split_advisories
from harvard_schedule_revision import candidate
from harvard_schedule_revision_trial import digest, read_rows, score, write_json


NAMES = ("bound_access_subject", "recurrence_aware")


def predict(source, output):
    if output.exists():
        raise FileExistsError(output)
    rows = []
    for item in read_rows(source):
        text = item["text"]
        amended, policies = split_advisories(text)
        rows.append({"id": item["id"], "text_sha256": sha256(text.encode()).hexdigest(),
                     "methods": {NAMES[0]: candidate(text), NAMES[1]: amended}, "standing_policies": policies})
    modules = ("harvard_schedule_recurrence_trial.py", "harvard_schedule_recurrence.py",
               "harvard_schedule_revision.py", "harvard_schedule_revision_trial.py",
               "harvard_indexed_evidence.py", "harvard_temporal_ownership.py")
    write_json(output, {"inputs_sha256": digest(source), "methods": NAMES, "predictions": rows,
                        "code_sha256": {name: digest(Path(__file__).with_name(name)) for name in modules}})
    print(f"{len(rows)} input units frozen, {digest(output)}")


def score_with_policy(prediction, reference, output):
    score(prediction, reference, output)
    final = json.loads(output.read_bytes())
    predicted = {row["id"]: bool(row["standing_policies"])
                 for row in json.loads(prediction.read_bytes())["predictions"]}
    adjudicated = {item["id"]: item["standing_policy"] for item in read_rows(reference)
                   if type(item.get("standing_policy")) is bool}
    final["recurrence_unit_accuracy"] = {
        "binary_reference_units": len(adjudicated),
        "standing_policy_true": sum(adjudicated.values()),
        "standing_policy_correct": sum(predicted[key] and val for key, val in adjudicated.items()),
        "standing_policy_false": sum(predicted[key] and not val for key, val in adjudicated.items()),
        "standing_policy_missed": sum(not predicted[key] and val for key, val in adjudicated.items()),
        "unit_results": [{"id": key, "expected": val, "predicted": predicted[key]} for key, val in adjudicated.items()],
    }
    write_json(output, final)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    classify = actions.add_parser("predict")
    classify.add_argument("sources", type=Path)
    classify.add_argument("output", type=Path)
    evaluate = actions.add_parser("score")
    evaluate.add_argument("predictions", type=Path)
    evaluate.add_argument("references", type=Path)
    evaluate.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "predict":
        predict(args.sources, args.output)
    else:
        score_with_policy(args.predictions, args.references, args.output)
