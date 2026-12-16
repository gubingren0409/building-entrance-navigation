from common import *
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
mpl.rcParams['font.family']=next((s for s in ['Microsoft YaHei','Noto Sans CJK SC','SimHei'] if any(f.name==s for f in font_manager.fontManager.ttflist)),'DejaVu Sans')
root=Path(sys.argv[1]);out=root/'figures';out.mkdir(exist_ok=True)
ink='#19364B';blue='#235ED0';teal='#008765';gold='#D77412';red='#B92D48'
def start(title,note):
 global fig,axes
 fig,axes=plt.subplots(1,2,figsize=(16,9));fig.subplots_adjust(.05,.13,.95,.79,wspace=.09)
 fig.patch.set_facecolor('#F4F8FB');fig.text(.05,.91,title,color=ink,size=24,weight='bold')
 fig.text(.05,.855,note,color=ink,size=13)
def end(name):
 fig.text(.05,.04,'© OpenStreetMap contributors    ·    持证且可走台阶的用户，室外接近。紫色为历史预测区，橙色虚线为对齐或诊断，未核实现场通行。',size=11,color=ink)
 fig.savefig(out/(name+'.png'),dpi=135);plt.close(fig)
def panel(ax,label,center,w,bar,view):
 ax.set_title(label,loc='left',color=ink,size=15,pad=10);ax.set_aspect('equal')
 x,y=center;h=w*ax.get_position().height*9/(ax.get_position().width*16)
 ax.set(xlim=(x-w/2,x+w/2),ylim=(y-h/2,y+h/2),xticks=[],yticks=[])
 for sp in ax.spines.values():sp.set_color('#BECFDC')
 sc=get('masked/'+view+'.json')
 for k,v in sc['objects'].items():
  g=shape(v['geometry'])
  if v['kind']=='building':ax.fill(*g.exterior.xy,facecolor='#CCDDE6',ec=ink)
  if v['kind']=='surface':ax.fill(*g.exterior.xy,facecolor='#E3F1EB',hatch='///',ec='#BDD7CE')
  if v['kind']=='walk':ax.plot(*g.xy,color='#8399A6',lw=1)
 ax.text(.91,.92,'↑ N',transform=ax.transAxes,zorder=10)
 ax.plot([.07,.07+bar/w],[.07,.07],color=ink,lw=3,transform=ax.transAxes,zorder=10)
 ax.text(.07,.095,str(bar)+' m',color=ink,transform=ax.transAxes,zorder=10)
def show(ax,z):
 r=z['attachment']
 for c in z['candidates']:
  g=shape(c['metric'])
  if g.geom_type=='Polygon':ax.fill(*g.exterior.xy,color='#924BAE',alpha=.23,zorder=3)
  if c.get('target'):ax.plot(*c['target'],'*',color=red,ms=17,zorder=9)
 if not r:return
 if z['request']['mode']=='last_segment':
  a=z['front']['xy'];ax.plot(*zip(*a),color=blue,lw=5,zorder=4);ax.plot(*a[-1],'s',color=ink,ms=9,zorder=8);ax.plot(*a[0],'o',color=blue,ms=8,zorder=8)
 else:ax.plot(*r['arcs'][0]['xy'][0],'o',color=blue,ms=9,zorder=8)
 for e in r['arcs']:
  native=e['kind']=='NATIVE'
  line=ax.plot(*zip(*e['xy']),color=teal if native else gold,ls='-' if native else '--',lw=2.8,zorder=6)[0]
  assert line.get_xydata().tolist()==e['xy']
def getrun(k):return get(root/'tests'/k/'result.json')
for direction,label in [('north','北'),('west','西'),('east','东')]:
 l=getrun('T19_'+direction);d=getrun('T19_'+direction+'_direct')
 start('Widener Library   /   '+label+'侧出发，两种决策时机','蓝线为 OSRM，方块为实际停点，绿线为新求解路线。重叠部分可能发生折返，右图仅适用于尚未出发时。')
 for ax,z,title in zip(axes,[l,d],['先到原终点再补走','出发前直接规划到门']):
  panel(ax,title+'    %.2f m'%z['metrics']['total_m'],(325734,4693424),255,50,'C1');show(ax,z)
 end(direction)
start('空间证据决定接网边界','左侧为合成接近点，有台阶面支持且 0.30 米接线计入路线。右侧强遮蔽删除台阶，保留未知缺口。')
a=getrun('T12');b=getrun('T04')
panel(axes[0],'支持接线   /   并非建筑门点',a['attachment']['input'],4,1,'C1');show(axes[0],a)
panel(axes[1],'拒绝跨越约 11.28 米未知空间',(325753,4693459),32,5,'C2');show(axes[1],b)
e=b['candidates'][0]['inference']['evidence'][0];axes[1].plot(*zip(e['endpoint'],e['xy']),color=gold,lw=2,ls='--')
end('limits')
