'use strict';
const $=id=>document.getElementById(id), canvas=$('map'),ctx=canvas.getContext('2d')
const blue='#246add',orange='#d95612',green='#00795c',purple='#8337bb'
let data,r=null,phase=0,seq=0,center,scale,W,H,offset,drag,active
const layers={建筑:true,步道:true,候选区域:true,原导航:true,补走:true,直达:true}
for(const k in layers){
 const el=document.createElement('label'),ch=document.createElement('input')
 ch.type='checkbox';ch.checked=true;ch.onchange=()=>{layers[k]=ch.checked;draw()}
 el.append(ch,k);$('switches').append(el)
}
$('layers').onclick=()=>$('switches').hidden=!$('switches').hidden
const screen=([x,y])=>[offset+(x-center[0])*scale,H/2-(y-center[1])*scale]
function fit(){
 if(!data)return
 W=canvas.clientWidth;H=canvas.clientHeight
 offset=W>840?W/2+176:W/2
 const points=[...building()[2],...(r?.front||[]),...(r?.direct||[]),...(r?.back||[])]
 if(r)points.push(r.start)
 const x=points.map(p=>p[0]),y=points.map(p=>p[1])
 center=[(Math.min(...x)+Math.max(...x))/2,(Math.min(...y)+Math.max(...y))/2]
 scale=Math.min(7,(W-(W>840?460:62))/(Math.max(...x)-Math.min(...x)+30),(H-128)/(Math.max(...y)-Math.min(...y)+24))
 draw()
}
function building(){return data.features.find(f=>'way/'+f[0]===data.index[$('scene').value].building)}
function zoom(f,x=offset,y=H/2){
 const next=Math.min(22,Math.max(.6,scale*f))
 center[0]+=(x-offset)*(1/scale-1/next);center[1]-=(y-H/2)*(1/scale-1/next)
 scale=next;draw()
}
$('plus').onclick=()=>zoom(1.3);$('minus').onclick=()=>zoom(.77);$('fit').onclick=fit
canvas.onwheel=e=>{e.preventDefault();zoom(e.deltaY>0?.82:1.22,e.clientX,e.clientY)}
canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY,...center]}
canvas.onpointermove=e=>{if(drag){center=[drag[2]-(e.clientX-drag[0])/scale,drag[3]+(e.clientY-drag[1])/scale];draw()}}
canvas.onpointerup=canvas.onpointercancel=()=>drag=null
window.onresize=fit
function line(points,color,width,dash=[],fill=null,dy=0){
 if(!points?.length)return
 ctx.beginPath()
 for(let p of points){let [x,y]=screen(p);ctx.lineTo(x,y+dy)}
 if(fill){ctx.fillStyle=fill;ctx.fill()}
 ctx.setLineDash(dash);ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();ctx.setLineDash([])
}
function dot(x,y,rad,color){ctx.beginPath();ctx.arc(x,y,rad,0,Math.PI*2);ctx.fillStyle=color;ctx.fill()}
function text(str,x,y,color,font,halo){
 ctx.font=font;ctx.textAlign='center';ctx.textBaseline='middle'
 if(halo){ctx.lineWidth=3;ctx.strokeStyle=halo;ctx.strokeText(str,x,y)}
 ctx.fillStyle=color;ctx.fillText(str,x,y)
}
function marker(pt,label,color,side){
 let [x,y]=screen(pt)
 ctx.font='bold 14px Microsoft YaHei'
 let w=ctx.measureText(label).width+22,h=31,l=side===0?x-w/2:side<0?x-w-15:x+15,t=side===0?y-48:y-16
 l=Math.max(3,Math.min(W-w-4,l))
 ctx.shadowColor='#19382e40';ctx.shadowBlur=7;ctx.shadowOffsetY=2
 dot(x,y,10,'white');ctx.fillStyle=color;ctx.beginPath();ctx.roundRect(l,t,w,h,9);ctx.fill()
 ctx.shadowColor='transparent';dot(x,y,7,color);dot(x,y,2.5,'white')
 text(label,l+w/2,t+h/2,'white','bold 14px Microsoft YaHei')
}
function geom(g,col,w,fill){
 if(!g)return
 let pts=g.coordinates
 if(g.type==='Point')dot(...screen(pts),6,col)
 else for(let p of g.type==='LineString'?[pts]:pts)line(p,col,w,fill?[6,4]:[],fill)
}
function draw(){
 if(!center)return
 const d=devicePixelRatio
 canvas.width=W*d;canvas.height=H*d;ctx.scale(d,d)
 ctx.lineCap='round';ctx.lineJoin='round'
 ctx.fillStyle='#e0ebda';ctx.fillRect(0,0,W,H)
 let B=building(),labels=[]
 const paths=data.features.filter(f=>f[1]!=='building'&&!(active.view==='C2'&&data.removed.includes(f[0])))
 if(layers.步道)for(let pass of [0,1])for(let [,k,p] of paths){
  let width=Math.max(2,scale*(['steps','footway','path','cycleway'].includes(k)?2.25:k==='service'?4:8))
  line(p,pass?'#fffef8':'#cdd7c8',width+(pass?0:2))
  if(pass&&k==='steps')line(p,'#c3bab0',width,[1.5,3])
 }
 for(let p of data.trees){let [x,y]=screen(p);dot(x,y+1,scale*1.8,'#b2d0ad');dot(x-1,y-1,scale*1.5,'#c3dfb8')}
 if(layers.建筑)for(let f of data.features){
  let [,k,p,name,q]=f
  if(k!=='building'||!q)continue
  const on=f===B
  line(p,on?'#629f91':'#bfbdb4',1,[],on?'#89c2b0':'#ccc9bf',Math.min(scale,6))
  line(p,on?'#167969':'#c3bfb4',on?2:1,[],on?'#b4e0d2':'#e5e1d9')
  if(name)labels.push([name,...screen(q),on])
 }
 const visible=[]
 for(let [name,x,y,on] of labels.sort((a,b)=>b[3]-a[3])){
  if(!on&&(scale<2||visible.some(([a,b])=>Math.abs(a-x)<138&&Math.abs(b-y)<52)))continue
  visible.push([x,y])
  if(on){text($('scene').value==='U5'?'怀德纳图书馆':'霍顿图书馆',x,y-6,'#12584d','bold 17px Microsoft YaHei','#d6f0e6');text(name,x,y+15,'#245e55','600 14px Segoe UI','#d6f0e6')}
  else text(name,x,y,'#706f68','600 14px Segoe UI','#faf9f3')
 }
 $('legend').replaceChildren()
 function key(name,col,style){let item=document.createElement('span'),sw=document.createElement('i');sw.style.borderColor=col;sw.style.borderTopStyle=style;item.append(sw,name);$('legend').append(item)}
 if(r){
  if(phase&&layers.候选区域&&r.rows.some(c=>c.metric)){
   for(let c of r.rows){geom(c.metric,purple,2,'#903ec31a');geom(c.wall,purple,5)}
   key(active.source==='manual_example'?'入口区域':active.source==='manual'?'人工框选':'预测范围',purple,'dashed')
  }
  if(layers.原导航&&r.front.length){line(r.front,'white',13);line(r.front,blue,9);key('原导航',blue,'solid')}
  if(phase&&layers.补走&&r.back.length){line(r.back,'white',7,[13,9]);line(r.back,orange,5,[13,9]);key('补走',orange,'dashed')}
  if(phase===2&&layers.直达&&r.direct.length){line(r.direct,'white',9,[2,9]);line(r.direct,green,7,[2,9]);key('直达',green,'dotted')}
  if(layers.原导航&&r.front.length&&phase===0)arrows(r.front,blue)
  if(phase&&layers.补走)arrows(r.back,orange)
  if(phase===2&&layers.直达)arrows(r.direct,green)
  marker(r.start,'起点',blue,0)
  if(r.front.length&&layers.原导航)marker(r.front.at(-1),'原导航终点','#254777',1)
  if(phase&&r.target)marker(r.target,target(),green,-1)
 }
 let m=scale>=4?10:scale>=1.6?25:50,x=W-35-m*scale,y=H-(W>840?44:82)
 ctx.strokeStyle='#355550';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(x,y-6);ctx.lineTo(x,y);ctx.lineTo(x+m*scale,y);ctx.lineTo(x+m*scale,y-6);ctx.stroke()
 text(m+' m',x+m*scale/2,y-14,'#244740','600 13px Segoe UI','#fff')
 ctx.save()
 if(W<=840)ctx.translate(71-W,-228)
 text('北',W-47,251,'#203c3a','bold 14px Microsoft YaHei','#fff')
 ctx.fillStyle='#1d4841';ctx.beginPath();ctx.moveTo(W-47,265);ctx.lineTo(W-56,291);ctx.lineTo(W-47,286);ctx.lineTo(W-38,291);ctx.fill()
 ctx.restore()
}
function arrows(pts,color){
 let distance=65
 for(let i=1;i<pts.length;i++){
  const [x,y]=screen(pts[i-1]),[u,v]=screen(pts[i]),len=Math.hypot(u-x,v-y)
  while(distance<len){
   if(distance>7&&len-distance>7){
    ctx.save();ctx.translate(x+(u-x)*distance/len,y+(v-y)*distance/len)
    ctx.rotate(Math.atan2(v-y,u-x));ctx.beginPath();ctx.moveTo(-5,-6);ctx.lineTo(6,0);ctx.lineTo(-5,6)
    ctx.lineWidth=6;ctx.strokeStyle='white';ctx.stroke();ctx.strokeStyle=color;ctx.lineWidth=3;ctx.stroke();ctx.restore()
   }
   distance+=125
  }
  distance-=len
 }
}

