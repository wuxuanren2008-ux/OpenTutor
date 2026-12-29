import {build} from 'esbuild'
import {copyFileSync} from 'node:fs'
import {fileURLToPath} from 'node:url'

process.chdir(fileURLToPath(new URL('.',import.meta.url)))
copyFileSync('../LICENSE','../static/licenses/OpenTutor.txt')
await build({
  entryPoints:['../static/standalone-entry.js'],outfile:'../static/standalone.js',
  bundle:true,platform:'browser',target:'es2022',format:'iife',legalComments:'inline',minify:true
})
