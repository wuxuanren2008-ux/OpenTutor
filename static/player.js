import {exportClass} from './share.js'
import {referenceViewer} from './reference.js'
import {selectVoice,voiceMenu} from './voice.js'
import {$,$$,esc,icon,paint,app,dialog,state,modelLabel,providers,message,request,post,on,bind,run,
  pop,go,clock,durations,download,pageView,poll,markup} from './ui.js'

function mdNotes(d){
  let out=['# '+d.title,'',d.goal,'']
  d.sections.forEach((s,i)=>{
    out.push('## '+(i+1)+'. '+s.title,'','> '+s.hook,'')
    s.beats.forEach(b=>out.push('**'+b.board+'**','',b.say,''))
    out.push('### '+s.visual.label,'')
    if(s.visual.kind==='code')out.push('```',...s.visual.items,'```','')
    else out.push(...s.visual.items.map(t=>'- '+t),'')
    out.push('### 随堂测验','',s.quiz.question,'',...s.quiz.options.map((t,i)=>'ABC'[i]+'. '+t),
      '','正确选项 '+ 'ABC'[s.quiz.answer]+'。'+s.quiz.why,'','**复述练习**  '+s.retell,'')
    s.refs.forEach(ref=>{const r=d.sources[ref-1];if(r)out.push('- '+r.name+' · 第 '+r.page+' '+r.unit)})
    out.push('')
  })
  return out.concat(['## 课堂小结','',...d.recap.map(r=>'- '+r),'',...d.notes]).join('\n')
}
function words(text,counter){
  return text.split(/(\$[^$\n]{1,460}\$)/g).map(piece=>{
    if(/^\$.+\$$/.test(piece)){
      try{return `<span data-u="${counter.n++}" class="dt2-wb-on dt2-wb-math">${Grind.tex(piece.slice(1,-1))}</span>`}catch{}
    }
    return Array.from(piece).map(ch=>`<span data-u="${counter.n++}" class="dt2-wb-on">${esc(ch)}</span>`).join('')
  }).join('')
}
function whiteLine(text,counter,tag='div',extra=''){
  return `<${tag} class="dt2-wb-line ${extra}"><span class="dt2-wb-line-body">${words(text,counter)}</span></${tag}>`
}
function cardVisual(v,counter){
  return `<div class="visual kind-${v.kind}"><div class="visual-title">${icon({example:'lightbulb',contrast:'columns-2',formula:'sigma',code:'braces',flow:'network'}[v.kind]==='columns-2'?'layers':{example:'lightbulb',formula:'sigma',code:'braces',flow:'network'}[v.kind],17)}${whiteLine(v.label,counter)}</div>
  <div class="visual-items">${v.items.map((t,i)=>
    `${v.kind==='flow'&&i?icon('arrow-right',16):''}${whiteLine(t,counter,v.kind==='code'?'code':'div','vis-item')}`).join('')}</div></div>`
}
const speedValues=[.75,1,1.15,1.25,1.5,1.75,2]
const pref=(key,fallback)=>{if(state.isOfflineFile)return fallback;try{return localStorage.getItem('ot-'+key)??fallback}catch{return fallback}}
const remember=(key,value)=>{if(state.isOfflineFile)return;try{localStorage.setItem('ot-'+key,String(value))}catch{}}
const timeFor=(s)=>Math.max(1,Math.round(Grind.speechMs(s)/1000))
function withTimeout(promise,ms){
  let timer=null
  return Promise.race([
    Promise.resolve(promise),
    new Promise(resolve=>{timer=setTimeout(()=>resolve(null),ms)})
  ]).finally(()=>{if(timer)clearTimeout(timer)})
}
function focusSelector(el,root){
  if(!el||!root||!root.contains(el))return ''
  if(el.id)return '#'+CSS.escape(el.id)
  for(const attr of ['data-section','data-beat','data-answer','data-read','data-ref','data-to']){
    const v=el.getAttribute(attr)
    if(v!==null)return `[${attr}="${CSS.escape(v)}"]`
  }
  return ''
}
function keepFocus(root,fn){
  if(!root)return fn()
  const sel=focusSelector(document.activeElement,root)
  const out=fn()
  if(sel&&(!document.activeElement||document.activeElement===document.body||!root.contains(document.activeElement))){
    const next=$(sel,root)
    if(next&&!next.disabled)next.focus({preventScroll:true})
  }
  return out
}

