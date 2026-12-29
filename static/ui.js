export const $ = (selector, root=document) => root.querySelector(selector)
export const $$ = (selector, root=document) => Array.from(root.querySelectorAll(selector))
export const esc = v => String(v??'').replace(/[&"'<>]/g,c=>'&#'+c.charCodeAt(0)+';')
export const icon = (name, size=18) => `<i data-lucide="${name}" width="${size}" height="${size}"></i>`
export const paint = () => {
  Grind.paint()
  $$('svg[data-lucide]').forEach(e=>e.removeAttribute('data-lucide'))
}
export function markup(text) {
  return String(text??'').split(/(\$[^$\n]{1,480}\$|`[^`\n]+`|\*\*[^*\n]+\*\*)/g).map(piece=>{
    if(/^\$.+\$$/.test(piece)){
      try{return '<span class="ot-math">'+Grind.tex(piece.slice(1,-1))+'</span>'}catch{}
    }
    if(piece.startsWith('`')&&piece.endsWith('`')&&piece.length>1) return '<code>'+esc(piece.slice(1,-1))+'</code>'
    if(piece.startsWith('**')&&piece.endsWith('**')) return '<strong>'+esc(piece.slice(2,-2))+'</strong>'
    return esc(piece)
  }).join('')
}
export const app = $('#app')
export const dialog = $('#modal')
export const state = {catalog:null,limits:null,authLoading:false,cleanup:null,active:null,version:0}
export const providers={antigravity:'Antigravity',codex:'ChatGPT 订阅',magpie:'Magpie',openai:'兼容接口',ollama:'本机 Ollama',offline:'离线回放',sample:'示范课'}
export const modelLabel=()=>{
  const c=state.catalog.config
  if(c.provider==='offline')return '未连接 AI'
  return c.provider==='magpie'?c.magpie_model.split('/').pop():providers[c.provider]
}
export const message=(content,long=false)=>{
  const el=document.createElement('div')
  el.className='alert'
  el.textContent=content
  $('#alerts').append(el)
  setTimeout(()=>el.remove(),long?7500:3100)
}
export async function request(path, init={}){
  if(state.localRequest)return state.localRequest(path,init)
  if(init.method==='POST')init.headers={...init.headers,'X-OpenTutor-Session':document.querySelector('meta[name=ot-session]')?.content||''}
  let res
  try{res=await fetch(path.startsWith('/api/')?path:'/api/studio'+path,{cache:'no-store',...init})}
  catch{throw Error('无法连接本机 OpenTutor。请重新打开程序。')}
  const body=await res.json().catch(()=>null)
  if(!res.ok || !body || body.error && !body.status)throw Error(body?.error || '请求未完成，请重试。')
  return body
}
export function post(path, body={}){
  if(path==='/start')body={...body,revision:state.catalog.config.revision}
  return request(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
}
export function run(fn) {
  return async e=>{try{await fn(e)}catch(error){message(error.message,true)}}
}
export function on(sel,fn,type='click',root=document){
  const el=$(sel,root)
  if(el)el.addEventListener(type,run(fn))
}
export function bind(sel,fn,root=document){
  $$(sel,root).forEach(el=>el.addEventListener('click',run(e=>fn(el,e))))
}
export function pop(title, body, clazz=''){
  if (dialog.open)dialog.close()
  dialog.className=clazz
  dialog.innerHTML=`<div class="modal-head"><h2 id="dialog-title">${esc(title)}</h2><button aria-label="关闭" title="关闭" class="icon-btn" id="modal-close">${icon('x',20)}</button></div>${body}`
  $('#modal-close').onclick=()=>dialog.close()
  paint()
  dialog.showModal()
}
dialog.addEventListener('click',e=>{
  if(e.target!==dialog)return
  const b=dialog.getBoundingClientRect()
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)dialog.close()
})
export function confirmBox({title,body,yes='确定',no='取消',danger=false}){
  return new Promise(resolve=>{
    pop(title,`<div class="modal-body"><p>${esc(body)}</p></div><div class="modal-actions"><button id="deny" class="secondary">${esc(no)}</button><button id="affirm" class="primary ${danger?'danger':''}">${esc(yes)}</button></div>`)
    dialog.returnValue=''
    dialog.addEventListener('close',()=>resolve(dialog.returnValue==='yes'),{once:true})
    $('#deny').onclick=()=>dialog.close('no')
    $('#affirm').onclick=()=>dialog.close('yes')
  })
}
export function go(hash=''){
  if(location.hash.slice(1)===hash)window.dispatchEvent(new Event('hashchange'))
  else location.hash=hash
}
export function durations(doc){
  const seconds=doc.sections.map(s=>s.beats.map(b=>Math.round(Grind.speechMs(b.say)/1000)||1))
  return {seconds,total:seconds.flat().reduce((a,b)=>a+b,0)}
}
export const clock=seconds=>Math.floor(seconds/60)+':'+String(Math.floor(seconds%60)).padStart(2,'0')
export function linkTitle(el){
  if(el && el.scrollWidth>el.clientWidth)el.title=el.textContent
}
export function download(name,text,type='text/markdown;charset=utf-8'){
  const url=URL.createObjectURL(new Blob([text],{type}))
  const link=document.createElement('a')
  link.href=url;link.download=name.replace(/[<>:"/\\|?*]/g,'_')
  link.click()
  setTimeout(()=>URL.revokeObjectURL(url),3000)
}
export const accept='.pdf,.pptx,.ppt,.docx,.doc,.txt,.md,.markdown,.csv,.png,.jpg,.jpeg,.webp'
export async function upload(file){
  if(!file||!file.size)throw Error('请选择非空文件。')
  if(file.size>60*1024*1024)throw Error('每份材料最多 60 MB，请先拆分。')
  return request('/source?name='+encodeURIComponent(file.name),{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file})
}
export function chooseFile(fn){
  const input=document.createElement('input')
  input.type='file';input.accept=accept
  input.onchange=run(async()=>{if(input.files[0])await fn(input.files[0])})
  input.click()
}
export async function pageView(source,n,ocr=false){
  const id=source.id
  const idx=Number(n)
  const viewKey=id+'-'+idx
  pop(source.name,`<div class="src-load" data-page="${esc(viewKey)}"><span class="spinner"></span>正在本机${ocr?'识别图片文字':'准备原页'}…</div>`,'source-modal')
  let res
  try{res=await (ocr?post('/ocr',{id,n:idx}):request(`/page?id=${encodeURIComponent(id)}&n=${idx}`))}
  catch(e){
    if(!dialog.open||!$('.src-load')||$('.src-load').dataset.page!==viewKey)return
    $('.src-load').innerHTML=`<p>${esc(e.message)}</p><button class="primary" id="relink-file">${icon('file-up')} 重新选择原件</button>`
    on('#relink-file',()=>chooseFile(async file=>{
      const newDoc=await upload(file)
      if(newDoc.id!==id)throw Error('文件内容不一致，请选择原来的文件。')
      pageView({...source,count:newDoc.count},idx)
    }))
    paint()
    return
  }
  const frame=$('.src-load')
  if(!dialog.open||!frame||frame.dataset.page!==viewKey)return
  if(source.sizes && res.text)source.sizes[idx-1]=res.text.length
  frame.className='src-body'
  frame.innerHTML=`<div class="src-bar"><div class="row">
    ${source.count?`<button id="src-prev" class="icon-btn" ${idx===1?'disabled':''} aria-label="上一页">${icon('chevron-left')}</button>`:''}
    <b>第 ${idx} ${esc(source.unit)} ${source.count?'/ '+source.count:''}</b>
    ${source.count?`<button id="src-next" class="icon-btn" ${idx===source.count?'disabled':''} aria-label="下一页">${icon('chevron-right')}</button>`:''}</div>
    <div class="row">${res.ocr?'<small>OCR 结果需核对</small>':''}
    ${res.image?`<button class="subtle" id="src-text">${icon('align-left',16)} 提取文字</button>${!res.ocr?`<button class="subtle" id="src-ocr">${icon('scan-text',16)} 图片识别</button>`:''}`:''}</div>
  </div>${res.note?`<div class="notice">${esc(res.note)}</div>`:''}
  <div class="src-content">
    ${res.image?`<img id="src-img" alt="原页预览" src="data:image/png;base64,${res.image}">`:''}
    <pre id="src-words" ${res.image?'hidden':''}>${esc(res.text||'暂时未能识别文字。可勾选附图后交给 Codex 讲解。')}</pre>
  </div>`
  on('#src-prev',()=>pageView(source,idx-1));on('#src-next',()=>pageView(source,idx+1))
  on('#src-ocr',()=>pageView(source,idx,true))
  on('#src-text',()=>{
    const it=$('#src-img');it.hidden=!it.hidden
    $('#src-words').hidden=!it.hidden
    $('#src-text').textContent=it.hidden?'查看原图':'提取文字'
  })
  paint()
}
export const wait=(ms,signal)=>new Promise((resolve,reject)=>{
  if(signal?.aborted){reject(Error('已停止。'));return}
  const onAbort=()=>{clearTimeout(timer);reject(Error('已停止。'))}
  const timer=setTimeout(()=>{signal?.removeEventListener('abort',onAbort);resolve()},ms)
  signal?.addEventListener('abort',onAbort,{once:true})
})
export async function poll(key,onTick,signal){
  let errors=0
  for(;;){
    if(signal?.aborted)throw Error('已停止。')
    let j
    try{j=await request('/job?id='+key,signal?{signal}:{});errors=0}
    catch(e){
      if(signal?.aborted)throw Error('已停止。')
      if(++errors>2)throw e
      await wait(1000,signal)
      continue
    }
    if(signal?.aborted)throw Error('已停止。')
    if(j.status==='ready')return j.result
    if(j.status!=='running')throw Error(j.error||'任务已停止。')
    onTick?.(j)
    await wait(750,signal)
  }
}
