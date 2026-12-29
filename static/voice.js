// The browser and Windows must use on-device synthesis. All audio lives in RAM.
import {request,state} from './ui.js'
let available
async function localList(lang){
  if(!available){
    available=request('/voices').then(r=>r.voices||[]).catch(()=>{available=null;return []})
  }
  return (await available).filter(v=>v.lang===lang)
}
export async function voiceMenu(lang){
  const [native,web]=await Promise.all([localList(lang),Grind.listVoices(lang).catch(()=>[])])
  return [
    ...native.map(v=>({name:'win:'+v.id,label:v.name+' · Windows'})),
    ...web.map(v=>({name:v.name,label:v.name+' · 浏览器'}))
  ]
}
export async function selectVoice(lang,chosen){
  if(state.soundtrack?.size)return windowsVoice('embedded',lang)
  let local=null
  if(!chosen||chosen.startsWith('win:')){
    const list=await localList(lang)
    local=list.find(v=>'win:'+v.id===chosen)||list[0]
    if(local)return windowsVoice(local.id,lang)
  }
  const voice=await Grind.systemVoice(lang,chosen).catch(()=>null)
  if(voice)return voice
  if(chosen){
    local=(await localList(lang))[0]
    if(local)return windowsVoice(local.id,lang)
  }
  return null
}
function windowsVoice(voice,lang){
  return {silent:false,speak(text,options){
    const ctrl=new AbortController(),sound=new Audio()
    let url='',stopped=false,alternate=null,usingBackup=false
    const cleanup=()=>{
      sound.onended=sound.onerror=sound.onplaying=null
      sound.pause()
      sound.removeAttribute('src')
      if(url)URL.revokeObjectURL(url)
      url=''
    }
    const fallback=async()=>{
      if(stopped||usingBackup)return
      usingBackup=true;cleanup()
      const web=await Grind.systemVoice(lang).catch(()=>null)
      if(stopped)return
      if(!web){options.onFail();return}
      try{alternate=web.speak(text,options)}catch{options.onFail()}
    }
    sound.onended=()=>{cleanup();if(!stopped)options.onEnd()}
    sound.onerror=fallback
    sound.onplaying=()=>{if(!stopped)options.onStart()}
    if(voice==='embedded'){
      const data=state.soundtrack.get(text)
      if(data&&data.startsWith('data:audio/wav;base64,')){
        sound.src=data;sound.playbackRate=options.rate
        sound.play().catch(fallback)
      }else fallback()
    }else fetch('/api/studio/speak',{method:'POST',signal:ctrl.signal,cache:'no-store',
      headers:{'Content-Type':'application/json','X-OpenTutor-Session':document.querySelector('meta[name=ot-session]')?.content||''},body:JSON.stringify({voice,text})})
      .then(r=>{if(!r.ok)throw Error();return r.blob()})
      .then(blob=>{
        if(stopped)return
        url=URL.createObjectURL(blob)
        sound.src=url
        sound.playbackRate=options.rate
        return sound.play()
      }).catch(fallback)
    return ()=>{stopped=true;ctrl.abort();cleanup();alternate?.()}
  }}
}
