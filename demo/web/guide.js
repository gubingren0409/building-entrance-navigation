import * as map from "/guide-map.js";

const el = id => document.getElementById(id);
const research = new URLSearchParams(location.search).get("research")==="1";
const icons = {
  route:"M6 18V7a3 3 0 0 1 6 0v10a3 3 0 0 0 6 0V5 M15 8l3-3 3 3 M4 19a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  person:"M6 21v-2a6 6 0 0 1 12 0v2 M8 7a4 4 0 1 0 8 0 4 4 0 1 0-8 0",
  help:"M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0 M9 9a3 3 0 1 1 4 2.8q-1 .5-1 2 M12 17h.01",
  right:"m9 6 6 6-6 6", close:"m6 6 12 12 M6 18 18 6", plus:"M5 12h14 M12 5v14",minus:"M5 12h14",
  expand:"M9 4H4v5 M15 4h5v5 M9 20H4v-5 M15 20h5v-5",reset:"M3 4v6h6 M3.7 10A8.5 8.5 0 1 1 5 17",
  bell:"M5 10a7 7 0 1 1 14 0c0 5 2 5 2 7H3c0-2 2-2 2-7 M10 20q2 3 4 0",
  scan:"M8 3H5q-2 0-2 2v3 M16 3h3q2 0 2 2v3 M8 21H5q-2 0-2-2v-3 M16 21h3q2 0 2-2v-3 M3 12h18 M8 8h8v8H8Z",
  play:"M6 4v16l14-8Z",pause:"M7 4h3v16H7Z M14 4h3v16h-3Z",
  nav:"M4 20 12 3l8 17-8-4Z",focus:"M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0 M12 1v4 M1 12h4 M12 19v4 M19 12h4 M10 12a2 2 0 1 0 4 0 2 2 0 1 0-4 0"
};
function icon(node,name){
  const fill=["play","pause","nav"].includes(name)?"currentColor":"none";
  node.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24" fill="'+fill+'" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[name]+'"/></svg>';
}
document.querySelectorAll("[data-icon]").forEach(node=>icon(node,node.dataset.icon));
function make(tag,text,cls){
  const node=document.createElement(tag);
  node.textContent=text;
  if(cls)node.className=cls;
  return node;
}
function link(label,url){
  if(!url?.startsWith("https://"))return make("span",label);
  const a=make("a",label);
  a.href=url;a.target="_blank";a.rel="noopener";
  return a;
}
const scenes={
  hall:["Johnston 院门维修","正常通行","维修绕行","恢复通行"],
  gate:["院门与入口维修","出发","绕行","恢复","换门","重开","闭馆"],
  brattle:["Brattle 横道施工","施工前","横道关闭","计划结束"],
  lamont:["拉蒙特自动门维修","自动门","改走普通门","恢复"],
  houghton:["霍顿图书馆开放时间","开放","闭馆"]
};
const doors={8723387673:"怀德纳北门",1727:"马萨诸塞大道自动门",1735:"昆西街自动门",1146:"昆西街普通门",1736:"霍顿东侧主入口"};
const reasons={
  "johnston_gate:gate":"Johnston Gate 维修，暂停行人通行",
  "widener:door:main":"怀德纳北门维修，暂停通行",
  "lamont:door:automatic":"自动门维修，请改走昆西街普通门",
  "crosswalks:crosswalk":"Brattle 街两处横道同时翻修"
};
const errors={
  ALREADY_INSIDE_YARD:"你已在庭院内，请直接选择建筑",GATE_ACCESS_UNCERTAIN:"暂时无法核实院门通行条件",
  SERVICE_CLOSED:"阅览室已关闭",SERVICE_ACCESS_UNCONFIRMED:"阅览室准入信息待确认",SCHEDULE_UNAVAILABLE:"馆历暂时不可用",
  UNKNOWN_START:"该位置无法接入步道，请点选附近的人行道",
  BUILDING_CLOSED:"图书馆已闭馆",UNKNOWN_CONNECTION:"起点到入口的连接尚未核实",
  NO_LEGAL_ROUTE:"当前通行条件下没有可用路线", ACCESS_DENIED:"当前身份无法通行",
  ENTRANCE_UNAVAILABLE:"该入口暂不可用", NOTICE_REFRESH_PENDING:"正在核对最新通行公告",
  RESTRICTION_DURING_WALK:"预计抵达前路线将受限",UNKNOWN_HOURS:"开放时间待核实",
  UNVERIFIED_CROSSWALK_ACCESS:"过街施工计划存在冲突，暂停推荐"
};
const s={dest:"",scene:"gate",replay:true,frame:0,pin:null,follow:false,result:null,old:null};
let serial=0,visionId=0,playing=false,playTimer,cv=null,inspecting=false,compare=false,busy=false;
let toastTimer,deadline=Infinity;
function message(text,ms=3600){
  clearTimeout(toastTimer);
  el("message").hidden=!text;
  el("message").textContent=text;
  if(text&&ms)toastTimer=setTimeout(()=>message(""),ms);
}
async function request(url,body){
  const options=body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{};
  options.signal=AbortSignal.timeout(url==="/guide/vision"?105000:url==="/guide/config"?45000:15000);
  const response=await fetch(url,options);
  if(!response.ok)throw new Error("请求失败 "+response.status);
  return response.json();
}
const minutes=m=>Math.max(1,Math.round(m/72));
const localClock=t=>t?.slice(11,16)??"";
const atDate=t=>t?.slice(5,10).replace("-","/")+" "+localClock(t);
// Only registered outdoor destinations participate in shortest-walk selection.
const locations={
  widener:[8723387673,1727], lamont:[1735,1146], houghton:[1736],
  woodberry:[1735]
};
const photos={
  8723387673:["widener-north-main","Phoebe Barghouty","by-sa","3.0","Widener_Library_front.jpg"],
  1727:["widener-massachusetts-avenue","giggel","by","3.0","Cambridge_-_USA_-_Harvard_University_-_Harry_Elkins_Widener_Memorial_Library_-_panoramio.jpg"],
  1735:["lamont-quincy-facade","Ajay Suresh","by","4.0","Lamont_Library_-_Harvard_University_(54940853636).jpg"],
  1146:["lamont-quincy-2012","John Phelan","by-sa","3.0","Lamont_Library,_Cambridge_MA.jpg"],
  1736:["houghton-east-main","Ajay Suresh","by","4.0","Houghton_Library_-_Harvard_University_(54941110594).jpg"]
};
const hints={8723387673:"北侧主入口 · 有台阶",1727:"南侧 · Massachusetts Ave",
  1735:"昆西街入口组 · 立面参考",1146:"昆西街入口组 · 近景参考",1736:"东侧主入口"};
