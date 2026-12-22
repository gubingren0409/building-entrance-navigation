'use strict'
const $=id=>document.getElementById(id)
const canvas=$('map'), ctx=canvas.getContext('2d'), photo=new Image()
let assets, result, serial=0, zoom=1, offset=[0,0], scale, origin, drag, box
const fmt=x=>x.toFixed(2)+' m'
function pixel([x,y]){
 const [a,b,,c,,d]=assets.binding.gdal_geo_transform
 return [(x-a)/b,(y-c)/d]
}
function world([x,y]){return [origin[0]+x*scale,origin[1]+y*scale]}
function line(points,color,width,dash=[],fill=null){
 if(!points.length)return
 ctx.beginPath()
 for(const p of points)ctx.lineTo(...world(pixel(p)))
 ctx.strokeStyle=color;ctx.setLineDash(dash);ctx.lineWidth=width
 if(fill){ctx.fillStyle=fill;ctx.fill()}
 ctx.stroke();ctx.setLineDash([])
}
function text(p,label,color,dy=-13){
 const [x,y]=p
 ctx.font='bold 15px "Segoe UI","Microsoft YaHei"';ctx.textAlign='center'
 ctx.lineWidth=4;ctx.strokeStyle='white';ctx.strokeText(label,x,y+dy)
 ctx.fillStyle=color;ctx.fillText(label,x,y+dy)
}
function mark(p,label,color,dy,radius=7){
 const at=world(pixel(p))
 ctx.beginPath();ctx.arc(...at,radius,0,Math.PI*2)
 ctx.strokeStyle='#fff';ctx.lineWidth=3;ctx.stroke();ctx.fillStyle=color;ctx.fill()
 text(at,label,color,dy)
}
function draw(){
 if(!assets)return
 const w=canvas.clientWidth,h=canvas.clientHeight,d=devicePixelRatio
 canvas.width=w*d;canvas.height=h*d;ctx.scale(d,d)
 ctx.lineJoin=ctx.lineCap='round'
 scale=Math.min(w/1020,h/($('photo').checked?1190:930))*zoom
 const center=$('photo').checked?[480,480]:[480,$('start').value==='N'?235:375]
 origin=[w/2-center[0]*scale+offset[0],h/2-center[1]*scale+offset[1]]
 const aerial=$('photo').checked
 if(aerial&&photo.naturalWidth)ctx.drawImage(photo,...origin,960*scale,960*scale)
 for(const [id,kind,pts] of assets.features){
  if(kind==='building')line(pts,'#b8c4b8',1,[],aerial?'#fff1':'#f1f1ea')
  else if(!aerial)line(pts,'#fafaf2',9)
 }
 for(const p of assets.roads)line(p,aerial?'#ffffff88':'#bbcec2',2)
 line(assets.building.coordinates[0],'#325c54',2,[],aerial?'#28452919':'#c2dace')
 if(!aerial)text(world([480,495]),'Lamont Library','#214c44',0)
 if(result){
  const {front,rows,reference}=result
  const back=reference?.doors[reference.winners.back]?.back||result.back
  const direct=reference?.doors[reference.winners.direct]?.direct||result.direct
  if($('old').checked){line(front.xy,'white',12);line(front.xy,'#205fca',9)}
  for(const [id,r,color] of [['extra',back,'#ed6125'],['fast',direct,'#00785c']]){
   if(!$(id).checked||!r?.arcs?.length)continue
   const p=[r.arcs[0].xy[0],...r.arcs.map(e=>e.xy[1])]
   if(id==='fast')line(p,'white',8)
   line(p,color,id==='fast'?5:6,id==='extra'?[12,10]:[])
  }
  if($('regions').checked)for(const row of rows){
   line(row.region.coordinates[0],'#f1a000',3,[],'#ffbf002b')
   const conf=row.raw.confidence
   text(world(pixel(row.region.coordinates[0][0])),conf==null?'手动框':conf.toFixed(3),'#774300',-8)
  }
  mark(front.O,'起点','#153b38',-17)
  mark(front.T,'原终点','#205fca',-17)
  if(result.target)mark(result.target,reference&&reference.doors.A.point.every((v,i)=>Math.abs(v-result.target[i])<1e-7)?'候选 / A':'候选门外','#00785c',26)
  if(reference)for(const [k,v] of Object.entries(reference.doors)){
   const same=result.target&&Math.hypot(...result.target.map((x,j)=>x-v.point[j]))<1e-6
   if(!same)mark(v.point,'登记 '+k,'#7f3688',26)
  }
 }
 if(box){
  const [x,y]=world(box.slice(0,2)),[u,v]=world(box.slice(2))
  ctx.strokeStyle='#ffb900';ctx.lineWidth=3;ctx.strokeRect(x,y,u-x,v-y)
 }
 const size=20*scale/.15
 ctx.fillStyle='#153b38';ctx.fillRect(22,h-36,size,3)
 text([22+size/2,h-36],'20 m','#153b38',-6)
}
function clear(){
 serial++;result=null;box=null
 $('dist').replaceChildren();$('comparison').textContent='';$('message').textContent=''
 draw()
}
function display(r){
 const notes={NO_PREDICTION:'未检测到入口，可改用手动框选。',NO_TARGET:'检测区域缺少外墙或步道支持。',ACCESS_DENIED:'仅支持持证且可走台阶的用户。',START_CONFLICT:'原终点落入建筑，拒绝补走。可切换到邻近路口。',OSRM_ONLY:'原导航止于建筑附近，尚未到门。',BOUND:'已定位外墙候选，黄色框表示输入区域。'}
 $('message').textContent=(r.rows.length?r.rows.length+' 个框 · ':'')+(notes[r.status]||r.status)
 const ref=r.reference, back=ref?.doors[ref.winners.back]?.back||r.back
 const direct=ref?.doors[ref.winners.direct]?.direct||r.direct
 function metric(name,value,cls){
  const div=document.createElement('div');div.className=cls
  div.textContent=name
  const b=document.createElement('b');b.textContent=fmt(value);div.append(b);$('dist').append(div)
 }
 metric('原导航',r.front.distance,'blue')
 if(back?.total!=null)metric('补走 '+fmt(back.length)+' · 合计',back.total,'orange')
 if(direct?.length!=null)metric('从起点直达',direct.length,'green')
 if(back?.total!=null&&direct?.length!=null){
  const delta=back.total-direct.length
  const el=document.createElement('strong')
  el.textContent=(delta>=0?'直达少走 ':'直达多走 ')+fmt(Math.abs(delta));$('dist').append(el)
 }
 if(ref){
  $('comparison').textContent='按步行距离选登记门。补走选 '+(ref.winners.back||'无')+'，直达选 '+(ref.winners.direct||'无')+'。'+
   Object.entries(ref.doors).map(([k,v])=>k+' 直达 '+fmt(v.direct.cost)).join('，')+'。此处按地图假设比较，非模型检出。'
 }
 draw()
}
function fit(){zoom=1;offset=[0,0];draw()}
async function plan(documentInput){
 clear()
 const seq=serial, source=$('source').value
 $('file').hidden=source!=='file'
 $('go').textContent=source.startsWith('live')?'执行本机 YOLO 推理':source==='manual'?'重新框选':'重新规划'
 if(source==='manual'&&!documentInput){$('photo').checked=true;fit();$('message').textContent='请在航片上拖动框选入口区域。';return}
 if(source==='file'&&!documentInput){$('message').textContent='请导入与当前航片绑定的预测文件。';return}
 const q=Object.fromEntries(['source','start','user','method','reference','dest'].map(k=>[k,$(k).value]))
 q.document=documentInput
 $('message').textContent=source.startsWith('live')?'正在加载本机权重并检测…':'正在计算步行路线…'
 try{
  const response=await fetch('/library',{method:'POST',body:JSON.stringify(q)})
  const data=await response.json()
  if(seq!==serial)return
  if(!response.ok)throw Error(data.error)
  result=data;display(result)
 }catch(e){
  if(seq!==serial)return
  clear()
  $('message').textContent=e.message==='MODEL_NOT_READY'?'模型尚未就绪，请先运行安装脚本。':source.startsWith('live')?'本机推理失败，可选真实预测回放。':'输入或请求无效，请核对图片身份及文件。'
 }
}
function at(e){return [(e.offsetX-origin[0])/scale,(e.offsetY-origin[1])/scale]}
canvas.onpointerdown=e=>{
 if(!assets)return
 canvas.setPointerCapture(e.pointerId)
 if($('source').value==='manual'){clear();drag=at(e);box=[...drag,...drag]}
 else drag=[e.clientX-offset[0],e.clientY-offset[1]]
}
canvas.onpointermove=e=>{
 if(!drag)return
 if(box)box=[...drag,...at(e)]
 else offset=[e.clientX-drag[0],e.clientY-drag[1]]
 draw()
}
canvas.onpointercancel=()=>{drag=box=null;draw()}
canvas.onpointerup=()=>{
 drag=null
 if(!box)return
 const [x,y,u,v]=box
 const a=assets.binding
 plan({schema_version:'1.0',building_id:a.building,image_id:a.image_id,image_sha256:a.png_sha256,image_width:960,image_height:960,model_version:'manual',coordinate_frame:'original',pixel_convention:'edge_xy',predictions:[{prediction_id:'manual',geometry_type:'bbox_xyxy',class_name:'entrance_region',confidence:null,values:[Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]}]})
}
$('building').onchange=()=>location.assign('/#'+$('building').value)
$('reset').onclick=()=>location.replace('/lamont')
$('photo').onchange=fit
for(const id of ['regions','old','extra','fast'])$(id).onchange=draw
$('plus').onclick=()=>{zoom=Math.min(4,zoom*1.25);draw()}
$('minus').onclick=()=>{zoom=Math.max(.5,zoom/1.25);draw()}
$('fit').onclick=fit
$('file').onchange=async()=>{
 clear()
 const seq=serial,f=$('file').files[0];$('file').value=''
 try{
  if(!f||f.size>1048576)throw Error()
  const raw=await f.text()
  if(seq===serial)plan(JSON.parse(raw))
 }catch{if(seq===serial)$('message').textContent='文件无效，请重新选择。'}
}
for(const id of ['start','source','user','reference','method','dest'])$(id).onchange=()=>plan()
$('go').onclick=()=>plan()
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
window.onresize=draw
photo.onload=draw;photo.src='/library.png'
fetch('/library').then(r=>r.json()).then(data=>{assets=data;plan()}).catch(()=>{$('message').textContent='场景加载失败，请重启服务。'})
