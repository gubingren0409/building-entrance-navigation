// All layers use the same metric projection as the walking engine (EPSG:26919).
const building = {widener:29725638, lamont:29634503, houghton:29633581};
const names = {
  "Widener Library":"怀德纳图书馆", "Houghton Library":"霍顿图书馆", "Lamont Library":"拉蒙特图书馆",
  "University Hall":"大学礼堂", "Memorial Church":"纪念教堂", "Smith Campus Center":"史密斯校园中心",
  "Harvard Hall":"哈佛大厅", "Massachusetts Hall":"马萨诸塞大厅", "Cambridge KiOSK":"哈佛广场",
};
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const streets = {primary:11,secondary:10,tertiary:8,residential:6,service:4,busway:5,cycleway:2.3,street:7};
const blue = "#1862ef", red = "#dc483b";
const canvas = document.getElementById("canvas"), ctx = canvas.getContext("2d");
let w, h, data, down, features=[], trees=[], image, tile, vision, comparison, preview;
let center=[325680,4693460], scale=2, lastFit;
const pixel = ([x,y]) => [(x-center[0])*scale+w/2, (center[1]-y)*scale+h/2];
const world = ([x,y]) => [center[0]+(x-w/2)/scale,center[1]-(y-h/2)/scale];
const screen = ev => {
  const box=canvas.getBoundingClientRect();
  return [ev.clientX-box.left,ev.clientY-box.top];
};
function paintLine(points, stroke, width, fill=null, dash=[]) {
  if (!points?.length) return;
  ctx.beginPath();
  points.forEach((p,i)=>i ? ctx.lineTo(...pixel(p)) : ctx.moveTo(...pixel(p)));
  if (fill) {ctx.fillStyle=fill;ctx.fill();}
  ctx.setLineDash(dash);
  ctx.strokeStyle=stroke;
  ctx.lineWidth=width;
  ctx.stroke();
  ctx.setLineDash([]);
}
function circle(x,y,r,fill,border,weight=1){
  ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);
  ctx.fillStyle=fill;ctx.fill();
  if(border){ctx.strokeStyle=border;ctx.lineWidth=weight;ctx.stroke();}
}
function text(label,x,y,size,color,bold=false){
  ctx.font=(bold?"600 ":"500 ")+size+'px "Segoe UI","Microsoft YaHei UI",sans-serif';
  ctx.textAlign="center";ctx.textBaseline="middle";
  ctx.lineWidth=3;ctx.strokeStyle="#ffffffde";ctx.strokeText(label,x,y);
  ctx.fillStyle=color;ctx.fillText(label,x,y);
}
function tag(label,p,fill="#fff",color="#193255",dy=-36) {
  const [x,py]=pixel(p);
  if(x < -5 || x>w+5 || py<0 || py>h)return;
  ctx.font='600 13px "Microsoft YaHei UI",sans-serif';
  const width=ctx.measureText(label).width+22;
  const cx=clamp(x,width/2+3,w-width/2-3),y=py+dy;
  ctx.save();ctx.shadowColor="#1b2d4c36";ctx.shadowBlur=9;ctx.shadowOffsetY=2;
  ctx.beginPath();ctx.roundRect(cx-width/2,y-14,width,28,8);
  ctx.fillStyle=fill;ctx.fill();ctx.restore();
  ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillStyle=color;ctx.fillText(label,cx,y);
}
function arrow(a,b,t) {
  const [x,y]=pixel(a), [u,v]=pixel(b);
  ctx.save();ctx.translate(x+(u-x)*t,y+(v-y)*t);ctx.rotate(Math.atan2(v-y,u-x));
  ctx.beginPath();ctx.moveTo(-2.3,-3);ctx.lineTo(1,0);ctx.lineTo(-2.3,3);
  ctx.lineWidth=1.8;ctx.strokeStyle="#fff";ctx.stroke();ctx.restore();
}
function baseMap() {
  ctx.fillStyle="#eef0ec";ctx.fillRect(0,0,w,h);
  const visible=features.filter(f=> {
    const [l,t]=pixel([f.minX,f.maxY]),[r,b]=pixel([f.maxX,f.minY]);
    return r>=-10 && b>=-10 && l<=w+10 && t<=h+10;
  });
  const yard=data.yard;
  if(yard) paintLine(yard,"#b4d8b0",1,"#cfe7c9");
  for(const f of visible) if(f.type==="green") paintLine(f.pts,"#c1dfb8",1,"#c5e2bb");
  for(const f of visible) if(streets[f.type]){
    paintLine(f.pts,"#d4d5cd",streets[f.type]*scale+2);
  }
  for(const f of visible) if(streets[f.type]){
    paintLine(f.pts,streets[f.type]>=8?"#fff8e8":"#fff",streets[f.type]*scale);
  }
  for(const f of visible) {
    if(["footway","pedestrian","path","campus_approach","steps"].includes(f.type)){
      const wide=clamp(scale*1.62,1.6,14);
      paintLine(f.pts,"#bfcdbd",wide+1.3);
      paintLine(f.pts,"#fffffc",wide);
      if(f.type==="steps")paintLine(f.pts,"#a3afac",wide,null,[1,3]);
    } else if(f.type==="boundary")paintLine(f.pts,"#9fae99",.9,null,[2,3]);
  }
  for(const p of trees) {
    const [x,y]=pixel(p),r=clamp(scale*1.85,1,16);
    circle(x+1,y+2,r,"#6b9c7130");circle(x,y,r,"#95c48e99","#8aba8688");
    circle(x-r*.2,y-r*.2,r*.58,"#b1d7a6bf");
  }
  const buildings=visible.filter(f=>f.type==="building");
  ctx.save();ctx.translate(1.3,clamp(scale*1.7,2,8));
  for (const f of buildings) paintLine(f.pts,"#b5bbb6",1,"#bbc2bd");
  ctx.restore();
  for(const f of buildings) {
    const chosen=f.id===building[data.dest];
    paintLine(f.pts,chosen?"#c19377":"#c0c6c3",chosen?1.6:1,chosen?"#f2d1b5":"#dce0df");
  }
  const occupied=[];
  function place(label,p,size,color,bold,angle=0){
    let [x,y]=pixel(p);
    if(x<0||x>w||y<0||y>h)return;
    const wide=(label.length*(/[^\x00-\xff]/.test(label)?1:.51)*size)/2+4;
    if(occupied.some(([a,b,r])=>Math.abs(a-x)<wide+r && Math.abs(b-y)<size+6))return;
    occupied.push([x,y,wide]);ctx.save();ctx.translate(x,y);ctx.rotate(angle);
    text(label,0,0,size,color,bold);ctx.restore();
  }
  if (scale>1.15) place("哈 佛 庭 院",[325742,4693523],15,"#498258",true);
  for (const f of buildings.filter(f=>names[f.name] && f.center)){
    const main = f.id===building[data.dest];
    place(names[f.name],f.center,main?15:12,main?"#834622":"#516270",true);
  }
  for(const f of buildings) if(f.center && f.name && !names[f.name] && scale>1.5 && f.name.length<24)
    place(f.name,f.center,11,"#66717b",false);
  const roads=new Set();
  for (const f of visible) {
    if (!streets[f.type] || !f.name || roads.has(f.name)) continue;
    let longest=0,mid,angle;
    f.pts.slice(1).forEach(([x,y],i)=>{
      const [a,b]=f.pts[i],length=Math.hypot(x-a,y-b)*scale;
      if(length>longest){longest=length;mid=[(a+x)/2,(b+y)/2];angle=Math.atan2(b-y,x-a);}
    });
    if(longest>65){
      place(f.name,mid,11,"#8e8266",true,Math.cos(angle)<0?angle+Math.PI:angle);
      roads.add(f.name);
    }
  }
}
function draw(){
  if(!data||!w)return;
  ctx.lineCap="round";ctx.lineJoin="round";
  baseMap();
  if(image?.naturalWidth && tile){
    const [x,y]=pixel(tile.top);
    ctx.drawImage(image,x,y,tile.width*scale,tile.height*scale);
    const approaches=data.aerialPins?.map(pin=>pin.approach)??vision?.approach_candidates??[];
    for(const item of approaches){
      if(!item?.path||!item.nearby_node)continue;
      paintLine(item.path,"#fff",7);
      paintLine(item.path,"#008579",4);
    }
    if(!data.aerialPins&&vision?.approach_candidates){
      for(const item of vision.approach_candidates){
        if(!item.nearby_node)circle(...pixel(item.point),4,"#ffbf48","#643b02",1.5);
      }
    }
    if(comparison){
      paintLine(comparison.front,"#80bbff",5);
      paintLine(comparison.back,"#ffac24",5,null,[7,5]);
      paintLine(comparison.direct,"#04d59b",4);
    }
    for(const r of vision?.boxes??[]){
      if(!r.matched)continue;
      if(r.quad){
        const points=r.quad.map(([x,y])=>pixel(tilePoint(x,y)));
        ctx.beginPath();
        for(const [i,[x,y]] of points.entries())i?ctx.lineTo(x,y):ctx.moveTo(x,y);
        ctx.closePath();
        ctx.fillStyle="#33edd855";ctx.strokeStyle="#3afae4";ctx.lineWidth=3;
        ctx.fill();ctx.stroke();
        continue;
      }
      const [a,b,c,d]=r.box;
      const [left,top]=pixel(tilePoint(a,b));
      const [right,bottom]=pixel(tilePoint(c,d));
      ctx.strokeStyle="#ffdf39";ctx.fillStyle="#ffdf391f";ctx.lineWidth=2;
      ctx.fillRect(left,top,right-left,bottom-top);ctx.strokeRect(left,top,right-left,bottom-top);
      if(r.confidence!=null)text((r.confidence*100).toFixed(1)+"%",left+19,top-9,12,"#222",true);
    }
    if(vision?.target)circle(...pixel(vision.target),6,"#fecf00","#fff",2);
    if(preview){ctx.strokeStyle="#ffda00";ctx.lineWidth=2;ctx.strokeRect(...preview);}
  }
  const doc=data.result, route=doc?.route, status=doc?.source_status;
  if(!comparison){
    if(data.old)paintLine(data.old,"#8191a6",5,null,[7,6]);
    if(route?.length){
      paintLine(route,"#fff",12);paintLine(route,"#124fc3",8.5);paintLine(route,"#2c7aff",5.6);
      let offset=48;
      for(let i=1;i<route.length;i++){
        const a=route[i-1],b=route[i],len=Math.hypot(a[0]-b[0],a[1]-b[1])*scale;
        while(offset<len){arrow(a,b,offset/len);offset+=82;}
        offset-=len;
      }
    }
    for(const f of status?.restriction_lines??[]){
      paintLine(f.coordinates,"white",8);paintLine(f.coordinates,red,5,null,[6,4]);
    }
    for(const gate of status?.yard_access?.entry_markers??[]){
      const name=gate.name==="Widener"?"Morgan":gate.name;
      if(!doc?.gate_names?.includes(name+" Gate") || scale<1.6) continue;
      if(route && Math.hypot(route[0][0]-gate.xy[0],route[0][1]-gate.xy[1])*scale<60)continue;
      circle(...pixel(gate.xy),5,"white",blue,2);tag(name+" Gate",gate.xy,"#fff","#264678",25);
    }
    const origin=route?.[0]??data.pin;
    if(origin){
      const [x,y]=pixel(origin);
      circle(x,y,18,"#3174f733");circle(x,y,10,blue,"#fff",3);
      if(!image)tag(data.follow?"当前位置":"起点",origin,blue,"#fff",-34);
    }
    if(route&&!data.aerialPins){
      const end=route.at(-1),[x,y]=pixel(end);
      ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x-10,y-14);ctx.lineTo(x+10,y-14);ctx.closePath();
      ctx.fillStyle=red;ctx.fill();circle(x,y-20,12,red,"white",2);circle(x,y-20,4,"white");
      if(!image)tag(data.door,end,"#fff","#b93126",-53);
    }
    for(const pin of data.aerialPins??[]){
      const [x,y]=pixel(pin.point);
      pin.btn.style.left=x+"px";
      pin.btn.style.top=y+"px";
      pin.btn.classList.toggle("current",pin.node===doc?.door?.node);
      const label=pin.btn.firstElementChild,half=label.offsetWidth/2;
      label.style.left=(6-half+clamp(x,half+6,w-half-6)-x)+"px";
    }
    for(const door of data.aerialPins?[]:status?.entrance_options?.[data.dest]??[]){
      if(door.status==="ENTRANCE_RESTRICTED")closed(door.point);
      else if(door.node!==doc?.door?.node && scale>3.5)circle(...pixel(door.point),5,"white","#657285",2);
    }
    if(status?.events?.some(e=>e.key==="johnston_gate:gate")){
      const gate=status.yard_access?.entry_markers?.find(g=>g.name==="Johnston");
      if(gate)closed(gate.xy);
    }
  }
  const unit=[1,2,5,10,20,50,100,200].filter(u=>u*scale<105).at(-1)??1;
  const bar=document.getElementById("scale");
  bar.style.width=unit*scale+"px";bar.textContent=unit+" 米";
}
function closed(p){
  const [x,y]=pixel(p);circle(x,y,10,red,"white",2);ctx.fillStyle="white";ctx.fillRect(x-6,y-1.5,12,3);
}
function tilePoint(a,b){return [tile.top[0]+a*tile.rx,tile.top[1]-b*tile.ry];}
function fit(pts,minSize=120,maxScale=9){
  if(!pts?.length)return;
  lastFit=[pts,minSize,maxScale];
  const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
  const l=Math.min(...xs),r=Math.max(...xs),t=Math.max(...ys),b=Math.min(...ys);
  const mobile=w<620 || h<550;
  const simple=!!data.aerialPins;
  const top=simple?70:mobile?96:132, bottom=simple?90:image?(mobile?h*.50:50):data.replay?(mobile?134:190):78;
  const left=simple?(mobile?10:64):image&&!mobile?385:mobile?45:108, right=simple?left:mobile?60:100;
  scale=clamp(Math.min((w-left-right)/Math.max(r-l,minSize),
      (h-top-bottom)/Math.max(t-b,minSize*.65)),.45,maxScale);
  center=[(l+r)/2+(right-left)/(2*scale),(t+b)/2+(top-bottom)/(2*scale)];
  draw();
}
function resize(){
  const box=canvas.getBoundingClientRect(),d=window.devicePixelRatio||1;
  w=box.width;h=box.height;canvas.width=w*d;canvas.height=h*d;ctx.setTransform(d,0,0,d,0,0);
  if(lastFit)fit(...lastFit);else draw();
}
function zoom(by,x=w/2,y=h/2){
  const focus=world([x,y]);scale=clamp(scale*by,.42,38);
  center=[focus[0]-(x-w/2)/scale,focus[1]+(y-h/2)/scale];draw();
}
export function setup(state,geo,onPin,onBox){
  data=state;trees=data.config.trees;
  for(const [key,hall] of Object.entries(data.config.halls??{})){
    building[key]=hall.way;
    names[hall.english]=hall.name;
  }
  features=geo.features.filter(f=>f[2].length>1).map(([id,type,pts,name,center])=>{
    const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
    return {id,type,pts,name,center,minX:Math.min(...xs),maxX:Math.max(...xs),minY:Math.min(...ys),maxY:Math.max(...ys)};
  });
  resize();new ResizeObserver(resize).observe(canvas);
  canvas.onpointerdown=ev=>{
    canvas.setPointerCapture(ev.pointerId);
    down={start:screen(ev),center,manual:!!image&&data.manual,moved:false};
  };
  canvas.onpointermove=ev=>{
    if(!down)return;
    const [x,y]=screen(ev),dx=x-down.start[0],dy=y-down.start[1];
    if(Math.hypot(dx,dy)<4&&!down.moved)return;
    down.moved=true;
    if(down.manual)preview=[...down.start,dx,dy];
    else center=[down.center[0]-dx/scale,down.center[1]+dy/scale];
    draw();
  };
  canvas.onpointerup=ev=>{
    if(!down)return;
    const start=world(down.start),end=world(screen(ev)),d=down;
    down=null;preview=null;draw();
    if(d.manual && d.moved){
      const x=[start[0],end[0]].map(v=>(v-tile.top[0])/tile.rx);
      const y=[start[1],end[1]].map(v=>(tile.top[1]-v)/tile.ry);
      onBox([Math.min(...x),Math.min(...y),Math.max(...x),Math.max(...y)]);
    }else if(!d.moved&&!d.manual)onPin(end);
  };
  canvas.onpointercancel=()=>{down=null;preview=null;draw();};
  canvas.addEventListener("wheel",ev=>{ev.preventDefault();zoom(ev.deltaY<0?1.22:1/1.22,...screen(ev));},{passive:false});
  document.getElementById("plus").onclick=()=>zoom(1.4);
  document.getElementById("minus").onclick=()=>zoom(1/1.4);
}
export function overview(){
  if(image)return focusTile();
  if(!data.pin)return fit(Object.values(data.config.anchors).filter(Boolean),300,3);
  const points=[...(data.result?.route??[]),...(data.old??[])];
  if(!points.length && data.pin)points.push(data.pin);
  fit(points.length?points:[[325700,4693450]],points.length>1?92:250,points.length>1?6:3);
}
export function lastSegment(){
  const pts=data.result?.route;
  if(!pts?.length)return;
  let i=pts.length-1,d=0;
  while(i>0&&d<28){d+=Math.hypot(pts[i][0]-pts[i-1][0],pts[i][1]-pts[i-1][1]);i--;}
  fit(pts.slice(i),48,14);
}
function focusTile(){fit([tile.top,tilePoint(...tile.size)],1,12);}
export function aerial(info,src,onError){
  vision=null;comparison=null;image=null;
  if(!info){overview();return;}
  const [x,rx,,y,,dy]=info.gdal_geo_transform;
  tile={top:[x,y],rx,ry:-dy,size:info.size_wh,width:rx*info.size_wh[0],height:-dy*info.size_wh[1]};
  const next=new Image();image=next;
  next.onload=()=>{if(image===next)draw();};next.onerror=()=>{if(image===next)onError();};next.src=src;
  focusTile();
}
export function showVision(value,compare=false){
  vision=value;comparison=compare?value.comparison:null;
  if(comparison)fit([...comparison.front,...comparison.direct,...comparison.back],65,8);
  else draw();
}
export {draw};
