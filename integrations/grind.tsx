// dsh-Grind · standalone mounting points, no remote services or evaluation of user code.
import {createRoot} from 'react-dom/client'
import {Experiment} from 'grind/client/lecture/physics/lab.tsx'
import {LAB_STYLES} from 'grind/client/lecture/physics/styles-lab.ts'
import {MODELS,modelOf,settings,studies} from 'grind/model/lecture/physics/registry.ts'
import {subjects} from 'grind/model/lecture/labs/catalog.ts'
import {selectModels} from 'grind/model/lecture/physics/choose.ts'
import {models as computer} from 'grind/model/lecture/labs/computer.ts'
import {models as ai} from 'grind/model/lecture/labs/ai.ts'
import {models as math} from 'grind/model/lecture/labs/math.ts'
import {models as statistics} from 'grind/model/lecture/labs/statistics.ts'
import {models as logic} from 'grind/model/lecture/labs/logic.ts'
import {models as biology} from 'grind/model/lecture/labs/biology.ts'
import {models as chemistry} from 'grind/model/lecture/labs/chemistry.ts'
import {models as geo} from 'grind/model/lecture/labs/geo.ts'
import {models as economics} from 'grind/model/lecture/labs/economics.ts'
import {models as language} from 'grind/model/lecture/labs/language.ts'
import {models as history} from 'grind/model/lecture/labs/history.ts'
import {models as music} from 'grind/model/lecture/labs/music.ts'
import {readText} from 'grind/client/lecture/circle/words.ts'
import {readThings} from 'grind/client/lecture/circle/spots.ts'
import {regionOf,inkPath,loopAround} from 'grind/client/lecture/circle/shape.ts'
import {circleZh} from 'grind/client/lecture/circle-text.ts'
import {systemVoice,silentVoice,listVoices,warmVoices} from 'grind/client/lecture/voice.ts'
import {sentencesOf,speechMs} from 'grind/model/lecture/timing.ts'
import {tex} from 'grind/client/ui/tex.ts'
import {createIcons,BookOpen,BookOpenCheck,LibraryBig,GraduationCap,Settings2,Settings,House,ChartNoAxesColumn,Brain,Clock,Clock3,
  Layers,NotebookPen,NotebookTabs,FolderOpen,MonitorPlay,FileText,FileUp,FilePlus,CloudUpload,Upload,Plus,ArrowUp,ArrowUpRight,
  ArrowRight,ArrowLeft,ChevronDown,ChevronUp,ChevronRight,ChevronLeft,ChevronsRight,Ellipsis,Square,SquarePen,PanelLeft,
  PanelRight,Trash2,Star,Minus,Maximize,Minimize,Play,Pause,SkipForward,SkipBack,RefreshCw,Check,CheckCheck,
  CheckCircle2,Sparkles,Send,Hand,MessageCircle,MessagesSquare,Lightbulb,AlignLeft,File,Focus,RectangleEllipsis,
  Presentation,FlaskConical,Atom,Code2,Network,AudioLines,Mic,Volume2,VolumeX,Headphones,Languages,GraduationCap as Cap,
  BookMarked,Eye,EyeOff,HelpCircle,Search,Lasso,PenLine,PencilLine,PenTool,Eraser,Sigma,ChartSpline,Compass,Shapes,
  Timer,RotateCcw,Download,Clipboard,Copy,Menu,X,PlusCircle,Link2,Plug,Unplug,Orbit,Cpu,ExternalLink,WifiOff,HardDrive,ShieldCheck,Lock,
  List,ClipboardList,Target,SquareStack,Boxes,Book,UserRound,MousePointer2,Bookmark,Shuffle,Notebook,TrendingUp,
  CheckCircle,AlertCircle,Info,Server,Radio,Globe,LoaderCircle,TextCursorInput,FileCheck2,Monitor,Cloud,
  SquareArrowOutUpRight,ArrowDown,ArrowDownToLine,LayoutGrid,PanelLeftClose,PanelLeftOpen,Dot,CalendarDays,History,Expand,Contrast,FileImage,Keyboard,RotateCw,
  ListChecks,ScanText,ScanLine,Gauge,Paperclip,ChartPie,SlidersHorizontal,Save,Quote,BookOpenText,MessageSquareText,Repeat2,
  Undo2,Redo2,Highlighter,PanelTop,Braces,ChevronsLeft,FileStack,Image,FileQuestion,Database,Palette,Sparkle} from 'lucide'
