"""Generate paired confirmation and browser-update figures from recorded results."""
from pathlib import Path
import argparse
import json

import matplotlib.pyplot as plt

from harvard_figures import save


def claim_plot(folder):
    run=folder/"second_confirmation_v3"
    scores=json.loads((run/"scores.json").read_bytes())["summary"]
    diagnostic=next(iter(json.loads((run/"posthoc_scores.json").read_bytes())["summary"].values()))
    names=["Original prompt","Field-specific prompt","With evidence gate","After diagnostics*"]
    arms=[*scores.values(),diagnostic]
    colors=["#758993","#007266","#456d90","#b15e40"]
    fig,axes=plt.subplots(1,2,figsize=(11.5,4.1),facecolor="#fffdf7")
    for ax, key, denominator, title in (
        (axes[0],"object_matches",13,"Action, object and scope"),
        (axes[1],"strict_matches",4,"Strict eligible claims"),
    ):
        for i,(arm,color) in enumerate(zip(arms,colors)):
            n=arm[key]
            ax.barh(i,n,color=color,alpha=.95,height=.63,hatch="///" if i==3 else None)
            ax.text(n+.16,i,f"{n}/{denominator}",va="center",fontsize=10,fontweight="bold")
        ax.set_yticks(range(4),names)
        ax.set_xlim(0,denominator+1.1)
        ax.invert_yaxis()
        ax.set_title(title,loc="left",weight="bold")
        ax.spines[["top","right","left"]].set_visible(False)
        ax.xaxis.grid(alpha=.14)
    fig.suptitle("Second source confirmation and follow-up diagnostics",x=.08,ha="left",fontsize=17,weight="bold")
    fig.text(.08,.025,"* Same material after opening labels. Diagnostic result only.",fontsize=9)
    fig.tight_layout(rect=(.02,.06,1,.93))
    save(fig,folder/"figures","second_confirmation_results")


def frozen_confirmation_plot(folder):
    third = folder / "third_confirmation_v4"
    fourth = folder / "fourth_confirmation_v5"
    common = ("scores.json", "temporal_scores.json")
    panels = [(third, common, "Third confirmation")]
    if (fourth / "schedule_scores.json").is_file():
        panels.append((fourth, (*common, "schedule_scores.json"), "Fourth confirmation"))
    fig, axes = plt.subplots(len(panels), 2, figsize=(10.8, 3.8 * len(panels)),
                             squeeze=False, facecolor="#fffdf7")
    colors = ["#758993", "#007266", "#456d90", "#b15e40", "#7b5079"]
    names = ["Original prompt", "Field-specific prompt", "Evidence gate", "Temporal evidence", "Scoped schedule"]
    for row, (run, files, title) in enumerate(panels):
        arms = [metrics for file in files
                for metrics in json.loads((run / file).read_bytes())["summary"].values()]
        for column, (hits, total, metric) in enumerate((
                ("object_matches", "targets", "Object matching"),
                ("strict_matches", "strict_eligible", "Strict matching"))):
            ax = axes[row][column]
            for index, arm in enumerate(arms):
                count, denominator = arm[hits], arm[total]
                ax.barh(index, count, color=colors[index], height=.62)
                ax.text(count + .10, index, f"{count}/{denominator}", va="center", weight="bold")
            ax.set_yticks(range(len(arms)), names[:len(arms)])
            ax.set_xlim(0, max(arm[total] for arm in arms) + .9)
            ax.set_title(f"{title} · {metric}", loc="left", weight="bold")
            ax.spines[["top", "right", "left"]].set_visible(False)
            ax.xaxis.grid(alpha=.14)
            ax.invert_yaxis()
    fig.suptitle("Frozen evaluations on official access notices", x=.07, ha="left", fontsize=17, weight="bold")
    fig.text(.07, .024, "Counts are per reference claim. Strict scores cover eligible claims only. "
                       "Notice extraction does not certify field access.", fontsize=9)
    fig.tight_layout(rect=(.02,.06,1,.93))
    save(fig, folder / "figures", "frozen_confirmation_results")


