// Rebuild the local classroom bundle from the pinned MIT code. No DSH account/runtime needed.
import {build} from 'esbuild'
import {readFileSync, copyFileSync, writeFileSync, mkdirSync} from 'node:fs'
import {resolve, join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {execFileSync} from 'node:child_process'
process.chdir(fileURLToPath(new URL('.', import.meta.url)))
const rev = '19899649ffbdd9bc1f165e1723f4f9cca903969b'
if (!process.argv[2]) throw Error('npm run build -- <path to dsh-Grind checkout>')
const repo = resolve(process.argv[2])
if(execFileSync('git',['-C',repo,'rev-parse','HEAD'],{encoding:'utf8'}).trim()!==rev) throw Error('Expected dsh-Grind '+rev)
const dir=resolve('../static')
const result=await build({
  entryPoints:['grind.tsx'], bundle:true, platform:'browser', format:'iife', globalName:'Grind',
  loader:{'.woff2':'empty'}, jsx:'automatic', target:'es2022', outfile:join(dir,'grind.js'), minify:true, metafile:true,
  define:{'process.env.NODE_ENV':'"production"'}, nodePaths:[resolve('node_modules')],
  alias:{'grind':join(repo,'src')}, legalComments:'inline',
  banner:{js:'/*! DSH-Grind (c) 2026 SenmuuuuW, MIT. See licenses/DSH-Grind.txt and licenses/third-party.txt */'},
  plugins:[{name:'local-only', setup(builder){
    // Host-only portraits are separately licensed. Use the project's vector fallback scenes.
    builder.onResolve({filter:/\.woff2$/},()=>({path:'empty',namespace:'systemfonts'}))
    builder.onLoad({filter:/.*/,namespace:'systemfonts'},()=>({contents:'export default null'}))
    builder.onResolve({filter:/cloud-voice\.js$/},()=>({path:'voice',namespace:'local'}))
    builder.onResolve({filter:/\/ui\/tutor\.js$/},()=>({path:'portrait',namespace:'local'}))
    builder.onLoad({filter:/.*/,namespace:'local'},()=>({contents:
      'export const cloudVoice=()=>null, TutorFace=()=>null, TutorReaction=()=>null, TutorPose=()=>null;'}))
  }}]
})
const paths=Object.entries(result.metafile.outputs).flatMap(([,o])=>Object.entries(o.inputs).filter(([,i])=>i.bytesInOutput>0).map(([k])=>k))
if(paths.some(p=>/\.(webp|png|jpg|woff2?)$|cloud-voice\.ts/.test(p))) throw Error('Unexpected asset '+paths.filter(p=>/\.(webp|png|jpg|woff2?)$|cloud-voice\.ts/.test(p)))
const licenses=join(dir,'licenses')
mkdirSync(licenses,{recursive:true})
copyFileSync(join(repo,'LICENSE'),join(licenses,'DSH-Grind.txt'))
writeFileSync(join(licenses,'third-party.txt'),['react','react-dom','scheduler','lucide','katex','zod'].map(pkg=>
  pkg+' '+JSON.parse(readFileSync('node_modules/'+pkg+'/package.json','utf8')).version+'\n'+readFileSync('node_modules/'+pkg+'/LICENSE','utf8')).join('\n\n'))
console.log('Grind bundle ready:',paths.length,'modules. Source',rev)
await import('./standalone.mjs')
