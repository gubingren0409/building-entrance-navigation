"""Build an OSRM request path or inspect a saved response offline. No server calls."""
import argparse, hashlib, json, math
from pathlib import Path
INPUTS=Path(__file__).resolve().parents[1]/'inputs'/'route_inputs.json'
def require(ok,why):
    if not ok:raise ValueError(why)
def number(x):
    return type(x) in (int,float) and math.isfinite(x)
def point(p):
    require(isinstance(p,list) and len(p)==2 and all(number(v) for v in p) and abs(p[0])<=180 and abs(p[1])<=90,'INVALID_LONLAT')
    return p
def arc(p,q):
    """Spherical distance for a serialization check only, never used for graph cost."""
    lon,lat=map(math.radians,p)
    lo,la=map(math.radians,q)
    h=math.sin((la-lat)/2)**2+math.cos(lat)*math.cos(la)*math.sin((lo-lon)/2)**2
    return 12742017.6 * math.asin(min(1,math.sqrt(h)))
def path_for(case):
    loc=lambda x: ','.join(f'{v:.9f}' for v in point(x))
    return ('/route/v1/foot/'+loc(case['s_lonlat'])+';'+loc(case['b_lonlat'])+
            '?alternatives=false&geometries=geojson&overview=full&steps=false')
def inspect(case,doc):
    require(isinstance(doc,dict) and doc.get('code')=='Ok','OSRM_NOT_OK')
    ways=doc.get('waypoints')
    routes=doc.get('routes')
    require(isinstance(ways,list) and len(ways)==2 and all(isinstance(p,dict) for p in ways),'WAYPOINTS')
    require(isinstance(routes,list) and len(routes)==1 and isinstance(routes[0],dict),'ROUTES')
    r=routes[0];line=r.get('geometry')
    require(isinstance(line,dict) and line.get('type')=='LineString','NEED_GEOJSON')
    pts=line.get('coordinates')
    require(isinstance(pts,list) and len(pts)>=2,'BAD_GEOMETRY')
    for p in pts:point(p)
    require(number(r.get('distance')) and r['distance']>=0,'BAD_DISTANCE')
    a,b=[point(w.get('location')) for w in ways]
    first,last=pts[0],pts[-1]
    ga,gb=arc(a,first),arc(b,last)
    check= max(ga,gb)<=0.20
    out=dict(case=case['case'],expected_path=path_for(case),route_index=0,
             s_requested=case['s_lonlat'],b_requested=case['b_lonlat'],
             s_waypoint=a,t_waypoint=b,first_geometry=first,last_geometry=last,
             s_gap_m=ga,t_gap_m=gb,s_requested_to_first_m=arc(case['s_lonlat'],first),
             b_requested_to_last_m=arc(case['b_lonlat'],last),
             serialized_geometry_m=sum(arc(u,v) for u,v in zip(pts,pts[1:])),
             osrm_distance_m=r['distance'],geometry_points=len(pts),
             status='ENDPOINTS_AGREE' if check else 'CHECK_ENDPOINT_MISMATCH',
             t_candidate_lonlat=last if check else None)
    return out
if __name__=='__main__':
    pa=argparse.ArgumentParser(description=__doc__)
    pa.add_argument('case')
    pa.add_argument('saved_response',type=Path,nargs='?')
    a=pa.parse_args()
    cases={r['case']:r for r in json.loads(INPUTS.read_bytes())}
    if a.case not in cases:pa.error('unknown case')
    c=cases[a.case]
    if a.saved_response is None:print(path_for(c))
    else:
        raw=a.saved_response.read_bytes()
        result=inspect(c,json.loads(raw))
        result['raw_sha256']=hashlib.sha256(raw).hexdigest()
        print(json.dumps(result,indent=2,allow_nan=False))
        if result['t_candidate_lonlat'] is None:raise SystemExit(2)
