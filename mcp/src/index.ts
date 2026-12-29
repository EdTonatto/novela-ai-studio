import {McpServer} from "@modelcontextprotocol/sdk/server/mcp.js";
import {WebStandardStreamableHTTPServerTransport} from "@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js";
import {z} from "zod";
import Ajv from "ajv";
import schema from "../schema/story.json";
import {oauthRoute,oauthAuthorized,oauthChallenge,type OAuthEnv} from "./oauth";
interface Env extends OAuthEnv {WORKER_TOKEN:string}
const validate=new Ajv({allErrors:true,strict:false}).compile(schema);
const json=(body:unknown,status=200)=>Response.json(body,{status,headers:{"Cache-Control":"no-store"}});
async function authorized(req:Request,secret:string|undefined){
 if(!secret || secret.length<32)return false;
 const got=req.headers.get("Authorization")||"";
 const enc=new TextEncoder();
 const a=new Uint8Array(await crypto.subtle.digest("SHA-256",enc.encode(got)));
 const b=new Uint8Array(await crypto.subtle.digest("SHA-256",enc.encode("Bearer "+secret)));
 let diff=0;for(let i=0;i<a.length;i++)diff|=a[i]^b[i];return diff===0;
}
function result(value:unknown){return {content:[{type:"text" as const,text:JSON.stringify(value)}]}}
function error(message:string){return {...result({error:message}),isError:true}}
function server(env:Env){
 const s=new McpServer({name:"novela-ai-studio",version:"0.1.0"});
 s.registerTool("get_story_schema",{description:"Contrato JSON v1 para roteiro e direção criativa. Preencha creative integralmente. Para novelas cinematográficas, escreva creative.scenes[scene_id].cinematic com emotional_intent, setting_detail e shots: pesos relativos, ângulo (-65 a 65 graus), foco, câmera, movimento, atores individuais (posição inicial/final, ação, emoção, energia, look_at). Garanta continuidade espacial entre planos, incluindo poses, reações, cenário e acessórios. O Studio interpreta essa direção tanto no motor Web (principal, procedural local) quanto no Blender. Para modo híbrido marque até 8 planos silenciosos curtos (máximo 5s após ajuste de voz, sem diálogo) com ai_prompt; os demais são locais. Consulte antes de enviar.",inputSchema:{}},async()=>result(schema));
 s.registerTool("submit_story",{description:"Enfileira roteiro completo com creative e direção cinematográfica por plano; preencha cinematic.shots para todas as cenas novas. Opcionalmente revise projeto existente usando target com project_id e revisão atual fornecidos pelo Studio. Não gera vozes nem renderiza. Use request_key único e estável em retries.",inputSchema:{request_key:z.string().min(8).max(128),story:z.record(z.unknown()),target:z.object({project_id:z.string().uuid(),revision:z.number().int().min(1)}).optional()}},async({request_key,story,target})=>{
  if(!validate(story))return error("Roteiro inválido: "+JSON.stringify(validate.errors));
  if(target&&!story.creative)return error("Revisão exige direção criativa completa.");
  const body=JSON.stringify(target?{story,target}:story);if(new TextEncoder().encode(body).length>512000)return error("Roteiro excede 512 KB");
  const existing=await env.DB.prepare("SELECT id,status,story FROM jobs WHERE request_key=?").bind(request_key).first<{id:string;status:string;story:string}>();
  if(existing){if(existing.story!==body)return error("request_key já usada com outro roteiro");return result({id:existing.id,status:existing.status});}
  const id=crypto.randomUUID();
  await env.DB.prepare("INSERT OR IGNORE INTO jobs(id,request_key,story) VALUES(?,?,?)").bind(id,request_key,body).run();
  const row=await env.DB.prepare("SELECT id,status,story FROM jobs WHERE request_key=?").bind(request_key).first<{id:string;status:string;story:string}>();
  if(!row||row.story!==body)return error("request_key já usada com outro roteiro");
  return result({id:row.id,status:row.status});
 });
 s.registerTool("get_story_memory",{description:"Memória de roteiros enviados pelo MCP (até 50), para evitar repetir ideias. Não inclui projetos exclusivamente locais. Consulte antes de criar.",inputSchema:{limit:z.number().int().min(1).max(50).optional()}},async({limit})=>{
  const rows=await env.DB.prepare("SELECT id,story,status,project_id FROM jobs WHERE status IN ('pending','imported') ORDER BY created_at DESC LIMIT ?").bind(limit??20).all<{id:string;story:string;status:string;project_id:string|null}>();
  const entries=rows.results.map(r=>{const data=JSON.parse(r.story);const story=data.target?data.story:data;return {id:r.id,project_id:r.project_id,status:r.status,title:story.title,rule:story.rule,new_rule:story.new_rule,synopsis:story.synopsis};});
  return result({entries,scope:"Roteiros enviados pelo MCP"});
 });
 s.registerTool("get_story_status",{description:"Consulta status de importação de um roteiro.",inputSchema:{id:z.string().uuid()}},async({id})=>{
  const row=await env.DB.prepare("SELECT id,status,project_id,error,updated_at FROM jobs WHERE id=?").bind(id).first();
  return row?result(row):error("Solicitação não encontrada");
 });
 return s;
}
export default {async fetch(req:Request,env:Env):Promise<Response>{
 const path=new URL(req.url).pathname;
 if(path==="/health"&&req.method==="GET")return json({status:"ok",version:"0.1.0"});
 const oauth=await oauthRoute(req,env);if(oauth)return oauth;
 if(path==="/mcp"){
  if(!await oauthAuthorized(req,env))return oauthChallenge(env);
  const s=server(env);
  const transport=new WebStandardStreamableHTTPServerTransport({sessionIdGenerator:undefined,enableJsonResponse:true});
  await s.connect(transport);
  try{return await transport.handleRequest(req)}catch{return json({error:"MCP request failed"},500)}
 }
 if(!path.startsWith("/worker/"))return json({error:"Not found"},404);
 if(!await authorized(req,env.WORKER_TOKEN))return json({error:"Unauthorized"},401);
 if(path==="/worker/jobs"&&req.method==="GET"){
  const rows=await env.DB.prepare("SELECT id,story FROM jobs WHERE status='pending' ORDER BY created_at LIMIT 10").all<{id:string;story:string}>();
  return json({jobs:rows.results.map(r=>{const data=JSON.parse(r.story);return data.target?{id:r.id,...data}:{id:r.id,story:data}})});
 }
 if(path==="/worker/ack"&&req.method==="POST"){
  const shape=z.object({id:z.string().uuid(),status:z.enum(["imported","rejected"]),project_id:z.string().uuid().optional(),error:z.string().max(500).optional()});
  let data;try{data=shape.safeParse(await req.json())}catch{return json({error:"Invalid JSON"},400)}
  if(!data.success)return json({error:"Invalid acknowledgement"},400);
  const j=data.data;if(j.status==="imported"&&!j.project_id)return json({error:"project_id required"},400);
  const current=await env.DB.prepare("SELECT status,project_id FROM jobs WHERE id=?").bind(j.id).first<{status:string;project_id:string|null}>();
  if(!current)return json({error:"Not found"},404);
  if(current.status!=="pending")return current.status===j.status&&current.project_id===(j.project_id??null)?json({ok:true}):json({error:"Already acknowledged"},409);
  const update=await env.DB.prepare("UPDATE jobs SET status=?,project_id=?,error=?,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND status='pending'").bind(j.status,j.project_id??null,j.error??null,j.id).run();
  return update.meta.changes===1?json({ok:true}):json({error:"Concurrent acknowledgement"},409);
 }
 return json({error:"Not found"},404);
}};

