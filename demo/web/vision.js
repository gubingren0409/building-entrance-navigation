'use strict'
// Manual rectangles are separate inputs. Only the user can switch to this source.
const editor=$('editor'), region=$('region'), training=$('training')
for(const dialog of [editor,training]){
 dialog.querySelector('.dismiss').onclick=()=>dialog.close()
}
let editSeq=0
async function openEditor(){
 const a=data.aerial[active.scene], id=++editSeq
 if(!a||editor.open)return
 const img=new Image(), c=region.getContext('2d')
 let corner=null,box=null
 $('applyBox').disabled=true
 region.hidden=$('sample').hidden=true
 $('boxStatus').textContent='正在加载航片…'
 $('editCredit').textContent=a.credit+' · '+a.version
 editor.showModal()
 img.src='/'+encodeURIComponent(a.image_id)+'.png'
 try{
  await img.decode()
  if(img.naturalWidth!==a.size_wh[0]||img.naturalHeight!==a.size_wh[1])throw Error()
 }catch{
  if(id===editSeq)$('boxStatus').textContent='航片不可用，请检查本地影像。'
  return
 }
 if(!editor.open||id!==editSeq)return
 region.width=img.naturalWidth
 region.height=img.naturalHeight
 region.hidden=false
 const sample=data.manual_examples[active.scene]
 $('sample').hidden=!sample
 function paint(next){
  box=next
  c.drawImage(img,0,0)
  if(box){
   const [x,y,u,v]=box
   c.strokeStyle='#ffe641';c.lineWidth=4;c.fillStyle='#ffe64126'
   c.fillRect(x,y,u-x,v-y);c.strokeRect(x,y,u-x,v-y)
  }
  $('applyBox').disabled=!box||!!corner
  $('boxStatus').textContent=box?'原图坐标  '+box.join('  ·  '):'请在图中拖动鼠标或手指框选。'
 }
 function point(e){
  const rect=region.getBoundingClientRect()
  const px=(v,n)=>Math.round(Math.min(1,Math.max(0,v))*n)
  return [px((e.clientX-rect.left)/rect.width,region.width),px((e.clientY-rect.top)/rect.height,region.height)]
 }
 region.onpointerdown=e=>{
  if(e.button!==0||!e.isPrimary)return
  region.setPointerCapture(e.pointerId)
  corner=point(e)
  paint(null)
 }
 region.onpointermove=region.onpointerup=e=>{
  if(!corner||!e.isPrimary)return
  const [x,y]=corner,[u,v]=point(e)
  if(e.type==='pointerup')corner=null
  paint(x!==u&&y!==v?[Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]:null)
 }
 region.onpointercancel=()=>{corner=null;paint(null)}
 $('sample').onclick=()=>paint(sample?.box)
 $('applyBox').onclick=()=>{
  if(!box||corner||a!==data.aerial[active.scene])return
  manualBox={image_id:a.image_id,image_sha256:a.png_sha256,box}
  $('source').value=box===sample?.box?'manual_example':'manual'
  editor.close()
  plan('box')
 }
 paint(active.source==='manual_example'?sample?.box:active.source==='manual'?manualBox?.box:null)
}
$('review').onclick=openEditor

function compareValidation(pred){
 const img=$('comparison')
 const request=++previewId
 img.hidden=true
 $('caption').textContent='正在加载…'
 img.onload=()=>{
  if(request!==previewId)return
  img.hidden=false
  $('caption').textContent=pred?'预测图右下角显示一个入口候选框。':'四张图共标注了七个疑似人行入口。'
 }
 img.onerror=()=>{if(request===previewId)$('caption').textContent='本地缺少匹配的验证图。'}
 img.alt=pred?'验证集预测框':'验证集人工标注框'
 img.src=pred?'/val_batch0_pred.jpg':'/val_batch0_labels.jpg'
}
let previewId=0
function renderSamples(){
 const gallery=$('gallery')
 gallery.replaceChildren()
 for(const [i,item] of data.gallery.entries()){
  const [w,h]=item.size
  const card=document.createElement('button'),scene=document.createElement('span'),img=document.createElement('img')
  const label=document.createElement('b'),stats=document.createElement('small')
  const title='样例 '+(i+1)+' · '+item.matches.length+' 个入口匹配'
  img.alt=title
  img.src='/training/'+i+'.jpg'
  img.onerror=()=>{stats.textContent='航片加载失败';card.disabled=true}
  scene.append(img)
  for(const key of ['detections','labels']){
   for(const [x,y,right,bottom] of item[key]){
    const box=document.createElement('i')
    box.className=key
    Object.assign(box.style,{left:x/w*100+'%',top:y/h*100+'%',width:(right-x)/w*100+'%',height:(bottom-y)/h*100+'%'})
    scene.append(box)
   }
  }
  label.textContent=title
  const mean=item.matches.reduce((sum,m)=>sum+m[2],0)/item.matches.length
  stats.textContent=(item.matches.length>1?'平均 ':'')+'IoU '+(100*mean).toFixed(1)+'%'
  card.title=item.name.split('/').pop()
  card.append(scene,label,stats)
  card.setAttribute('aria-expanded','false')
  card.onclick=()=>{
   const zoom=card.getAttribute('aria-expanded')!=='true'
   card.setAttribute('aria-expanded',String(zoom))
   card.scrollIntoView({block:'nearest'})
  }
  gallery.append(card)
 }
}
function reportMode(mode){
 for(const id of ['predicted','annotated','overlay'])$(id).setAttribute('aria-pressed',String(id===mode))
 if($('gallery').hidden){compareValidation(mode==='predicted');return}
 $('gallery').setAttribute('data-mode',mode)
 $('caption').textContent=({predicted:'青色实线为模型预测框。',annotated:'黄色虚线为人工标注框。',overlay:'青色实线为预测，黄色虚线为标注。'})[mode]+'点击图片可放大或收起。'
}
function reportTab(featured){
 previewId++
 $('comparison').hidden=true
 $('featured').setAttribute('aria-pressed',String(featured))
 $('validation').setAttribute('aria-pressed',String(!featured))
 $('gallery').hidden=$('overlay').hidden=!featured
 $('reportNote').textContent=featured?'这 3 张图参与过训练。5 个预测框与 5 个标注一一匹配，IoU 表示两框的重叠程度。':'全部 4 张验证图共标注 7 个疑似入口。上方指标来自这一组图片。'
 if(featured)renderSamples()
 reportMode('predicted')
}
$('featured').onclick=()=>reportTab(true)
$('validation').onclick=()=>reportTab(false)
for(const id of ['predicted','annotated','overlay'])$(id).onclick=()=>reportMode(id)
$('report').onclick=()=>{
 const {counts,best_epoch,finished_epochs,metrics}=data.final_report
 $('trainingInfo').textContent='训练 '+counts.train.images+' 张 · 验证 '+counts.val.images+' 张 · 共 '+finished_epochs+' 轮 · 最佳第 '+best_epoch+' 轮 · 以下为验证集指标'
 $('scores').replaceChildren()
 for(const [name,value] of Object.entries(metrics)){
  const el=document.createElement('div'),num=document.createElement('b')
  num.textContent=(100*value).toFixed(2)+'%'
  el.append(num,({precision:'精确率',recall:'召回率'})[name]||name)
  $('scores').append(el)
 }
 $('reportTabs').hidden=!data.gallery.length
 reportTab(data.gallery.length>0)
 training.showModal()
 training.scrollTop=0
}