const startNames={gate:"Johnston Gate 西侧",quincy:"Quincy 街步道",brattle:"Brattle 街横道"};
const liveOnly=()=>s.dest==="woodberry";
const hasAerial=()=>!!s.config.views[s.dest];
const target=()=>s.dest==="woodberry"?"lamont":s.dest;
const siteName=()=>s.dest==="woodberry"?"伍德伯里诗歌阅览室":el("dest").selectedOptions[0].textContent;
const description={widener:"2 个入口 · 北门与南侧自动门",lamont:"2 个入口 · 自动门与普通门",houghton:"1 个入口 · 东侧主入口"};
const picker=el("picker");
let pickVersion=0;
function photoOf(node){
  const image=make("img","");
  image.alt=([1146,1735].includes(node)?"昆西街入口组参考":doors[node]);
  image.src=photos[node].photo_url??"/walk/entrance-photo/"+photos[node][0]+".jpg";
  return image;
}
function resetTrip(pin=null,name=""){
  s.pending=false;
  stop();hideCV();serial++;busy=false;
  Object.assign(s,{pin,origin:name,custom:name==="地图选点",dest:"",preferred:null,follow:false,frame:0,result:null,old:null});
  el("dest").disabled=!pin;el("dest").value="";
  el("room").hidden=true;
  el("start").textContent=pin?name:"在地图上选择起点";
  el("begin").hidden=!!pin;el("places").hidden=!pin;
  for(const id of ["arrival","journey","pick","layer","vision","clock","alerts","closed-note"])el(id).hidden=true;
  el("summary").replaceChildren();el("directions").open=false;
  document.querySelector(".scroll").scrollTop=0;
  if(pin)map.draw();else map.overview();
}
function setupStart(){
  for(const key of Object.keys(locations)){
    if(!s.config.matched[key]){
      el("dest").querySelector('[value="'+key+'"]')?.remove();
      delete locations[key];
    }
  }
  for(const [key,hall] of Object.entries(s.config.halls??{})){
    locations[key]=hall.doors.map(d=>d.node);
    description[key]=hall.english+" · "+hall.doors.length+" 个入口";
    el("dest").add(new Option(hall.name,key));
    for(const door of hall.doors){
      doors[door.node]=door.label;
      photos[door.node]=door;
      hints[door.node]=door.photo_scope==="facade_reference"?"建筑外观":"室外入口";
    }
  }
  for(const [key,title] of Object.entries(startNames)){
    const btn=make("button",""),label=make("span",title),mark=make("i",""),arrow=make("i","");
    icon(mark,"focus");icon(arrow,"right");
    label.append(make("small",({gate:"哈佛庭院西侧",brattle:"剑桥市政施工回放起点",quincy:"拉蒙特与霍顿图书馆附近"})[key]));
    btn.dataset.start=key;btn.append(mark,label,arrow);
    btn.onclick=()=>resetTrip(s.config.anchors[key],title);
    el("origins").append(btn);
  }
  for(const [key,nodes] of Object.entries(locations)){
    if(key==="woodberry")continue;
    const btn=make("button",""),label=make("span",el("dest").querySelector('[value="'+key+'"]').textContent),arrow=make("i","");
    const thumb=photos[nodes[0]]?photoOf(nodes[0]):make("i","","place-icon");
    if(!photos[nodes[0]])icon(thumb,"route");
    label.append(make("small",description[key]));icon(arrow,"right");
    btn.dataset.place=key;btn.append(thumb,label,arrow);
    btn.onclick=()=>{el("dest").value=key;selectPlace();};
    el("place-list").append(btn);
  }
  resetTrip();
}
function selectPlace(service){
  s.pending=true;s.doorOptions=[];
  stop();hideCV();s.dest=service==="woodberry"?"woodberry":el("dest").value;
  s.scene=s.config.halls?.[s.dest]?"hall":s.dest==="widener"?(s.origin===startNames.brattle?"brattle":"gate"):liveOnly()?"gate":target();
  s.preferred=null;s.follow=false;s.frame=0;
  if(liveOnly())s.replay=false;
  el("places").hidden=true;
  el("alerts").hidden=el("pick").hidden=false;
  el("selection").textContent="选择入口";
  el("room").hidden=target()!=="lamont";
  el("room").textContent=s.dest==="woodberry"?"伍德伯里诗歌阅览室 · 返回图书馆":"前往馆内的伍德伯里诗歌阅览室";
  loadScene(true);
}
function requestQuery(){
  return {building:target(),x:s.pin[0],y:s.pin[1],identity:el("who").value,
    allow_exterior:true,...(s.dest==="woodberry"?{visit_service:"woodberry"}:{})};
}
async function assessDoors(){
  const query=requestQuery(), dest=s.dest, replay=s.replay, scene=s.scene, frame=s.frame;
  const run=q=>replay?request("/guide/replay",{case:scene,frame,query:q}):request("/walk/plan",q);
  const list=locations[dest];
  const results=await Promise.all(list.map(node=>run({...query,preferred_door:node})));
  if(dest==="woodberry"&&["SERVICE_CLOSED","BUILDING_CLOSED","ARRIVAL_AFTER_CLOSE"].includes(results[0].status)){
    const exterior=await run({...query,visit_service:undefined,preferred_door:1735});
    if(exterior.status==="ROUTE"&&exterior.door.node===1735){
      results[0]={...exterior,service_closed:true,exterior_only:true,interior_access_granted:false};
    }
  }
  if(new Set(results.map(d=>d.source_status.revision)).size>1)throw new Error("revision");
  const entries=list.map(node=>{
    // A preference is soft in the underlying routing API. Never attribute its fallback to this door.
    const candidate=results.filter(d=>d.status==="ROUTE"&&d.door?.node===node)
       .sort((a,b)=>a.distance_m-b.distance_m)[0];
    return {node,meters:candidate?.distance_m??null,doc:candidate??results[list.indexOf(node)]};
  });
  const best=nearest(entries);
  return {entries,doc:best?.doc??results[0]};
}
function nearest(entries){
  return entries.filter(item=>Number.isFinite(item.meters)).sort((a,b)=>a.meters-b.meters)[0];
}
async function routeForSelection(){
  const preferred=s.preferred;
  const {entries,doc}=await assessDoors();
  const exact=entries.find(e=>e.node===preferred&&Number.isFinite(e.meters));
  return exact?.doc??doc;
}
function whyUnavailable(entry){
  const {node,doc}=entry;
  const option=doc.source_status.entrance_options?.[target()]?.find(d=>d.node===node);
  if(option?.status==="ENTRANCE_RESTRICTED")return "公告限制通行";
  if(el("who").value==="visitor"&&["lamont","widener"].includes(s.dest))return "需要哈佛证件";
  if(doc.status==="UNKNOWN_START")return "请在步道上重新选起点";
  if(node===1146)return "仅在公告明确指引改走普通门时可选";
  return errors[doc.status]??"未找到符合条件的步行路线";
}
function closureText(doc){
  if(doc?.building==="lehman"&&doc.closed_at_departure)return "寒假闭楼 · 仅导航至门外，1 月 4 日重新开放";
  if(["matthews","straus"].includes(doc?.building)&&doc.status==="ROUTE")return "学生宿舍 · 仅导航至门外，访客请联系住户";
  if(doc?.hours_unknown&&doc.status==="ROUTE")return "导航至门外 · 楼内开放时间未知";
  if(doc?.service_closed)return "阅览室当前或预计到达时已关闭 · 仅导航至拉蒙特馆外";
  if(doc?.exterior_only)return doc.closed_at_departure?"已闭馆 · 仅导航至门外，无法入馆":"预计到达时已闭馆 · 仅导航至门外";
  if(doc?.source_status?.schedule?.[target()]==="SCHEDULED_CLOSED")return "已闭馆 · 未确认可通行的门外路线";
  return "";
}

