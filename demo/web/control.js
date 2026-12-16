const target=()=>r.semantic==='approach_point'?'道路接近点':r.decision.source==='OSM_REFERENCE'?'登记门外':'候选门外'
const reasons={ACCESS_DENIED:'当前路线要求持证且能走台阶。其他通道未核实。',UNKNOWN_CONNECTION:'缺少合法接驳证据，无法继续规划。',NO_PREDICTION:'没有检测到入口，请换一份预测文件。',INVALID_INPUT:'输入无效，请核对影像身份、尺寸、坐标和文件格式。',INVALID_TARGET:'目标位置不合法，无法接入路网。',REGION_ONLY:'仅识别候选区域，无法确定可接入的门位。',AMBIGUOUS:'多个候选存在歧义，未选择目标。',REJECTED:'候选未通过空间检查。',UNREACHABLE:'未找到可达路线。',UNKNOWN:'证据不足，暂不规划。',NO_REGISTERED_TARGET:'没有可用登记门。'}
const tabs=[...document.querySelectorAll('nav button')]
const fmt=v=>v.toFixed(2)
function show(n){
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
  title=r.front.length?'无法继续步行':'原导航无路 · NoRoute'
  desc=(reasons[d.status]||'未生成后续路线。')+' '+d.status
  btn='返回原导航'
 }else if(n===1){
  title='<span>至'+target()+'</span>还需走 <strong>'+fmt(m.back_m)+'</strong> 米'
  desc=r.semantic==='approach_point'?'终点是道路接近点，未确认门位。':(active.source==='registered'?'登记信息仅供参考。':'候选门位由预测推断。')+'仅到室外，不保证入馆。'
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
async function plan(changed){
 const id=++seq
 r=null;show(0);$('digest').textContent='';$('out').textContent='正在核对地图…'
 let u4=$('scene').value==='U4'
 if(changed==='scene'){
  $('view').value='C1';$('source').value='history';$('start').value='north';$('user').value='permit_stairs'
 }
 if(changed==='view')$('source').value=$('view').value==='D1'?'registered':'history'
 if(['scene','view','source'].includes(changed))$('file').value=''
 $('view').disabled=$('start').disabled=u4
 $('view').options[1].text=u4?'外环缺门标':'C1 隐藏门标'
 for(const opt of $('source').options)opt.disabled=opt.value==='registered'?$('view').value!=='D1':u4&&!['file','history'].includes(opt.value)
 active=Object.fromEntries(controls.map(k=>[k,$(k).value]))
 const ext=active.source==='file'
 $('upload').hidden=!ext
 $('hint').textContent=u4?'U4 外环实际缺少入口标签，仅支持北侧。':active.view==='C1'?'人工隐藏入口标签，保留台阶线索。':active.view==='C2'?'人工移除直接通路，检验接驳证据。':active.source==='registered'?'使用原图登记门，仅规划到室外。':'原图手动改用预测，不自动选择登记门。'
 fit()
 const file=$('file').files[0]
 if(ext&&!file){$('out').textContent='请选择预测 JSON 文件。外部来源未经核验。';return}
 try{
  if(ext&&file.size>1048576)throw Error('文件超过 1 MiB')
  const res=await fetch('/plan?'+new URLSearchParams(active),{method:'POST',body:ext?file:null})
  if(!res.ok)throw Error('请求失败，请检查输入并重试。')
  const z=await res.json()
  if(id!==seq)return
  r=z
  if(ext)$('digest').textContent='EXTERNAL_UNVERIFIED · '+(z.image_id||'影像未知')+' · SHA-256 '+z.sha
  fit();show(changed==='file'||!z.target||changed==='source'||changed==='user'?1:0)
 }catch(e){if(id===seq){r=null;show(0);$('out').textContent='未生成路线。'+(e instanceof TypeError?'请检查本地服务后重试。':e.message)}}
}
for(let k of controls.concat('file'))$(k).onchange=()=>plan(k)
$('reset').onclick=()=>{ $('scene').value='U5';$('switches').hidden=true;for(let ch of document.querySelectorAll('#switches input'))if(!ch.checked)ch.click();plan('scene');$('reset').closest('aside').scrollTop=0}
const dlg=document.querySelector('dialog'),pre=document.querySelector('pre'),pic=$('image')
$('close').onclick=()=>dlg.close()
$('info').onclick=()=>{
 pic.hidden=true;document.querySelector('h2').textContent='路线与来源'
 pre.textContent=JSON.stringify({scene:active,source:r.decision.source,provider:r.provider,sha256:r.sha,image:r.image_id,status:r.decision.status,front:r.decision.front_status,permission:r.decision.permission,semantic:r.semantic,selected_26919:r.target,predictions:r.rows.map(c=>c.raw),metrics:r.metrics,direct_m:r.direct_m,session:r.id},null,2)
 dlg.showModal()
}
$('photo').onclick=async()=>{
 const z=r,s=active.scene
 pic.hidden=true;document.querySelector('h2').textContent='俯瞰图与输入位置'
 pre.textContent=z.image_available?'正在加载…':'缺少匹配的本地授权影像，地图仍可使用。'
 dlg.showModal()
 if(!z.image_available)return
 const img=new Image();img.src='/'+s+'.png'
 try{await img.decode()}catch{pre.textContent='影像不可用';return}
 if(z!==r||!dlg.open)return
 pic.hidden=false;pic.width=img.width;pic.height=img.height
 const c=pic.getContext('2d');c.drawImage(img,0,0);c.lineWidth=3;c.strokeStyle='#ffff22'
 for(let row of z.rows){
  const [x,y,a,b]=row.decoded.original
  if(a==null){c.beginPath();c.arc(x,y,6,0,7);c.stroke()}else c.strokeRect(x,y,a-x,b-y)
 }
 pre.textContent=data.index[s].image_id+' · '+z.decision.source+'\n仅限内部几何核对。黄线表示通过校验的输入位置。'
}
show(0)
fetch('/map').then(res=>res.json()).then(m=>{data=m;plan('scene')}).catch(()=>{$('out').textContent='本地地图加载失败，请重新启动服务。'})