def gate_plot(folder, run):
    receipt=json.loads((folder/run/"receipt.json").read_bytes())
    before,after=receipt["before"],receipt["after"]
    route=after["route"]
    x0,y0=route[0]
    g=after["door"]["point"]
    locations=[(x-x0,y-y0) for x,y in route]
    fig,axes=plt.subplots(1,2,figsize=(10.5,4.45),facecolor="#fffdf7")
    for i,ax in enumerate(axes):
        ax.set_facecolor("#eef1e3")
        xs,ys=zip(*locations)
        ax.plot(xs,ys,color="#bac6b4",lw=2,linestyle="--")
        if i:
            ax.plot(xs,ys,color="#007266",lw=3.4)
            ax.scatter(xs[-1],ys[-1],s=90,color="#923f2a",edgecolor="white",zorder=3)
            ax.annotate("Yard-side threshold",(xs[-1],ys[-1]),xytext=(-2.2,1.8),fontsize=10,
                        arrowprops={"arrowstyle":"-","color":"#44574c"})
        ax.scatter(0,0,s=70,color="#253c5b",edgecolor="white",zorder=3)
        ax.scatter(g[0]-x0,g[1]-y0,s=52,color="#b46d46",edgecolor="white",zorder=4)
        ax.annotate("Gate POI",(g[0]-x0,g[1]-y0),xytext=(-4.5,-.9),fontsize=9,
                    arrowprops={"arrowstyle":"-","color":"#44574c"})
        ax.set(xlim=(-5.2,1.2),ylim=(-1.35,2.35),aspect="equal",xticks=[],yticks=[])
        ax.spines[:].set_color("#cdd7c8")
    axes[0].set_title("Before the reviewed posting arrives",fontsize=12,loc="left",weight="bold")
    axes[1].set_title("After the same request is rerun",fontsize=12,loc="left",weight="bold")
    axes[0].text(-5.0,1.93,before["status"].replace("_"," ").title(),fontsize=8)
    axes[1].text(-5.0,1.93,f'Surveyed route · {after["distance_m"]:.2f} m',fontsize=8)
    fig.suptitle("Solomon Gate route availability",x=.08,ha="left",fontsize=18,weight="bold")
    fig.text(.08,.03,"Current published gate schedule · test click at the street-side path · no field observation",fontsize=9)
    fig.tight_layout(rect=(.03,.07,1,.92))
    save(fig,folder/"figures","solomon_reviewed_posting_update")


def indexed_confirmation_plot(folder):
    path = folder/"fifth_confirmation_indexed"/"comparison_scores.json"
    if not path.is_file():
        return
    data = json.loads(path.read_bytes())
    names = {
        "Advisory gpt-6.2-sol high":"Original advisory",
        "Role-specific prompt":"Field-specific prompt",
        "Prompt + evidence gate":"Evidence gate",
        "Scoped schedule evidence":"Prior schedule binding",
        "Indexed event evidence":"Indexed event evidence",
    }
    methods = data["exact"]["summary"]
    palette = ["#778993","#b29472","#7b6b91","#456d90","#007266"]
    fig,axes = plt.subplots(1,2,figsize=(9.4,4.4),facecolor="#fffdf7")
    specs = (("object_matches","targets","Object, action and extent"),
             ("strict_matches","strict_eligible","Strict eligible claims"))
    for axis,(metric,denominator,title) in zip(axes,specs):
        for i, (name,values) in enumerate(methods.items()):
            size = values[metric]
            axis.barh(i,size,color=palette[i%len(palette)],height=.58)
            axis.text(size+.13,i,f'{size}/{values[denominator]}',va="center",fontsize=10,weight="bold")
        axis.set_yticks(range(len(methods)),[names.get(key,key) for key in methods])
        axis.set_title(title,loc="left",fontsize=12,weight="bold")
        axis.set_xlim(0,max(v[denominator] for v in methods.values())+1)
        axis.invert_yaxis()
        axis.spines[["top","right","left"]].set_visible(False)
        axis.xaxis.grid(alpha=.15)
    fig.suptitle("Fifth blind evaluation on official Harvard-area access notices",x=.055,ha="left",
                 fontsize=17,weight="bold",color="#233c37")
    fig.text(.055,.042,"7 separate events · Fixed exact scorer · Candidate extraction only",fontsize=9)
    fig.tight_layout(rect=(0,.08,1,.9))
    save(fig,folder/"figures","fifth_indexed_confirmation")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("evidence",type=Path)
    p.add_argument("--browser-run",default="yard_browser_current_update_fast")
    a=p.parse_args()
    claim_plot(a.evidence)
    frozen_confirmation_plot(a.evidence)
    gate_plot(a.evidence,a.browser_run)
    indexed_confirmation_plot(a.evidence)
