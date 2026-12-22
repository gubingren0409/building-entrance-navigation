const target=()=>r.semantic==='approach_point'?'道路接近点':r.decision.source==='OSM_REFERENCE'?'登记门外':'候选门外'
const reasons={ACCESS_DENIED:'当前路线要求持证且能走台阶。其他通道未核实。',UNKNOWN_CONNECTION:'缺少合法接驳证据，无法继续规划。',NO_PREDICTION:'未检测到入口，未生成补走路线。',INVALID_INPUT:'输入无效，请核对影像身份、尺寸、坐标和文件格式。',INVALID_TARGET:'目标位置不合法，无法接入路网。',REGION_ONLY:'仅识别候选区域，无法确定可接入的门位。',AMBIGUOUS:'多个候选存在歧义，未选择目标。',REJECTED:'候选未通过空间检查。',UNREACHABLE:'未找到可达路线。',UNKNOWN:'证据不足，暂不规划。',NO_REGISTERED_TARGET:'没有可用登记门。'}
const tabs=[...document.querySelectorAll('nav button')]
const fmt=v=>v.toFixed(2)
function show(n){
 $('origin').hidden=!r
 $('origin').textContent=r?.source_label||''
 phase=n
 tabs.forEach((t,i)=>{t.disabled=!r||(i===2&&!r.comparable);t.classList.toggle('on',i===phase)})
 $('action').hidden=!r;$('info').disabled=!r;$('photo').disabled=!r||active.source==='registered'
 draw()
 if(!r)return
 const m=r.metrics,d=r.decision
 let title,desc,btn
 if(!n){
  title=r.front.length?'<span>OSRM 冻结回放</span><strong>'+fmt(m.original_osrm_m)+'</strong> 米':'原导航无路线 · NoRoute'
  desc=r.front.length?'路线停在建筑附近，尚未核对入口。':'本次冻结请求没有路线，可单独检查入口区域。'
  btn=r.front.length?'查找入口，继续步行':'查看候选区域'
 }else if(!r.target){
  title=r.front.length?(d.status==='NO_PREDICTION'?'未检出入口':'无法继续步行'):'原导航无路 · NoRoute'
  desc=(reasons[d.status]||'未生成后续路线。')+' '+d.status
  if(yoloSources[r.entrance_source]&&d.status==='NO_PREDICTION'){
   title='未检测到入口，可手动框选'
   desc=(r.front.length?'仅保留原导航':'原导航无路')+' · NO_PREDICTION'
  }
  btn='返回原导航'
 }else if(n===1){
  title='<span>至'+target()+'</span>还需走 <strong>'+fmt(m.back_m)+'</strong> 米'
  desc=r.semantic==='approach_point'?'终点是道路接近点，未确认门位。':(active.source==='registered'?'登记信息仅供参考。':active.source==='manual_example'?'根据入口区域、外墙和步道推算门外接近点。':active.source==='manual'?'根据人工框和路网推断候选门位。':'候选门位由预测推断。')+'仅到室外，不保证入馆。'
  if(!r.comparable)desc+=' 直达路线不可比较。'
  btn=r.comparable?'对比从起点直达':'返回原导航'
 }else{
  let diff=m.graph_total_m-r.direct_m
  title='出发前直达'+(diff>=0?'少走':'多走')+' <strong>'+fmt(Math.abs(diff))+'</strong> 米'
  desc='同图接续 '+fmt(m.graph_total_m)+' 米，直达 '+fmt(r.direct_m)+' 米。仅比较同起点、同目标的两条路线。'
  btn='返回原导航'
 }
 $('out').innerHTML='<b>'+title+'</b><p>'+desc+'</p>'
 $('action').textContent=btn
}
tabs.forEach((t,i)=>t.onclick=()=>show(i))
$('action').onclick=()=>show(!phase?1:phase===1&&r.comparable?2:0)
const controls=['scene','view','start','user','source']
const yoloSources={live:'v1',yolo:'v1',live2:'v2',yolo2:'v2',live_final:'最终版',yolo_final:'最终版'}
let manualBox=null
const finalSource=src=>src==='live_final'||src==='yolo_final'
async function plan(changed){
 if($('scene').value==='LAMONT'){++seq;r=null;location.assign('/lamont');return}
 const id=++seq
 r=null;show(0);$('digest').textContent='';$('out').textContent='正在核对地图…'
 if(changed==='source')manualBox=null
 let u4=$('scene').value==='U4'
 if(changed==='scene'||changed==='reset'){
  manualBox=null
  $('view').value='C1';$('start').value='north';$('user').value='permit_stairs'
  if(changed==='reset'||!['file','manual','history',...Object.keys(yoloSources)].includes($('source').value)){
   const scene=$('scene').value
   $('source').value=data.manual_examples[scene]?'manual_example':data.yolo_final_ready.includes(scene)?'yolo_final':'history'
  }
 }
 if(changed==='view'&&['registered','history'].includes($('source').value))
  $('source').value=$('view').value==='D1'?'registered':'history'
 if(['scene','source','reset','box'].includes(changed))$('file').value=''
 $('view').disabled=$('start').disabled=u4
 $('view').options[1].text=u4?'外环缺门标':'C1 隐藏门标'
 for(const opt of $('source').options){
  if(opt.value==='manual_example')opt.disabled=!data.manual_examples[$('scene').value]
  else if(['cv','manual'].includes(opt.value)||yoloSources[opt.value]){
   opt.disabled=!data[opt.value+'_ready']?.includes($('scene').value)
   if(opt.value==='live_final')opt.textContent=opt.disabled?'本机推理 · 未安装或未就绪':'最终版 · 本机推理'
  }
  else opt.disabled=opt.value==='registered'?$('view').value!=='D1':u4&&!['file','history'].includes(opt.value)
 }
 active=Object.fromEntries(controls.map(k=>[k,$(k).value]))
 const ext=active.source==='file',manual=active.source==='manual'
 const example=active.source==='manual_example'
 $('cvLinks').hidden=!manual&&!example&&!finalSource(active.source)
 $('review').hidden=!data.manual_ready.includes(active.scene)
 $('review').textContent=example?'调整入口区域':manual?'重新框选入口':'人工框选入口'
 const version=yoloSources[active.source]
 if(active.source.startsWith('live'))$('out').textContent='正在本机运行 YOLO11n '+version+'，首次加载可能需要几秒…'
 $('upload').hidden=!ext
 $('hint').textContent=u4?'U4 外环实际缺少入口标签，仅支持北侧。':active.view==='C1'?'人工隐藏入口标签，保留台阶线索。':active.view==='C2'?'人工移除直接通路，检验接驳证据。':active.source==='registered'?'使用原图登记门，仅规划到室外。':'原图手动改用预测，不自动选择登记门。'
 if(example&&active.view==='C1')$('hint').textContent='C1 隐藏门标，依据台阶和步道定位。'
 fit()
 if(manual){
  $('hint').textContent+=' 人工标注，不计入模型预测。'
  if(!manualBox){
   $('out').textContent='请在航片上框选入口区域。'
   if(changed==='source')openEditor()
   return
  }
 }
 if($('source').selectedOptions[0].disabled){$('out').textContent='当前场景缺少该来源的文件。';return}
 const file=$('file').files[0]
 if(ext&&!file){$('out').textContent='请选择预测 JSON 文件。外部来源未经核验。';return}
 try{
  if(ext&&file.size>1048576)throw Error('文件超过 1 MiB')
  const res=await fetch('/plan?'+new URLSearchParams(active),{method:'POST',body:ext?file:manual?JSON.stringify(manualBox):null})
  if(!res.ok)throw Error(active.source.startsWith('live')?'本机推理失败，请检查模型环境。':version?'缓存预测读取失败，请检查文件。':'请求失败，请检查输入并重试。')
  const z=await res.json()
  if(id!==seq)return
  if(z.entrance_source!==active.source||z.scene!==active.scene||z.view!==active.view||z.start_id!==active.start||z.user!==active.user)throw Error('响应与当前选择不一致。')
  r=z
  if(active.source==='cv')$('hint').textContent+=' 航片匹配得到 '+z.rows.length+' 个候选框，未经实地核验。'
  if(version){
   const rejected=z.rows.filter(row=>row.status==='REJECTED').length
   $('hint').textContent+=' YOLO11n '+version+(z.rows.length?' 返回 '+z.rows.length+' 个候选框，空间检查拒绝 '+rejected+' 个。':' 未检出置信度达到 25% 的候选框。')
  }
  if(ext)$('digest').textContent='EXTERNAL_UNVERIFIED · '+(z.image_id||'影像未知')+' · SHA-256 '+z.sha
  fit();show(example||changed==='box'||changed==='file'||!z.target||changed==='source'||changed==='user'?1:0)
 }catch(e){if(id===seq){r=null;show(0);$('out').textContent='未生成路线。'+(e instanceof TypeError?'请检查本地服务后重试。':e.message)}}
}
for(let k of controls.concat('file'))$(k).onchange=()=>plan(k)
$('reset').onclick=()=>{ $('scene').value='U5';$('switches').hidden=true;for(let ch of document.querySelectorAll('#switches input'))if(!ch.checked)ch.click();plan('reset');$('reset').closest('aside').scrollTop=0}
const dlg=document.querySelector('dialog'),pre=document.querySelector('pre'),pic=$('image')
$('close').onclick=()=>dlg.close()
$('info').onclick=()=>{
 pic.hidden=true;document.querySelector('h2').textContent='入口定位与路线详情'
 const note=$('originNote')
 note.hidden=false
 note.textContent=active.source==='manual_example'
  ?'数据来源为 U5 航片上的人工示例框，未经现场核实。此模式未使用 YOLO 检测。入口接近点和路线由导航引擎计算。'
  :r.source_label
 pre.textContent=JSON.stringify({scene:active,origin:r.source_label,engine_source:r.decision.source,provider:r.provider,model:r.model_version,sha256:r.sha,image:r.image_id,status:r.decision.status,front:r.decision.front_status,permission:r.decision.permission,semantic:r.semantic,selected_id:r.selected_id,selected_26919:r.target,predictions:r.rows.map(c=>({...c.raw,status:c.status})),metrics:r.metrics,direct_m:r.direct_m,session:r.id},null,2)
 dlg.showModal()
}
$('photo').onclick=async()=>{
 $('originNote').hidden=true
 const z=r,s=active.scene
 pic.hidden=true;document.querySelector('h2').textContent='入口定位 · 俯瞰图'
 pre.textContent=z.image_available?'正在加载…':'缺少匹配的本地授权影像，地图仍可使用。'
 dlg.showModal()
 if(!z.image_available)return
 const img=new Image();img.src='/'+encodeURIComponent(z.image_id||s)+'.png'
 try{await img.decode()}catch{pre.textContent='影像不可用';return}
 if(z!==r||!dlg.open)return
 pic.hidden=false;pic.width=img.width;pic.height=img.height
 const c=pic.getContext('2d');c.drawImage(img,0,0);c.lineWidth=3;c.strokeStyle='#ffff22'
 const numbered=!!yoloSources[active.source]
 for(const [i,row] of z.rows.entries()){
  c.strokeStyle=row.raw.prediction_id===z.selected_id?'#14ff91':'#ffff22'
  const [x,y,a,b]=row.decoded.original
  if(a==null){c.beginPath();c.arc(x,y,6,0,7);c.stroke()}else c.strokeRect(x,y,a-x,b-y)
  if(numbered){
   const label=(i+1)+' · '+(100*row.raw.confidence).toFixed(1)+'%'
   c.font='bold 18px sans-serif'
   const width=c.measureText(label).width+12,left=Math.min(x,img.width-width),top=Math.max(0,y-26)
   c.fillStyle='#102721';c.fillRect(left,top,width,26)
   c.fillStyle=c.strokeStyle;c.fillText(label,left+6,top+19)
  }
 }
 const scores=numbered?z.rows.map(({raw,status},i)=>(i+1)+'  '+(raw.confidence*100).toFixed(1)+'%  '+status):[]
 pre.textContent=[z.image_id,z.source_label].filter(Boolean).join(' · ')+(z.rows.length?'\n黄色表示候选，绿色表示选中的输入。\n':'\n未检测到入口。\n')+(z.credit||'仅限内部几何核对。')+'\n'+scores.join('\n')
}
show(0)
fetch('/map').then(res=>res.json()).then(m=>{data=m;if(location.hash==='#U4')$('scene').value='U4';plan('reset')}).catch(()=>{$('out').textContent='本地地图加载失败，请重新启动服务。'})
