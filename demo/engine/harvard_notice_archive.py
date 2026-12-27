"""Keep the exact verified Brattle publisher responses needed to audit routing."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from harvard_crosswalk_network import brattle_scope
from harvard_navigation import encode_claim
from harvard_sources import MAX_BYTES


RESPONSE_BYTES = "_brattle_response_bytes"
NOT_EVIDENCE = {"observed_at", "evidence_start", "evidence_end"}


def reviewed_claim(claim):
    return (claim.phase == "announced" and claim.precision == "minute"
            and claim.start is not None and claim.end is not None and claim.start < claim.end
            and brattle_scope(claim.source, claim.target, claim.scope, claim.mode, claim.action))


def claim_json(claim):
    return json.dumps(encode_claim(claim), sort_keys=True, separators=(",", ":"))


def window_id(claim):
    fields = {name: value for name, value in encode_claim(claim).items() if name not in NOT_EVIDENCE}
    return sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def same_schedule(old, new):
    return (old.source, old.key, old.target, old.action, old.scope, old.mode, old.permission, old.gates, old.start, old.end) == (
        new.source, new.key, new.target, new.action, new.scope, new.mode, new.permission, new.gates, new.start, new.end)


def initialize_archive(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS brattle_documents (
            digest TEXT PRIMARY KEY, raw_bytes INTEGER NOT NULL, body BLOB NOT NULL
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS brattle_receipts (
            source_url TEXT NOT NULL, window_id TEXT NOT NULL, phase TEXT NOT NULL,
            observed_at TEXT NOT NULL, read_completed_at TEXT NOT NULL, digest TEXT NOT NULL, charset TEXT NOT NULL,
            claim TEXT NOT NULL, PRIMARY KEY (source_url, window_id, phase),
            FOREIGN KEY (digest) REFERENCES brattle_documents(digest)
        )
    """)


def record_archive(connection, rows, previous, accepted_states):
    for row in rows:
        if row["status"] not in accepted_states or RESPONSE_BYTES not in row:
            continue
        body, charset, completed = row[RESPONSE_BYTES]
        observed = row["checked_at"]
        for claim in row["claims"]:
            if not reviewed_claim(claim) or claim.source != row["url"] or claim.observed_at != observed:
                continue
            url, window = claim.source, window_id(claim)
            known = {phase for phase, in connection.execute(
                "SELECT phase FROM brattle_receipts WHERE source_url=? AND window_id=?", (url, window))}
            if observed < claim.start:
                phase = "before_window"
            elif observed < claim.end:
                phase = "within_window"
            else:
                prior = previous.get(row["id"], {})
                tracked = [(prior["checked_at"], old) for old in prior.get("claims", ())]
                tracked.extend(prior.get("retained_claims", ()))
                seen_before_end = any(reviewed_claim(old) and when < claim.end and same_schedule(old, claim)
                                      for when, old in tracked)
                if not seen_before_end and not known.intersection({"before_window", "within_window"}):
                    continue
                phase = "after_window_read"
            if phase in known:
                continue
            digest = row["hash"]
            if len(body) > MAX_BYTES or sha256(body).hexdigest() != digest:
                raise ValueError("The exact verified publisher response could not be archived")
            if connection.execute("SELECT 1 FROM brattle_documents WHERE digest=?", (digest,)).fetchone() is None:
                connection.execute("INSERT INTO brattle_documents VALUES (?, ?, ?)", (digest, len(body), body))
            connection.execute("INSERT INTO brattle_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (url, window, phase, observed.isoformat(), completed.isoformat(), digest, charset, claim_json(claim)))


def export_archive(state, folder):
    """Verify and export local archived bytes. This export is not a routing input."""
    connection_uri = state.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(connection_uri, uri=True, timeout=2)) as connection:
        connection.row_factory = sqlite3.Row
        schemas = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        receipts = []
        if "brattle_receipts" in schemas:
            receipts = [dict(row) for row in connection.execute("""
                SELECT source_url, window_id, phase, observed_at, read_completed_at, brattle_receipts.digest AS digest,
                       charset, claim, raw_bytes FROM brattle_receipts LEFT JOIN brattle_documents USING (digest)
                ORDER BY observed_at, source_url, window_id, phase
            """)]
        folder.mkdir(parents=True, exist_ok=False)
        exported = set()
        for receipt in receipts:
            digest, size = receipt["digest"], receipt["raw_bytes"]
            if digest not in exported:
                if size is None or not 0 < size <= MAX_BYTES:
                    raise ValueError("Missing archived response or invalid original size")
                body, = connection.execute("SELECT body FROM brattle_documents WHERE digest=? AND length(body)=?",
                                           (digest, size)).fetchone() or (b"",)
                if len(body) != size or sha256(body).hexdigest() != digest:
                    raise ValueError("Archived publisher bytes failed integrity verification")
                (folder / f"{digest}.html").write_bytes(body)
                exported.add(digest)
            receipt["file"] = f"{digest}.html"
            receipt["claim"] = json.loads(receipt["claim"])
    manifest = {"kind": "official_publisher_reads", "receipts": receipts, "documents": len(exported)}
    (folder / "publisher_receipts.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("state", type=Path, help="SQLite navigation state")
    cli.add_argument("output", type=Path, help="New directory for the verified receipts and raw HTML")
    arguments = cli.parse_args()
    result = export_archive(arguments.state, arguments.output)
    print(f"Exported {len(result['receipts'])} observations and {result['documents']} distinct publisher bodies.")
