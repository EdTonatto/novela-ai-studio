import {useEffect,useState} from "react";
type Profile={body:string;skin:string;hair:string;shirt:string;pants:string;hairstyle:string};
type Direction={location:string;action:string;camera:string;mood:string;cast:string[];props:string[]};
type Scene={id:string;stage:string;location:string;visual_direction:string;frame_start:number;frame_end:number;duration_ms:number;direction:Direction};
type Character={id:string;name:string;role:string;visual:string;profile:Profile};
type Plan={plan_id:string;revision:number;version:number;characters:Character[];scenes:Scene[];fps:number;frame_end:number;duration_ms:number;warnings:string[]};
type Job={id:string;kind:"preview"|"blend"|"scene"|"movie";scene_id:string|null;quality:string;status:string;plan_id:string;error:string|null;progress:number|null};
type Props={project:{id:string};api:(path:string,opts?:RequestInit)=>Promise<any>;baseUrl:string;blender:boolean};
const stage:Record<string,string>={rule:"Regra",example:"Exemplo",problem:"Problema",attempt:"Tentativa",twist:"Reviravolta",ending:"Final"};
const locations:Record<string,string>={street:"Rua",park:"Parque",school:"Escola",hospital:"Hospital",home:"Casa",mansion:"Mansão",room:"Interior"};
const actions:Record<string,string>={idle:"Repouso",talk:"Gestos de fala",wave:"Acenar",walk:"Andar",sad:"Tristeza",celebrate:"Celebrar",hug:"Abraço gestual"};
const cameras:Record<string,string>={auto:"Automática · cortes",wide:"Aberta",medium:"Média",close:"Close"};
const moods:Record<string,string>={day:"Dia suave",cool:"Fria",warm:"Quente",dramatic:"Dramática"};
const propNames:Record<string,string>={coin:"Moedas",gift:"Presente",teddy:"Ursinho",lemonade:"Limonada",dog:"Cachorrinho",books:"Livros"};
const states:Record<string,string>={queued:"Na fila",running:"Renderizando",ready:"Pronto",failed:"Falhou",cancelled:"Cancelado",interrupted:"Interrompido"};
const kinds:Record<string,string>={preview:"Imagem",blend:"Projeto Blender",scene:"Vídeo da cena",movie:"Filme visual"};
export default function VisualPanel({project,api,baseUrl,blender}:Props){
 const path="/projects/"+project.id+"/visual";
 const [plan,setPlan]=useState<Plan|null>(null),[profiles,setProfiles]=useState<Record<string,Profile>>({}),[directions,setDirections]=useState<Record<string,Direction>>({}),[jobs,setJobs]=useState<Job[]>([]),[char,setChar]=useState(""),[scene,setScene]=useState(""),[quality,setQuality]=useState("draft"),[busy,setBusy]=useState(""),[dirty,setDirty]=useState(false),[error,setError]=useState(""),[preview,setPreview]=useState<Job|null>(null);
 const running=jobs.some(j=>j.status==="queued"||j.status==="running");
 const selected=plan?.scenes.find(s=>s.id===scene);
 const p=profiles[char];const d=directions[scene];
 const artifact=(j:Job,k:string)=>baseUrl+"/api"+path+"/jobs/"+j.id+"/artifact/"+k;
 function apply(v:Plan){setPlan(v);setProfiles(Object.fromEntries(v.characters.map(c=>[c.id,c.profile])));setDirections(Object.fromEntries(v.scenes.map(s=>[s.id,s.direction])));setChar(old=>v.characters.some(c=>c.id===old)?old:v.characters[0]?.id||"");setScene(old=>v.scenes.some(s=>s.id===old)?old:v.scenes[0]?.id||"");setDirty(false);setPreview(null)}
 async function run(label:string,fn:()=>Promise<void>){setBusy(label);setError("");try{await fn()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy("")}}
 async function refreshJobs(){const list=await api(path+"/jobs");setJobs(list)}
 async function reload(){return run("Carregando direção…",async()=>{apply(await api(path));await refreshJobs()})}
 useEffect(()=>{void reload();const timer=setInterval(()=>refreshJobs().catch(()=>{}),2000);return()=>clearInterval(timer)},[project.id]);
 useEffect(()=>{if(plan&&!dirty){const j=jobs.find(j=>j.kind==="preview"&&j.status==="ready"&&j.scene_id===scene&&j.plan_id===plan.plan_id);setPreview(j||null)}},[jobs,scene,plan,dirty]);
 function editProfile(key:keyof Profile,v:string){setProfiles({...profiles,[char]:{...p,[key]:v}});setDirty(true)}
 function editDirection<K extends keyof Direction>(key:K,v:Direction[K]){setDirections({...directions,[scene]:{...d,[key]:v}});setDirty(true)}
 function save(){if(!plan)return;return run("Salvando direção…",async()=>{apply(await api(path+"/settings",{method:"PUT",body:JSON.stringify({revision:plan.revision,version:plan.version,settings:{characters:profiles,scenes:directions}})}));await refreshJobs()})}
 function start(kind:Job["kind"]){if(!plan)return;return run("Iniciando Blender…",async()=>{await api(path+"/jobs",{method:"POST",body:JSON.stringify({plan_id:plan.plan_id,kind,quality,scene_id:kind==="preview"||kind==="scene"?scene:null})});await refreshJobs()})}
 function cancel(j:Job){return run("Cancelando…",async()=>{await api(path+"/jobs/"+j.id+"/cancel",{method:"POST"});await refreshJobs()})}
 function select(label:string,value:string,map:Record<string,string>,onChange:(v:string)=>void){return <label>{label}<select disabled={!!busy} value={value} onChange={e=>onChange(e.target.value)}>{Object.entries(map).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>}
 const toggle=(v:string,items:string[],max:number,fn:(x:string[])=>void)=>{if(items.includes(v))fn(items.filter(x=>x!==v));else if(items.length<max)fn([...items,v])};
 return <div className="visual-page">
 <section className="panel"><div className="voice-heading"><h2>Direção visual · Blender local</h2><span className="tag">{blender?"Blender detectado":"Blender não encontrado"}</span></div><p className="muted">Estilo blocado original · render procedural. Prévia PNG e vídeo sem áudio; narração/legendas continuam na Timeline.</p>{busy&&<p role="status">{busy}</p>}{error&&<div className="alert" role="alert">{error}</div>}{dirty&&<div className="notice">Alterações ainda não salvas. <button className="primary" onClick={()=>void save()} disabled={!!busy}>Salvar direção</button></div>}<button disabled={!!busy} onClick={()=>void reload()}>Recarregar direção</button>
 {plan&&<><div className="timeline-stats"><div><small>Cenas</small><strong>{plan.scenes.length}</strong></div><div><small>Personagens</small><strong>{plan.characters.length}</strong></div><div><small>Frames</small><strong>{plan.frame_end}</strong><small>{plan.fps} fps</small></div><div><small>Tempo visual</small><strong>{(plan.duration_ms/1000).toFixed(1)}s</strong></div></div>{plan.warnings.length>0&&<details><summary>Avisos da timeline ({plan.warnings.length})</summary><ul>{plan.warnings.map((w,i)=><li key={i}>{w}</li>)}</ul></details>}</>}
 </section>
 {plan&&<><section className="panel"><h2>Elenco e identidade visual</h2><div className="voice-fields">{select("Personagem",char,Object.fromEntries(plan.characters.map(c=>[c.id,c.name])),setChar)}</div>
 {p&&<><p className="muted">{plan.characters.find(c=>c.id===char)?.visual}</p><div className="voice-fields">{select("Proporção",p.body,{child:"Criança",adult:"Adulto"},v=>editProfile("body",v))}{select("Cabelo",p.hairstyle,{short:"Curto",long:"Longo",curly:"Cacheado"},v=>editProfile("hairstyle",v))}</div><div className="visual-colors">{(["skin","hair","shirt","pants"] as const).map((k,i)=><label key={k}>{["Pele","Cabelo","Camiseta","Calça"][i]}<input type="color" value={p[k]} onChange={e=>editProfile(k,e.target.value)}/><small>{p[k]}</small></label>)}</div></>}
 </section>
 <section className="panel"><h2>Storyboard 3D</h2><div className="timeline-scene-list">{plan.scenes.map(s=><button key={s.id} className={s.id===scene?"active":""} onClick={()=>setScene(s.id)}><strong>{stage[s.stage]}</strong><small>{s.location} · {(s.duration_ms/1000).toFixed(1)}s</small></button>)}</div>
 {selected&&d&&<><div className="visual-editor"><div className="visual-preview">{preview?<img src={artifact(preview,"preview")} alt="Prévia renderizada pelo Blender"/>:<div className="visual-empty"><span>9:16</span><p>Renderize uma prévia desta cena.</p></div>}</div><div className="visual-controls"><h3>{stage[selected.stage]} · {selected.location}</h3><p className="muted">{selected.visual_direction}</p><div className="voice-fields">{select("Cenário",d.location,locations,v=>editDirection("location",v))}{select("Ação",d.action,actions,v=>editDirection("action",v))}{select("Câmera",d.camera,cameras,v=>editDirection("camera",v))}{select("Iluminação",d.mood,moods,v=>editDirection("mood",v))}</div>
 <h4>Elenco (até 4)</h4><div className="visual-pills">{plan.characters.map(c=><button key={c.id} className={d.cast.includes(c.id)?"active":""} onClick={()=>toggle(c.id,d.cast,4,v=>editDirection("cast",v))}>{c.name}</button>)}</div>
 <h4>Objetos (até 4)</h4><div className="visual-pills">{Object.entries(propNames).map(([k,v])=><button key={k} className={d.props.includes(k)?"active":""} onClick={()=>toggle(k,d.props,4,x=>editDirection("props",x))}>{v}</button>)}</div>
 <div className="voice-fields">{select("Qualidade",quality,{draft:"Rascunho · 360×640",standard:"Padrão · 720×1280",full:"Full HD · 1080×1920"},setQuality)}</div><div className="toolbar"><button className="primary" disabled={!!busy||running||dirty||!blender} onClick={()=>void start("preview")}>Renderizar prévia</button><button disabled={!!busy||running||dirty||!blender} onClick={()=>void start("scene")}>Renderizar cena</button></div></div></div></>}
 </section>
 <section className="panel"><h2>Renderização local</h2><p className="muted">O vídeo visual não inclui narração nem legendas. A renderização completa pode demorar muito, especialmente em Full HD. Use a prévia antes de iniciar.</p><div className="toolbar"><button disabled={!!busy||running||dirty||!blender||!plan.scenes.length} onClick={()=>void start("blend")}>Gerar projeto .blend</button><button className="primary" disabled={!!busy||running||dirty||!blender||!plan.scenes.length||plan.duration_ms>180000} onClick={()=>void start("movie")}>Renderizar filme visual</button></div>
 {jobs.length===0?<p className="muted">Nenhum trabalho ainda.</p>:jobs.map(j=><article className="voice-line" key={j.id}><div className="voice-heading"><strong>{kinds[j.kind]} {j.scene_id||""} · {j.quality}</strong><span className="tag">{states[j.status]||j.status}{j.plan_id!==plan.plan_id?" · versão anterior":""}</span></div>{j.progress!==null&&j.status==="running"&&<progress value={j.progress} max={100} aria-label="Progresso do render"/>}{j.error&&<p className="alert">{j.error}</p>}
 <div className="toolbar">{(j.status==="queued"||j.status==="running")&&<button disabled={!!busy} onClick={()=>void cancel(j)}>Cancelar</button>}{j.status==="ready"&&<a className="button secondary" href={artifact(j,j.kind)} download={j.kind==="preview"?"preview.png":j.kind==="blend"?"visual.blend":j.kind+".mp4"} target="_blank" rel="noreferrer">Abrir arquivo</a>}<a className="button secondary" href={artifact(j,"log")} target="_blank" rel="noreferrer">Log</a></div>{j.status==="ready"&&(j.kind==="scene"||j.kind==="movie")&&<video controls preload="none" src={artifact(j,j.kind)} className="visual-video"/>}</article>)}
 </section></>}
 </div>
}
