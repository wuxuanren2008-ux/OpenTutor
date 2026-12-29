import {$,$$,esc,icon,paint,on,bind,chooseFile,upload,pageView,request} from './ui.js'

// A single visible page stays in RAM while the board advances. Never put originals in a lesson export.
export function referenceViewer(doc,pause){
  const source=n=>doc.sources[n-1]
  let page=0,preview=null,enabled=!!doc.byPage
  const drawn=()=>!!$('.source-card')
  function draw(card,sec,ref){
    if(!card||!source(ref))return
    const item=source(ref), key=item.id+'-'+item.page
    const chips=sec.refs.map(n=>{
      const r=source(n)
      return `<button data-cite="${n}" aria-pressed="${n===ref}" title="${esc(r.name)}" class="${n===ref?'current':''}">第 ${r.page} ${esc(r.unit)}</button>`
    }).join('')
    card.innerHTML=`<div class="cite-head"><span title="${esc(item.name)}">${icon(item.unit==='张'?'presentation':'file-text',16)} ${esc(item.name)}</span>
      <button class="subtle" id="example-back">${icon('layers',15)} 回到图解</button></div>
      <div class="cite-doc"><span class="spinner"></span></div>
      <div class="cite-foot"><div class="cite-tabs">${chips}</div><button id="cite-full" class="icon-btn" aria-label="放大原页" title="对照原页和提取文字">${icon('expand',17)}</button></div>`
    const target=$('.cite-doc',card)
    paint()
    const enlarge=()=>{pause();return pageView(item,item.page)}
    on('#cite-full',enlarge)
    bind('[data-cite]',el=>{page=+el.dataset.cite;draw(card,sec,page)},card)
    on('#example-back',()=>{enabled=false;swap(sec)})
    if(!preview||preview.key!==key)preview={key,pending:request(`/page?id=${encodeURIComponent(item.id)}&n=${item.page}`)}
    preview.pending.then(res=>{
      if(!target.isConnected)return
      target.innerHTML=res.image?
        `<button id="cite-img" title="放大原页"><img alt="第 ${item.page} ${esc(item.unit)}" src="data:image/png;base64,${res.image}"></button>`:
        `${res.note?`<div class="notice">${esc(res.note)}</div>`:''}<pre>${esc(res.text||'未提取到文字')}</pre>`
      if(res.ocr)target.insertAdjacentHTML('beforeend','<small>含 OCR 识别文字，请核对数字与公式</small>')
      on('#cite-img',enlarge)
    }).catch(()=>{
      if(!target.isConnected)return
      preview=null
      target.innerHTML=`<div class="reattach">${icon('file-stack',24)}
        <p>课堂没有保存原件。选择同一份文件即可对照，讲解仍可直接播放。</p>
        <button class="secondary" id="link-cite">选择原件</button></div>`
      paint()
      on('#link-cite',()=>chooseFile(async file=>{
        const added=await upload(file)
        if(added.id!==item.id)throw Error('这份文件与原件不同，请重新选择。')
        if(target.isConnected)draw(card,sec,ref)
      }))
    })
  }
  function swap(sec){
    const area=$('.explanation .visual')
    if(!area)return
    const shown=enabled&&sec.refs.length>0
    area.hidden=shown
    const open=$('#show-page')
    if(open){open.classList.toggle('pressed',shown);open.setAttribute('aria-pressed',String(shown))}
    if(!shown){
      $('.source-card')?.remove()
      return
    }
    if(!drawn())area.insertAdjacentHTML('afterend','<div class="source-card"></div>')
    if(!sec.refs.includes(page))page=sec.refs[0]
    draw($('.source-card'),sec,page)
  }
  return {
    setup(sec){
      if(!sec.refs.length||!$('.explanation'))return
      swap(sec)
      bind('[data-ref]',el=>{page=+el.dataset.ref;enabled=true;swap(sec)
        $('.source-card')?.scrollIntoView({block:'nearest',behavior:'smooth'})})
    },
    toolbar(sec){
      const open=$('#show-page')
      if(!open)return
      open.classList.toggle('pressed',drawn())
      open.setAttribute('aria-pressed',String(drawn()))
      on('#show-page',()=>{
        enabled=!drawn()
        swap(sec)
        if(enabled)$('.source-card')?.scrollIntoView({block:'nearest',behavior:'smooth'})
      })
    }
  }
}
