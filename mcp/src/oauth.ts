// Single-owner OAuth authorization server for the private Novela MCP.
// Opaque credentials are stored only as SHA-256 digests; all grant transitions
// use conditional updates so codes and refresh tokens cannot be reused.
export interface OAuthEnv {
  DB: D1Database;
  OAUTH_ISSUER: string;
  OAUTH_OWNER_SECRET?: string;
}
const scope = "novela:stories";
const accessSeconds = 3600;
const refreshSeconds = 30 * 86400;
const now = () => Math.floor(Date.now() / 1000);
const b64 = (data: Uint8Array) => btoa(String.fromCharCode(...data)).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
const random = () => b64(crypto.getRandomValues(new Uint8Array(32)));
const hash = async (s: string) => b64(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s))));
function equal(a:string,b:string) {
  if(a.length!==b.length)return false;
  let diff=0;for(let i=0;i<a.length;i++)diff|=a.charCodeAt(i)^b.charCodeAt(i);return diff===0;
}
const json=(data:unknown,status=200,extra:Record<string,string>={})=>Response.json(data,{status,headers:{"Cache-Control":"no-store","Pragma":"no-cache",...extra}});
const fail=(error:string,status=400)=>json({error},status);
const issuer=(env:OAuthEnv)=>env.OAUTH_ISSUER.replace(/\/$/,"");
const resource=(env:OAuthEnv)=>issuer(env)+"/mcp";
const metadata=(env:OAuthEnv)=>issuer(env)+"/.well-known/oauth-protected-resource/mcp";
const configured=(env:OAuthEnv)=>typeof env.OAUTH_OWNER_SECRET==="string"&&env.OAUTH_OWNER_SECRET.length>=32;
const ownerKey=(env:OAuthEnv)=>hash("novela-owner:"+env.OAUTH_OWNER_SECRET);
const tokenPattern=/^[A-Za-z0-9_-]{43}$/;
const verifierPattern=/^[A-Za-z0-9._~-]{43,128}$/;
type Client={id:string;redirects:string;auth_method:string;secret_hash:string|null};
type Grant={id:string;client_id:string;redirect_uri:string;challenge:string;resource:string;scope:string;owner_key:string;code_hash:string|null;code_exp:number;access_hash:string|null;access_exp:number|null;refresh_hash:string|null;refresh_exp:number|null};
function redirectAllowed(s:unknown):s is string {
  if(typeof s!=="string"||s.length>300)return false;
  return /^https:\/\/chatgpt\.com\/(?:connector_platform_oauth_redirect|connector\/oauth\/[A-Za-z0-9_-]{1,160})$/.test(s);
}
const getClient=(env:OAuthEnv,id:string)=>env.DB.prepare("SELECT * FROM oauth_clients WHERE id=?").bind(id).first<Client>();
const validResource=(p:URLSearchParams,env:OAuthEnv)=>!p.has("resource")||p.get("resource")===resource(env);
const validScope=(p:URLSearchParams)=>!p.get("scope")||p.get("scope")===scope;
const duplicate=(p:URLSearchParams)=>[...p.keys()].some(k=>p.getAll(k).length!==1);
async function form(req:Request):Promise<URLSearchParams|null>{
  if(!req.headers.get("content-type")?.toLowerCase().startsWith("application/x-www-form-urlencoded"))return null;
  const raw=await req.text();if(raw.length>8192)return null;
  const p=new URLSearchParams(raw);return duplicate(p)?null:p;
}
const htmlEscape=(s:string)=>s.replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]!));
function authorizePage(p:URLSearchParams,message="",status=200){
  const hidden=[...p].filter(([k])=>["client_id","redirect_uri","response_type","code_challenge","code_challenge_method","state","resource","scope"].includes(k)).map(([k,v])=>`<input type="hidden" name="${htmlEscape(k)}" value="${htmlEscape(v)}">`).join("");
  return new Response(`<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Autorizar Novela AI</title><style>body{font:16px system-ui;background:#14121f;color:#eee;margin:0;padding:24px}main{max-width:440px;margin:10vh auto;background:#242032;padding:28px;border-radius:16px}input,button{box-sizing:border-box;width:100%;padding:12px;margin:10px 0;font:inherit;border-radius:8px}button{background:#a28bf9;color:#171228;border:0;cursor:pointer}p{line-height:1.5}</style><main><h1>Conectar ao Novela AI</h1><p>Autorize o ChatGPT a consultar o contrato de roteiros, enviar histórias e consultar o status de importação. Nenhuma produção paga é iniciada.</p><p>${htmlEscape(message)}</p><form method="post" action="/oauth/authorize">${hidden}<label for="secret">Chave privada de autorização</label><input id="secret" type="password" name="owner_secret" autocomplete="off" required maxlength="512"><button type="submit" name="decision" value="allow">Autorizar ChatGPT</button><button type="submit" name="decision" value="deny" formnovalidate>Cancelar</button></form></main></html>`,{status,headers:{"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store","Referrer-Policy":"same-origin","X-Frame-Options":"DENY","Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; form-action 'self' https://chatgpt.com; frame-ancestors 'none'; base-uri 'none'"}});
}
async function register(req:Request,env:OAuthEnv){
  let input:any;try{const raw=await req.text();if(raw.length>8192)return fail("invalid_client_metadata");input=JSON.parse(raw)}catch{return fail("invalid_client_metadata")}
  if(!input||!Array.isArray(input.redirect_uris)||input.redirect_uris.length<1||input.redirect_uris.length>5||!input.redirect_uris.every(redirectAllowed))return fail("invalid_redirect_uri");
  const auth=input.token_endpoint_auth_method??"client_secret_basic";
  if(!["none","client_secret_post","client_secret_basic"].includes(auth))return fail("invalid_client_metadata");
  if(input.grant_types&&(!Array.isArray(input.grant_types)||input.grant_types.some((g:unknown)=>g!=="authorization_code"&&g!=="refresh_token")))return fail("invalid_client_metadata");
  if(input.response_types&&(!Array.isArray(input.response_types)||input.response_types.some((g:unknown)=>g!=="code")))return fail("invalid_client_metadata");
  const t=now(),bucket=await hash("registration:"+(req.headers.get("CF-Connecting-IP")||"unknown")+":"+Math.floor(t/3600));
  // Cloudflare supplies the connecting address. Store a short-lived digest only.
  await env.DB.prepare("DELETE FROM oauth_registration_limits WHERE expires_at<=?").bind(t).run();
  const limited=await env.DB.prepare("INSERT INTO oauth_registration_limits(bucket,attempts,expires_at) VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1 WHERE attempts<20").bind(bucket,t+3600).run();
  if(limited.meta.changes!==1)return fail("temporarily_unavailable",429);
  await env.DB.prepare("DELETE FROM oauth_grants WHERE (code_hash IS NOT NULL AND code_exp<=?) OR (code_hash IS NULL AND refresh_exp<=?)").bind(t,t).run();
  await env.DB.prepare("DELETE FROM oauth_clients WHERE created_at<? AND NOT EXISTS (SELECT 1 FROM oauth_grants WHERE client_id=oauth_clients.id)").bind(t-30*86400).run();
  const id=random(),secret=auth==="none"?null:random(),redirects=[...new Set<string>(input.redirect_uris)];
  // A personal service only needs a small number of clients. Bound public registration storage.
  const inserted=await env.DB.prepare("INSERT INTO oauth_clients(id,redirects,auth_method,secret_hash,created_at) SELECT ?,?,?,?,? WHERE (SELECT COUNT(*) FROM oauth_clients)<1000").bind(id,JSON.stringify(redirects),auth,secret?await hash(secret):null,now()).run();
  if(inserted.meta.changes!==1)return fail("temporarily_unavailable",503);
  return json({client_id:id,client_id_issued_at:now(),...(secret?{client_secret:secret,client_secret_expires_at:0}:{}),redirect_uris:redirects,token_endpoint_auth_method:auth,grant_types:["authorization_code","refresh_token"],response_types:["code"],scope},201);
}
async function authorize(req:Request,env:OAuthEnv){
 const p=req.method==="GET"?new URL(req.url).searchParams:await form(req);
 if(!p||duplicate(p))return fail("invalid_request");
 const id=p.get("client_id")||"",redirect=p.get("redirect_uri")||"",challenge=p.get("code_challenge")||"";
 const client=tokenPattern.test(id)?await getClient(env,id):null;
 if(!client||!redirectAllowed(redirect)||!JSON.parse(client.redirects).includes(redirect))return fail("invalid_request");
 if(p.get("response_type")!=="code"||p.get("code_challenge_method")!=="S256"||!tokenPattern.test(challenge)||!validResource(p,env)||!validScope(p)||(p.get("state")?.length??0)>1024)return fail("invalid_request");
 if(req.method==="GET")return authorizePage(p);
 // Chromium may serialize Origin as "null" for a form navigation under a
 // restrictive referrer policy. Fetch Metadata proves a same-origin browser
 // submission in that case; cross-site or opaque foreign forms stay blocked.
 const origin=req.headers.get("Origin"),site=req.headers.get("Sec-Fetch-Site");
 if((site&&site!=="same-origin"&&site!=="none")||(origin&&origin!==issuer(env)&&!(origin==="null"&&site==="same-origin")))
  return fail("invalid_request",403);
 const dest=new URL(redirect);if(p.has("state"))dest.searchParams.set("state",p.get("state")!);
 if(p.get("decision")==="deny"){dest.searchParams.set("error","access_denied");return new Response(null,{status:303,headers:{Location:dest.href,"Cache-Control":"no-store","Referrer-Policy":"no-referrer"}})}
 if(p.get("decision")!=="allow"||!equal(await hash("novela-owner:"+(p.get("owner_secret")||"")),await ownerKey(env)))return authorizePage(p,"Chave incorreta. Tente novamente.",403);
 const code=random();
 await env.DB.prepare("INSERT INTO oauth_grants(id,client_id,redirect_uri,challenge,resource,scope,owner_key,code_hash,code_exp) VALUES(?,?,?,?,?,?,?,?,?)").bind(random(),id,redirect,challenge,resource(env),scope,await ownerKey(env),await hash(code),now()+300).run();
 dest.searchParams.set("code",code);
 return new Response(null,{status:303,headers:{Location:dest.href,"Cache-Control":"no-store","Referrer-Policy":"no-referrer"}});
}
async function authenticateClient(req:Request,p:URLSearchParams,env:OAuthEnv){
 let id=p.get("client_id")||"",secret=p.get("client_secret")||"",method=p.has("client_secret")?"client_secret_post":"none";
 const header=req.headers.get("Authorization");
 if(header){
   if(!header.startsWith("Basic ")||p.has("client_secret"))return null;
   try{const raw=atob(header.slice(6)),colon=raw.indexOf(":");if(colon<0)return null;const basicId=decodeURIComponent(raw.slice(0,colon));if(id&&id!==basicId)return null;id=basicId;secret=decodeURIComponent(raw.slice(colon+1));method="client_secret_basic"}catch{return null}
 }
 if(!tokenPattern.test(id))return null;
 const client=await getClient(env,id);
 if(!client||client.auth_method!==method)return null;
 if(method!=="none"&&(!client.secret_hash||!equal(await hash(secret),client.secret_hash)))return null;
 return client;
}
async function token(req:Request,env:OAuthEnv){
 const p=await form(req);if(!p)return fail("invalid_request");
 const client=await authenticateClient(req,p,env);if(!client)return fail("invalid_client",401);
 if(!validResource(p,env)||!validScope(p))return fail("invalid_target");
 const type=p.get("grant_type"),isCode=type==="authorization_code";
 if(!isCode&&type!=="refresh_token")return fail("unsupported_grant_type");
 const credential=p.get(isCode?"code":"refresh_token")||"";
 if(!tokenPattern.test(credential))return fail("invalid_grant");
 const digest=await hash(credential),key=await ownerKey(env);
 const g=await env.DB.prepare(isCode?"SELECT * FROM oauth_grants WHERE code_hash=?":"SELECT * FROM oauth_grants WHERE refresh_hash=?").bind(digest).first<Grant>();
 if(!g||g.client_id!==client.id||g.resource!==resource(env)||g.scope!==scope||g.owner_key!==key)return fail("invalid_grant");
 const t=now();
 if(isCode){
   const verifier=p.get("code_verifier")||"";
   if(g.code_exp<=t||p.get("redirect_uri")!==g.redirect_uri||!verifierPattern.test(verifier)||!equal(await hash(verifier),g.challenge))return fail("invalid_grant");
 }else if(!g.refresh_exp||g.refresh_exp<=t)return fail("invalid_grant");
 const access=random(),refresh=random();
 const upd=await env.DB.prepare(isCode?
  "UPDATE oauth_grants SET code_hash=NULL,access_hash=?,access_exp=?,refresh_hash=?,refresh_exp=? WHERE id=? AND code_hash=? AND code_exp>?":
  "UPDATE oauth_grants SET code_hash=NULL,access_hash=?,access_exp=?,refresh_hash=?,refresh_exp=? WHERE id=? AND refresh_hash=? AND refresh_exp>?")
  .bind(await hash(access),t+accessSeconds,await hash(refresh),t+refreshSeconds,g.id,digest,t).run();
 if(upd.meta.changes!==1)return fail("invalid_grant");
 return json({access_token:access,token_type:"Bearer",expires_in:accessSeconds,refresh_token:refresh,scope});
}
async function revoke(req:Request,env:OAuthEnv){
 const p=await form(req);if(!p)return fail("invalid_request");
 const client=await authenticateClient(req,p,env);if(!client)return fail("invalid_client",401);
 const v=p.get("token")||"";if(tokenPattern.test(v)){
  const digest=await hash(v);
  await env.DB.prepare("DELETE FROM oauth_grants WHERE client_id=? AND (access_hash=? OR refresh_hash=?)").bind(client.id,digest,digest).run();
 }
 return new Response(null,{status:200,headers:{"Cache-Control":"no-store"}});
}
export async function oauthRoute(req:Request,env:OAuthEnv):Promise<Response|null>{
 const path=new URL(req.url).pathname,base=issuer(env);
 if(req.method==="GET"&&(path==="/.well-known/oauth-protected-resource/mcp"||path==="/.well-known/oauth-protected-resource"))return json({resource:resource(env),authorization_servers:[base],bearer_methods_supported:["header"],scopes_supported:[scope]});
 if(req.method==="GET"&&path==="/.well-known/oauth-authorization-server")return json({issuer:base,authorization_endpoint:base+"/oauth/authorize",token_endpoint:base+"/oauth/token",registration_endpoint:base+"/oauth/register",revocation_endpoint:base+"/oauth/revoke",response_types_supported:["code"],grant_types_supported:["authorization_code","refresh_token"],code_challenge_methods_supported:["S256"],token_endpoint_auth_methods_supported:["none","client_secret_post","client_secret_basic"],revocation_endpoint_auth_methods_supported:["none","client_secret_post","client_secret_basic"],scopes_supported:[scope]});
 if(!path.startsWith("/oauth/"))return null;
 if(!configured(env))return fail("temporarily_unavailable",503);
 if(path==="/oauth/register"&&req.method==="POST")return register(req,env);
 if(path==="/oauth/authorize"&&(req.method==="GET"||req.method==="POST"))return authorize(req,env);
 if(path==="/oauth/token"&&req.method==="POST")return token(req,env);
 if(path==="/oauth/revoke"&&req.method==="POST")return revoke(req,env);
 return fail("invalid_request",404);
}
export async function oauthAuthorized(req:Request,env:OAuthEnv):Promise<boolean>{
 if(!configured(env))return false;
 const bearer=req.headers.get("Authorization")||"";
 if(!bearer.startsWith("Bearer ")||!tokenPattern.test(bearer.slice(7)))return false;
 const g=await env.DB.prepare("SELECT * FROM oauth_grants WHERE access_hash=? AND access_exp>?").bind(await hash(bearer.slice(7)),now()).first<Grant>();
 return !!g&&g.resource===resource(env)&&g.scope===scope&&g.owner_key===await ownerKey(env);
}
export function oauthChallenge(env:OAuthEnv){
 return json({error:"Unauthorized"},401,{"WWW-Authenticate":`Bearer resource_metadata="${metadata(env)}", scope="${scope}"`});
}
