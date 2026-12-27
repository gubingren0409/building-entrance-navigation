"""Replay counterfactual token ownership assignments on the opened fifth set."""
import argparse
from pathlib import Path
import json

from harvard_indexed_evidence import compile_frame
from harvard_indexed_trial import packet


MUTATIONS = (
    ("F01",0,{"start_clock":"19:00:00","end_clock":"22:00:00"},"unrelated event hours"),
    ("F04",0,{"start_clock":"20:00:00"},"other mode's bridge hours"),
    ("F04",1,{"start_clock":"16:00:00"},"other mode's bridge hours"),
    ("F05",0,{"start_clock":"12:00:00","end_clock":"18:00:00"},"separate event hours"),
    ("F06",0,{"start_date":"2015-07-01"},"unrelated departure date"),
)


def check(evidence):
    sources = json.loads((evidence/"fifth_confirmation_sealed"/"source_units.json").read_bytes())
    lookup = {row["id"]:row for row in sources["documents"]}
    location = evidence/"fifth_confirmation_indexed"/"indexed"
    report = []
    for key,index,chosen,relation in MUTATIONS:
        item = lookup[key]
        lines,tokens,_ = packet(item)
        original = json.loads((location/f"{key}_raw.json").read_bytes())["claims"][index]
        accepted,rejection = compile_frame(item,lines,tokens,original)
        assert accepted is not None and rejection is None
        variant = dict(original)
        for field,value in chosen.items():
            kind = "date" if field.endswith("_date") else "clock"
            options = [name for name,row in tokens.items() if row["value"]==value and row["kind"]==kind]
            if len(options) != 1:
                raise ValueError(f"Expected one {field} in {key}, found {len(options)}")
            variant[field] = options[0]
        compiled,reason = compile_frame(item,lines,tokens,variant)
        leaked = bool(compiled and all(compiled["anchors"].get(field,{}).get("id")==variant[field]
                                      for field in chosen))
        report.append({"document":key,"frame":index,"changed_role":relation,"original_times":{
            name:accepted[name] for name in ("start","end")},"deliberate_assignment":chosen,
            "test_times":{name:compiled[name] for name in ("start","end")} if compiled else None,
            "retained_all_decoy_tokens":leaked,"warnings":compiled["uncertainty"] if compiled else [reason]})
    result = {"scope":"Post-hoc mutation of frozen model output. Not actual model predictions or a blind score.",
              "cases":report,"fully_retained":sum(row["retained_all_decoy_tokens"] for row in report)}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    result=check(args.evidence)
    args.output.write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(result["fully_retained"],"of",len(result["cases"]),"deliberate decoy assignments retained")
