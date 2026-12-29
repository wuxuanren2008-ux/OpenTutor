import {$,$$,esc,icon,paint,app,dialog,state,providers,modelLabel,message,request,post,on,bind,run,
  pop,confirmBox,go,clock,accept,upload,pageView,poll,markup} from './ui.js'
import {connections,isSub} from './connect.js'
import {classroom} from './player.js'

const form={topic:'',files:[],level:'college',size:'normal',style:'teach',lang:'mix',images:false,reading:0}
const sizes={quick:'精讲 3 节',normal:'标准 4 节',deep:'深入 6 节',pages:'逐页讲解'}
const languages={mix:'中英双语',zh:'中文讲解',en:'全英讲解'}
const levels={new:'零基础',college:'大学基础',advanced:'进阶'}
const styles={teach:'循序渐进',exam:'考前复习',practice:'边做边学'}
const nav=[['','house','开始学习'],['library','library-big','我的课堂'],['labs','flask-conical','互动实验'],['review','brain','间隔复习']]
const samples=[
  {id:'bubble',title:'冒泡排序，最小值一趟能到头吗？',label:'排序算法',type:'bubble',size:3},
  {id:'binary',title:'二分查找为什么不会死循环？',label:'查找算法',type:'binary',size:3}
]
const route=()=>location.hash.slice(1).split('/')
let reading=false,jobLive=null,loadSeq=0
function menuItem(id,ico,title,current){
  return `<a class="nav-item ${current===id?'selected':''}" href="#${id}" ${current===id?'aria-current="page"':''}>${icon(ico,19)}<span>${title}</span>${id==='review'&&state.catalog.stats.due?`<b>${state.catalog.stats.due}</b>`:''}</a>`
}
function shell(tab,title,body,wide=false){
  const catalogue=state.catalog
  app.className='frame'
  app.innerHTML=`<aside class="rail" id="rail">
      <a class="brand" href="#"><img alt="" src="/static/logo.svg" width="35" height="35">OpenTutor</a>
      <nav>${nav.map(n=>menuItem(...n,tab)).join('')}</nav>
      <div class="rail-divider"></div>
      <a href="/classic" class="nav-item classic-link">${icon('panel-top',19)}<span>经典工作台</span>${icon('arrow-up-right',15)}</a>
      <div class="recent">
        <div class="rail-heading">最近学习</div>
        ${catalogue.lessons.length?catalogue.lessons.slice(0,5).map(r=>`<a href="#lesson/${r.id}" title="${esc(r.title)}">${icon(r.pages?'file-text':'book-open',15)}<span>${esc(r.title)}</span></a>`).join(''):
          `<a href="#lesson/bubble">${icon('book-open',15)}<span>冒泡排序示范课</span></a><a href="#lesson/binary">${icon('book-open',15)}<span>二分查找示范课</span></a>`}
      </div>
      <div class="rail-foot">
        <div class="quota-box" id="rail-quota"></div>
        ${menuItem('settings','settings','模型设置',tab)}
      </div>
    </aside>
    <div id="shade"></div>
    <div class="desk">
      <header class="mast"><div class="row"><button class="icon-btn nav-toggle" id="toggle" title="切换侧栏" aria-label="切换侧栏">${icon('panel-left',18)}</button>
      <span class="mast-sep"></span><span class="crumb">${esc(title)}</span></div>
      <div class="row"><button id="engine" class="engine" title="当前模型来源"><i class="dot"></i><span>${esc(modelLabel())}</span>${icon('chevron-down',14)}</button>
      <button class="icon-btn" id="help" title="使用帮助" aria-label="使用帮助">${icon('help-circle',19)}</button></div></header>
      <main class="workspace ${wide?'wide':''}">${body}</main>
    </div>`
  $('#toggle').onclick=()=>app.classList.toggle('alter')
  $('#shade').onclick=()=>app.classList.remove('alter')
  $('#engine').onclick=()=>go('settings')
  $('#help').onclick=()=>pop('使用帮助',`<div class="modal-body explain">
    <h3>把学习材料变成课堂</h3><p>输入想学的主题，或拖入最多 6 份文件。可以只指定课件的几页，也可以加一句要求，例如“用 C++ 举例，重点讲指针”。</p>
    <h3>听课时随时打断</h3><p>空格播放或暂停，方向键前后切换。点「圈选提问」，在板书上画一个圈，或点中一整行。课后用自己的话讲一遍，老师会指出遗漏。</p>
    <h3>逐页讲解和离线网页</h3><p>添加文件后，在课堂长度中选「逐页讲解」，每页各讲一节。听课时点「原页」对照。想带走整堂课，点右上角的「离线网页」保存含讲解和小测的 HTML，可选本机配音。</p>
    <h3>订阅与隐私</h3><p>首次使用请在「模型设置」选择 ChatGPT 或 Antigravity 并检查本机登录。未登录时请在官方页面完成，回到这里点击「授权并使用」。</p><p>解析和预览在本机进行。点生成后，主题和选中范围的文字会交给当前模型。只有勾选附图才会发送原页图。追问和复述只提交本节讲解、输入与必要上下文。生成内容和学习进度保存在本机，原件不会收入新课堂库。</p>
    <h3>无需额度的功能</h3><p>示范课、回放、语音、小测与互动实验均可离线使用。断网或额度耗尽时不会自动改用其他模型。</p>
    <p class="credits">OpenTutor 2.1 · 互动实验、圈选、语音与复习逻辑来自 <a target="_blank" rel="noreferrer" href="https://github.com/SenmuuuuW/dsh-Grind">DSH-Grind</a>。<a target="_blank" href="/static/licenses/DSH-Grind.txt">MIT 许可</a> · <a target="_blank" href="/static/licenses/third-party.txt">第三方许可</a></p>
  </div>`)
  renderLimits()
  paint()
  if(isSub(catalogue.config.provider)&&!state.limits)loadLimits()
}
function limitName(n){
  return !n?'用量窗口':n%1440===0?(n/1440)+' 天':n%60===0?(n/60)+' 小时':n+' 分钟'
}
function quotaHtml(long=false){
  const q=state.limits
  if(!q)return `<div class="row muted">${icon('loader-circle',15)} 正在读取订阅</div>`
  const t=`<div class="quota-title"><span>${icon('gauge',16)} 订阅额度</span><span class="good ${q.logged_in?'':'off'}">${q.logged_in?'已连接':'未连接'}</span></div>`
  return t+(q.windows.length?q.windows.map(w=>{
    const reset=w.reset?new Date(w.reset*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'}):''
    return `<div class="limit" title="${reset?'下次重置 '+esc(reset):''}"><p>${limitName(w.minutes)}剩余 <b>${w.left}%</b></p>
      <div class="bar"><i style="width:${w.left}%"></i></div>${long&&reset?`<small>${esc(reset)} 重置</small>`:''}</div>`
  }).join(''):`<p class="muted">${esc(q.note)}</p>`)
}
function renderLimits(){
  const here=$('#rail-quota')
  if(here){
    const c=state.catalog.config.provider
    here.innerHTML=c==='offline'?'<a href="#settings" class="rail-connect">'+icon('plug',16)+' 连接本机 AI '+icon('arrow-up-right',14)+'</a>':`<a href="#settings">${isSub(c)?quotaHtml():`<div class="row">${icon('server',16)} ${esc(modelLabel())}</div>`}</a>`
    $('.engine .dot')?.classList.toggle('off',c==='offline'||(isSub(c)&&(!state.limits || !state.limits.logged_in)))
  }
  if($('#full-limits'))$('#full-limits').innerHTML=quotaHtml(true)
  paint()
}
async function loadLimits(force=false){
  const owner=state.catalog.config.provider
  if(!isSub(owner)||(!force&&state.authLoading===owner))return
  state.authLoading=owner
  if(force){state.limits=null;renderLimits()}
  try{
    const info=await request('/limits'+(force?'?refresh=1':''))
    if(state.catalog.config.provider===owner&&info.provider===owner)state.limits=info
  }
  catch{if(state.catalog.config.provider===owner)state.limits={provider:owner,logged_in:false,windows:[],note:'暂时无法读取订阅信息。'}}
  finally{if(state.authLoading===owner)state.authLoading=false;renderLimits()}
}
function options(map,active){
  return Object.entries(map).map(([k,v])=>`<option value="${esc(k)}" ${k===active?'selected':''}>${esc(v)}</option>`).join('')
}
function formSelect(field,ico,values){
  return `<label class="choice">${icon(ico,16)}<span>${values[form[field]]}</span>${icon('chevron-down',14)}<select aria-label="${field==='lang'?'讲解语言':'课堂长度'}" data-pick="${field}">${options(values,form[field])}</select></label>`
}
function sampleArt(kind){
  if(kind==='bubble')return `<svg viewBox="0 0 167 118" aria-hidden="true"><defs>
    <pattern id="bdot" width="11" height="11" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r=".75" fill="#b3c6f3"/></pattern>
    <linearGradient id="bar" x2="0.1" y2="1"><stop stop-color="#7097ff"/><stop offset="1" stop-color="#355ce0"/></linearGradient></defs>
    <rect width="167" height="118" rx="10" fill="#e8efff"/><rect width="167" height="118" fill="url(#bdot)"/>
    <g stroke-width="1.8" fill="none" stroke="#335cd9" stroke-linejoin="round" stroke-linecap="round"><path d="M49 36C48 13 99 13 100 34L94 30M100 34L105 27"/><path d="M22 96H145" stroke="#9eb9ef"/></g>
    ${[5,2,4,3,1].map((n,i)=>`<rect x="${26+i*24}" y="${86-n*9}" width="18" height="${9+n*9}" rx="4" fill="${i===4?'#ffba4d':'url(#bar)'}"/><text x="${35+i*24}" y="${80-n*9}" text-anchor="middle" fill="#3151ae" font-size="11" font-weight="700">${n}</text>`).join('')}</svg>`
  return `<svg viewBox="0 0 167 118" aria-hidden="true"><rect width="167" height="118" rx="10" fill="#e2f6f2"/>
    <g stroke="#bedfdc" fill="none" opacity=".85"><circle cx="103" cy="57" r="52"/><circle cx="103" cy="57" r="65"/><circle cx="103" cy="57" r="80"/></g>
    <g fill="white" stroke="#a2d3cb">${[0,1,2,3,4,5].map(i=>`<rect x="${13+24*i}" y="46" width="21" height="22" rx="4"/>`).join('')}</g>
    <g fill="#498883" font-weight="600" font-size="10">${[3,6,9,12,15,18].map((n,i)=>`<text x="${23.5+i*24}" y="61" text-anchor="middle">${n}</text>`).join('')}</g>
    <path d="M115 73L133 93" stroke="#137672" stroke-width="9" stroke-linecap="round"/>
    <circle cx="96" cy="53" r="26" fill="#f6fffd" stroke="#1da799" stroke-width="5"/><circle cx="96" cy="53" r="20" stroke="#b9eae1" fill="#d8faf4"/>
    <text x="96" y="60" text-anchor="middle" font-size="20" font-weight="700" fill="#13877f">12</text>
    <path d="M48 73V78H75M32 38H52V33" fill="none" stroke="#4eb0a4" stroke-width="2" stroke-linecap="round"/>
    <path d="M133 18Q134 25 141 26Q134 27 133 34Q132 27 125 26Q132 25 133 18" fill="#efa437"/></svg>`
}
function samplesHtml(){
  return `<div class="block-title"><h2>示范课堂</h2><small>无需模型额度</small></div>
    <div class="sample-grid">${samples.map(s=>`<a class="sample" href="#lesson/${s.id}"><div class="thumb">${sampleArt(s.type)}</div><div class="sample-body">
    <small>${s.label} · 3 节</small><h3>${s.title}</h3><span class="sample-link">${icon('play',14)} 开始试听</span></div></a>`).join('')}</div>`
}
function lessonRows(rows,limit=300){
  if(!rows.length)return `<div class="empty">${icon('book-open-text',32)}<h3>还没有生成课堂</h3><p>从一份讲义、一个主题，或下方的示范课开始。</p><a class="primary" href="#">${icon('plus')} 新建课堂</a></div>`
  return `<div class="lesson-list">${rows.slice(0,limit).map(r=>`<article class="lesson-entry">
    <a href="#lesson/${r.id}" class="lesson-row">
      <span class="type-img ${r.pages?'mint':''}">${icon(r.pages?'file-text':'book-open',22)}</span>
      <div class="rowtitle"><h3>${esc(r.title)}</h3><small>${esc(r.subject)} <i>·</i> ${r.pages?r.pages+' 页材料':esc(providers[r.provider]||'课堂')} <i>·</i> ${r.updated.slice(0,10)}</small></div>
      <div class="rowprog"><small>${r.done===r.size?'已学完':'已学 '+r.done+' / '+r.size+' 节'}</small><div class="bar"><i style="width:${r.done*100/r.size}%"></i></div></div>
      <span class="openlabel">${r.done===r.size?'回放':r.done||r.section||r.beat?'继续学习':'开始学习'} ${icon('chevron-right',16)}</span></a>
    <button class="icon-btn erase" title="移除课堂" aria-label="移除课堂" data-delete="${r.id}">${icon('trash-2',16)}</button>
    </article>`).join('')}</div>`
}
function bindDelete(){
  bind('[data-delete]',async el=>{
    if(!await confirmBox({title:'移除这堂课？',body:'课堂、进度与相关的复习题会从本机移除。原始文件不受影响。',yes:'移除',danger:true}))return
    await post('/delete',{id:el.dataset.delete,confirm:true})
    routePage()
  })
}
function uploadInfo(){
  return form.files.map((s,i)=>`<div class="attachment">
    <button class="att-title" title="查看原件" data-view="${i}">${icon(s.unit==='张'?'presentation':'file-text',19)}
      <span>${esc(s.name)}</span><small>${s.count} ${s.unit}${s.sizes.some(t=>!t)?' · 含图片页':''}</small>
    </button>
    <input type="text" aria-label="选择第 ${i+1} 份材料的范围" title="选择范围，例如 1-5,8,12" data-range="${i}" placeholder="全部 · 例 1-5,8" value="${esc(s.range||'')}">
    <button class="icon-btn" data-remove="${i}" aria-label="移除材料">${icon('x',16)}</button>
  </div>`).join('')
}
function updateFiles(){
  const wrap=$('#attachments')
  if(!wrap)return
  wrap.innerHTML=uploadInfo()+ (form.reading?`<div class="reading"><span class="spinner"></span>本机解析中…</div>`:'')
  $('#generate').disabled=!!form.reading
  const pageOption=$('[data-pick=size] option[value=pages]')
  if(pageOption){
    pageOption.disabled=!form.files.length
    if(!form.files.length&&form.size==='pages'){
      form.size='normal';pageOption.parentElement.value='normal'
      $('span',pageOption.parentElement.parentElement).textContent=sizes.normal
    }
  }
  const tip=$('#page-size-tip')
  if(tip)tip.hidden=!form.files.length
  const imagesAllowed=form.files.some(s=>s.visual)&&state.catalog.config.provider==='codex'
  $('#images-label').hidden=!imagesAllowed
  if(!imagesAllowed)form.images=false
  $('#images').checked=form.images
  $('#topic').placeholder=form.files.length?'想重点听哪一部分？可选，留空按材料讲解。':'输入主题，例如「用一个例子讲清递归与调用栈」'
  bind('[data-remove]',e=>{form.files.splice(+e.dataset.remove,1);updateFiles()})
  bind('[data-view]',e=>{
    const s=form.files[+e.dataset.view]
    const n=Number(s.range?.match(/\d+/)?.[0])||1
    return pageView(s,n>s.count?1:n)
  })
  $$('[data-range]').forEach(el=>el.oninput=()=>{form.files[+el.dataset.range].range=el.value.trim()})
  paint()
}
async function addFiles(list){
  const files=Array.from(list)
  if(!files.length || reading)return
  if(form.files.length+files.length>6)throw Error('一次最多合讲 6 份文件。')
  reading=true
  form.reading=files.length
  updateFiles()
  try{
    for (const file of files){
      try{
        const data=await upload(file)
        if(!form.files.some(s=>s.id===data.id))form.files.push({...data,range:''})
        else message('已添加这份文件。')
      }catch(e){message(file.name+' · '+e.message,true)}
      form.reading--;updateFiles()
    }
  }finally{reading=false;form.reading=0;updateFiles()}
}
function prefs(){
  const label=(key,title,values)=>`<label class="pref-line"><span>${title}</span><select id="set-${key}">${options(values,form[key])}</select></label>`
  pop('课堂偏好',`<div class="modal-body pref-form">
    ${label('level','我的基础',levels)}${label('style','讲解方式',styles)}${label('size','课堂长度',sizes)}${label('lang','讲解语言',languages)}
    <p class="muted">中英双语用中文讲解，并保留英文专业词。添加材料后可选逐页讲解，每页或每段各讲一节，一次最多 8 页。</p></div><div class="modal-actions"><button id="apply-prefs" class="primary">应用</button></div>`)
  $('#set-size option[value=pages]').disabled=!form.files.length
  $('#apply-prefs').onclick=()=>{
    for(const k of ['style','level','size','lang'])form[k]=$('#set-'+k).value
    dialog.close();home()
  }
}
function validatePages(){
  let total=0,figures=0,chars=0,empty=0
  for(const f of form.files){
    const indices=new Set()
    for(const seg of (f.range || ('1-'+f.count)).split(/[,，、]/)){
      const v=seg.match(/^\s*(\d{1,4})\s*(?:[-–—~至]\s*(\d{1,4}))?\s*$/)
      if(!v)throw Error('请用 1-5,8 这样的格式指定页码。')
      const a=+v[1],b=+(v[2]||v[1])
      if(a<1||b>f.count||a>b)throw Error(f.name+' 的页码有误，请选择 1 至 '+f.count+'。')
      for(let i=a;i<=b;i++)indices.add(i)
    }
    total+=indices.size
    for(const idx of indices){const n=f.sizes[idx-1];chars+=n;empty+=n===0?1:0}
    if(f.visual)figures+=indices.size
  }
  if(form.size==='pages'&&(!total||total>8))throw Error('逐页讲解需选择 1 至 8 页。可以分批填写页码，或改用标准课堂。')
  if(total>120)throw Error('一次最多选 120 页。请填写页码范围，分章讲解。')
  if(form.images&&figures>5)throw Error('勾选附图时最多选择 5 页。请缩小范围，或取消附图。')
  return {chars,empty}
}
function formSnapshot(){
  return JSON.stringify([form.topic,form.files.map(x=>[x.id,x.range]),form.size,form.level,form.style,form.lang,form.images])
}
async function generate(force=false){
  const provider=state.catalog.config.provider
  if(provider==='offline'){go('settings');return}
  if(!form.files.length&&!form.topic.trim()){
    $('#topic').focus();throw Error('请输入一个主题，或添加一份文件。')
  }
  const {chars,empty}=validatePages()
  if(!force&&((empty>16&&!form.images)||chars>60000)){
    const detail=[...(chars>60000?['超过 6 万字，程序会对较长的页选取首尾文字。']:[]),...(empty>16&&!form.images?['每堂课最多自动识别 16 个图片页，其他没有文字的页会跳过。']:[])].join('')+'可以先缩小页码范围。'
    if(!await confirmBox({title:'当前材料较长',body:detail,yes:'按当前范围讲解',no:'调整页码'}))return
  }
  const {topic,level,lang,size,style,images}=form
  $('#generate').disabled=true
  try{
    const snapshot=formSnapshot()
    const j=await post('/start',{topic,level,lang,size,style,images,provider,force,kind:'generate',
      sources:form.files.map(f=>({id:f.id,range:f.range||''}))})
    if(j.existing){
      if(await confirmBox({title:'已有相同课堂',body:'可直接打开，不重复消耗额度。重新生成会保留两个版本。',yes:'打开已有课堂',no:'返回'})){
        go('lesson/'+j.existing)
      }else{
        const old=$('#prior')
        if(old){old.hidden=false;old.innerHTML=`<button class="subtle" id="again">${icon('refresh-cw',15)} 仍要重新生成一份</button>`;on('#again',()=>generate(true));paint()}
      }
      return
    }
    form.submitted=j.job;form.snapshot=snapshot
    go('job/'+j.job)
  }finally{if($('#generate'))$('#generate').disabled=false}
}
function home(){
  const recent=state.catalog.lessons.filter(r=>r.provider!=='sample')
  const showPref=form.level!=='college'||form.style!=='teach'
  const provider=state.catalog.config.provider
  const disclosure={antigravity:'通过本机反重力 CLI 发送主题和所选文字，使用当前模型的额度。',codex:'由本机 Codex 使用 ChatGPT 订阅生成。主题与选中文字会发送给模型。',ollama:'讲解由本机 Ollama 生成。',magpie:'通过本机 Magpie 发送给所选服务，按该服务的额度规则使用。',offline:'尚未连接 AI。可先添加课件或输入主题，连接后再生成。示范课可直接试听。',openai:'内容将交给设置中的兼容接口，可能产生 API 费用。'}[provider]
  shell('','讲解课堂',`
    <section class="hero"><div>
      <h1>今天想学<span>什么<svg viewBox="0 0 100 12" aria-hidden="true"><path d="M3 9Q40 -1 97 5" fill="none" stroke="#ffc453" stroke-width="5" stroke-linecap="round"/></svg></span>？</h1>
      <p>给我一份课件，或一个主题。我们从第一步开始讲。</p>
    </div><img class="hero-art" src="/static/hero.svg" alt=""></section>
    ${state.catalog.active.length?`<a href="#job/${state.catalog.active[0]}" class="working"><span class="spinner"></span>有一堂课正在生成，查看进度 ${icon('arrow-right')}</a>`:''}
    <section class="composer">
      <textarea id="topic" aria-label="学习主题和讲解要求" maxlength="1400" spellcheck="false" rows="3">${esc(form.topic)}</textarea>
      <div id="attachments"></div>
      <div class="upload-strip"><button id="attach" class="add-file">${icon('paperclip',17)} 添加课件</button>
        <span>或拖入 PDF、PPT、Word、图片、文本</span>
        <input type="file" id="choose" accept="${accept}" multiple hidden></div>
      <label id="images-label" class="check-line" hidden><input type="checkbox" id="images"> 附上原页图给 Codex 讲解图表，最多 5 页</label>
      <div id="page-size-tip" hidden>可填写页码范围，或在下方选择「逐页讲解」，每页一节，最多 8 页。</div>
      <div class="compose-foot"><div class="row choices">
        ${formSelect('size','layers',sizes)}${formSelect('lang','languages',languages)}
        <button id="prefs" title="我的基础与讲解方式" aria-label="课堂偏好" class="choice pref-btn ${showPref?'changed':''}">${icon('sliders-horizontal',16)} <span>${showPref?styles[form.style]:'偏好'}</span></button></div>
        <button id="generate" class="primary make" title="Ctrl + Enter">${provider==='offline'?icon('plug',18)+' 连接 AI':icon('sparkles',18)+' 生成课堂'}</button></div>
    </section>
    <div class="privacy">${icon('shield-check',15)}<span>${esc(disclosure)}</span></div>
    <div id="prior" hidden></div>
    <div class="ideas"><small>试试这些</small>${['递归与调用栈','贝叶斯定理','机会成本'].map(s=>`<button class="idea" data-topic="${s}">${s} ${icon('arrow-up-right',14)}</button>`).join('')}</div>
    ${recent.length?`<div class="block-title"><h2>继续学习</h2><a href="#library">查看全部 ${icon('chevron-right',15)}</a></div>${lessonRows(recent,2)}`:''}
    ${samplesHtml()}`)
  updateFiles()
  on('#prefs',prefs)
  on('#generate',()=>generate())
  on('#attach',()=>$('#choose').click())
  on('#choose',e=>{const files=Array.from(e.target.files);e.target.value='';return addFiles(files)},'change')
  $('#images').onchange=e=>{form.images=e.target.checked}
  $$('[data-pick]').forEach(el=>el.onchange=()=>{
    form[el.dataset.pick]=el.value
    $('span',el.parentElement).textContent=el.selectedOptions[0].textContent
  })
  bind('[data-topic]',el=>{form.topic=el.dataset.topic;$('#topic').value=form.topic;$('#topic').focus()})
  $('#topic').oninput=e=>{form.topic=e.target.value;$('#prior').hidden=true}
  on('#topic',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing&&!$('#generate').disabled)return generate()},'keydown')
  bindDelete()
}

