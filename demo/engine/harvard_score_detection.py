"""Score saved detector output against separate source references."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

LEGACY_ACTION = {
    "REPORTED_CLOSURE": "CLOSE",
    "REPORTED_REOPENING": "REOPEN",
    "RESTRICTION_LIFTED": "REOPEN",
}
IDENTITIES = {
    "Lamont Library": ("lamont", "building"),
    "Harvard Yard": ("yard", "yard_entry"),
    "Widener Library": ("widener", "building"),
    "Houghton Library": ("houghton", "building"),
    "Bow Street": ("bow", "street"),
    "Super Crosswalks": ("crosswalks", "crosswalk"),
    "Tercentenary Theatre": ("theatre", "area"),
}


def native_claims(output):
    """Map explicit legacy object bindings to the shared scope vocabulary.

    Candidate words and unbound action spans remain in raw output. They do not
    count as extracted restrictions. No time/permission enrichment is added.
    """
    rows = []
    for item in output["base_entries"]:
        action = LEGACY_ACTION.get(item["action"]["category"])
        if not action or item["action"].get("polarity") != "AFFIRMATIVE":
            continue
        for role in item["event_roles"]:
            if role["role"] != "AFFECTED":
                continue
            value = role["source_object"]["text"].casefold()
            for alias, (target, scope) in IDENTITIES.items():
                if alias.casefold() not in value:
                    continue
                fields = item["field_binding"]["mode"].get("evidence", [])
                modes = " ".join(x.get("text", "") for x in fields).casefold()
                mode = "foot" if any(k in modes for k in ("pedestrian", "foot")) else None
                rows.append({"action": action, "target": target, "scope": scope, "mode": mode})
    for item in output["facts"]:
        data = item["value"]
        action = LEGACY_ACTION.get(data.get("relation", data.get("category")))
        value = data.get("object_span", {}).get("text", "").casefold()
        mode = data.get("mode") or (data.get("modes") or [None])[0]
        mode = {"PEDESTRIAN": "foot", "VEHICLE": "motor_vehicle"}.get(mode, mode)
        for alias, (target, scope) in IDENTITIES.items():
            if action and alias.casefold() in value:
                rows.append({"action": action, "target": target, "scope": scope, "mode": mode})
    return rows


def comparable(row):
    return tuple(row.get(k) for k in ("action", "target", "scope"))


def missing_fields(reference, prediction):
    fields = []
    for key in ("mode", "phase", "start", "end", "permission", "gates", "rain_date"):
        expected = reference.get(key)
        actual = prediction.get(key)
        if expected is None:
            continue
        if key in ("start", "end") and len(expected) == 10 and actual:
            actual = actual[:10] if prediction.get("precision") == "day" else actual
        if key == "gates":
            expected, actual = sorted(expected), sorted(actual or ())
        if key == "phase":
            expected = {"planned": "announced", "scheduled": "announced"}.get(expected, expected)
        if actual != expected:
            fields.append(key)
    return fields


def score(predictions, labels):
    refs = {doc["id"]: doc["claims"] for doc in labels["documents"]}
    scores = defaultdict(lambda: {"docs": 0, "strict_hit": 0, "strict_n": 0,
                                  "scope_hit": 0, "scope_n": 0, "scope_predictions": 0,
                                  "unmatched_predictions": 0})
    diagnostics = []
    for prediction in predictions:
        source = prediction["id"]
        if source not in refs:
            continue
        method = prediction["method"]
        result = prediction["output"]
        rows = native_claims(result) if isinstance(result, dict) else result
        summary = scores[method]
        summary["docs"] += 1
        summary["scope_predictions"] += len(rows)
        unmatched = set(range(len(rows)))
        for ref in refs[source]:
            summary["scope_n"] += 1
            summary["strict_n"] += int(ref["strict_eligible"])
            choices = [i for i in unmatched if comparable(rows[i]) == comparable(ref)]
            best = min(choices, key=lambda idx: len(missing_fields(ref, rows[idx])), default=None)
            remaining = ["scope"] if best is None else missing_fields(ref, rows[best])
            if best is not None:
                unmatched.remove(best)
                summary["scope_hit"] += 1
                summary["strict_hit"] += int(ref["strict_eligible"] and not remaining)
            diagnostics.append({"method": method, "source": source, "claim": ref["id"],
                                "scope_hit": best is not None, "different_fields": remaining})
        summary["unmatched_predictions"] += len(unmatched)
    return {"partition": labels["partition"], "summary": dict(scores), "diagnostics": diagnostics}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("predictions", type=Path)
    p.add_argument("reference", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    stats = score(json.loads(args.predictions.read_bytes()), json.loads(args.reference.read_bytes()))
    args.output.write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps(stats["summary"], indent=2))
