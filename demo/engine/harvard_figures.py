"""Render reproducible figures from saved route, accuracy and timing outputs."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
import statistics

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import NullFormatter

from harvard_graph import CambridgeGraph


def save(fig, folder, stem):
    folder.mkdir(exist_ok=True, parents=True)
    fig.savefig(folder/f"{stem}.png", dpi=300, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(folder/f"{stem}.pdf", bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def reroute(results, folder):
    g = CambridgeGraph()
    geometry = {x["case"]: x["result"]["route"] for x in results["slots"]
                if x["case"] in {"before_event", "during_event"}}
    polygon = g.polygon(1006817435)
    before, after = geometry["before_event"], geometry["during_event"]
    extent = (min(p[0] for p in before+after)-28, max(p[0] for p in before+after)+32,
              min(p[1] for p in before+after)-25, max(p[1] for p in before+after)+25)
    fig, ax = plt.subplots(figsize=(10, 7), facecolor="#fffdf7")
    fig.subplots_adjust(bottom=.16)
    ax.set_facecolor("#eef1e3")
    ax.add_collection(LineCollection([[(a,b) for a,b in p.coords] for p in g.segments],
                                     colors="#c2cbb5", linewidths=.55, zorder=1))
    ax.add_collection(PolyCollection([list(p.exterior.coords) for p in g.obstacles],
                                     facecolors="#e4d9c3", edgecolors="#c9b99a", linewidths=.35, zorder=2))
    ax.add_patch(plt.Polygon(list(polygon.exterior.coords), facecolor="#bc573130",
                            edgecolor="#a55035", linewidth=1.2, linestyle="--", zorder=3))
    ax.plot(*zip(*after), color="#fffdf7", lw=7, zorder=4)
    ax.plot(*zip(*after), color="#007266", lw=3.4, zorder=5)
    ax.plot(*zip(*before), color="#253c5b", lw=2, ls=(0,(4,3)), zorder=6)
    for point, title, offset in [(before[0], "Start near Johnston Gate", (11, 12)),
                                 (before[-1], "Lamont east door candidate", (-163,-18))]:
        ax.scatter(*point, s=81, color="#253c5b", edgecolor="#fffdf7", linewidth=1.5, zorder=7)
        ax.annotate(title, point, xytext=offset, textcoords="offset points", fontsize=10, zorder=8,
                    bbox={"boxstyle": "round,pad=.3", "fc": "#fffdf7", "ec": "none"})
    x,y=polygon.centroid.coords[0]
    ax.annotate("Tercentenary Theatre", (x,y), ha="center", fontsize=9, color="#713621")
    ax.plot([extent[0]+10,extent[0]+60],[extent[2]+9]*2,color="#31463b",lw=2)
    ax.text(extent[0]+10,extent[2]+12,"50 m",fontsize=9)
    ax.set(xlim=extent[:2],ylim=extent[2:],aspect="equal",xticks=[],yticks=[])
    for spine in ax.spines.values():
        spine.set_color("#cdd7c8")
    ax.set_title("Same entrance, different route", loc="left", fontsize=21, fontweight="bold", pad=13)
    ax.legend(handles=[Line2D([],[],color="#253c5b",ls="--",label="Before · 379.38 m"),
                       Line2D([],[],color="#007266",lw=3,label="During · 404.20 m"),
                       Patch(fc="#bc573130",ec="#a55035",label="OSM candidate area")],
              loc="upper center",bbox_to_anchor=(.5,-.025),ncol=3,frameon=False)
    fig.text(.12,.06,"Historical snapshot, controlled boundary and entrance eligibility. Yard entry rule evaluated separately.",
             fontsize=9,color="#46584d")
    fig.text(.12,.034,"© OpenStreetMap contributors · ODbL 1.0",fontsize=8,color="#46584d")
    save(fig,folder,"same_door_reroute")


def percentiles(path):
    groups = defaultdict(list)
    with path.open(encoding="utf8") as source:
        for row in csv.DictReader(source):
            groups[row["method"]].append(row)
    result = []
    for method, rows in groups.items():
        ms = [int(x["wall_ns"])/1e6 for x in rows]
        q = statistics.quantiles(ms, n=100, method="inclusive")
        result.append({"method":method,"n":len(rows),"p50_ms":statistics.median(ms),
                       "p95_ms":q[94],"p99_ms":q[98],
                       "median_cpu_ms":statistics.median(int(x["cpu_ns"]) for x in rows)/1e6,
                       "reuse":sum(x["reuse"]=="True" for x in rows),
                       "legal_results":sum(bool(x["cost"]) for x in rows),
                       "peak_sampled_rss":max(int(x["rss_sample"]) for x in rows)})
    return sorted(result,key=lambda x:x["p50_ms"])


def campus_backdrop(ax, graph, bounds):
    ax.set_facecolor("#eef1e3")
    ax.add_collection(LineCollection([list(p.coords) for p in graph.segments],
                                     colors="#c2cbb5", linewidths=.65))
    ax.add_collection(PolyCollection([list(p.exterior.coords) for p in graph.obstacles],
                                     facecolors="#e4d9c3", edgecolors="#c9b99a", linewidths=.45))
    ax.set(xlim=bounds[:2],ylim=bounds[2:],aspect="equal",xticks=[],yticks=[])
    for spine in ax.spines.values():
        spine.set_color("#cdd7c8")


def entrance_plots(results, evidence, folder):
    graph = CambridgeGraph()
    slots = {r["case"]: r["result"] for r in results["slots"]}
    west, east = slots["local_route_before"]["route"],slots["controlled_lamont_door_closed"]["route"]
    figure, ax = plt.subplots(figsize=(8.5,5.3),facecolor="#fffdf7")
    all_pts=west+east
    bounds=(min(p[0] for p in all_pts)-16,max(p[0] for p in all_pts)+13,
            min(p[1] for p in all_pts)-14,max(p[1] for p in all_pts)+18)
    campus_backdrop(ax,graph,bounds)
    ax.plot(*zip(*west),color="#253c5b",lw=2.2,ls="--",label="West candidate · 36.98 m",zorder=4)
    ax.plot(*zip(*east),color="#007266",lw=3.2,label="East candidate · 85.15 m",zorder=3)
    ax.scatter(*west[-1],marker="x",s=100,lw=2.5,color="#923f2a",zorder=6)
    ax.scatter(*east[-1],s=67,color="#007266",edgecolor="white",zorder=6)
    ax.scatter(*west[0],s=65,color="#253c5b",edgecolor="white",zorder=6)
    ax.annotate("West entrance restricted",west[-1],xytext=(-13,12),textcoords="offset points",fontsize=10)
    ax.set_title("Changing entrance after a door restriction",loc="left",weight="bold",size=17)
    ax.legend(loc="upper center",bbox_to_anchor=(.5,-.06),ncol=2,frameon=False)
    figure.text(.13,.06,"Controlled door closure and eligibility. Routes terminate at different doors.",fontsize=9)
    figure.text(.13,.03,"© OpenStreetMap contributors · ODbL 1.0",fontsize=8)
    save(figure,folder,"lamont_entrance_switch")

    file = evidence/"houghton_controlled_route.json"
    if not file.exists():
        return
    houghton = json.loads(file.read_bytes())["route"]
    line=houghton["route"]
    fg, ax = plt.subplots(figsize=(8.5,5.7),facecolor="#fffdf7")
    bounds=(min(p[0] for p in line)-17,max(p[0] for p in line)+16,
            min(p[1] for p in line)-18,max(p[1] for p in line)+18)
    campus_backdrop(ax,graph,bounds)
    ax.plot(*zip(*line),color="#fffdf7",lw=7,zorder=3)
    ax.plot(*zip(*line),color="#007266",lw=3.5,zorder=4,label="Mapped approach · 89.66 m")
    ax.scatter(*line[0],s=65,color="#253c5b",edgecolor="white",zorder=6)
    ax.scatter(*line[-1],s=74,color="#923f2a",edgecolor="white",zorder=6)
    ax.annotate("Solomon Gate · Yard side",line[0],xytext=(-135,-18),textcoords="offset points",fontsize=10)
    ax.annotate("Houghton automatic main entrance",line[-1],xytext=(-36,16),textcoords="offset points",fontsize=10)
    ax.set_title("Last walking segment to the Houghton door",loc="left",weight="bold",size=17)
    ax.legend(loc="upper center",bbox_to_anchor=(.5,-.06),frameon=False)
    fg.text(.13,.05,"Harvard campus pathways · controlled opening-hours test · excludes gate crossing",fontsize=9)
    fg.text(.13,.023,"Basemap © OpenStreetMap contributors · ODbL 1.0",fontsize=8)
    save(fg,folder,"houghton_last_segment")


def widener_entrance_plot(evidence, folder):
    recorded = evidence / "widener_access" / "verification.json"
    if not recorded.is_file():
        return
    data = json.loads(recorded.read_bytes())
    main, alternate = data["same_origin_main"], data["closed_main_alternate"]
    routes = main["route"] + alternate["route"]
    graph = CambridgeGraph()
    fig = plt.figure(figsize=(9.8,6.45),facecolor="#fffdf7")
    ax = fig.add_axes([.06,.14,.57,.73])
    notes = fig.add_axes([.64,.14,.32,.73])
    notes.set(xlim=(0,1),ylim=(0,1))
    notes.axis("off")
    bounds = (min(p[0] for p in routes)-28,max(p[0] for p in routes)+30,
              min(p[1] for p in routes)-20,max(p[1] for p in routes)+25)
    campus_backdrop(ax,graph,bounds)
    ax.plot(*zip(*main["route"]),color="#38577b",lw=2.6,ls="--",zorder=3)
    ax.plot(*zip(*alternate["route"]),color="#007266",lw=3.6,zorder=4)
    ax.scatter(*main["route"][-1],marker="x",s=74,lw=2.2,color="#923f2a",zorder=6)
    ax.scatter(*alternate["route"][-1],s=70,color="#007266",edgecolor="white",zorder=7)
    ax.scatter(*alternate["route"][0],s=68,color="#253c5b",edgecolor="white",zorder=7)
    ax.annotate("North entrance",main["route"][-1],xytext=(-12,-7),
                ha="right",textcoords="offset points",fontsize=10)
    ax.annotate("Start",alternate["route"][0],xytext=(8,-13),
                textcoords="offset points",fontsize=9)
    ax.annotate("Automatic\nentrance approach",alternate["route"][-1],xytext=(10,10),
                textcoords="offset points",fontsize=9)
    fig.text(.075,.925,"Widener Library entrance switch",size=21,weight="bold",color="#233c37")
    notes.plot([0,.21],[.80,.80],color="#38577b",ls="--",lw=2.6)
    notes.text(0,.735,"Original north entrance",fontsize=12,weight="bold",color="#253c5b")
    notes.text(0,.665,f'{main["distance_m"]:.1f} m to the main door',fontsize=11)
    notes.plot([0,.21],[.52,.52],color="#007266",lw=3.6)
    notes.text(0,.455,"Massachusetts Avenue",fontsize=12,weight="bold",color="#007266")
    notes.text(0,.385,f'{alternate["distance_m"]:.1f} m to the exterior approach',fontsize=11)
    notes.text(0,.245,"Same map click and access profile.\nThe change follows a controlled\nmain entrance closure.",
               fontsize=10,linespacing=1.35,va="top")
    notes.text(0,.055,"The new route ends 0.73 m from\nthe official automatic door.",
               fontsize=9,linespacing=1.35,color="#46584d")
    x0,y0=bounds[0]+10,bounds[2]+11
    ax.plot([x0,x0+25],[y0,y0],color="#31463b",lw=2)
    ax.text(x0,y0+2,"25 m",fontsize=9)
    fig.text(.075,.058,"Controlled library access · Path reference Harvard campus map",fontsize=9)
    fig.text(.075,.032,"Basemap © OpenStreetMap contributors · ODbL 1.0",fontsize=8)
    save(fig,folder,"widener_entrance_switch")


def street_approach_plot(evidence, folder):
    path = evidence/"street_junctions"/"validated_routes.json"
    if not path.is_file():
        return
    records = json.loads(path.read_bytes())["street_origins"]
    graph = CambridgeGraph()
    size = [list(zip(*record["route"]["route"])) for record in records]
    width = max(max(x)-min(x) for x,_ in size) + 36
    height = max(max(y)-min(y) for _,y in size) + 32
    fig, axes = plt.subplots(1,2,figsize=(10.6,5.7),facecolor="#fffdf7")
    fig.subplots_adjust(left=.045,right=.97,top=.85,bottom=.20,wspace=.10)
    for ax, record in zip(axes,records):
        result = record["route"]
        route = result["route"]
        street_edges = len(result["native_arc_ids"])
        street, campus = route[:street_edges+1],route[street_edges+1:]
        xs, ys = zip(*route)
        cx,cy = (min(xs)+max(xs))/2,(min(ys)+max(ys))/2
        bounds = (cx-width/2,cx+width/2,cy-height/2,cy+height/2)
        campus_backdrop(ax,graph,bounds)
        ax.plot(*zip(*street),color="#38577b",lw=3,label="City sidewalk route",zorder=4)
        ax.plot(*zip(*campus),color="#007266",lw=3,label="Harvard path",zorder=4)
        ax.scatter(*street[0],s=55,color="#38577b",edgecolor="white",zorder=6)
        ax.scatter(*campus[-1],s=55,color="#007266",edgecolor="white",zorder=6)
        ax.scatter(*street[-1],s=67,marker="D",facecolors="#fffdf7",edgecolors="#923f2a",zorder=7)
        ax.annotate("Start",street[0],xytext=(3,9),textcoords="offset points",fontsize=9)
        ax.annotate("Yard side",campus[-1],xytext=(0,10),textcoords="offset points",fontsize=9)
        x0,y0 = bounds[0]+5,bounds[2]+4
        ax.plot([x0,x0+15],[y0,y0],lw=2,color="#46584d")
        ax.text(x0,y0+1.4,"15 m",fontsize=8)
        ax.set_title(f'{result["street_junction"]["gate"]} · {result["distance_m"]:.1f} m',
                     loc="left",fontsize=12,weight="bold")
    fig.suptitle("Walk from the public sidewalk into Harvard Yard",
                 x=.07,y=.96,ha="left",fontsize=18,weight="bold",color="#233c37")
    fig.legend(handles=[
        Line2D([],[],color="#38577b",lw=3,label="Mapped city sidewalk"),
        Line2D([],[],color="#007266",lw=3,label="Surveyed campus path"),
        Line2D([],[],color="#923f2a",marker="D",ls="none",mfc="#fffdf7",label="Reviewed junction"),
    ],ncol=3,loc="lower center",bbox_to_anchor=(.5,.095),frameon=False)
    fig.text(.07,.064,"Browser test origins · Published winter entry window",fontsize=9)
    fig.text(.07,.033,"Basemap © OpenStreetMap contributors · ODbL 1.0",fontsize=8)
    save(fig,folder,"harvard_street_gate_routes")


def street_latency_plot(evidence, folder):
    path = evidence/"street_junctions"/"matched_preflight"/"street_feeder_latency.json"
    if not path.is_file():
        return
    results = json.loads(path.read_bytes())
    fig, axes = plt.subplots(1,2,figsize=(10.2,4.35),facecolor="#fffdf7")
    methods = ("dijkstra","astar","reachable_dijkstra")
    names = ("Dijkstra","A*","Reachability check + Dijkstra")
    colors = ("#395376","#a26449","#007266")
    titles = ("All requests", "By outcome")
    panels = ((("P50","p50_ms"),("P95","p95_ms"),("P99","p99_ms")),
              (("Route found","p50_route_ms"),("Route refused","p50_refused_ms")))
    for ax, panel, title in zip(axes,panels,titles):
        for i, (method,color) in enumerate(zip(methods,colors)):
            for row, (_,key) in enumerate(panel):
                value = results["summary"][method][key]
                ax.barh(row+(i-1)*.19,value,height=.17,color=color,zorder=3)
                ax.text(value+.022,row+(i-1)*.19,f"{value:.2f}",va="center",fontsize=8)
        ax.set_title(title,loc="left",weight="bold")
        ax.set_yticks(range(len(panel)),[name for name,_ in panel])
        ax.set_xlim(0,1.76)
        ax.invert_yaxis()
        ax.set_xlabel("Milliseconds per request")
        ax.grid(axis="x",alpha=.17,zorder=0)
        ax.spines[["top","right","left"]].set_visible(False)
    fig.suptitle("Checking sidewalk reachability before searching",x=.06,ha="left",fontsize=17,
                 weight="bold",color="#233c37")
    fig.legend([Patch(fc=color) for color in colors],names,ncol=3,loc="lower center",
               bbox_to_anchor=(.5,.078),frameon=False)
    fig.text(.06,.043,"30 street origins × 24 runs per method · Route API and output serialization",fontsize=8.5)
    fig.text(.06,.013,"Outcome panel shows median time. One-time reachability build median 0.68 ms.",fontsize=8.5)
    fig.tight_layout(rect=(.02,.16,1,.91))
    save(fig,folder,"street_feeder_latency")


def door_terminal_plot(evidence, folder):
    report = evidence/"door_terminal_evidence"/"outline_comparison.json"
    if not report.is_file():
        return
    doors = json.loads(report.read_bytes())["doors"]
    fig,axes = plt.subplots(1,len(doors),figsize=(10.45,4.65),facecolor="#fffdf7")
    fig.subplots_adjust(left=.055,right=.97,bottom=.22,top=.81,wspace=.16)
    style = {"OSM":("#395376","-"),"Cambridge":("#ac6748","--")}
    for ax,record in zip(axes,doors):
        world_x,world_y = record["terminal"]
        local = lambda points: [(x-world_x,y-world_y) for x,y in points]
        ax.set_facecolor("#eef1e3")
        for layer in record["comparison"]:
            color,dash = style[layer["source"]]
            ax.plot(*zip(*local(layer["outline_exterior"])),color=color,lw=1.7,ls=dash,zorder=2)
        ax.plot(*zip(*local(record["campus_geometry"])),color="#007266",lw=3.2,zorder=4)
        ax.scatter(0,0,s=55,color="#923f2a",edgecolors="white",zorder=5)
        ax.plot([-2.01,-1.01],[-1.96,-1.96],color="#46584d",lw=1.6)
        ax.text(-2.01,-1.83,"1 m",fontsize=8)
        ax.set_title(record["building"].title(),loc="left",weight="bold",fontsize=12)
        ax.set(xlim=(-2.4,2.4),ylim=(-2.35,2.35),aspect="equal",xticks=[],yticks=[])
        for edge in ax.spines.values():
            edge.set_color("#cdd7c8")
    handles=[Line2D([],[],color=color,ls=line,label=source+" outline") for source,(color,line) in style.items()]
    handles.extend((Line2D([],[],color="#007266",lw=3,label="Harvard campus path"),
                    Line2D([],[],color="#923f2a",marker="o",ls="none",label="Harvard door point")))
    fig.suptitle("Building outlines at three Harvard entrance thresholds",x=.06,y=.965,ha="left",
                 weight="bold",fontsize=17,color="#233c37")
    fig.legend(handles=handles,ncol=4,loc="lower center",bbox_to_anchor=(.5,.095),frameon=False,fontsize=9)
    fig.text(.056,.059,"Map overlays centered at each door. Measurements represent source geometry.",fontsize=9)
    fig.text(.056,.029,"Cambridge Buildings · Harvard Campus Map · © OpenStreetMap contributors",fontsize=8)
    save(fig,folder,"door_terminal_outline_comparison")


def latency(paths, folder):
    stats = {p.stem: percentiles(p) for p in paths}
    fig, axs = plt.subplots(1,len(paths),figsize=(6.0*len(paths),5.6),squeeze=False,facecolor="#fffdf7")
    names = {"joint_astar_reuse":"Joint A* with reuse", "joint_dijkstra":"Joint Dijkstra",
             "joint_astar":"Joint A*", "reuse_astar":"Per-door A* with reuse", "astar_per_door":"Per-door A*",
             "dijkstra_per_door":"Per-door Dijkstra", "static_reverse_potential":"Static reverse potential"}
    for (stem, rows), ax in zip(stats.items(), axs[0]):
        for field, c, marker in [("p50_ms","#007266","o"),("p95_ms","#38577b","s"),("p99_ms","#a34f30","^")]:
            ax.scatter([x[field] for x in rows],range(len(rows)),label=field.split("_")[0].upper(),
                       c=c,marker=marker,s=45,zorder=4)
        ax.set(yticks=range(len(rows)),yticklabels=[names[x["method"]] for x in rows],
               xscale="log",xlabel="Milliseconds per update (log scale)")
        ax.set_title(stem.replace("_", " ").title(),loc="left",weight="bold")
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.invert_yaxis()
        ax.grid(True,axis="x",alpha=.2)
        ax.spines[["right","top"]].set_visible(False)
        ax.legend(loc="lower right",frameon=False)
    fig.tight_layout()
    save(fig,folder,"planning_latency")
    (folder/"planning_latency_data.json").write_text(json.dumps(stats,indent=2),encoding="utf8")


def detection(paths, folder):
    fig, axs = plt.subplots(1,len(paths),figsize=(5.8*len(paths),4.1),squeeze=False,facecolor="#fffdf7")
    keys = [("BASE","NYC baseline"),("A+B","NYC joint"),("Harvard lexical baseline","Harvard lexical"),
            ("Harvard","Harvard adapted")]
    for path, ax in zip(paths,axs[0]):
        data = json.loads(path.read_bytes())
        stats=data["summary"]
        for i,(method,label) in enumerate(keys):
            r=stats[method]
            denom = r["scope_n"]
            ax.barh(i, r["scope_hit"],height=.52,color="#007266" if method=="Harvard" else "#739483")
            ax.text(r["scope_hit"]+.12,i,f'{r["scope_hit"]}/{denom}',va="center",fontsize=10)
        ax.set(yticks=range(4),yticklabels=[b for a,b in keys],xlim=(0,denom+1),
               xlabel="Reference claims with matching action, object and scope")
        ax.set_title(data["partition"].replace("_"," ").title(),loc="left",weight="bold")
        ax.invert_yaxis()
        ax.grid(True,axis="x",alpha=.18,zorder=0)
        ax.spines[["right","top"]].set_visible(False)
    fig.tight_layout()
    save(fig,folder,"notice_scope_results")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence",type=Path)
    a=p.parse_args()
    location=a.evidence/"figures"
    archive = a.evidence/"first_chain_latest.json"
    results=json.loads((archive if archive.is_file() else a.evidence/"first_chain.json").read_bytes())
    reroute(results,location)
    entrance_plots(results,a.evidence,location)
    widener_entrance_plot(a.evidence,location)
    street_approach_plot(a.evidence,location)
    street_latency_plot(a.evidence,location)
    door_terminal_plot(a.evidence,location)
    latency([a.evidence/f"{name}_benchmark.csv" for name in ("campus","city","local")],location)
    detection([a.evidence/"detector_dev_scores.json",a.evidence/"detector_reserve_scores.json"],location)
