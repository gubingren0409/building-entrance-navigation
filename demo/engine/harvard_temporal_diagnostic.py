"""Source-clock and role diagnostics after the second confirmation was opened.

This module is evaluated separately from the frozen comparison. It keeps
literal source values and flags inferred date boundaries and venue scope.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json
import re

from harvard_evidence_verifier import NY, candidate_bundle, known, mentions_day, times_in, norm_entity

NUMERIC = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?!\d)")
YEAR_ONLY = re.compile(r"^(20\d\d|19\d\d)$")
DATE_HEADING = re.compile(r"^[A-Za-z]+\s+\d{1,2},?\s+(20\d\d|19\d\d)$")
THROUGH = re.compile(r"\b(?:through|thru)\s+(?:vehicles?|motor traffic|traffic)\b",re.I)
ROAD = re.compile(r"\b(?:vehicular|vehicle|vehicles|motor vehicle|motor vehicles)\b",re.I)
LOCAL_AUTHORITIES = ("harvard.edu","cambridgema.gov")


def date_context(item):
    value=item.get("published_on")
    if value:
        try:
            return date.fromisoformat(value), "published_date"
        except ValueError:
            pass
    heading=item["text"].split("\n",1)[0].strip()
    if match:=YEAR_ONLY.fullmatch(heading) or DATE_HEADING.fullmatch(heading):
        return date(int(match[1]),1,1),"explicit_document_heading_year"
    return None,None


def same_day(day,quote,context):
    if mentions_day(quote,context,day):
        return True
    return any(
        (int(m[1]),int(m[2]))==(day.month,day.day)
        and (int(m[3])==day.year if m[3] else context and context.year==day.year)
        for m in NUMERIC.finditer(quote)
    )


def local_time(raw,item):
    value=known(raw)
    if not value:
        return None
    try:
        if "T" not in value:
            return date.fromisoformat(value)
        moment=datetime.fromisoformat(value)
        if moment.tzinfo is None:
            from urllib.parse import urlsplit
            host=urlsplit(item["url"]).hostname or ""
            if not any(host==d or host.endswith("."+d) for d in LOCAL_AUTHORITIES):
                return None
            first=moment.replace(tzinfo=NY,fold=0)
            second=moment.replace(tzinfo=NY,fold=1)
            if first.utcoffset()!=second.utcoffset():
                return None
            if first.astimezone(timezone.utc).astimezone(NY).replace(tzinfo=None)!=moment:
                return None
            moment=first
        return moment.astimezone(NY)
    except ValueError:
        return None


def quote_for(item,row,key):
    interval=row["anchors"].get(key)
    return item["text"][interval[0]:interval[1]] if interval else ""


def time_value(item, raw, quote, context):
    clock=local_time(raw,item)
    if isinstance(clock,datetime):
        return clock.isoformat() if same_day(clock.date(),quote,context) and (
            clock.hour,clock.minute
        ) in times_in(quote) else None
    return clock.isoformat() if clock and same_day(clock,quote,context) else None


def proof(candidate,row,item):
    event=quote_for(item,row,"event_quote")
    target=quote_for(item,row,"target_quote")
    mode=quote_for(item,row,"mode_quote")
    where=quote_for(item,row,"geometry_quote")
    phase=quote_for(item,row,"phase_quote") or event
    credential=quote_for(item,row,"permission_quote")
    when=date_context(item)
    local_start=quote_for(item,row,"start_quote")
    local_end=quote_for(item,row,"end_quote")
    start=time_value(item,candidate.get("start"),local_start,when[0])
    end=time_value(item,candidate.get("end"),local_end,when[0])
    proof_tags=list(row["uncertainty"])
    details={"source_clock_anchor":when[1],"last_listed_closed_day":None,"location_anchor":None,
             "mode_basis":"explicit" if row["mode"] else "unspecified"}
    def corrected(name):
        verdict=name+"_not_supported"
        if verdict in proof_tags:
            proof_tags.remove(verdict)
    if start:
        row["start"]=start
        corrected("start")
    if end:
        row["end"]=end
        corrected("end")
    # An unambiguous date-only range on a CLOSED line represents closed
    # calendar days, never an observed midnight reopening.
    left=local_time(candidate.get("start"),item)
    right=local_time(candidate.get("end"),item)
    dates_only=isinstance(left,date) and not isinstance(left,datetime) and isinstance(right,date) and not isinstance(right,datetime)
    if (row["action"]=="CLOSE" and dates_only and left<=right and start and end
            and re.search(r"\bclosed\b",event,re.I)
            and re.search(r"(?:through|\d{1,2}\s*[-–—]\s*\d{1,2})",event,re.I)
            and not re.search(r"\b(?:until|approximate|around|expected|tentative)\b",event,re.I)):
        row["end"]=(right+timedelta(days=1)).isoformat()
        details["last_listed_closed_day"]=right.isoformat()
        proof_tags.append("exclusive_date_from_listed_closed_calendar_days")
    scope=row["scope"]
    if scope=="sidewalk":
        match=re.search(r"\b(\d{2,5})\s+(Mass(?:achusetts)?)(?:\.?\s+(?:Ave\.?|Avenue))?\b",target,re.I)
        if match and "mass" in norm_entity(row["target"]):
            row["target"]="massachusetts_avenue"
            details["location_anchor"]=match[1]+" Massachusetts Avenue"
        if not row["mode"] and re.search(r"\bsidewalk\b[^.]{0,24}\bclosed\b",event,re.I):
            row["mode"]=["foot"]
            details["mode_basis"]="derived_sidewalk_facility"
        if re.search(r"\bclosed to (?:the )?public\b",event,re.I):
            row["permission"]="public_access_prohibited"
    if ROAD.search(mode) and "motor_vehicle" in (candidate.get("mode") or []):
        row["mode"]=sorted(set(row["mode"])|{"motor_vehicle"})
        details["mode_basis"]="explicit"
        corrected("explicit_mode")
    if THROUGH.search(mode+" "+quote_for(item,row,"direction_quote")) and "motor_vehicle" in row["mode"]:
        row["direction"]="all_through"
        corrected("direction")
    if re.search(r"\b(?:tentative|subject to change)\b",phase,re.I):
        row["phase"]="tentative"
        corrected("phase")
    elif candidate.get("phase")=="reported" and re.search(r"\b(?:occasionally closed|closed to (?:the )?public)\b",phase,re.I):
        row["phase"]="reported"
        corrected("phase")
    if not row["mode"] and scope=="road_segment" and re.search(r"\bfull road closure\b",event,re.I):
        row["mode_detail"]="full_road_closure_unenumerated"
    if scope in {"building","library_locations","library_service_room"} and not row["mode"]:
        row["mode_detail"]="venue_access_no_transport_mode_named"
    if re.search(r"\bharvard\s+students\s*,\s*faculty\s*,?\s+and\s+staff\b",credential,re.I):
        row["permission"]="harvard_students_faculty_staff"
        corrected("permission")
    if not row["segment"] and where and not details["location_anchor"]:
        details["location_anchor"]=where
    start_kind="minute" if row["start"] and "T" in row["start"] else "day"
    end_kind="minute" if row["end"] and "T" in row["end"] else "day"
    if row["start"] and row["end"]:
        row["precision"]=start_kind if start_kind==end_kind else f"start_{start_kind}_end_{end_kind}"
    elif row["start"] or row["end"]:
        row["precision"]=start_kind if row["start"] else end_kind
    if row["start"] and row["end"] and row["start"]>=row["end"]:
        row["end"]=None
        proof_tags.append("non_positive_interval")
    row.update(uncertainty=proof_tags,temporal_diagnostics=details,usable_as_live_update=False)
    return row


def read_data(source, predictions):
    docs=source["documents"]
    rows=[]
    for item in docs:
        raw=json.loads((predictions/"evidence"/f"{item['id']}.json").read_bytes())["claims"]
        accepted=[]
        rejected=[]
        for candidate in raw:
            subset,issues=candidate_bundle(item,[candidate],gate=True)
            accepted.extend(proof(candidate,row,item) for row in subset)
            rejected.extend(issues)
        from hashlib import sha256
        rows.append({"id":item["id"],"method":"Post-confirmation temporal and role diagnostics",
                     "input_sha256":sha256(item["text"].encode()).hexdigest(),"exit_code":0,
                     "output":accepted,"rejected":rejected})
    return rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources",type=Path)
    parser.add_argument("trial",type=Path)
    parser.add_argument("result",type=Path)
    args=parser.parse_args()
    rows=read_data(json.loads(args.sources.read_bytes()),args.trial)
    args.result.write_text(json.dumps(rows,indent=2,ensure_ascii=False),encoding="utf8")
