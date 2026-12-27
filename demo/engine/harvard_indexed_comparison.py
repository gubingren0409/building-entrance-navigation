"""Compare indexed frames under the frozen scorer and a shared alias diagnostic."""
import argparse
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import re
from statistics import median

from harvard_evidence_verifier import norm_entity
from harvard_field_scoring import summarize


ROAD_TYPES = {
    "street":"street","st":"street","avenue":"avenue","ave":"avenue",
    "road":"road","rd":"road","drive":"drive","dr":"drive",
    "boulevard":"boulevard","blvd":"boulevard","lane":"lane","ln":"lane",
    "place":"place","pl":"place","square":"square","sq":"square",
    "court":"court","ct":"court","way":"way",
}
LINEAR_SCOPES = {"road_segment","street","sidewalk","crosswalk"}
SUFFIX = "|".join(sorted(ROAD_TYPES,key=len,reverse=True))


def alias_context(text):
    possessives = {norm_entity(m[0]):norm_entity(m[0].replace("’","").replace("'",""))
                   for m in re.finditer(r"\b[A-Za-z][A-Za-z'-]+['’]s\b",text,re.I)}
    return [norm_entity(line) for line in text.splitlines()],possessives


def alias_entity(value, context, linear):
    lines,possessives = context
    normalized = norm_entity(value)
    for old,new in sorted(possessives.items()):
        normalized = re.sub(r"\b"+re.escape(old)+r"\b",new,normalized)
    if not linear or not normalized:
        return normalized
    base,_,last = normalized.rpartition(" ")
    if base and last in ROAD_TYPES:
        return base + " " + ROAD_TYPES[last]
    matches = {ROAD_TYPES[m[1]] for line in lines for m in re.finditer(
        rf"\b{re.escape(normalized)}\s+({SUFFIX})\b",line)}
    return normalized+" "+next(iter(matches)) if len(matches)==1 else normalized


def alias_copy(runs, labels, sources):
    contexts = {doc["id"]:alias_context(doc["text"]) for doc in sources["documents"]}

    def normalize(claim, context):
        claim["target"] = alias_entity(claim.get("target") or "",context,claim.get("scope") in LINEAR_SCOPES)
        claim["segment"] = [alias_entity(value,context,True) for value in claim.get("segment") or []]

    shadow_runs,shadow_labels = deepcopy(runs),deepcopy(labels)
    for record in shadow_runs:
        for claim in record["output"]:
            normalize(claim,contexts[record["id"]])
    for doc in shadow_labels["documents"]:
        for claim in doc["claims"]:
            normalize(claim,contexts[doc["id"]])
    return shadow_runs,shadow_labels


def by_group(scores, labels, sources):
    source_group = {row["id"]:row.get("event_group",row.get("group_id",row["id"]))
                    for row in sources["documents"]}
    eligible = {(doc["id"],claim.get("id",i)) for doc in labels["documents"]
                for i,claim in enumerate(doc["claims"]) if claim.get("strict_eligible")}
    group = defaultdict(lambda: defaultdict(lambda: {"object_matches":0,"strict_eligible":0,"strict_matches":0}))
    for row in scores["pairs"]:
        source,method = row["source"],row["method"]
        out = group[method][source_group[source]]
        out["object_matches"] += int(row["prediction"] is not None)
        strict = (source,row["reference"]) in eligible
        out["strict_eligible"] += int(strict)
        out["strict_matches"] += int(strict and row["prediction"] is not None and not row.get("different_fields",[]))
    return {method:dict(groups) for method,groups in group.items()}


def summary_cost(runs):
    durations = defaultdict(lambda: {"wall":[],"compiler":[]})
    for row in runs:
        arm = durations[row["method"]]
        if "elapsed_ns" in row:
            arm["wall"].append(row["elapsed_ns"]/1e9)
        if "verification_ns" in row:
            arm["compiler"].append(row["verification_ns"]/1e6)
    return {name:{"wall_p50_s":median(dist["wall"]) if dist["wall"] else None,
                  "compiler_p50_ms":median(dist["compiler"]) if dist["compiler"] else None}
            for name,dist in durations.items()}


def compare(runs, labels, sources):
    exact = summarize(runs,labels,sources)
    alternate_runs,alternate_labels = alias_copy(runs,labels,sources)
    alternate = summarize(alternate_runs,alternate_labels,sources)
    return {"exact":exact,"source_alias_diagnostic":alternate,"exact_event_groups":by_group(exact,labels,sources),
            "source_alias_event_groups":by_group(alternate,labels,sources),"timing":summary_cost(runs),
            "alias_scope":"Common suffix spelling, uniquely explicit source suffix and matching source possessive only."}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources",type=Path)
    parser.add_argument("labels",type=Path)
    parser.add_argument("scores",type=Path)
    parser.add_argument("receipts",type=Path,nargs="+")
    args=parser.parse_args()
    runs=[row for path in args.receipts for row in json.loads(path.read_bytes())]
    sources,labels=(json.loads(path.read_bytes()) for path in (args.sources,args.labels))
    result=compare(runs,labels,sources)
    args.scores.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps({key:result[key]["summary"] for key in ("exact","source_alias_diagnostic")},indent=2))
