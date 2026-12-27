"""Blind scoring with disclosed normalization shared by all detector arms."""
from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import argparse
import json
import re

from harvard_evidence_verifier import known, norm_entity


SCOPE_ALIASES = {"street":"road_segment","service_room":"library_service_room"}
PHASE_ALIASES = {"planned":"announced","scheduled":"announced","observed":"reported"}
CORE_FIELDS = ("mode","mode_detail","direction","phase","start","end","permission","precision","approximate")


def modes(values):
    if isinstance(values,str):
        values = {"foot_and_bicycle":["foot","bicycle"],"all_modes":["all_modes"]}.get(values,[values])
    return sorted(set(item for item in values or [] if known(item)))


def canonical(raw, *, reference=False):
    row=dict(raw)
    target=norm_entity(row.get("target"))
    scope=norm_entity(row.get("scope")).replace(" ","_")
    scope=SCOPE_ALIASES.get(scope,scope)
    side=known(row.get("side"))
    segment=row.get("segment") or []
    if not reference and not segment and (m:=re.search(r"\s+between\s+(.+?)\s+and\s+(.+)$",target)):
        target,segment=target[:m.start()],list(m.groups())
    if scope=="sidewalk" and not side and (m:=re.search(r"\s+(north|south|east|west)(?: side)? sidewalk$",target)):
        target,side=target[:m.start()],m[1]
    if scope=="library_locations":
        target=re.sub(r"^all\s+", "", target)
    phase=known(row.get("phase"))
    row.update(
        target=target,scope=scope,action=(known(row.get("action")) or "").upper(),
        side=side.casefold() if side else None,
        segment=sorted(norm_entity(x) for x in segment),mode=modes(row.get("mode")),
        phase=PHASE_ALIASES.get(phase,phase),
    )
    for field in ("direction","mode_detail","start","end","permission","precision"):
        row[field]=known(row.get(field))
    return row


def same_object(ref,pred):
    return all(pred[k]==ref[k] for k in ("action","target","scope","side","segment"))


def compare_fields(ref,pred):
    not_exact=[]
    for key in CORE_FIELDS:
        a=ref.get(key)
        b=pred.get(key)
        if key=="approximate":
            if a is not None and bool(a)!=bool(b):
                not_exact.append(key)
        elif a is not None and a!=b:
            not_exact.append(key)
    for key in ref.get("required_unknown",[]):
        if pred.get(key) not in (None,[],False,"unknown"):
            not_exact.append(key)
    if not ref.get("mode") and pred.get("mode"):
        not_exact.append("mode")
    return sorted(set(not_exact))


def paired(references,predictions):
    """Prioritize one-to-one object matches, then strict and partial fields."""
    matches=[
        [(j,compare_fields(ref,pred)) for j,pred in enumerate(predictions) if same_object(ref,pred)]
        for ref in references
    ]
    @lru_cache(maxsize=None)
    def choose(i,used):
        if i==len(references):
            return (0,0,0),()
        best,rest=choose(i+1,used)
        results=(None,)+rest
        for index,issues in matches[i]:
            if index in used:
                continue
            nxt,tail=choose(i+1,used|{index})
            score=(nxt[0]+1,nxt[1]+int(bool(references[i].get("strict_eligible")) and not issues),nxt[2]-len(issues))
            if score>best or (score==best and results[0] is None):
                best,results=score,((index,issues),)+tail
        return best,results
    return choose(0,frozenset())[1]


def summarize(runs,labels,sources):
    ref={r["id"]:r["claims"] for r in labels["documents"]}
    inputs={x["id"]:sha256(x["text"].encode("utf8")).hexdigest() for x in sources["documents"]}
    stats=defaultdict(lambda:{
        "documents":0,"failed_documents":0,"targets":0,"predictions":0,"object_matches":0,
        "strict_eligible":0,"strict_matches":0,"unmatched_predictions":0,
        "explicit_mode_n":0,"explicit_mode_match":0,"unknown_mode_overclaim":0
    })
    details=[]
    seen=set()
    for source in runs:
        key,arm=source["id"],source["method"]
        if key not in ref or (key,arm) in seen or source["input_sha256"]!=inputs.get(key):
            raise ValueError(f"Unmatched, duplicate or changed input for {arm} {key}")
        seen.add((key,arm))
        counts=stats[arm]
        counts["documents"]+=1
        counts["failed_documents"]+=int(source.get("exit_code")!=0 or bool(source.get("error")))
        expected=[canonical(c,reference=True) for c in ref[key]]
        actual=[canonical(c) for c in source["output"]]
        pairs=paired(expected,actual)
        counts["targets"]+=len(expected)
        counts["predictions"]+=len(actual)
        assigned=set()
        for i,(gold,pair) in enumerate(zip(expected,pairs)):
            counts["strict_eligible"]+=int(gold.get("strict_eligible",False))
            counts["explicit_mode_n"]+=int(bool(gold["mode"]))
            entry={"source":key,"method":arm,"reference":gold.get("id",i),"prediction":None}
            if pair is not None:
                j,issues=pair
                assigned.add(j)
                counts["object_matches"]+=1
                counts["strict_matches"]+=int(gold.get("strict_eligible",False) and not issues)
                counts["explicit_mode_match"]+=int(bool(gold["mode"]) and "mode" not in issues)
                counts["unknown_mode_overclaim"]+=int(not gold["mode"] and bool(actual[j]["mode"]))
                entry.update(prediction=j,different_fields=issues)
            details.append(entry)
        counts["unmatched_predictions"]+=len(actual)-len(assigned)
    for method in stats:
        missing=set(ref)-{key for key,arm in seen if arm==method}
        if missing:
            raise ValueError(f"Arm {method} missing {sorted(missing)}")
    return {"partition":labels.get("partition"),"summary":stats,"pairs":details,
            "object_fields":["action","target","scope","side","segment"],"strict_fields":CORE_FIELDS}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs",type=Path)
    p.add_argument("labels",type=Path)
    p.add_argument("sources",type=Path)
    p.add_argument("result",type=Path)
    args=p.parse_args()
    score=summarize(*(json.loads(path.read_bytes()) for path in (args.runs,args.labels,args.sources)))
    args.result.write_text(json.dumps(score,indent=2,ensure_ascii=False),encoding="utf8")
    print(json.dumps(score["summary"],indent=2))
