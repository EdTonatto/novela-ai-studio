type BackendConfig={base_url:string;session:string;managed:boolean;error:string|null;log_path:string};
type TauriWindow=Window&{__TAURI__?:{core?:{invoke<T>(cmd:string):Promise<T>}}};
let session="";
export let API=import.meta.env.VITE_API_URL||"http://127.0.0.1:8765";
export let desktop:BackendConfig|null=null;
export async function studioFetch(input:RequestInfo|URL,init:RequestInit={}){
 const target=typeof input==="string"?input:input instanceof URL?input.href:input.url;
 const headers=new Headers(init.headers);
 if(session&&target.startsWith(API+"/api/"))headers.set("X-Novela-Session",session);
 return fetch(input,{...init,headers});
}
export async function api(path:string,options:RequestInit={}){
 const res=await studioFetch(API+"/api"+path,{...options,headers:{"Content-Type":"application/json","X-Novela-Client":"studio",...options.headers}});
 const data=await res.json();if(!res.ok)throw new Error(typeof data.detail==="string"?data.detail:JSON.stringify(data.detail));return data;
}
export async function bootstrap(){
 const invoke=(window as TauriWindow).__TAURI__?.core?.invoke;
 if(!invoke)return;
 desktop=await invoke<BackendConfig>("backend_config");
 if(desktop.error)throw new Error(desktop.error);
 if(!desktop.managed)return;
 if(!/^http:\/\/127\.0\.0\.1:\d+$/.test(desktop.base_url)||!desktop.session)throw new Error("Configuração desktop inválida.");
 API=desktop.base_url;session=desktop.session;
 const until=Date.now()+45000;
 while(Date.now()<until){
  try{const h=await api("/health");if(h.status==="ok")return}catch{}
  const status=await invoke<BackendConfig>("backend_config");if(status.error)throw new Error(status.error);
  await new Promise(resolve=>setTimeout(resolve,500));
 }
 throw new Error("O backend local não respondeu em 45 segundos.");
}