async function jobPage(key){
  const seq=++loadSeq
  shell('','生成课堂',`<div class="loading-card">
    <div class="orb"><span></span><img src="/static/logo.svg" alt=""></div>
    <h1 id="job-label">正在准备课堂</h1><p id="job-info">连接本机服务…</p>
    <div class="loading-bar"><i></i></div>
    <p class="muted" id="job-elapsed"></p>
    <div class="actions" id="job-actions"><a href="#library" class="secondary">先看我的课堂</a>
    <button id="stop-job" class="subtle">停止生成</button></div>
    <small>可以切换到其他页面。请保持 OpenTutor 窗口开启。</small></div>`)
  on('#stop-job',async e=>{
    e.currentTarget.disabled=true
    await post('/cancel',{id:key})
  })
  if(!jobLive||jobLive.key!==key){
    const obj={key,latest:null}
    obj.promise=poll(key,j=>{obj.latest=j})
    jobLive=obj
  }
  const current=jobLive
  const timer=setInterval(()=>{
    if(!$('#job-label')||seq!==loadSeq)return
    const data=current.latest
    if(!data)return
    $('#job-label').textContent=data.label
    $('#job-info').textContent=data.detail
    $('#job-elapsed').textContent='已用时 '+clock(Math.max(0,Date.now()/1000-data.started))+' · '+modelLabel()
  },350)
  try{
    const result=await current.promise
    if(seq!==loadSeq)return
    state.limits=null
    if(form.submitted===key&&form.snapshot===formSnapshot()){
      Object.assign(form,{topic:'',files:[],images:false,submitted:null,snapshot:null})
      if(form.size==='pages')form.size='normal'
    }
    if(route()[0]==='job')location.replace('#lesson/'+result.id)
    else {message('课堂已生成，可以在「我的课堂」打开。');if($('#job-ready'))$('#job-ready').href='#lesson/'+result.id;if(route()[0]==='library'||route()[0]==='')routePage()}
  }catch(e){
    if(seq!==loadSeq)return
    if($('#job-label')){
      $('.orb').classList.add('halt')
      $('#job-label').textContent=e.message.includes('停止')?'已停止生成':'这次未能生成课堂'
      $('#job-info').textContent=e.message
      $('#job-elapsed').textContent='未切换模型。已发出的请求可能计入用量。'
      $('#job-actions').innerHTML='<a class="primary" href="#">返回修改</a><a class="secondary" href="#settings">模型设置</a>'
      $('.loading-bar').hidden=true;$('.loading-card small').hidden=true
    }else message(e.message,true)
  }finally{clearInterval(timer);if(jobLive===current)jobLive=null}
}
function head(title,intro,action=''){
  return `<div class="page-heading"><div><h1>${title}</h1><p>${intro}</p></div>${action}</div>`
}
function searchBox(name){
  return `<label class="search">${icon('search',17)}<input id="search" type="search" autocomplete="off" aria-label="${name}" placeholder="${name}"></label>`
}
async function library(){
  const rows=state.catalog.lessons
  shell('library','我的课堂',`${head('我的课堂','课堂和进度保存在这台电脑，可以随时继续。',`<a class="primary" href="#">${icon('plus')} 新建课堂</a>`)}
    ${state.catalog.active.length?`<a id="job-ready" class="working" href="#job/${state.catalog.active[0]}"><span class="spinner"></span>正在准备新课堂，查看进度 ${icon('arrow-right')}</a>`:''}
    <div class="filter-bar"><div class="tabs"><button class="pressed" data-filter="all">全部 ${rows.length}</button><button data-filter="active">学习中</button><button data-filter="done">已学完</button></div>
    ${searchBox('搜索课堂或学科')}</div><div id="my-lessons"></div><div id="old-list"></div>${samplesHtml()}`)
  let filter='all',courses=[]
  function redraw(){
    if(!$('#my-lessons')||!$('#search'))return
    const q=$('#search').value.toLowerCase().trim()
    const matches=r=>(r.title+r.subject).toLowerCase().includes(q)
    const items=rows.filter(r=>matches(r)&&({all:true,active:r.done<r.size,done:r.done===r.size}[filter]))
    $('#my-lessons').innerHTML=!items.length&&(filter!=='all'||q)?'<p class="empty">没有找到相符的课堂。</p>':lessonRows(items)
    const legacy=courses.filter(matches)
    $('#old-list').innerHTML=!legacy.length?'':`<div class="block-title"><h2>经典课程</h2><a href="/classic">打开工作台 ${icon('arrow-up-right',15)}</a></div>
      <div class="lesson-list">${legacy.map(c=>`<a class="lesson-row legacy" href="#course/${encodeURIComponent(c.id)}"><span class="type-img mist">${icon('folder-open',21)}</span><div class="rowtitle"><h3>${esc(c.title)}</h3><small>${esc(c.subject)} · ${c.doc_count} 份讲义</small></div><span class="openlabel">导入备课 ${icon('chevron-right',16)}</span></a>`).join('')}</div>`
    bindDelete();paint()
  }
  $('#search').oninput=redraw
  bind('[data-filter]',el=>{filter=el.dataset.filter;$$('[data-filter]').forEach(x=>x.classList.toggle('pressed',x===el));redraw()})
  redraw()
  const old=await request('/api/academy')
  if(route()[0]!=='library')return
  courses=old.subjects.flatMap(s=>s.courses.map(c=>({...c,subject:s.name})))
  redraw()
}
function labs(){
  const groups=[...new Set(Grind.labs.map(l=>l.group))]
  const tabs=['全部',...groups]
  let filter='全部'
  const icons=['braces','network','sigma','chart-spline','atom','shapes','chart-pie','flask-conical','leaf','compass','languages','history','audio-lines']
  shell('labs','互动实验',`${head('互动实验',`${groups.length} 个学科，${Grind.labs.length} 个可操作的实验。拖动参数，观察结果怎么变。`,searchBox('搜索实验或英文术语'))}
    <div class="lab-chips">${tabs.map((t,i)=>`<button class="${i===0?'pressed':''}" data-group="${t}">${t}</button>`).join('')}</div>
    <div class="lab-grid" id="lab-list"></div>`,true)
  function redraw(){
    const q=$('#search').value.toLowerCase().trim()
    const items=Grind.labs.filter(l=>(filter==='全部'||l.group===filter)&&(l.title+l.en+l.group+l.question).toLowerCase().includes(q))
    $('#lab-list').innerHTML=items.map(l=>{
      const i=groups.indexOf(l.group)
      return `<a class="lab-tile tone${i%5}" href="#lab/${l.name}"><div class="lab-label"><span>${icon(icons[i]==='leaf'?'shapes':icons[i],20)}</span>${esc(l.group)}${icon('arrow-up-right',16)}</div>
        <h3>${esc(l.title)}</h3><small>${esc(l.en)}</small><p>${esc(l.question)}</p></a>`
    }).join('')||'<p class="muted">没有找到相关实验，换一个词试试。</p>'
    paint()
  }
  bind('[data-group]',el=>{
    filter=el.dataset.group
    $$('[data-group]').forEach(btn=>btn.classList.toggle('pressed',btn===el));redraw()
  })
  $('#search').oninput=redraw
  redraw()
}
function labPage(name){
  const lab=Grind.labs.find(l=>l.name===name)
  if(!lab){go('labs');return}
  shell('labs','互动实验 / '+lab.group,`<div class="lab-top"><a href="#labs" class="subtle">${icon('arrow-left',16)} 全部实验</a><button id="lab-teach" class="secondary">${icon('sparkles',16)} 围绕实验开课</button></div>
    <div class="lab-sheet"><h2>${esc(lab.question||lab.title)}</h2><div id="experiment"></div></div>
    <p class="lab-note">DSH-Grind · 在本机运行，不消耗模型额度</p>`)
  state.cleanup=Grind.mountLab($('#experiment'),name)
  on('#lab-teach',()=>{
    form.topic=lab.title+'。'+lab.question;form.files=[];form.images=false
    go('')
  })
}
async function review(){
  const {items}=await request('/review')
  if(route()[0]!=='review')return
  const ready=items.filter(i=>i.ready),later=items.filter(i=>!i.ready)
  shell('review','间隔复习',`${head('间隔复习','答错的题明天再练，答对后间隔逐渐变长。',`<a class="secondary" href="/classic#practice">经典练习场 ${icon('arrow-up-right',15)}</a>`)}
    <div class="block-title review-heading"><h2>今天要复习</h2><small>${ready.length} 道</small></div>
    <div id="review-card"></div>
    ${!later.length?'':`<div class="block-title"><h2>接下来</h2></div><div class="lesson-list">${later.slice(0,80).map(item=>`<a href="#lesson/${item.id}/${item.section}" class="lesson-row future"><span class="type-img ${item.correct?'mint':'sand'}">${icon(item.correct?'check':'rotate-ccw')}</span>
      <div class="rowtitle"><h3>${esc(item.lesson_title)}</h3><small>${esc(item.title)}</small></div>
      <span class="openlabel">${esc(item.due)} ${icon('chevron-right',15)}</span></a>`).join('')}</div>`}`)
  if(!ready.length){
    $('#review-card').innerHTML=`<div class="empty">${icon('book-open-check',32)}<h3>今天没有到期的题</h3><p>课堂里的小测答过一次，就会自动安排复习。</p><a href="#library" class="secondary">回到我的课堂</a></div>`
  }else{
    const item=ready[0]
    $('#review-card').innerHTML=`<div class="quiz review-quiz"><small>${esc(item.title)} · ${esc(item.lesson_title)}</small>
      <h2>${markup(item.question)}</h2><div class="answers">${item.options.map((o,i)=>`<button data-review="${i}"><b>${'ABC'[i]}</b><span>${markup(o)}</span></button>`).join('')}</div><div id="explain-answer"></div></div>`
    bind('[data-review]',async el=>{
      $$('[data-review]').forEach(x=>x.disabled=true)
      const res=await post('/answer',{id:item.id,section:item.section,choice:+el.dataset.review,review:true})
      $$('[data-review]')[res.answer].classList.add('right');if(!res.correct)el.classList.add('wrong')
      $('#explain-answer').innerHTML=`<div class="feedback"><b>${res.correct?'答对了':'再想想这一步'}</b> · ${res.due?'下次复习 '+esc(res.due):'已完成复习'}<p>${markup(res.why)}</p></div>
        <div class="actions"><a href="#lesson/${item.id}/${item.section}" class="secondary">回看本节</a><button id="review-next" class="primary">${ready.length>1?'下一题':'完成'}</button></div>`
      on('#review-next',()=>routePage())
    })
  }
  paint()
}
function settings(){
  return connections({shell,head,quotaHtml,loadLimits,selected:route()[1]})
}
let inSetup=false
async function holdDuringLogin(tab){
  const name='ot-setup-tab'
  try{
    const id=sessionStorage.getItem(name)
    if(tab!=='settings'){
      inSetup=false
      if(id){
        sessionStorage.removeItem(name)
        await post('/auth-draft',{action:'clear',id})
      }
      return
    }
    if(inSetup)return
    inSetup=true
    if(id){
      const draft=await post('/auth-draft',{action:'restore',id})
      if(draft.missing)message('部分材料已过期，请回首页后重新添加。',true)
      if(Array.isArray(draft.files))Object.assign(form,draft)
    }else if(form.topic||form.files.length){
      const saved=await post('/auth-draft',{action:'hold',topic:form.topic,size:form.size,level:form.level,
        lang:form.lang,style:form.style,images:form.images,files:form.files.map(f=>({id:f.id,range:f.range}))})
      sessionStorage.setItem(name,saved.id)
    }
  }catch{ /* Storage disabled: keep the regular in-page draft intact. */ }
}
async function routePage(){
  const version=++state.version
  if(dialog.open)dialog.close()
  const [tab,arg,idx]=route()
  if(state.cleanup)state.cleanup()
  state.cleanup=null
  if(!['','course','job','library','labs','lab','review','settings','lesson'].includes(tab)){go('');return}
  try{
    const [catalogue]=await Promise.all([request(''),holdDuringLogin(tab)])
    if(version!==state.version)return
    state.catalog=catalogue
    if(state.limits&&(state.limits.provider!==state.catalog.config.provider||Date.now()/1000-state.limits.checked>120))state.limits=null
    document.title='OpenTutor · 讲解课堂'
    if(tab==='lesson'){
      const doc=await request('/lesson?id='+encodeURIComponent(arg))
      if(version!==state.version)return
      return classroom(doc,idx)
    }
    if(tab==='course'){
      const c=await post('/course',{id:decodeURIComponent(arg)})
      if(version!==state.version)return
      form.topic=c.title;form.files=c.sources.map(s=>({...s,range:''}));form.images=false
      history.replaceState(null,'',location.pathname)
      home();message(c.sources.length?'已带入原课程讲义，请确认范围。':'已带入课程名，可直接按主题讲解。')
      return
    }
    if(tab==='job'){jobPage(arg);return}
    const render={'':home,settings,library,labs,lab:()=>labPage(arg),review}[tab]
    await render()
  }catch(e){
    if(version!==state.version)return
    app.className='error-shell'
    app.innerHTML=`<div class="empty"><h2>没有打开这个页面</h2><p>${esc(e.message)}</p><a href="#" class="secondary">回到首页</a><button class="primary" id="reload">刷新</button></div>`
    on('#reload',()=>location.reload())
    console.error(e)
  }
}
window.addEventListener('hashchange',routePage)
document.addEventListener('dragover',e=>{
  if(!e.dataTransfer.types.includes('Files'))return
  e.preventDefault()
  if($('#topic')&&!dialog.open)$('#dropzone').hidden=false
})
document.addEventListener('dragleave',e=>{if(!e.relatedTarget)$('#dropzone').hidden=true})
document.addEventListener('drop',run(async e=>{
  e.preventDefault();$('#dropzone').hidden=true
  if($('#topic')&&!dialog.open)await addFiles(e.dataTransfer.files)
}))
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&app.classList.contains('frame'))app.classList.remove('alter')
})
routePage()
