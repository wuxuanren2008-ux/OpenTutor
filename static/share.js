import {$,dialog,download,esc,icon,on,pop,request,message} from './ui.js'

// Export only authored teaching material. No provider, course ID, filenames, questions,
// selections, learner answers, progress, preferences or source text are in this payload.
function publicLesson(doc){
  const sections=doc.sections.map(s=>({
    title:s.title,hook:s.hook,beats:s.beats.map(b=>({say:b.say,board:b.board})),
    visual:{kind:s.visual.kind,label:s.visual.label,items:s.visual.items},
    quiz:{question:s.quiz.question,options:s.quiz.options,answer:s.quiz.answer,why:s.quiz.why},
    retell:s.retell,refs:[]
  }))
  return {title:doc.title,subject:doc.subject,lang:doc.lang,goal:doc.goal,sections,recap:doc.recap}
}
async function asset(name,signal){
  const response=await fetch('/static/'+name,{signal})
  if(!response.ok)throw Error('缺少本机课堂播放器文件，无法导出。')
  return (await response.text()).replace(/\r\n?/g,'\n')
}
function encodeBlob(blob){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader()
    reader.onload=()=>resolve(reader.result)
    reader.onerror=()=>reject(Error('本机音频编码失败。'))
    reader.readAsDataURL(blob)
  })
}
async function speech(lesson,voice,signal,progress){
  const audio=[]
  if(!voice)return audio
  const lines=lesson.sections.flatMap(s=>s.beats.flatMap(b=>{
    const parts=Grind.sentencesOf(b.say)
    return parts.length?parts:[b.say]
  }))
  let total=0
  const unique=[...new Set(lines)]
  for(const [i,text] of unique.entries()){
    progress(`本机正在配音 · ${i+1} / ${unique.length} 句`)
    const res=await fetch('/api/studio/speak',{signal,method:'POST',headers:{'Content-Type':'application/json','X-OpenTutor-Session':document.querySelector('meta[name=ot-session]')?.content||''},body:JSON.stringify({voice,text})})
    if(!res.ok)throw Error('有一句未能配音，请改选其他本机声音或导出精简网页。')
    const sound=await res.blob()
    total+=sound.size
    if(total>95*1024*1024)throw Error('本次音频较大，请导出精简网页。')
    audio.push([text,await encodeBlob(sound)])
  }
  return audio
}
async function pack(doc,voice,signal,progress){
  const lesson=publicLesson(doc)
  const [shell,player,grind,style1,style2,logo,mit,third,license]=await Promise.all([
    'standalone.html','standalone.js','grind.js','studio.css','player.css',
    'logo.svg','licenses/DSH-Grind.txt','licenses/third-party.txt','licenses/OpenTutor.txt'
  ].map(name=>asset(name,signal)))
  const audio=await speech(lesson,voice,signal,progress)
  if(signal.aborted)return
  progress('正在封装离线课堂…')
  const script=(grind+'\n;\n'+player).replace(/<\/script/gi,'<\\/script')
  const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(script)))
  const hash=btoa(String.fromCharCode(...digest))
  const data=JSON.stringify({lesson,audio,logo:'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(logo)}).replace(/</g,'\\u003c')
  const fields={TITLE:esc(lesson.title),HASH:hash,STYLE:style1+'\n'+style2,DATA:data,JS:script,
    LICENSE:esc([license,mit,third].join('\n\n'))}
  const html=shell.replace(/@@([A-Z]+)@@/g,(_,key)=>fields[key])
  if(signal.aborted)return
  download(lesson.title+'.html',html,'text/html;charset=utf-8')
  dialog.close()
  message('已导出离线课堂，可直接在浏览器中打开。')
}
export async function exportClass(doc,selected){
  const lang=doc.lang==='en'?'en':'zh'
  pop('导出离线课堂',`<div class="modal-body pref-form">
    <p>保存成单个 HTML 文件，双击就能看板书、听讲解、做小测和操作实验。</p>
    <label class="pref-line">讲解声音<select id="share-voice" disabled><option value="">正在检查语音…</option></select></label>
    <p id="share-note" class="muted"></p>
    <p class="muted">文件只收录老师生成的课堂内容。原文件、页码、问答和你的答题记录都不包含在内。转发前请核对讲稿中是否提到了私人信息。</p>
    <p id="share-status" aria-live="polite"></p>
  </div><div class="modal-actions"><button class="secondary" id="share-cancel">取消</button><button id="share-go" class="primary" disabled>${icon('download',17)} 保存网页</button></div>`)
  const select=$('#share-voice'), status=$('#share-status'), ctrl=new AbortController()
  dialog.addEventListener('close',()=>ctrl.abort(),{once:true})
  on('#share-cancel',()=>dialog.close())
  const {voices}=await request('/voices').catch(()=>({voices:[]}))
  if(!select.isConnected||!dialog.open||ctrl.signal.aborted)return
  const native=voices.filter(v=>v.lang===lang)
  select.innerHTML=native.map(v=>`<option value="${esc(v.id)}" ${selected==='win:'+v.id?'selected':''}>${esc(v.name)} · 含配音</option>`).join('')+
    '<option value="">精简网页 · 用播放设备的语音</option>'
  const explain=()=>{$('#share-note').textContent=select.value?'配音在本机完成，无需模型额度。含配音的文件偏大，在其他设备也能听到相同声音。':'文件较小。播放设备缺少对应的本地语音时，仍可用自动字幕学习。'}
  select.disabled=false;$('#share-go').disabled=false;explain()
  on('#share-voice',explain,'change')
  on('#share-go',async e=>{
    const button=e.currentTarget
    button.disabled=true;select.disabled=true;status.textContent='正在准备播放器…'
    try{await pack(doc,select.value,ctrl.signal,label=>status.textContent=label)}
    catch(error){if(!ctrl.signal.aborted)status.textContent=error.message}
    finally{button.disabled=false;select.disabled=false}
  })
}