function showOptions({doc,entries}){
  s.doorOptions=doc.source_status.entrance_options?.[target()]??s.config.halls?.[target()]?.doors??[];
  const best=nearest(entries),solo=entries.length===1;
  const list=el("door-list"),info=el("pick-notice");
  list.replaceChildren();
  info.textContent=closureText(doc)||(!best?(errors[doc.status]||"当前未找到可用的入口，请更换起点或检查通行条件。"):"");
  info.hidden=!info.textContent;
  function addChoice(node,title,detail,action,style){
    const btn=make("button","",style),label=make("span","");
    btn.dataset.node=node;
    if(photos[node])btn.append(photoOf(node));
    else {const i=make("i","");icon(i,"focus");btn.append(i);}
    const detailLine=make("small",detail);
    detailLine.dataset.detail=detail;
    label.append(make("strong",title),detailLine);
    if(action)label.append(make("em",action));
    btn.append(label);
    btn.disabled=!entries.some(e=>e.node===node&&Number.isFinite(e.meters));
    if(!solo&&!btn.disabled){const arrow=make("i","");icon(arrow,"right");btn.append(arrow);}
    btn.onclick=()=>{s.pending=false;s.preferred=node;picker.close("confirm");plan("new");};
    list.append(btn);
  }
  for(const e of entries){
    let action=whyUnavailable(e);
    if(Number.isFinite(e.meters)){
      const metres=Math.round(e.meters)+" 米";
      action=solo?(doc.exterior_only?"导航到门外":"确认去这里")+" · "+metres:
        metres+" · 约 "+minutes(e.meters)+" 分钟"+(e===best?" · 最近":"");
    }
    addChoice(e.node,doors[e.node],hints[e.node]??"室外入口",action,solo?"solo":"");
    const pic=photos[e.node];
    if(pic?.photo_url)el("credits").append(link(pic.photo_credit,pic.photo_source)," · ",link(pic.photo_license_label,pic.photo_license),"　");
    else if(pic)el("credits").append(link(pic[1],"https://commons.wikimedia.org/wiki/File:"+pic[4])," · ",
      link("CC "+pic[2].toUpperCase()+" "+pic[3],"https://creativecommons.org/licenses/"+pic[2]+"/"+pic[3]+"/"),"　");
  }
  markMatches();
}
// Immutable aerial scenes only. Never cache routes, access decisions or calendars.
const visionCache=new Map();
let backgroundScan=Promise.resolve();
function scan(building,method){
  const key=building+"/"+method;
  if(!visionCache.has(key)){
    const run=()=>request("/guide/vision",{building,method});
    const pending=(method==="live"?backgroundScan.then(run):run()).catch(()=>{
      visionCache.delete(key);
      return null;
    });
    if(method==="live")backgroundScan=pending;
    visionCache.set(key,pending);
  }
  return visionCache.get(key);
}
function approachAt(node){
  return s.config.approaches?.[target()]?.find(item=>item.source==="campus"&&item.nearby_node===node);
}
function markMatches(){
  for(const line of el("door-list").querySelectorAll("[data-detail]")){
    const node=Number(line.closest("button").dataset.node);
    const image=s.matches?.includes(node),path=approachAt(node);
    const source=path?(image?"航片与校方步道吻合":"校方步道接近入口"):(image?"航片匹配":"地图登记");
    line.textContent=line.dataset.detail+" · "+source;
  }
}
async function readVision(version){
  const building=target(),live=s.config.model;
  const canvas=el("thumbnail"),ctx=canvas.getContext("2d");
  const img=new Image(),caption=el("cv-text");
  el("cv-result").hidden=false;
  ctx.clearRect(0,0,canvas.width,canvas.height);
  img.src=building==="lamont"?"/library.png":"/"+s.config.views[building].image_id+".png";
  const loaded=img.decode().catch(()=>null);
  caption.textContent="";
  function render(result){
    if(version!==pickVersion)return;
    const detections=result.boxes.filter(r=>r.matched);
    const n=detections.length;
    s.matches=result.matches??(result.preferred?[result.preferred]:[]);
    markMatches();
    caption.textContent=research&&n?"匹配到 "+s.matches.length+" 个登记入口":"";
    if(!img.naturalWidth)return;
    const scale=Math.min(canvas.width/img.naturalWidth,canvas.height/img.naturalHeight);
    const x=(canvas.width-img.naturalWidth*scale)/2,y=(canvas.height-img.naturalHeight*scale)/2;
    ctx.drawImage(img,x,y,img.naturalWidth*scale,img.naturalHeight*scale);
    ctx.lineWidth=3;ctx.strokeStyle="#ffe22b";
    if(!research)return;
    for(const item of detections){
      const [a,b,c,d]=item.box;
      ctx.strokeRect(x+a*scale,y+b*scale,(c-a)*scale,(d-b)*scale);
    }
  }
  try{
    const saved=await scan(building,"saved");
    const pending=live?scan(building,"live"):null;
    await loaded;
    if(version!==pickVersion)return;
    if(saved)render(saved);
    if(live){
      const actual=await pending;
      if(actual)render(actual);
    }
  }catch{
    if(version===pickVersion&&!img.naturalWidth)el("cv-result").hidden=true;
  }
}
async function openPicker(focusNode){
  stop();hideCV();
  s.matches=s.config.matched[target()]??[];
  const version=++pickVersion;
  el("pick-title").textContent=siteName()+(locations[s.dest].length===1?" · 是去这里吗？":" · 选择入口");
  el("pick-from").textContent="从"+s.origin+"出发 · "+(s.replay?"事件回放":"实时导航");
  el("door-list").textContent="计算步行距离…";
  el("credits").textContent="";
  el("pick-notice").hidden=el("cv-result").hidden=true;
  picker.showModal();
  if(hasAerial())readVision(version);
  try{
    const results=await assessDoors();
    if(version!==pickVersion||!picker.open)return;
    showOptions(results);
    if(typeof focusNode==="number")el("door-list").querySelector('[data-node="'+focusNode+'"]')?.focus();
    if(!nearest(results.entries)){
      const back=make("button","返回地图，调整起点或条件");back.onclick=()=>picker.close();
      el("door-list").append(back);
    }
  }catch{
    if(version===pickVersion)el("door-list").textContent="入口信息更新中，请关闭后重新选择。";
  }
}
el("pick").onclick=openPicker;
el("cancel-pick").onclick=()=>picker.close();
el("cv-open").onclick=()=>{picker.close();inspect();};
picker.onclose=()=>{pickVersion++;};
function changeMode(replay){
  if(replay&&!s.config.replay)return message("需要先恢复校方步道及横道资料");
  stop();hideCV();s.replay=replay;s.follow=false;s.frame=0;
  if(replay&&liveOnly())resetTrip(s.pin,s.origin);
  loadScene();
}
function loadScene(choosing=false){
  el("live").setAttribute("aria-pressed",!s.replay);
  el("replay").setAttribute("aria-pressed",s.replay);
  if(!s.dest)return;
  el("clock").hidden=!s.replay||inspecting;
  el("story").replaceChildren();
  for(const key of s.dest==="widener"?["gate","brattle"]:[s.scene]){
    el("story").add(new Option(scenes[key][0],key));
  }
  el("story").value=s.scene;
  el("basis").textContent=s.scene==="brattle"?"市政原文回放 · 时间及准入条件受控 · 美东时间":"维修及开放时段为受控演示 · 美东时间";
  if(s.scene==="houghton")el("basis").textContent="受控开放时段 · 美东时间";
  el("frames").replaceChildren(...scenes[s.scene].slice(1).map((text,i)=>{
    const btn=make("button",text);
    btn.onclick=()=>{stop();advance(i);};
    return btn;
  }));
  if(s.scene==="hall")el("basis").textContent="院门维修为演示事件 · 美东时间";
  el("vision").hidden=el("layer").hidden=!hasAerial();
  el("vision-title").textContent=research?"航片识别入口":"入口位置";
  el("cvtag").textContent=research?"查看匹配":"查看航片";
  if(hasAerial())el("layer").querySelector("img").src=s.dest==="lamont"?"/library.png":"/"+s.config.views[s.dest].image_id+".png";
  if(choosing){
    ++serial;busy=false;s.result=s.old=null;
    el("journey").hidden=el("arrival").hidden=el("closed-note").hidden=true;
    el("summary").replaceChildren(make("p","请选择入口后查看路线。"));
    map.draw();openPicker();
  }else plan("new");
}
function stop(){
  clearTimeout(playTimer);playing=false;icon(el("play"),"play");el("play").setAttribute("aria-label","自动播放");
}
async function advance(i){
  s.frame=i;
  await plan("event");
  if(!playing)return;
  if(i>=scenes[s.scene].length-2)stop();
  else playTimer=setTimeout(()=>advance(i+1),5400);
}
el("play").onclick=()=>{
  if(s.pending)return openPicker();
  if(playing)return stop();
  playing=true;icon(el("play"),"pause");el("play").setAttribute("aria-label","暂停");
  advance(s.frame>=scenes[s.scene].length-2?0:s.frame+1);
};
el("story").onchange=()=>{
  stop();s.scene=el("story").value;s.frame=0;
  if(!s.custom){s.pin=s.config.anchors[s.scene];s.origin=startNames[s.scene];}
  loadScene();
};
el("replay").onclick=()=>{if(!s.replay)changeMode(true);};
el("live").onclick=()=>{if(s.replay)changeMode(false);};
el("dest").onchange=selectPlace;
el("room").onclick=()=>selectPlace(s.dest==="woodberry"?null:"woodberry");
el("who").onchange=()=>{stop();plan("new");};
el("start").onclick=()=>{if(s.pin)resetTrip();message("在地图的步道上点选你的位置");};
el("reset").onclick=()=>resetTrip();
el("reset").title="重新选择起点";el("reset").setAttribute("aria-label","重新选择起点");
el("fit").onclick=map.overview;
el("last").onclick=()=>{hideCV();map.lastSegment();};
el("follow").onclick=()=>{
  s.follow=!s.follow;
  el("directions").open=s.follow;
  followLabel();
  if(s.follow)message("点击步道更新当前位置，路线会随之重算");
  else map.overview();
  map.draw();
};
function followLabel(){el("follow-label").textContent=s.follow?"结束导航":"开始步行导航";}
function directions(points){
  const list=el("legs");list.replaceChildren();
  let length=0,prev;
  for(let i=1;i<points.length;i++){
    const dx=points[i][0]-points[i-1][0],dy=points[i][1]-points[i-1][1];
    const meters=Math.hypot(dx,dy);
    if(meters<.1)continue;
    const heading=Math.atan2(dx,dy)*180/Math.PI;
    const turn=(heading-prev+540)%360-180;
    if(length>=6&&meters>1&&Math.abs(turn)>48){
      list.append(make("li","步行 "+Math.round(length)+" 米，"+(Math.abs(turn)>150?"沿路折返":turn>0?"向右转":"向左转")));
      length=0;
    }
    prev=heading;length+=meters;
  }
  list.append(make("li","继续约 "+Math.round(length)+" 米，到达"+s.door));
}
function arrival(doc){
  const d=doc.door;
  el("arrival").hidden=!d.photo_url;
  if(!d.photo_url)return;
  el("picture").src=d.photo_url;el("picture").alt=s.door;
  el("door").textContent=s.door;
  el("credit").replaceChildren(link(d.photo_credit,d.photo_source)," · ",link(d.photo_license_label,d.photo_license));
}
function showSummary(doc,prior){
  const note=closureText(doc);
  el("closed-note").hidden=!note;el("closed-note").textContent=note;
  el("selection").textContent=doors[s.preferred]??"选择入口";
  const view=doc.source_status, events=view.events??[];
  updateNoticeCount(view);
  el("date").textContent=atDate(view.evaluated_at);
  const summary=el("summary");
  summary.replaceChildren();el("change").textContent="";
  el("journey").hidden=doc.status!=="ROUTE";el("arrival").hidden=true;
  if(doc.status!=="ROUTE"){
    const label=errors[doc.status]??"暂时无法确认通行条件";
    let explanation=doc.reason||"请检查起点和通行条件。";
    if(doc.status==="BUILDING_CLOSED")explanation=s.replay?"回放馆历已到闭馆时间。":"请查看官方开放时间。";
    if(doc.status==="UNKNOWN_START"){
      if(explanation.includes("beyond the gate approach"))explanation="院门内外需分开定位。请点选门外人行道或门内的校园步道。";
      else if(explanation.includes("your side"))explanation="请在院墙同一侧的步道上选点。";
      else if(explanation.includes("Select a mapped walking segment"))explanation="请沿地图上的步道重新选点，或点起点右侧的复位按钮。";
    }
    summary.append(make("h2",label),make("p",explanation));
    return;
  }
  s.door=doors[doc.door.node]??doc.door.label;
  const m=doc.distance_m;
  const via=doc.gate_names?.length?"经 "+doc.gate_names.join("、")+" · ":"";
  const eta=doc.arrival_estimate_local;
  if(eta)summary.append(make("span",localClock(eta)+" 预计到达","eta"));
  summary.append(make("strong",String(minutes(m))),make("span","分钟","unit"),
    make("span",Math.round(m)+" 米","minor"),make("p",via+s.door));
  if(prior?.route&&JSON.stringify(prior.route)!==JSON.stringify(doc.route)){
    s.old=prior.route;
    const delta=m-prior.distance_m;
    const detail=events.find(e=>reasons[e.key])??doc.planned_avoidance?.[0];
    const why=detail?eventText(detail):"通行状态更新";
    el("change").textContent=why+"。"+(prior.door.node!==doc.door.node?"已更换入口":"已更新路线")+
      "，"+(delta>=0?"多走":"少走")+Math.round(Math.abs(delta))+" 米，约 "+Math.round(Math.abs(delta)/1.2)+" 秒。";
  }else if(events.length||doc.planned_avoidance?.length){
    const event=doc.planned_avoidance?.[0]??events[0];
    el("change").textContent=(doc.planned_avoidance?.length?"已避开预计生效的限制 · ":"")+(eventText(event));
  }
  if(s.preferred&&doc.door.node!==s.preferred){
    el("change").textContent=doors[s.preferred]+"当前不可用，已改往"+s.door+"。"+el("change").textContent;
  }
  directions(doc.route);arrival(doc);followLabel();
}
async function plan(kind){
  if(!s.dest||!s.pin||s.pending)return;
  const id=++serial,prior=s.result;
  busy=true;
  if(kind!=="refresh"){
    s.old=null;s.result=null;el("journey").hidden=el("arrival").hidden=true;
    el("summary").replaceChildren(make("h2","正在计算步行路线…"));
    el("start").textContent=s.origin;
    Array.from(el("frames").children).forEach((node,i)=>node.setAttribute("aria-current",i===s.frame));
    map.draw();
  }
  try{
    const begin=performance.now();
    const doc=await routeForSelection();
    if(id!==serial)return;
    const state=doc.source_status;
    s.elapsed=performance.now()-begin;
    deadline=doc.revalidate_at?begin+Date.parse(doc.revalidate_at)-Date.parse(state.evaluated_at):Infinity;
    s.result=doc;
    if(kind==="refresh")s.old=null;
    showSummary(doc,["event","refresh"].includes(kind)?prior:null);
    if(!inspecting&&kind!=="refresh"&&!(kind==="pin"&&(s.follow||!doc.route)))map.overview();
    else map.draw();
    if(s.follow&&doc.route&&doc.distance_m<35&&!inspecting)map.lastSegment();
    if(!doc.route)el("directions").open=false;
  }catch(err){
    if(id!==serial)return;
    stop();s.result=null;s.old=null;el("journey").hidden=el("arrival").hidden=true;
    el("summary").replaceChildren(make("h2","路线暂不可用"),make("p","请检查本机服务和校方地图资源后重试。"));
    map.draw();
  }finally{if(id===serial)busy=false;}
}
function modal(title,large=false){
  stop();
  el("title").textContent=title;
  el("content").replaceChildren();
  el("modal").classList.toggle("large",large);
  el("modal").showModal();
  return el("content");
}
function section(parent,title,description){
  const row=make("article","");
  row.append(make("h3",title),make("p",description));parent.append(row);return row;
}
el("close").onclick=()=>el("modal").close();
el("photo").onclick=()=>{
  const d=s.result.door,content=modal(s.door,true);
  for(const photo of [d,d.photo_detail].filter(Boolean)){
    const img=make("img","");img.src=photo.photo_url;img.alt=s.door;
    content.append(img,make("p",photo.photo_caption),link(photo.photo_credit,photo.photo_source)," · ",link(photo.photo_license_label,photo.photo_license));
  }
};
el("help").onclick=()=>{
  const content=modal("如何使用门径");
  section(content,"在地图上点选位置","点选人行道或校园步道，拖动平移，滚轮缩放。导航中再次点选当前位置即可更新路线。定位只覆盖已接入路网的区域。");
  section(content,"从航片找门","点击「查看航片」查看入口位于建筑的哪一侧。点击门名可查看照片和步行距离，确认要去的门。");
  section(content,"看一次改道","点击地图下方的播放键，或选择时间点。用事件下拉框切换 Brattle 真实公告和门禁演示。蓝线是当前路线，灰色虚线是上条路线，红色表示受限位置。");
  section(content,"实时导航","使用应用最近读取的官方资料。已发布的时段、地图路径和照片只供参考，请核对现场指示。");
};
const publishers={
  E01:"哈佛大学警务处 · 拉蒙特图书馆安全通报",E02:"怀德纳图书馆 · 2002 年入口维修公告",
  E03:"怀德纳图书馆 · 2003 年重新开放公告",E05:"哈佛大学 · 校园出入规定",
  E06:"剑桥市公共工程局 · 哈佛广场人行横道施工",E07:"剑桥市交通局 · Bow 街步行区",
  E08:"哈佛大学 · 校庆活动安排",KIOSK_PROJECT:"剑桥市公共工程局 · 哈佛广场改造",
  V01:"哈佛大学 · 访客入校须知",D01:"哈佛大学图书馆 · 开放时间",
  WOODBERRY_ACCESS:"伍德伯里诗歌阅览室 · 访客须知",LAMONT_ACCESS:"拉蒙特图书馆 · 出入口说明",
  HKS_BUILDING_ACCESS:"肯尼迪学院 · 访客及通行规定",DPW_INDEX:"剑桥市公共工程局 · 最新公告",
  HUPD_INDEX:"哈佛大学警务处 · 安全通报",TRANSPORT_INDEX:"剑桥市交通局 · 出行公告",
  LIBRARY_INDEX:"哈佛大学图书馆 · 最新消息"
};
function sourceName(source){
  if(publishers[source.id])return publishers[source.id];
  const url=source.url??"";
  if(url.includes("lot2harvardsqclosed"))return "剑桥市交通局 · 哈佛广场 2 号停车场施工";
  if(url.includes("publicworks/"))return "剑桥市公共工程局 · 施工公告";
  if(url.includes("cambridgema.gov"))return "剑桥市政府 · 交通公告";
  if(url.includes("hupd.harvard.edu"))return "哈佛大学警务处 · 安全通报";
  if(url.includes("library.harvard.edu"))return "哈佛大学图书馆 · 通行公告";
  return url.includes("harvard.edu")?"哈佛大学 · 校园公告":"公共通行公告";
}
function eventText(ev){
  const title=reasons[ev.key];
  if(title&&s.replay)return title;
  const places={"widener:door:main":"怀德纳北门","widener:door:mass_ave":"马萨诸塞大道自动门",
    "lamont:door:automatic":"昆西街自动门","lamont:door:standard":"昆西街普通门",
    "johnston_gate":"Johnston Gate","morgan_gate":"Morgan Gate","solomon_gate":"Solomon Gate",
    "wadsworth_gate":"Wadsworth Gate","yard_entry":"哈佛庭院","crosswalks":"哈佛广场人行横道",
    widener:"怀德纳图书馆",lamont:"拉蒙特图书馆",houghton:"霍顿图书馆"};
  const place=places[ev.key]??places[ev.target]??(ev.scope==="sidewalk"?"人行道":"校园周边");
  return place+" · "+({CLOSE:"暂停通行",REOPEN:"恢复通行",LIMIT_ENTRY:"限制进入",EVACUATE:"疏散通知"}[ev.action]??"通行提示");
}
function sourceList(panel,sources){
  if(!sources?.length)return;
  const details=make("details","","source-list");
  details.append(make("summary","官方信息来源"));
  const urls=new Set();
  for(const item of sources){
    if(!item.url||urls.has(item.url))continue;
    urls.add(item.url);
    const row=make("div","");
    row.append(link(sourceName(item)+" ↗",item.url),
      make("small",item.status==="FETCHED"&&item.checked_at?"更新于 "+atDate(item.checked_at):"暂未更新"));
    details.append(row);
  }
  panel.append(details);
}
function renderInterpretation(panel,item){
  const scope={road_segment:"路段",sidewalk:"人行道",crosswalk:"人行横道",library_locations:"所有分馆",
    library_service_room:"馆内空间",door:"入口",building:"建筑",path:"步道",parking:"停车场",bike_lane:"自行车道",
    bridge:"桥梁",service:"馆内服务",gate:"院门",yard_entry:"庭院入口"}[item.scope]??"通行信息";
  const action={CLOSE:"关闭",REOPEN:"恢复开放",RECOMMEND_DETOUR:"建议绕行",LIMIT_ENTRY:"限制进入",
    NOT_AFFECTED:"维持通行",EVACUATE:"疏散"}[item.action]??"通行变化";
  const name=({widener:"怀德纳图书馆",lamont:"拉蒙特图书馆",houghton:"霍顿图书馆",
    crosswalks:"哈佛广场",yard:"哈佛庭院",woodberry_poetry_room:"伍德伯里诗歌阅览室",
    cambridge_public_library:"剑桥公共图书馆"})[item.target]??
    item.target.replaceAll("_"," ").replace(/\b[a-z]/g,c=>c.toUpperCase()).replace(/\bJfk\b/g,"JFK");
  const modes=item.mode.map(m=>({foot:"步行",pedestrian:"步行",bicycle:"骑行",motor_vehicle:"机动车"})[m]).filter(Boolean);
  const moment=t=>t.length===10?t: t.slice(0,10)+" "+localClock(t);
  const when=item.start?moment(item.start)+(item.end?" 至 "+moment(item.end):""):"时段未明确";
  const info=section(panel,name+" · "+action,[scope,modes.join("、")||"通行方式未明确",when].join(" · "));
  if(item.excerpt){
    const detail=make("details","","literal");
    detail.append(make("summary","原文片段"),make("p",item.excerpt));
    info.append(detail);
  }
  if(item.url)info.append(link(item.operator_copy?"查看所附来源 ↗":"查看公告来源 ↗",item.url));
}
function noticeReader(panel){
  const box=make("details","","source-list notice-reader");
  const field=make("textarea","");
  field.maxLength=12000;field.rows=4;
  field.placeholder="粘贴英文公告，保留道路名称和日期所在的行";
  field.setAttribute("aria-label","公告原文");
  const date=make("input","");date.type="date";date.setAttribute("aria-label","公告发布日期");
  const label=make("label","发布日期（可选）");label.append(date);
  const run=make("button","解读公告");run.disabled=true;
  const row=make("div","","read-row");row.append(label,run);
  const result=make("div","");result.setAttribute("aria-live","polite");
  let version=0;
  field.oninput=date.oninput=()=>{version++;result.replaceChildren();run.disabled=!field.value.trim();};
  run.onclick=async()=>{
    const current=++version;
    result.textContent="正在解读…";run.disabled=true;
    try{
      const doc=await request("/guide/notice",{text:field.value,published:date.value||null});
      if(current!==version)return;
      result.replaceChildren();
      if(!doc.items.length)result.textContent="未识别出明确的通行变化，请查看公告原文。";
      else for(const item of doc.items)renderInterpretation(result,item);
    }catch{
      if(current===version)result.textContent="暂时无法解读，请检查原文和日期。";
    }finally{if(current===version)run.disabled=false;}
  };
  box.append(make("summary","解读其他公告"),make("p","仅供阅读，不更改当前路线。时间按美东当地时间显示。","notice-time"),field,row,result);
  panel.append(box);
}
function updateNoticeCount(view){
  const active=view.events?.length??0,notes=view.supplementary?.length??0;
  const count=active+(view.upcoming?.length??0);
  el("count").textContent=count?count+" 条":notes?notes+" 条提示":s.replay?"暂无变更":"查看来源";
  el("count").classList.toggle("active",!!active);
  el("news").textContent=active?"通行限制与公告":"通行公告";
}
el("alerts").onclick=()=>{
  const doc=s.result;
  if(!doc)return message("请选择入口后查看沿途公告");
  const view=doc.source_status;
  const panel=modal("通行公告");
  const upcoming=view.upcoming??[], active=view.events??[];
  const events=[...active,...upcoming];
  panel.append(make("p",(s.replay?"回放 · ":"")+"美东时间 "+atDate(view.evaluated_at),"notice-time"));
  const note=closureText(doc);
  const key=target(),review=s.config.halls?.[key]?.hours_review;
  if(review){
    const item=section(panel,siteName()+" · 开放时间",review.note);
    item.append(link(review.label+" ↗",review.url));
  }else{
    const close=view.calendar_closing_at?.[key],open=view.calendar_next_open_at?.[key];
    const state=view.schedule?.[key];
    const message=state==="SCHEDULED_OPEN"?"按日历开放"+(close?"，预计 "+atDate(close)+" 闭馆":""):
      state==="SCHEDULED_CLOSED"?"按日历闭馆"+(open?"，下次开放 "+atDate(open):""):"暂无当天开放时间";
    const item=section(panel,siteName()+(s.replay?" · 演示时段":" · 开放时间"),[message,note].filter(Boolean).join("。"));
    if(!s.replay)item.append(link("查看校方馆历 ↗","https://libcal.library.harvard.edu/hours/"));
  }
  const archived=s.replay&&s.scene==="brattle";
  if(doc.status==="ROUTE"&&el("change").textContent){
    const delta=el("change").textContent.split("。").find(t=>t.includes("多走")||t.includes("少走"));
    if(delta)section(panel,"路线变化",delta+"。");
  }
  const seen=new Set();
  for(const ev of events){
    const key=[ev.key,ev.action,ev.start,ev.end].join("/");
    if(seen.has(key))continue;
    seen.add(key);
    const when=active.includes(ev)?"生效中":"计划中";
    const mode={foot:"步行",pedestrian:"步行",motor_vehicle:"机动车",bicycle:"自行车"}[ev.mode];
    if(archived&&ev.target==="crosswalks")continue;
    const title=eventText(ev);
    const entry=section(panel,title,[when,mode,(ev.start?atDate(ev.start):"开始时间待定")+" 至 "+(ev.end?atDate(ev.end):"结束时间待定")].filter(Boolean).join(" · "));
    if(!s.replay&&ev.source)entry.append(link("查看官方公告 ↗",ev.source));
  }
  if(archived){
    const original=doc.replay?.notices?.find(i=>i.kind==="archived");
    const ev=events.find(item=>item.target==="crosswalks");
    const entry=section(panel,"Brattle 街 · 两处人行横道施工",
      ["施工开始前，按当前路线过街。","横道暂时关闭，请沿蓝色路线绕行。","公告中的施工时段已结束，请留意现场标志。"][s.frame]);
    if(ev?.start&&ev?.end)entry.append(make("p",atDate(ev.start)+" 至 "+atDate(ev.end)));
    entry.append(make("p","剑桥市公共工程局"));
    if(original?.url)entry.append(link("查看市政府原文 ↗",original.url));
  }else if(!events.length&&!note&&!view.supplementary?.length){
    const uncertain=view.notice_refresh_pending||view.notice_state_unavailable;
    section(panel,uncertain?"通行信息暂未更新":"暂无生效或计划中的通行限制",
      uncertain?"请稍后重试。":doc.route?"当前路线前往"+s.door+"。":"请检查出发位置和通行身份。");
  }
  if(view.supplementary?.length){
    const notes=make("details","","source-list");
    notes.append(make("summary","其他通行提示（"+view.supplementary.length+"）"),
      make("p","尚未确认是否影响本次步行，未用于改道。","notice-time"));
    for(const item of view.supplementary)renderInterpretation(notes,item);
    panel.append(notes);
  }
  if(s.replay)panel.append(make("p",archived?"市政公告回放 · 时间与准入条件为演示设定":el("basis").textContent,"notice-time"));
  else sourceList(panel,view.sources);
  noticeReader(panel);
};
function showDoorPins(){
  const entries=s.result?.source_status?.entrance_options?.[s.dest]??s.config.halls?.[s.dest]?.doors??s.doorOptions??[];
  s.aerialPins=entries.map((entry,i)=>{
    const restricted=entry.status==="ENTRANCE_RESTRICTED";
    const label=doors[entry.node]+(restricted?" · 受限":"");
    const btn=make("button","","aerial-door"+(i===1?" below":"")+(restricted?" restricted":""));
    btn.append(make("span",label));
    btn.onclick=()=>openPicker(entry.node);
    return {btn,point:entry.point,node:entry.node,approach:approachAt(entry.node)};
  });
  el("aerial-doors").replaceChildren(...s.aerialPins.map(p=>p.btn));
  el("aerial-doors").hidden=el("aerial-back").hidden=false;
  el("aerial-back").textContent=s.pending?"返回选门":"返回路线";
  el("cvtag").textContent="返回地图";
}
function leaveAerial(){
  if(s.pending&&!research)openPicker();
  else hideCV();
}
el("aerial-back").onclick=leaveAerial;
function hideCV(){
  if(!inspecting)return;
  inspecting=false;cv=null;s.manual=false;visionId++;
  s.aerialPins=null;
  el("aerial-doors").hidden=el("aerial-back").hidden=true;
  el("aerial-doors").replaceChildren();
  if(!research)el("cvtag").textContent="查看航片";
  el("inspect").hidden=true;el("clock").hidden=!s.replay;
  el("aerial-credit").hidden=true;el("layer").lastElementChild.textContent="航片";
  map.aerial(null);
}
function inspect(){
  if(inspecting)return leaveAerial();
  stop();inspecting=true;s.manual=false;
  el("clock").hidden=true;el("inspect").hidden=!research;el("aerial-credit").hidden=false;
  el("layer").lastElementChild.textContent="地图";
  const info=s.config.views[s.dest];
  if(!research)showDoorPins();
  map.aerial(info,s.dest==="lamont"?"/library.png":"/"+info.image_id+".png",()=>message("航片资源不可用"));
  if(!research)return;
  const select=el("method");
  select.hidden=!s.config.model;
  select.replaceChildren(new Option("航片联合检测 · 已保存","saved"));
  if(s.config.model){
    select.add(new Option("航片联合检测 · 重新运行","live"));
  }
  detect();
}
async function detect(box){
  const method=el("method").value,version=++visionId;
  s.manual=method==="manual";cv=null;compare=false;
  el("apply").textContent=s.pending?"返回选择入口":"返回当前路线";
  el("compare").replaceChildren();map.showVision(null);
  el("apply").disabled=el("detect").disabled=false;
  if(s.manual&&!box){
    el("outcome").textContent="拖框覆盖外墙和门前步道，松开后核对连接。";
    return;
  }
  el("apply").disabled=el("detect").disabled=true;
  el("outcome").textContent="正在定位入口并检查通路…";
  try{
    const value=method==="saved"?await scan(s.dest,method):await request("/guide/vision",{building:s.dest,method,box});
    if(!value)throw new Error("Missing prediction");
    if(version!==visionId)return;
    cv=value;map.showVision(cv);
    const matched=cv.boxes.filter(r=>r.matched);
    const count=matched.length;
    const sources=[...new Set(matched.map(r=>r.detector==="yolo"?"YOLO 入口框":"门前通道边缘"))];
    let text=count?sources.join("、")+"与登记位置吻合。":"本次未匹配到登记入口。";
    const paths=cv.approach_candidates?.filter(x=>x.source==="campus"&&x.nearby_node)??[];
    for(const p of paths)text+="校方步道延伸至"+doors[p.nearby_node]+"附近。";
    if(cv.preferred){
      const name=doors[cv.preferred];
      el("apply").textContent="前往"+name;
    }else if(cv.matches?.length){
      text+="与"+cv.matches.map(node=>doors[node]).join("、")+"位置吻合，请在列表中选门。";
    }else if(cv.matched){
      text+="已定位到西侧候选，通行权限待核。可改用校方登记入口。";
    }else text+=count?"没有匹配到登记入口，仍可按地图选门。":"可按地图选门。";
    el("outcome").textContent=text;
    const pair=cv.comparison;
    if(pair.direct?.length&&pair.back?.length){
      const btn=make("button","对比原导航与直达");
      btn.onclick=()=>{
        compare=!compare;map.showVision(cv,compare);
        btn.textContent=compare?"返回入口识别":"对比原导航与直达";
        if(compare)el("outcome").textContent="固定"+(s.dest==="lamont"?"西":"北")+"侧样例 · 持证且可走台阶。蓝线为原导航回放，橙色虚线补走"+(pair.total?"，合计 "+pair.total.toFixed(1)+" 米":"")+"。绿色直达 "+pair.direct_m.toFixed(1)+" 米。";
        else {el("outcome").textContent=text;map.overview();}
      };
      el("compare").append(btn);
    }
  }catch{
    if(version===visionId)el("outcome").textContent=s.manual?"请在航片范围内重新框选。":"本次未能读取模型结果，可改用校方入口。";
  }finally{if(version===visionId)el("apply").disabled=el("detect").disabled=false;}
}
el("layer").onclick=el("vision").onclick=inspect;
el("method").onchange=()=>detect();
el("detect").onclick=()=>detect();
el("close-cv").onclick=hideCV;
el("apply").onclick=()=>{
  s.preferred=cv?.preferred??s.preferred??null;
  if(!s.preferred&&s.pending){hideCV();openPicker();return;}
  s.pending=false;
  el("cvtag").textContent=cv?.preferred?"已匹配入口":"地图入口";
  hideCV();plan("new");
};
async function refresh(){
  if(s.replay||busy||!s.dest||s.pending||picker.open)return;
  const version=serial;
  try{
    const state=await request("/walk/status");
    if(version!==serial||s.replay)return;
    const old=s.result?.source_status;
    if(!old||old.revision!==state.revision||performance.now()>=deadline){
      await plan("refresh");
    }else{
      s.result.source_status=state;
      updateNoticeCount(state);
      map.draw();
    }
  }catch{
    if(version!==serial||s.replay)return;
    s.result=null;s.old=null;el("journey").hidden=el("arrival").hidden=true;
    el("summary").replaceChildren(make("h2","服务连接中断"),make("p","恢复连接后将重新核对路线。"));
    map.draw();
  }
}
async function init(){
  const [config,geo]=await Promise.all([request("/guide/config"),request("/walk/map")]);
  s.config=config;s.yard=config.yard;
  map.setup(s,geo,p=>{
    if(!s.dest)return resetTrip(p,"地图选点");
    stop();s.pin=p;s.custom=true;s.origin="地图选点";
    if(s.pending){el("start").textContent=s.origin;map.draw();if(!inspecting)openPicker();return;}
    if(inspecting&&compare)el("compare").querySelector("button")?.click();
    plan("pin");
  },box=>detect(box));
  setupStart();changeMode(config.replay);
  setInterval(refresh,3500);
}
init().catch(()=>message("地图加载失败，请检查本机导航服务后刷新",0));
