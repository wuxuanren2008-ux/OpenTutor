import {$,$$,bind,esc,icon,paint,post,request,state,on,go,message,confirmBox,run,modelLabel} from './ui.js'

const services={
  codex:{title:'ChatGPT',cli:'Codex CLI',label:'使用 ChatGPT 登录',hint:'文字和可选原页图',icon:'messages-square',
    note:'使用官方 Codex CLI 的订阅登录和本机默认模型。支持附上所选页的原图。',command:'codex login'},
  antigravity:{title:'Antigravity',cli:'Antigravity CLI',label:'使用 Google 登录',hint:'反重力 · 选择可用模型',icon:'orbit',
    note:'使用 Google 账号和反重力 CLI。按提取的文字讲课，所选模型的额度以官方返回为准。',command:'agy login'}
}
export const isSub=p=>Object.hasOwn(services,p)
const busy=stage=>['waiting','checking','verifying'].includes(stage)
const api=(action,props={})=>post('/connect',{action,...props})
const input=(n,t,val,h='',type='text')=>`<label class="field">${t}<input name="${n}" type="${type}" value="${esc(val)}" placeholder="${esc(h)}" autocomplete="off" spellcheck="false"></label>`

function others(cfg){
  const fields=[
    ['ollama','server','本地 Ollama','让本机运行的模型讲解，不依赖云端订阅。'],
    ['magpie','network','本机 Magpie','选择已经接入本机网关的服务。'],
    ['openai','braces','OpenAI 兼容接口','可填写自选服务地址。远程 API 可能按量计费。'],
    ['offline','wifi-off','离线回放','关闭模型调用。示范课、已保存的课堂和实验均可用。']
  ]
  const active=!isSub(cfg.provider)&&cfg.provider!=='offline'
  return `<details class="sheet extras" ${active?'open':''}>
    <summary>${icon('sliders-horizontal',18)}其他模型与离线模式 ${icon('chevron-down',16)}</summary>
    <form id="preferences" autocomplete="off">${fields.map(([p,ic,title,desc])=>`<div class="provider-choice" data-provider="${p}">
      <label class="provider-line"><span class="type-img">${icon(ic,19)}</span><span><b>${title}</b><small>${desc}</small></span><input type="radio" name="provider" value="${p}" ${cfg.provider===p?'checked':''}></label>
      <div class="provider-more" hidden>${({
        magpie:`<label class="field">网关模型<select name="magpie_model" id="magpie-pick"><option value="">请选择模型</option></select></label><small id="magpie-detail"></small><button class="subtle" type="button" id="renew-gateway">${icon('refresh-cw',15)} 刷新模型</button>`,
        ollama:input('ollama_model','模型名',cfg.ollama_model)+input('ollama_base_url','本机地址',cfg.ollama_base_url),
        openai:input('base_url','服务地址',cfg.base_url)+input('model','模型名',cfg.model)+input('api_key','API Key（仅本次运行）','',cfg.api_key_set?'已设置，留空保留':'本地免密服务可留空','password')+`<a class="subtle" href="/classic#settings">用量账本 ${icon('arrow-up-right',14)}</a>`,
        offline:'<small>不会退出本机其他应用的登录。</small>'
      })[p]}</div></div>`).join('')}
      <div class="settings-save"><button class="primary" id="save-settings" type="submit">保存设置</button></div>
    </form></details>`
}

function wireOthers(cfg,complete){
  let gatewayLoaded=false
  async function loadGateway(){
    gatewayLoaded=true
    const {models}=await request('/gateway')
    if(!$('#magpie-pick'))return
    $('#magpie-pick').innerHTML='<option value="">请选择网关模型</option>'+models.map(m=>
      `<option value="${esc(m.id)}" ${m.id===cfg.magpie_model?'selected':''}>${esc(m.id)}</option>`).join('')
    $('#magpie-detail').textContent=models.length?'来自 127.0.0.1:3425。请向服务商核对额度。':'未发现可用模型，请打开 Magpie。'
  }
  function activate(){
    const p=$('input[name=provider]:checked')?.value
    $$('[data-provider]').forEach(el=>{
      const selected=el.dataset.provider===p
      el.classList.toggle('picked',selected)
      $('.provider-more',el).hidden=!selected
      $$('input:not([type=radio]),select',el).forEach(e=>e.disabled=!selected)
    })
    $('#save-settings').disabled=!p
    if(p==='magpie'&&!gatewayLoaded)run(loadGateway)()
  }
  $$('[name=provider]').forEach(el=>el.onchange=activate)
  on('#renew-gateway',loadGateway)
  activate()
  on('#preferences',async e=>{
    e.preventDefault()
    const body=Object.fromEntries(new FormData(e.target))
    if(!body.provider)return
    if(body.provider==='magpie'&&!body.magpie_model)throw Error('请先选择一个网关模型。')
    $('#save-settings').disabled=true
    try{complete(await post('/settings',body))}
    finally{if($('#save-settings'))$('#save-settings').disabled=false}
  },'submit')
}