export function classroom(doc,asked){
  document.title=doc.title+' · OpenTutor'
  const total=doc.sections.length,d=durations(doc),lang=doc.lang==='en'?'en':'zh'
  const chapters=doc.sections.map((sec,i)=>({
    ...sec,
    labs:Grind.selectModels([sec.title,sec.hook,sec.visual.label,...sec.beats.map(b=>b.board),doc.title],[doc.subject]),
    seconds:d.seconds[i].reduce((a,b)=>a+b,0)
  }))
  const askedText=asked===undefined||asked===null?'':String(asked).trim()
  const explicit=/^\d+$/.test(askedText)&&Number(askedText)<total
  let pos=explicit?Number(askedText):doc.current, step=explicit?0:doc.beat, sentence=0
  let mode='board',side='',tool='',showAll=false,activeLab='',selected='',drawn={},aboutToLeave=false
  let voice=null,playing=false,muted=pref('mute','0')==='1',rate=+pref('rate','1')||1
  let voiceName=pref('voice-'+lang,''), continuous=pref('continuous','0')==='1', noVoice=false
  if(!speedValues.includes(rate))rate=1
  let stopSpeech=null,seq=0,unmountLab=null,sync=Promise.resolve(),feedback=null
  let handJob=null,attemptBusy=false,resetInk=null,coolVoices=null
  const messages={},drafts={},pendingDone=new Set()
  const sourceView=referenceViewer(doc,pause)
  const current=()=>chapters[pos]
  const beat=()=>current().beats[step]
  const sentences=()=>Grind.sentencesOf(beat().say).length?Grind.sentencesOf(beat().say):[beat().say]
  const lastStep=()=>step===current().beats.length-1
  const inDone=i=>doc.done.includes(i)
  const labNames=()=>current().labs.map(key=>Grind.labs.find(l=>l.name===key)).filter(Boolean)
  const timeline=chapters.flatMap((s,i)=>s.beats.map((b,j)=>({section:i,beat:j,duration:d.seconds[i][j],name:b.board})))
  const position=()=>timeline.findIndex(t=>t.section===pos&&t.beat===step)
  const done=()=>doc.done.length
  const subt=()=>sentences()[sentence]||''
  const playerTitle=()=>`<button class="icon-btn" id="prev-beat" aria-label="上一步" title="上一步（←）">${icon('skip-back',19)}</button>
    <button class="play-btn" id="play" aria-label="开始讲解" title="播放或暂停（空格）">${icon('play',21)}</button>
    <button class="icon-btn" id="next-beat" aria-label="下一步" title="下一步（→）">${icon('skip-forward',19)}</button>`
  if(state.isOfflineFile){muted=false;voiceName='';continuous=false;rate=1}
  app.className='classroom'
  app.innerHTML=`<header class="class-top">
    <div class="row class-identity">
      <a class="icon-btn" href="#library" aria-label="回到我的课堂" title="我的课堂">${icon('arrow-left',19)}</a>
      <span class="v-line"></span><a class="wordmark" href="#" title="OpenTutor 首页"><img src="${esc(state.logo||'/static/logo.svg')}" alt="OpenTutor" width="29" height="29"></a>
      <h1 title="${esc(doc.title)}">${esc(doc.title)}</h1>
    </div>
    <div class="row class-actions">
      <button class="subtle" id="share" title="保存为可播放的离线网页" aria-label="导出离线课堂">${icon('monitor-play',17)} <span>离线网页</span></button>
      <button class="subtle" id="export" title="导出 Markdown 笔记">${icon('download',17)} <span>导出笔记</span></button>
      <button class="icon-btn" id="fullscreen" title="全屏" aria-label="全屏">${icon('maximize',17)}</button>
      <button class="icon-btn" id="player-settings" title="播放设置" aria-label="播放设置">${icon('settings-2',18)}</button>
    </div>
  </header>
  <div class="room">
    <aside class="toc"><div class="toc-head"><h3>课堂目录</h3><button id="collapse-toc" class="icon-btn" aria-label="收起目录" title="收起目录">${icon('panel-left-close',17)}</button></div>
    <div id="room-progress"></div><div class="toc-items" id="chapters"></div>
    <div class="toc-more"><button class="subtle" id="summary">${icon('notebook-tabs',17)} 课堂小结</button>
    <button class="subtle" id="transcript">${icon('align-left',17)} 全部讲稿</button>
    ${doc.sources.length?`<button id="all-sources" class="subtle">${icon('file-stack',16)} 讲解材料 · ${doc.sources.length}</button>`:''}
    </div></aside><div class="toc-shade"></div>
    <div class="lesson-center">
      <div id="board-toolbar"></div>
      <div class="paper-wrap" id="paper">
        <div class="paper-scroll" id="p-scroll"><div id="ink-host"><div id="board" class="dt2-wb-note"></div>
          <svg id="ink" aria-hidden="true" xmlns="http://www.w3.org/2000/svg"></svg></div>
      </div></div>
      <div id="deck"><div class="subtitle"><span class="speaker">${icon('audio-lines',17)}</span><span id="caption"></span></div>
      <div class="tape"><div class="time-rail" id="time-rail"></div></div>
      <div class="transport">
        <div class="controls">${playerTitle()}<span class="clock" id="playtime"></span></div>
        <div class="controls">
          <button id="repeat" class="icon-btn" title="本节重播" aria-label="本节重播">${icon('rotate-ccw',18)}</button>
          <label class="rate" title="播放倍速"><span id="rate">${rate}×</span><select id="speed" aria-label="播放倍速">${speedValues.map(r=>`<option value="${r}" ${r===rate?'selected':''}>${r}×</option>`).join('')}</select></label>
          <button class="icon-btn" id="sound" title="开关讲解声音" aria-label="开关讲解声音"></button>
          <span class="v-line"></span>
          <button class="primary raise" aria-label="举手提问" id="ask">${icon('hand',17)} <span>举手提问</span></button>
        </div>
      </div></div>
    </div><aside id="aside" hidden></aside>
  </div>`

  function syncConceal(){
    const concealing=side==='retell'
    app.classList.toggle('conceal',concealing)
    const paper=$('#paper'),deck=$('#deck')
    if(paper)paper.inert=concealing
    if(deck)deck.inert=concealing
  }
  function record(mark){
    if(mark!==undefined){
      pendingDone.add(mark)
      if(!inDone(mark))doc.done.push(mark)
    }
    const sec=pos,b=step
    sync=sync.then(async()=>{
      const batch=Array.from(pendingDone)
      const data={id:doc.id,section:sec,beat:b}
      if(batch.length)data.done=batch.length===1?batch[0]:batch
      const res=await post('/progress',data)
      batch.forEach(m=>pendingDone.delete(m))
      if(Array.isArray(res.done)){
        doc.done=Array.from(new Set([...res.done,...pendingDone])).sort((a,b)=>a-b)
      }
    }).catch(()=>{if(!aboutToLeave)message('本次进度未能保存。')})
    toc()
  }
  function toc(){
    keepFocus($('.toc'),()=>{
      $('#room-progress').innerHTML=`<div class="row progress-copy"><span>已完成 ${done()} / ${total} 节</span><small>约 ${Math.ceil(d.total/60)} 分钟</small></div><div class="bar"><i style="width:${100*done()/total}%"></i></div>`
      $('#chapters').innerHTML=chapters.map((c,i)=>`<button data-section="${i}" class="chapter ${pos===i&&mode!=='summary'?'current':''}">
        <span class="chapter-num ${inDone(i)?'learned':''}">${inDone(i)?icon('check',15):String(i+1).padStart(2,0)}</span>
        <span><strong>${esc(c.title)}</strong><small>${clock(c.seconds)} ${c.labs.length?' · 互动实验':''}</small></span>
      </button>`).join('')
      bind('[data-section]',e=>{selectBeat(+e.dataset.section,0,false);app.classList.remove('show-toc')})
      $('#summary').classList.toggle('pressed',mode==='summary')
      $('#summary').setAttribute('aria-pressed',String(mode==='summary'))
      paint()
    })
  }
  function toolbar(){
    keepFocus($('#board-toolbar'),()=>{
      const labList=labNames()
      $('#board-toolbar').innerHTML=`<div class="tool-left">
        <button id="open-toc" class="icon-btn" title="课堂目录" aria-label="课堂目录">${icon('panel-left',18)}</button>
        <button id="show-board" class="subtle ${mode==='board'?'pressed':''}" aria-pressed="${mode==='board'}">${icon('presentation',16)} 板书</button>
        ${!current().refs.length||mode!=='board'?'':`<button id="show-page" class="subtle" title="在图解和课件原页间切换">${icon('file-text',16)} 原页</button>`}
        ${!labList.length?'':`<button id="show-lab" class="subtle ${mode==='lab'?'pressed':''}" aria-pressed="${mode==='lab'}" title="${esc(labList.map(l=>l.title).join('、'))}">${icon('flask-conical',16)} 实验</button>`}
        <button id="check" class="subtle ${mode==='quiz'?'pressed':''}" aria-pressed="${mode==='quiz'}">${icon('list-checks',17)} 小测</button>
        <button id="teachback" class="subtle ${side==='retell'?'pressed':''}" aria-pressed="${side==='retell'}">${icon('messages-square',16)} 我来讲</button>
      </div><div class="tool-right">${mode==='board'||mode==='lab'?`
        ${mode==='board'?`<button class="icon-btn" id="unfold" title="${showAll?'分步展示':'展开全部板书'}" aria-label="展开或折叠板书" aria-pressed="${showAll}">${icon(showAll?'eye-off':'eye',17)}</button>
        <button id="pen" class="icon-btn ${tool==='pen'?'pressed':''}" title="写批注" aria-label="写批注" aria-pressed="${tool==='pen'}">${icon('pencil-line',17)}</button>
        ${drawn[pos]?.length?`<button id="undo" class="icon-btn" title="撤销笔迹" aria-label="撤销笔迹">${icon('undo-2',17)}</button>`:''}`:''}
        <button aria-label="圈选提问" class="subtle circle-btn ${tool==='circle'?'pressed':''}" id="circle" title="圈住板书或实验中的内容" aria-pressed="${tool==='circle'}">${icon('lasso',16)}<span>${tool==='circle'?'取消圈选':'圈选提问'}</span></button>`:''}
      </div>`
      on('#open-toc',()=>{
        app.classList.remove('hide-toc')
        app.classList.toggle('show-toc',window.innerWidth<=920||!!side&&window.innerWidth<=1200)
      })
      on('#show-board',()=>changeMode('board'))
      sourceView.toolbar(current())
      on('#show-lab',()=>changeMode('lab'))
      on('#check',()=>changeMode('quiz'))
      on('#teachback',()=>{if(side==='retell')closeSide();else openSide('retell')})
      on('#pen',()=>setTool('pen'))
      on('#circle',()=>setTool('circle'))
      on('#undo',()=>{drawn[pos]?.pop();inks();toolbar()})
      on('#unfold',()=>{pause();showAll=!showAll;renderBoard(false)})
      paint()
    })
  }
  function inks(){
    const svg=$('#ink')
    if(!tool)resetInk?.()
    svg.style.pointerEvents=tool?'auto':'none'
    svg.classList.toggle('write-mode',!!tool)
    svg.innerHTML=mode!=='board'?'':(drawn[pos]||[]).map(p=>`<path d="${p}" stroke="#2860d7" stroke-width="2.8"/>`).join('')
    $('#ink-host').classList.toggle('using-tool',!!tool)
  }
  function setTool(name){
    pause()
    tool=tool===name?'':name
    if(tool&&side==='retell')closeSide()
    if(tool==='circle')message('在板书上画圈或划线，也可以点中一整行。')
    if(tool==='pen')message('拖动写批注。批注保留在本次课堂中。')
    toolbar();inks()
  }
  function inkEvents(){
    const svg=$('#ink')
    let points=[],path=null,bounds=null,active=null
    function pt(e){return {x:e.clientX-bounds.left,y:e.clientY-bounds.top}}
    resetInk=()=>{active=null;points=[];path=null;bounds=null}
    svg.onpointerdown=e=>{
      if(!tool||active!==null||e.button!==0)return
      bounds=svg.getBoundingClientRect();active=e.pointerId;svg.setPointerCapture(active)
      path=document.createElementNS('http://www.w3.org/2000/svg','path')
      path.setAttribute('stroke',tool==='circle'?'#f07c31':'#2860d7')
      path.setAttribute('stroke-width',tool==='circle'?'3.2':'2.8')
      svg.appendChild(path);points=[pt(e)]
    }
    svg.onpointermove=e=>{
      if(!tool||active!==e.pointerId||points.length>3500)return
      const point=pt(e),prev=points.at(-1)
      if(Math.hypot(point.x-prev.x,point.y-prev.y)<1.8)return
      points.push(point);path.setAttribute('d',Grind.inkPath(points))
    }
    svg.onpointercancel=()=>{active=null;points=[];inks()}
    svg.onpointerup=e=>{
      if(active!==e.pointerId)return
      if(!tool){resetInk();return}
      active=null;points.push(pt(e))
      if(tool==='pen'){
        const cache=drawn[pos]??=[]
        if(cache.length>=100)cache.shift()
        cache.push(Grind.inkPath(points));inks();toolbar()
      }else{
        const box=svg.getBoundingClientRect()
        const hit=Grind.circle($('#board'),points.map(p=>({x:p.x+box.left,y:p.y+box.top})))
        if(!hit.text){message('没圈到文字或对象。点一行文字，或把圈画大一点。');inks();return}
        selected=hit.text;tool='';openSide('ask');inks()
        $('#ask-input')?.focus()
      }
      points=[]
    }
  }
  function autoScroll(top=false){
    const wrap=$('#p-scroll')
    if(top)wrap.scrollTop=0
    else{
      const target=$('.board-step.here')
      if(!target)return
      const r=target.getBoundingClientRect(),b=wrap.getBoundingClientRect()
      if(r.top<b.top||r.bottom>b.bottom-20)wrap.scrollTo({top:wrap.scrollTop+r.top-b.top-55,behavior:'smooth'})
    }
  }
  function renderBoard(top=false){
    if(unmountLab){unmountLab();unmountLab=null}
    const sec=current(),counter={n:0}
    const board=$('#board')
    const head=`<div class="chapter-label">第 ${pos+1} 节 <i></i> ${esc(doc.subject)}</div>${whiteLine(sec.title,counter,'h2','section-title')}`
    board.className='dt2-wb-note page-'+mode
    $('#paper').className='paper-wrap for-'+mode
    if(mode==='board'){
      keepFocus(board,()=>{
        const labs=labNames()
        const all=showAll||lastStep()
        const bullets=sec.beats.map((b,i)=>{
          const visible=showAll||i<=step
          return `<button data-beat="${i}" class="board-step ${i===step?'here':''} ${visible?'':'pending'}" ${visible?'':'aria-label="显示下一步"'}><b>${i+1}</b>${visible?whiteLine(b.board,counter):'<span class="hidden-stroke"></span>'}</button>`
        }).join('')
        board.innerHTML=`<div class="paper-title">${head}</div>
          <div class="hook">${icon('lightbulb',19)}${whiteLine(sec.hook,counter)}</div>
          <div class="explanation"><div class="steps">${bullets}</div>
            ${cardVisual(sec.visual,counter)}</div>
          <div class="board-bottom">
            ${labs.length?`<button class="try-lab" id="try-lab">${icon('flask-conical',16)} 动手试试 · ${esc(labs[0].title)} ${icon('arrow-right',14)}</button>`:''}
            <div class="refs">${sec.refs.map(n=>{const r=doc.sources[n-1];return !r?'':`<button class="ref" data-ref="${n}" title="${esc(r.name)}">${icon('file-text',13)} <span>${esc(r.name)}</span> 第 ${r.page} ${r.unit}</button>`}).join('')}</div>
            ${all?`<button class="go-check" id="do-quiz">随堂测验 ${icon('arrow-right',15)}</button>`:''}
          </div>`
        bind('[data-beat]',el=>selectBeat(pos,+el.dataset.beat,playing))
        sourceView.setup(sec)
        on('#try-lab',()=>changeMode('lab'))
        on('#do-quiz',()=>{if(lastStep())record(pos);changeMode('quiz')})
      })
    }else if(mode==='lab'){
      const list=labNames()
      if(!list.some(l=>l.name===activeLab))activeLab=list[0]?.name
      if(!activeLab){mode='board';renderBoard();return}
      const chosen=list.find(l=>l.name===activeLab)
      board.innerHTML=`<div class="activity-head">${list.length>1?`<select id="lab-name" aria-label="切换实验">${list.map(l=>`<option value="${l.name}" ${l.name===activeLab?'selected':''}>${esc(l.title)}</option>`).join('')}</select>`:''}
        <p>${esc(chosen.question)}</p></div><div id="experiment"></div>`
      on('#lab-name',e=>{activeLab=e.target.value;renderBoard(true)},'change')
      unmountLab=Grind.mountLab($('#experiment'),activeLab)
    }else if(mode==='quiz')renderQuiz()
    else if(mode==='summary')renderSummary()
    $('#deck').hidden=!['board','lab'].includes(mode)
    syncConceal()
    inks();toolbar();toc();transport()
    autoScroll(top)
  }
  function changeMode(nextMode){
    pause();tool=''
    if(side==='retell'||nextMode==='quiz'||nextMode==='summary')closeSide(false)
    if(nextMode!==mode){mode=nextMode;feedback=null}
    renderBoard(true)
  }
  function renderQuiz(){
    const sec=current(),q=sec.quiz
    const past=doc.checks[String(pos)]
    const choice=feedback?.choice
    $('#board').innerHTML=`<div class="quiz"><div class="chapter-label">随堂测验 <i></i> 第 ${pos+1} 节 </div>
    <h2>${markup(q.question)}</h2>
    <div class="answers">${q.options.map((o,i)=>`<button data-answer="${i}"
      class="${feedback?(q.answer===i?'right':i===choice?'wrong':''):''}" ${feedback||attemptBusy?'disabled':''}><b>${'ABC'[i]}</b><span>${markup(o)}</span>${feedback&&q.answer===i?icon('check',20):''}</button>`).join('')}</div>
    ${feedback?`<div class="feedback ${feedback.correct?'correct':''}"><b>${feedback.correct?'回答正确':'正确选项是 '+ 'ABC'[q.answer]}</b><p>${markup(q.why)}</p>
    <small>${state.isOfflineFile?'离线练习 · 结果仅在本页可见':feedback.due?'下次复习 '+esc(feedback.due):'已完成复习'}</small></div>`:
      `<p class="muted">${state.isOfflineFile?'选一个答案，查看解析。':past?'可以重新练习。原来的复习安排保持不变。':'选一个答案。提交后自动安排复习。'}</p>`}
      <div class="actions"><button class="secondary" id="back-chapter">${icon('rotate-ccw',16)} 回看讲解</button>
      ${feedback?`<button class="secondary" id="try-retell">${icon('messages-square',16)} 我来讲一遍</button>`:''}
      <button class="${feedback?'primary':'subtle'}" id="after-quiz">${feedback?(pos===total-1?'课堂小结':'下一节'):'跳过本题'} ${icon('arrow-right',16)}</button></div></div>`
    bind('[data-answer]',async el=>{
      if(attemptBusy||feedback)return
      attemptBusy=true;const section=pos,choice=+el.dataset.answer
      $$('[data-answer]').forEach(btn=>btn.disabled=true)
      try{
        const result=await post('/answer',{id:doc.id,section,choice})
        if(Array.isArray(result.done)){
          pendingDone.delete(section)
          doc.done=Array.from(new Set([...result.done,...pendingDone])).sort((a,b)=>a-b)
        }else if(!inDone(section)){
          doc.done.push(section)
        }
        if(aboutToLeave)return
        doc.checks[String(section)]=result
        if(pos===section&&mode==='quiz'){
          feedback={...result,choice}
          record(section);renderQuiz();paint()
          $('.feedback')?.scrollIntoView({block:'nearest'})
        }else{
          toc()
        }
      }finally{
        attemptBusy=false
        if(!aboutToLeave&&!feedback)$$('[data-answer]').forEach(btn=>btn.disabled=false)
      }
    })
    on('#back-chapter',()=>selectBeat(pos,0,false))
    on('#try-retell',()=>openSide('retell'))
    on('#after-quiz',()=>advanceSection(false))
  }
  function renderSummary(){
    const answered=Object.keys(doc.checks).length
    $('#board').innerHTML=`<div class="summary-page"><div class="chapter-label">课堂小结 <i></i> 已完成 ${done()} / ${total} 节</div>
      <h2>${esc(doc.title)}</h2><p>${markup(doc.goal)}</p>
      <ol>${doc.recap.map(t=>`<li>${markup(t)}</li>`).join('')}</ol>
      <p class="muted">已完成 ${answered} 道测验。${state.isOfflineFile?'本次进度仅在此页保留。':answered?'复习题已加入间隔复习。':'可以点左侧目录回到课堂做测验。'}</p>
      <div class="actions"><button class="primary" id="save-notes">${icon('download',17)} 导出笔记</button>
        <a href="#review" class="secondary">间隔复习</a><a href="#" class="subtle">开始新课 ${icon('arrow-right',16)}</a>
      </div></div>`
    on('#save-notes',saveNotes)
  }
  function saveNotes(){download(doc.title+'.md',mdNotes(doc));message('已导出课堂笔记。')}
  function selectBeat(i,j,shouldPlay=false,mark){
    if(!chapters[i]?.beats[j])return
    const changed=pos!==i
    pause();tool='';mode='board';feedback=null
    if(changed||side==='retell')closeSide(false)
    pos=i;step=j;sentence=0
    if(changed){showAll=false;selected='';activeLab=''}
    record(mark);renderBoard(changed||j===0)
    if(side==='script')renderSide()
    if(shouldPlay)play()
  }
  function advanceSection(auto=false){
    if(pos+1<total)selectBeat(pos+1,0,auto,pos)
    else {record(pos);changeMode('summary')}
  }
  function next(auto){
    if(!lastStep()){selectBeat(pos,step+1,auto);return}
    if(auto&&continuous){advanceSection(true);return}
    record(pos);changeMode('quiz')
  }
  function previous(){
    if(step>0)selectBeat(pos,step-1,playing)
    else if(pos>0)selectBeat(pos-1,chapters[pos-1].beats.length-1,playing)
    else selectBeat(0,0,playing)
  }
  function pause(){
    seq++;playing=false
    if(stopSpeech)stopSpeech()
    stopSpeech=null
    if(!aboutToLeave)transport()
  }
  async function play(){
    if(playing||aboutToLeave)return
    if(mode==='quiz'||mode==='summary')return
    if(mode==='lab'){mode='board';renderBoard(true)}
    if(side==='retell')closeSide()
    tool='';inks();toolbar()
    playing=true
    const id=++seq
    transport()
    if(!muted&&!voice&&!noVoice){
      try{voice=await withTimeout(selectVoice(lang,voiceName),3000)}catch{voice=null}
      if(!voice&&!aboutToLeave&&id===seq&&!muted){noVoice=true;message('找不到对应的本机语音，已切换到字幕播放。')}
    }
    if(id!==seq||aboutToLeave)return
    const lines=sentences()
    const say=()=>{
      if(seq!==id||!playing||aboutToLeave)return
      transport()
      const engine=!muted&&voice&&!noVoice?voice:Grind.silentVoice
      const text=lines[sentence]||beat().say
      let settled=false,started=false,failed=false,watchdog=null,rawCancel=null
      const clearWatch=()=>{if(watchdog){clearTimeout(watchdog);watchdog=null}}
      const finish=()=>{
        if(settled||seq!==id||!playing||aboutToLeave)return
        settled=true;clearWatch();stopSpeech=null
        if(sentence+1<lines.length){sentence++;say()}
        else next(true)
      }
      const fail=()=>{
        if(settled||failed||seq!==id||!playing||aboutToLeave)return
        failed=true;clearWatch()
        const notify=!noVoice
        noVoice=true
        if(notify)message('本机语音暂不可用，将跟随字幕继续播放。')
        try{rawCancel?.()}catch{}
        rawCancel=null
        const fallbackCancel=Grind.silentVoice.speak(text,{
          rate,onStart(){},onProgress(){},onEnd:finish,onFail:finish
        })
        if(!settled&&seq===id&&playing&&!aboutToLeave){
          stopSpeech=()=>{settled=true;clearWatch();fallbackCancel?.()}
        }else{
          fallbackCancel?.()
        }
      }
      if(!engine.silent){
        const est=Grind.speechMs(text,rate)||timeFor(text)*1000/rate
        const waitMs=Math.max(4500,Math.round(est*2.5+3500))
        watchdog=setTimeout(()=>{
          if(settled||seq!==id||!playing||aboutToLeave)return
          try{rawCancel?.()}catch{}
          rawCancel=null
          if(started)finish()
          else fail()
        },waitMs)
      }
      const speakOptions={rate,onStart(){started=true},onProgress(){},onEnd:finish,onFail:fail}
      try{
        const cancel=engine.speak(text,speakOptions)
        if(!failed&&!settled&&seq===id&&playing&&!aboutToLeave){
          rawCancel=cancel
          stopSpeech=()=>{settled=true;clearWatch();try{rawCancel?.()}catch{}}
        }else if(!failed){
          cancel?.()
        }
      }catch{fail()}
    }
    say()
  }
  function transport(){
    if(!$('#deck')||$('#deck').hidden)return
    $('#caption').textContent=subt()
    const title=playing?'暂停讲解':'播放讲解'
    $('#play').innerHTML=icon(playing?'pause':'play',21)
    $('#play').setAttribute('aria-label',title)
    $('#play').title=title+'（空格）'
    $('#sound').innerHTML=icon(muted||noVoice?'volume-x':'volume-2',19)
    const soundLabel=muted?'打开声音':noVoice?'重试本机语音':'静音'
    $('#sound').title=soundLabel
    $('#sound').setAttribute('aria-label',soundLabel)
    $('#sound').setAttribute('aria-pressed',String(muted||noVoice))
    const at=position()
    const elapsed=timeline.slice(0,at).reduce((sum,t)=>sum+t.duration,0)+sentences().slice(0,sentence).reduce((a,s)=>a+timeFor(s),0)
    $('#playtime').textContent=clock(elapsed)+' / '+clock(d.total)
    $('#playtime').title='按讲稿估算，实际播放时长随本机语音而变'
    const ratio=(sentence+.25)/sentences().length*100
    $$('#time-rail .seek').forEach((btn,i)=>{
      const now=i===at
      btn.classList.toggle('now',now)
      if(now)btn.setAttribute('aria-current','step')
      else btn.removeAttribute('aria-current')
      const bar=$('i',btn)
      if(bar)bar.style.width=(i<at?100:i===at?ratio:0)+'%'
    })
    paint()
  }
  function restartAudio(){
    const resume=playing;pause();if(resume)play()
  }
  async function options(){
    pause()
    pop('播放设置',`<div class="modal-body pref-form">
      <label class="pref-line">本机语音<select id="local-voice"><option>正在查找…</option></select></label>
      <label class="check-line"><input id="continuous" type="checkbox" ${continuous?'checked':''}> 连续播放，跳过节间小测</label>
      <p class="muted">语音由本机合成。没有对应语音时，课堂按字幕节奏自动播放。暂停后会从当前句开头继续。</p>
      <p class="muted">空格键播放或暂停，左右方向键切换讲解步骤。</p>
    </div>`)
    on('#continuous',e=>{continuous=e.target.checked;remember('continuous',continuous?'1':'0')},'change')
    const voices=await voiceMenu(lang).catch(()=>[])
    if(!$('#local-voice'))return
    if(state.soundtrack?.size){$('#local-voice').innerHTML='<option>随课堂配音播放</option>';$('#local-voice').disabled=true;return}
    $('#local-voice').innerHTML=`<option value="">${voices.length?'自动选择 · '+esc(voices[0].label):'暂无对应语言的本机语音'}</option>`+
      voices.map(v=>`<option value="${esc(v.name)}" ${voiceName===v.name?'selected':''}>${esc(v.label)}</option>`).join('')
    on('#local-voice',e=>{
      voiceName=e.target.value;remember('voice-'+lang,voiceName)
      voice=null;noVoice=false;muted=false;remember('mute','0');transport()
    },'change')
  }


  function keepDraft(){
    const box=$('#ask-input')
    if(box&&!box.disabled&&(side==='ask'||side==='retell'))drafts[side+pos]=box.value
  }
  function closeSide(refresh=true){
    keepDraft()
    side=''
    const panel=$('#aside')
    panel.hidden=true
    panel.innerHTML=''
    delete panel.dataset.sideKey
    app.classList.remove('with-side')
    syncConceal()
    if(refresh)toolbar()
  }
  function openSide(kind){
    pause();keepDraft();side=kind;tool=''
    app.classList.add('with-side')
    app.classList.remove('show-toc')
    syncConceal()
    $('#aside').hidden=false
    inks();toolbar();renderSide()
  }
  function updateChatLines(chat,log,currentJob,retell){
    const prevCount=Number(chat.dataset.renderedCount||0)
    if(log.length<prevCount){
      $$('.pair-item',chat).forEach(n=>n.remove())
      chat.dataset.renderedCount='0'
    }
    $$('.pending-item',chat).forEach(n=>n.remove())
    const start=Number(chat.dataset.renderedCount||0)
    for(let i=start;i<log.length;i++){
      const pair=log[i]
      const pupil=document.createElement('div')
      pupil.className='pupil pair-item'
      if(pair.selection){
        const qEl=document.createElement('q')
        qEl.textContent=pair.selection
        pupil.appendChild(qEl)
      }
      pupil.appendChild(document.createTextNode(pair.q))
      const coach=document.createElement('div')
      coach.className='coach pair-item'
      coach.innerHTML=markup(pair.a)
      chat.appendChild(pupil)
      chat.appendChild(coach)
    }
    chat.dataset.renderedCount=String(log.length)
    if(currentJob){
      const pupil=document.createElement('div')
      pupil.className='pupil pending-item'
      pupil.textContent=currentJob.q
      const thinking=document.createElement('div')
      thinking.className='coach thinking pending-item'
      thinking.innerHTML=`<span class="spinner"></span> ${retell?'正在读你的复述':'老师正在回答'}…`
      chat.appendChild(pupil)
      chat.appendChild(thinking)
    }
    chat.scrollTop=chat.scrollHeight
  }
  function renderSide(){
    if(!side||aboutToLeave)return
    const panel=$('#aside')
    keepFocus(panel,()=>{
      const section=pos,kind=side,retell=kind==='retell',key=kind+section
      const header=`<div class="side-head"><h3>${icon(retell?'messages-square':kind==='script'?'align-left':'hand',18)} ${retell?'我来讲一遍':kind==='script'?'全部讲稿':'举手提问'}</h3>
          <button class="icon-btn" id="close-side" aria-label="关闭侧栏">${icon('x',18)}</button></div>`
      if(kind==='script'){
        panel.dataset.sideKey='script'
        panel.innerHTML=header+`<div class="script-read">${chapters.map((sec,i)=>`<h4>${i+1}. ${esc(sec.title)}</h4>
            ${sec.beats.map((b,j)=>`<button class="script-line ${i===pos&&j===step?'current':''}" data-read="${i}-${j}">${markup(b.say)}</button>`).join('')}`).join('')}</div>`
        bind('[data-read]',el=>{
          const [i,j]=el.dataset.read.split('-').map(Number)
          selectBeat(i,j,false)
          if(!side)openSide('script')
        })
        on('#close-side',()=>closeSide(),'click',panel)
        $('.script-line.current')?.scrollIntoView({block:'nearest'})
      }else{
        const offline=state.catalog.config.provider==='offline'
        const log=messages[key]??=[]
        const currentJob=handJob?.key===key?handJob:null
        const otherJob=handJob&&handJob.key!==key?handJob:null
        const quote=!retell&&selected?selected.slice(0,520):''
        const placeholder=retell?'合上板书，用自己的话解释一下…':quote?'关于圈选的部分，有什么不明白的？':'你想问老师什么？'
        if(panel.dataset.sideKey!==key||!$('.chat-lines',panel)||!$('.compose',panel)){
          panel.dataset.sideKey=key
          panel.innerHTML=header+`<div class="chat-lines" aria-live="polite" data-rendered-count="0">
            <small class="side-context">第 ${pos+1} 节 · ${esc(current().title)}</small>
            <div class="coach">${retell?markup(current().retell):'哪里没听明白？你可以直接提问，或在板书上圈出想问的部分。'}</div>
          </div><div class="compose"></div>`
          on('#close-side',()=>closeSide(),'click',panel)
        }
        const chat=$('.chat-lines',panel)
        updateChatLines(chat,log,currentJob,retell)
        const compose=$('.compose',panel)
        const stopLabel=otherJob?`停止第 ${otherJob.section+1} 节${otherJob.kind==='retell'?'点评':'提问'}`:'停止'
        compose.innerHTML=`
          ${otherJob?`<div class="notice">第 ${otherJob.section+1} 节的${otherJob.kind==='retell'?'复述点评':'提问'}正在进行中，可先写草稿或停止该请求。</div>`:''}
          ${quote?`<div class="quote"><span>${esc(quote)}</span><button id="unquote" aria-label="移除圈选">${icon('x',15)}</button></div>`:''}
          ${!retell&&!handJob?`<div class="starter">${(quote?['解释圈选内容','举个例子']:['换个例子','这一步为什么成立？']).map(t=>`<button data-fill="${esc(t)}">${esc(t)}</button>`).join('')}</div>`:''}
          <textarea id="ask-input" rows="4" maxlength="2500" placeholder="${placeholder}" aria-label="${placeholder}" ${currentJob?'disabled':''}>${currentJob?'':esc(drafts[key]||'')}</textarea>
          <div class="compose-actions">${offline?'<a href="#settings">选择模型后可发送</a>':`<small title="发送当前小节、圈选内容与本轮对话给所选模型">${esc(modelLabel())} · 发送会用额度</small>`}
          ${handJob?`<button class="secondary" id="stop-ask">${icon('square',14)} ${esc(stopLabel)}</button>`:`<button id="submit-ask" class="primary" ${offline?'disabled':''} title="Ctrl + Enter">${icon('send',15)} ${retell?'请点评':'发送'}</button>`}
          </div><small class="chat-privacy">本节内容随提问发送。对话仅留在本次课堂中。</small>`
        bind('[data-fill]',el=>{const box=$('#ask-input');box.value=el.dataset.fill;box.focus()},compose)
        on('#unquote',()=>{keepDraft();selected='';renderSide()},'click',compose)
        on('#ask-input',e=>{
          if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing){
            const submit=$('#submit-ask',compose)
            if(submit&&!submit.disabled){e.preventDefault();submit.click()}
          }
        },'keydown',compose)
        on('#submit-ask',async()=>{
          if(handJob)return
          const q=$('#ask-input').value.trim()
          if(!q){message('先写下你想说的话。');$('#ask-input').focus();return}
          drafts[key]=q
          const task={key,section,kind,q,id:null,stop:false,ac:new AbortController()}
          handJob=task
          renderSide()
          try{
            const resp=await post('/start',{id:doc.id,section,kind,text:q,selection:quote,previous:log.slice(-2),provider:state.catalog.config.provider})
            task.id=resp.job
            if(task.stop||aboutToLeave){await post('/cancel',{id:task.id}).catch(()=>{});return}
            const result=await poll(task.id,null,task.ac.signal)
            if(aboutToLeave||task.stop)return
            log.push({q,a:result.answer,selection:quote})
            if(log.length>18){
              log.shift()
              if(side+pos===key)panel.dataset.sideKey=''
            }
            drafts[key]=''
            if(section===pos&&selected===quote)selected=''
            if(side!==kind||section!==pos)message(`第 ${section+1} 节的${retell?'点评':'回答'}已收到。`)
            state.limits=null
          }catch(e){
            if(task.id&&!task.stop)post('/cancel',{id:task.id}).catch(()=>{})
            if(!aboutToLeave)message(task.stop?'已停止。':e.message,true)
          }finally{
            if(side+pos!==key)keepDraft()
            if(handJob===task)handJob=null
            if(!aboutToLeave&&side)renderSide()
          }
        },'click',compose)
        on('#stop-ask',async()=>{
          if(!handJob)return
          const target=handJob
          target.stop=true
          target.ac.abort()
          if(target.id)await post('/cancel',{id:target.id}).catch(()=>{})
        },'click',compose)
      }
      paint()
    })
  }
  on('#collapse-toc',()=>{app.classList.remove('show-toc');app.classList.add('hide-toc')})
  on('.toc-shade',()=>app.classList.remove('show-toc'))
  on('#summary',()=>{app.classList.remove('show-toc');changeMode('summary')})
  on('#transcript',()=>openSide('script'))
  on('#all-sources',()=>{
    pause()
    pop('讲解材料',`<div class="modal-body src-list">
      ${doc.notes.map(n=>`<div class="notice">${esc(n)}</div>`).join('')}
      ${doc.sources.map((src,i)=>`<button class="subtle" data-source="${i}">${icon('file-text',16)} <span>${esc(src.name)}</span> 第 ${src.page} ${esc(src.unit)} ${icon('chevron-right',15)}</button>`).join('')}</div>`)
    bind('[data-source]',el=>{const s=doc.sources[+el.dataset.source];return pageView(s,s.page)})
  })
  on('#ask',()=>side==='ask'?closeSide():openSide('ask'))
  on('#play',()=>playing?pause():play())
  on('#prev-beat',previous);on('#next-beat',()=>next(playing))
  on('#sound',()=>{
    if(noVoice){noVoice=false;voice=null;muted=false}
    else muted=!muted
    remember('mute',muted?'1':'0')
    restartAudio()
  })
  on('#repeat',()=>selectBeat(pos,0,true))
  on('#speed',e=>{
    rate=Number(e.target.value);remember('rate',rate)
    $('#rate').textContent=rate+'×';restartAudio()
  },'change')
  on('#export',saveNotes)
  on('#share',()=>{pause();return exportClass(doc,voiceName)})
  on('#fullscreen',async()=>{
    try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen()}
    catch{message('此窗口不支持全屏。')}
  })
  on('#player-settings',options)
  function keys(ev){
    if(ev.defaultPrevented||dialog.open||ev.isComposing||ev.ctrlKey||ev.altKey||ev.metaKey)return
    if(ev.key==='Escape'){
      if(tool)setTool(tool)
      else if(side)closeSide()
      else app.classList.remove('show-toc')
      return
    }
    if(ev.target.closest('input,textarea,select,[contenteditable],#experiment')||mode!=='board')return
    if(ev.code==='Space'&&ev.target.closest('button,a')&&ev.target!==$('#play'))return
    if(ev.code==='Space'){ev.preventDefault();playing?pause():play()}
    else if(ev.key==='ArrowRight'){ev.preventDefault();next(playing)}
    else if(ev.key==='ArrowLeft'){ev.preventDefault();previous()}
  }
  function onPageHide(){
    if(state.isOfflineFile)return
    if(handJob?.id){
      try{
        fetch('/api/studio/cancel',{method:'POST',headers:{'Content-Type':'application/json','X-OpenTutor-Session':document.querySelector('meta[name=ot-session]')?.content||''},
          body:JSON.stringify({id:handJob.id}),keepalive:true})
      }catch{}
    }
    if(!aboutToLeave){
      const batch=Array.from(pendingDone)
      try{
        fetch('/api/studio/progress',{method:'POST',headers:{'Content-Type':'application/json','X-OpenTutor-Session':document.querySelector('meta[name=ot-session]')?.content||''},
          body:JSON.stringify({id:doc.id,section:pos,beat:step,done:batch.length===1?batch[0]:batch}),keepalive:true})
      }catch{}
    }
  }
  document.addEventListener('keydown',keys)
  window.addEventListener('pagehide',onPageHide)
  state.cleanup=()=>{
    aboutToLeave=true
    document.removeEventListener('keydown',keys)
    window.removeEventListener('pagehide',onPageHide)
    if(handJob){
      const target=handJob
      target.stop=true
      target.ac?.abort()
      if(target.id)post('/cancel',{id:target.id}).catch(()=>{})
    }
    pause();unmountLab?.()
    if(document.fullscreenElement)document.exitFullscreen().catch(()=>{})
    coolVoices?.()
  }
  $('#time-rail').innerHTML=timeline.map((t,i)=>`<button class="seek" style="flex:${Math.max(4,t.duration)}" data-to="${i}" aria-label="第 ${t.section+1} 节第 ${t.beat+1} 步" title="${esc(t.name)}"><i style="width:0%"></i></button>`).join('')
  bind('[data-to]',el=>{const p=timeline[+el.dataset.to];selectBeat(p.section,p.beat,playing)})
  inkEvents();renderBoard(true)
  if(explicit)record()
  coolVoices=Grind.warmVoices(()=>{if(noVoice&&!playing){noVoice=false;transport()}})
}
