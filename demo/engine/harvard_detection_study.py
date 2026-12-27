"""Run the actual four NYC source detectors and the Harvard adaptation on the same text."""
from datetime import datetime
from hashlib import sha256
import importlib.util
from pathlib import Path
from time import perf_counter_ns
import argparse
import json

from harvard_navigation import encode_claim
from harvard_notices import extract
from harvard_structured import interpret


def read_inputs(folder):
    docs = {}
    for row in json.loads((folder / "sources_initial/receipt.json").read_bytes()):
        if row["status"] == "FETCHED":
            docs[row["id"]] = {
                "url": row["url"], "text": (folder / "sources_initial" / row["text"]).read_text(encoding="utf8"),
                "observed_at": datetime.fromisoformat(row["checked_at"]), "input_kind": "parsed_official_html"
            }
    for row in json.loads((folder / "inspected_source_excerpts.json").read_bytes()):
        docs.setdefault(row["id"], {
            "url": row["url"], "text": row["text"], "observed_at": None, "input_kind": row["source_access"]
        })
    return docs


def load_nyc(root):
    file = root / "accuracy_5h_20261129/source_ab_joint_5h/common.py"
    spec = importlib.util.spec_from_file_location("nyc_four_arm_transfer", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(docs, nyc):
    groups = {"BASE": ("C0", "C0"), "A": ("Clex", "C0"), "B": ("C0", "Cdirect"), "A+B": ("Clex", "Cdirect")}
    results = []
    for key in sorted(docs):
        doc = docs[key]
        source_text = doc["text"]
        meta = {"id": key, "kind": doc["input_kind"], "url": doc["url"],
                "text_sha256": sha256(source_text.encode("utf8")).hexdigest()}
        for method, (typed, mode) in groups.items():
            t0 = perf_counter_ns()
            tp = nyc.typed.prepare(source_text)
            mp = nyc.mode.prepare(source_text)
            t = nyc.typed.predict(tp, typed)
            m = nyc.mode.predict(mp, mode)
            facts, audit = nyc.merge(t["typed_events"], m["mode_claims"])
            output = {"base_entries": tp["legacy_entries"], "facts": facts, "audit": audit}
            json.dumps(output, ensure_ascii=False).encode()
            results.append({**meta, "method": method, "elapsed_ns": perf_counter_ns()-t0, "output": output})
        for method, typed, scoped in (("Harvard lexical baseline", False, False),
                                      ("Harvard", True, True), ("Harvard no typed actions", False, True),
                                      ("Harvard no mode scope", True, False)):
            t0 = perf_counter_ns()
            claims = list(map(encode_claim, extract(source_text, doc["url"],
                                                    observed_at=doc["observed_at"], typed=typed, scoped=scoped)))
            json.dumps(claims, ensure_ascii=False).encode()
            results.append({**meta, "method": method, "elapsed_ns": perf_counter_ns()-t0, "output": claims})
        for method, guard, context in (("Harvard structured", True, True),
                                       ("Harvard structured without scope guard", False, True),
                                       ("Harvard scope guard only", True, False)):
            t0 = perf_counter_ns()
            claims = list(map(encode_claim, interpret(
                source_text, doc["url"], observed_at=doc["observed_at"], scope_guard=guard, contextual=context
            )))
            json.dumps(claims, ensure_ascii=False).encode()
            results.append({**meta, "method": method, "elapsed_ns": perf_counter_ns()-t0, "output": claims})
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("nyc", type=Path)
    p.add_argument("evidence", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--additional-inputs", type=Path)
    a = p.parse_args()
    inputs = read_inputs(a.evidence)
    if a.additional_inputs:
        for item in json.loads(a.additional_inputs.read_bytes()):
            inputs[item["id"]] = {"url": item["url"], "text": item["text"],
                                  "observed_at": None, "input_kind": item.get("source_access", "archived_excerpt")}
    rows = run(inputs, load_nyc(a.nyc.resolve()))
    a.output.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf8")
    print(len(rows), "document-method slots")
