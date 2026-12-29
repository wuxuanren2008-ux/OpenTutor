import {classroom} from './player.js'
import {state,esc,on,pop} from './ui.js'

const payload=JSON.parse(document.getElementById('ot-file').textContent)
document.getElementById('ot-file').remove()
const lesson=Object.assign(payload.lesson,{id:'replay',current:0,beat:0,provider:'offline',sources:[],notes:[],done:[],checks:{}})
state.catalog={config:{provider:'offline'}}
state.isOfflineFile=true
state.logo=payload.logo
state.soundtrack=new Map(payload.audio)
state.localRequest=(path,init)=>{
  const data=JSON.parse(init.body||'{}')
  if(path==='/voices')return {voices:[]}
  if(path==='/progress'){
    const marks=[data.done??[]].flat()
    return {done:Array.from(new Set([...lesson.done,...marks]))}
  }
  if(path==='/answer'){
    const q=lesson.sections[data.section].quiz
    return {answer:q.answer,correct:q.answer===data.choice,why:q.why,done:Array.from(new Set([...lesson.done,data.section]))}
  }
  throw Error('离线文件不发送请求。')
}
classroom(lesson)
const brand=document.querySelector('.wordmark')
brand.title='关于离线课堂'
on('.wordmark',e=>{
  e.preventDefault()
  pop('OpenTutor 离线课堂',`<div class="modal-body"><p>此文件仅含课内讲解和练习，关闭后不会保存进度。联网提问和间隔复习请使用桌面端。</p></div><pre id="about-text">${esc(document.getElementById('license').content.textContent)}</pre>`)
})