export {inkPath,loopAround,systemVoice,silentVoice,listVoices,warmVoices,sentencesOf,speechMs,tex,selectModels}
const sets={'计算机':computer,'人工智能':ai,'数学':math,'统计':statistics,'物理':MODELS,'逻辑':logic,'经济':economics,
  '化学':chemistry,'生物':biology,'地理与天文':geo,'语言':language,'历史':history,'音乐':music}
export const labs=Object.entries(sets).flatMap(([group,items])=>Object.keys(items).map(name=>{
  const spec=modelOf(name)!
  const study=studies[name]??subjects[name]?.study
  return {name,group,title:spec.title,en:spec.en,question:study?.why||subjects[name]?.hint?.[0]||''}
}))
const styles=document.createElement('style')
styles.textContent=LAB_STYLES
document.head.append(styles)
export function mountLab(el: HTMLElement, name:string, autoplay=false){
  const spec=modelOf(name)
  if(!spec)throw Error('未找到实验')
  const root=createRoot(el)
  const initial=settings(spec,{type:'physics',model:name,id:'activity'})
  root.render(<Experiment name={name} spec={spec} zh initial={initial} clock={0} autoplay={autoplay} />)
  return ()=>root.unmount()
}
export function circle(el:HTMLElement, dots:{x:number;y:number}[]){
  const area=regionOf(dots)
  const found=readText(el,area,circleZh.spots) || readThings(el,area,circleZh.spots)
  return {kind:area.kind,box:area.box,text:found?.words||'',within:found?.within||''}
}
const icons={BookOpen,BookOpenCheck,LibraryBig,GraduationCap,Settings2,Settings,House,ChartNoAxesColumn,Brain,Clock,Clock3,
  Layers,NotebookPen,NotebookTabs,FolderOpen,MonitorPlay,FileText,FileUp,FilePlus,CloudUpload,Upload,Plus,ArrowUp,ArrowUpRight,
  ArrowRight,ArrowLeft,ChevronDown,ChevronUp,ChevronRight,ChevronLeft,ChevronsRight,Ellipsis,Square,SquarePen,PanelLeft,
  PanelRight,Trash2,Star,Minus,Maximize,Minimize,Play,Pause,SkipForward,SkipBack,RefreshCw,Check,CheckCheck,
  CheckCircle2,Sparkles,Send,Hand,MessageCircle,MessagesSquare,Lightbulb,AlignLeft,File,Focus,RectangleEllipsis,
  Presentation,FlaskConical,Atom,Code2,Network,AudioLines,Mic,Volume2,VolumeX,Headphones,Languages,Cap,
  BookMarked,Eye,EyeOff,HelpCircle,Search,Lasso,PenLine,PencilLine,PenTool,Eraser,Sigma,ChartSpline,Compass,Shapes,
  Timer,RotateCcw,Download,Clipboard,Copy,Menu,X,PlusCircle,Link2,Plug,Unplug,Orbit,Cpu,ExternalLink,WifiOff,HardDrive,ShieldCheck,Lock,
  List,ClipboardList,Target,SquareStack,Boxes,Book,UserRound,MousePointer2,Bookmark,Shuffle,Notebook,TrendingUp,
  CheckCircle,AlertCircle,Info,Server,Radio,Globe,LoaderCircle,TextCursorInput,FileCheck2,Monitor,Cloud,
  SquareArrowOutUpRight,ArrowDown,ArrowDownToLine,LayoutGrid,PanelLeftClose,PanelLeftOpen,Dot,CalendarDays,History,Expand,Contrast,FileImage,Keyboard,RotateCw,
  ListChecks,ScanText,ScanLine,Gauge,Paperclip,ChartPie,SlidersHorizontal,Save,Quote,BookOpenText,MessageSquareText,Repeat2,
  Undo2,Redo2,Highlighter,PanelTop,Braces,ChevronsLeft,FileStack,Image,FileQuestion,Database,Palette,Sparkle}
export function paint(){createIcons({icons,attrs:{'stroke-width':1.85,'aria-hidden':'true'}})}