export async function connections({shell,head,quotaHtml,loadLimits,selected}){
  const cfg=state.catalog.config, stats=state.catalog.stats, active=cfg.provider
  const version=state.version, current=()=>state.version===version
  const subscribed=isSub(active), connected=active!=='offline'
  let chosen=isSub(selected)?selected:(subscribed?active:'codex')
  let task={stage:'idle'}, timer=0, sending=false, seq=0
  const intro='选择你自己的订阅。也可以跳过连接，直接试听示范课。'
  const cards=Object.entries(services).map(([key,s])=>`<button type="button" class="sub-card ${key}" id="select-${key}" data-sub="${key}" aria-pressed="false">
    <span class="sub-icon">${icon(s.icon,22)}</span><span><strong>${s.title}</strong><small>${s.hint}</small></span><i class="sub-check"></i></button>`).join('')
  const tools=`<div class="subscription-picks">${cards}</div><div id="connect-area" aria-live="polite"></div>`
  shell('settings','模型设置',`${head('连接本机 AI',intro)}
    <div class="settings-grid"><div class="provider-stack">
      <section class="sheet primary-settings">
        <div class="bar-title"><h2>AI 订阅</h2><span class="connect-step" id="connect-step"></span></div>
        ${tools}
      </section>${others(cfg)}
    </div>
    <aside class="settings-aside">
      <section class="sheet connection-summary">
        <div class="bar-title"><h3>当前连接</h3>${subscribed?`<button id="refresh-limits" class="icon-btn" title="刷新额度" aria-label="刷新额度">${icon('refresh-cw',16)}</button>`:''}</div>
        <div class="live-state ${connected?'online':''}"><i class="dot"></i>${esc(modelLabel())}</div>
        ${subscribed?`<div class="current-model">${esc(state.catalog.model)}</div>
          <div id="full-limits" class="full-limits">${quotaHtml(true)}</div><small>额度由官方工具返回，其他设备的使用也会计入。</small>`:
          connected?'<small>用量与费用由你选择的服务决定。</small>':'<p class="muted">尚未授权任何订阅，当前仅使用本机功能。</p>'}
        ${connected?`<button class="secondary disconnect" id="disconnect">${icon('unplug',16)}断开连接</button>`:
          `<a href="#lesson/bubble" class="secondary disconnect">${icon('play',16)}先听一节示范课</a>`}
      </section>
      <section class="sheet privacy-sheet"><h3>${icon('shield-check',18)}连接与隐私</h3>
        <p>登录由官方工具完成。OpenTutor 不接收密码、验证码或登录令牌。</p>
        <p>生成、提问和点评会向当前服务发送相应材料，消耗个人额度。官方工具可能保留会话。额度耗尽时不会自动换服务。</p>
        <small>本机已完成 ${stats.calls} 次请求，已做 ${stats.attempted} 道小测。</small>
      </section>
    </aside></div>`,true)
  function complete(next){
    if(!current())return
    state.catalog.config=next
    state.limits=null
    message(next.provider==='offline'?'连接已断开，已切换到离线模式。':'已连接 '+modelLabel()+'，可以生成课堂了。')
    go('')
  }
  function report(t){
    if(!current())return
    clearTimeout(timer)
    seq++
    task=t
    if(t.provider)chosen=t.provider
    const s=services[chosen], p=t.stage
    const ready=p==='ready', live=busy(p), authorized=active===chosen
    const choose=p==='idle'||p==='expired'||p==='failed'||p==='missing'||p==='login_required'
    $('#connect-step').textContent=ready?'第 2 步 · 确认授权':live?'第 1 步 · 等待验证':authorized?'当前使用':'第 1 步 · 检查登录'
    $$('[data-sub]').forEach(el=>{
      el.setAttribute('aria-pressed',String(el.dataset.sub===chosen))
      el.disabled=live&&el.dataset.sub!==chosen
    })
    const tip=t.note||s.note
    const fallback=`<button type="button" class="text-link" id="guide">安装指南 ${icon('arrow-up-right',14)}</button>`
    const check=authorized?'重新检查与设置':'检查本机登录'
    const model=ready&&chosen==='antigravity'?`<label class="field">讲课模型<select id="ag-model">${t.models.map(m=>`<option value="${esc(m.id)}" ${m.id===t.model?'selected':''}>${esc(m.name)}</option>`).join('')}</select></label>`:
      ready?`<div class="verified-model">${icon('cpu',16)} ${esc(t.model)}</div>`:''
    $('#connect-area').innerHTML=`<div class="auth-body">
        <div class="bar-title"><strong>${s.cli}</strong>${fallback}</div>
        <p class="auth-note ${p==='failed'||p==='missing'?'issue':''}">${live?icon('loader-circle',15):''}${esc(tip)}</p>
        ${model}
        ${ready?'<p class="consent-copy">允许 OpenTutor 通过本机 CLI 查询额度、生成课堂并回答问题。此选择保存在本机，随时可以断开。</p>':''}
        ${p==='login_required'||p==='waiting'?`<p class="terminal-tip">浏览器未弹出时，可在终端执行 <code>${s.command}</code> 后重新检查。</p>`:''}
        <div class="auth-actions">${p==='login_required'?`<button class="primary" id="login">${icon('external-link',16)} ${s.label}</button>`:''}
        ${choose?`<button class="${p==='login_required'?'secondary':'primary'}" id="check-login">${icon('scan-line',16)} ${check}</button>`:''}
        ${ready?`<button class="primary" id="authorize">${icon('check',16)} 授权并使用</button>`:''}
        ${ready||live?'<button class="secondary" id="cancel-login">取消</button>':''}
        </div>
      </div>`
    paint()
    on('#check-login',()=>invoke('check'))
    on('#login',()=>invoke('login'))
    on('#guide',async()=>{
      const r=await api('guide',{provider:chosen})
      if(!r.opened)message('请用系统浏览器打开官方 CLI 文档。')
    })
    on('#cancel-login',()=>invoke('cancel'))
    on('#authorize',()=>invoke('authorize',{model:$('#ag-model')?.value,consent:true}))
    if(live){
      const ticket=seq
      timer=setTimeout(run(async()=>{
        if(!current()||sending)return
        try{
          const updated=await request('/connection')
          if(current()&&seq===ticket&&!sending)report(updated)
        }catch(e){if(current()&&seq===ticket&&!sending)report({stage:'failed',note:e.message})}
      }),650)
    }
  }
  async function invoke(action,extra={}){
    if(!current()||sending)return
    sending=true
    clearTimeout(timer)
    try{
      const result=await api(action,{id:task.id,provider:chosen,...extra})
      if(action==='authorize')complete(result)
      else report(result)
    }catch(e){
      const latest=await request('/connection').catch(()=>null)
      if(latest&&busy(latest.stage))report(latest)
      else report({stage:'failed',note:e.message})
    }finally{sending=false}
  }
  const resume=run(async()=>{
    if(document.hidden||sending||!current())return
    const ticket=seq
    const [latest,progress]=await Promise.all([request(''),request('/connection')])
    if(!current()||sending||seq!==ticket)return
    if(cfg.revision!==latest.config.revision){go('settings');return}
    if(progress.id!==task.id||progress.stage!==task.stage)report(progress)
  })
  document.addEventListener('visibilitychange',resume)
  state.cleanup=()=>{clearTimeout(timer);document.removeEventListener('visibilitychange',resume)}
  bind('[data-sub]',async button=>{
    if(sending||busy(task.stage)||chosen===button.dataset.sub)return
    if(task.id)await invoke('cancel')
    chosen=button.dataset.sub
    report({stage:'idle'})
  })
  on('#refresh-limits',()=>loadLimits(true))
  on('#disconnect',async()=>{
    if(!await confirmBox({title:'断开当前连接？',body:'将停止正在进行的课堂请求并切回离线模式。本机官方工具依然保持登录，已保存的课堂会保留。',yes:'断开连接'}))return
    complete(await api('disconnect'))
  })
  wireOthers(cfg,complete)
  report({stage:'idle'})
  const ticket=seq
  const prev=await request('/connection')
  if(current()&&!sending&&seq===ticket&&task.stage==='idle'&&prev.stage!=='idle')report(prev)
}
