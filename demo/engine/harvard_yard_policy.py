"""Reviewed seasonal Yard gate policy with a separately bounded public window."""
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from hashlib import sha256
import json

from harvard_notices import NY
from harvard_graph import PROJECT


DEFAULT_POLICY = Path(__file__).resolve().parents[1]/"harvard_yard_review.json"
GATE_POINTS = (
    ("Johnston",152,-71.11849194,42.37468365),
    ("Meyer (Thayer)",136,-71.11673357,42.37560360),
    ("Solomon",134,-71.11505252,42.37292301),
    ("Sever",135,-71.11470971,42.37423429),
    ("Wadsworth",132,-71.11832855,42.37332990),
    ("Widener",139,-71.11667947,42.37288595),
)
GATE_MARKERS = tuple({"name":name,"oid":oid,"xy":PROJECT.transform(lon,lat)}
                     for name,oid,lon,lat in GATE_POINTS)
DEXTER_GATE_ID = "dexter_gate"
DEXTER_GATE = {
    "id": DEXTER_GATE_ID, "name": "Dexter Gate", "oid": 130,
    "xy": PROJECT.transform(-71.11626596461541, 42.37276546285385),
    "identity_source": "https://harvardplanning.emuseum.com/sites/2019/class-of-1890-gate",
}
DEXTER_ALIASES = frozenset({"dexter", "dexter gate", "class of 1890 gate"})


@dataclass(frozen=True)
class YardPolicy:
    data: dict
    start: datetime
    end: datetime
    public_from: date
    public_through: date
    observed: date
    checksum: str

    @classmethod
    def load(cls, path=DEFAULT_POLICY):
        if not path.is_file():
            return None
        raw=path.read_bytes()
        data=json.loads(raw)
        start,end=(datetime.fromisoformat(data[k]) for k in ("start","end"))
        first,last,checked=(date.fromisoformat(data[k]) for k in ("public_from","public_through","observed_on"))
        if start.tzinfo is None or end.tzinfo is None or end<=start or last<first or not start.date()<=checked<=end.date():
            raise ValueError("Invalid reviewed Yard interval")
        if (data["source"]!="https://accessibility.harvard.edu/campus-access"
                or data["public_source"]!="https://www.harvard.edu/visit/"
                or data["mapped_gate"]!="Solomon" or data["pathway_oid"]!=36905 or data["gate_oid"]!=134):
            raise ValueError("Reviewed pathway and gate are inconsistent")
        return cls(data,start,end,first,last,checked,sha256(raw).hexdigest())

    def active(self, now):
        return self.start<=now<self.end and now.astimezone(NY).date()>=self.observed

    def view(self, now):
        if not self.active(now):
            return None
        entry_gates = self.data["permitted_entry_gates"]
        result = {
            "id":self.data["id"],"status":"REVIEWED_POSTED_SCHEDULE","source":self.data["source"],
            "public_source":self.data["public_source"],"reviewed_date":self.observed.isoformat(),
            "start":self.start.isoformat(),"end":self.end.isoformat(),
            "entry_gates":entry_gates,
            "public_access_posted":self.public_from<=now.astimezone(NY).date()<=self.public_through,
            "mapped_gate":self.data["mapped_gate"],"gate_oid":self.data["gate_oid"],
            "entry_markers":[p for p in GATE_MARKERS if p["name"] in entry_gates],
            "map_source":"https://mapprod.cadm.harvard.edu/server/rest/services/Hosted/POI_Layer_View/FeatureServer/5",
            "review_sha256":self.checksum,
            "timezone":"America/New_York",
            "timing_basis":self.data["timing_basis"],"status_basis":self.data["status_basis"],
        }
        if self.data.get("entry_list_exhaustive") is True and not any(
            str(name).strip().casefold() in DEXTER_ALIASES for name in entry_gates
        ):
            result["entry_restrictions"] = [{**DEXTER_GATE, "status": "ENTRY_NOT_LISTED",
                                             "scope": "entry_only", "source": result["source"],
                                             "end": result["end"]}]
        return result


class ReviewedYardStore:
    """Reload locally reviewed records when their bytes change."""
    def __init__(self,path=DEFAULT_POLICY):
        self.path=Path(path)
        self.revision=None
        self.policy=None

    def load(self):
        try:
            stat=self.path.stat()
            key=(stat.st_mtime_ns,stat.st_size)
            if key==self.revision:
                return self.policy
            if stat.st_size>20000:
                raise ValueError("Yard record exceeds expected size")
            policy=YardPolicy.load(self.path)
            self.policy,self.revision=policy,key
        except (OSError,ValueError,KeyError,TypeError):
            self.policy,self.revision=None,None
        return self.policy
