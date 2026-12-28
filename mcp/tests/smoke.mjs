import {readFileSync} from "node:fs";
import {DatabaseSync} from "node:sqlite";
import assert from "node:assert/strict";
import worker from "../.test-build/worker.mjs";
const db=new DatabaseSync(":memory:");db.exec(readFileSync(new URL("../migrations/0001_jobs.sql",import.meta.url),"utf8"));
const DB={prepare(sql){const bound=(...args)=>({async first(){return db.prepare(sql).get(...args)??null},async all(){return {results:db.prepare(sql).all(...args)}},async run(){return {meta:{changes:Number(db.prepare(sql).run(...args).changes)}}}});return {...bound(),bind:bound};}};
const env={DB,MCP_TOKEN:"a".repeat(40),WORKER_TOKEN:"b".repeat(40)};
const story=JSON.parse(readFileSync(new URL("../../examples/abracos.json",import.meta.url),"utf8"));
const request=(path,{token,body,method=body?"POST":"GET"}={})=>worker.fetch(new Request("https://test.invalid"+path,{method,headers:{...(token?{Authorization:"Bearer "+token}:{}),Accept:"application/json, text/event-stream","Content-Type":"application/json"},...(body?{body:JSON.stringify(body)}:{})}),env);
assert.equal((await request("/worker/jobs")).status,401);
assert.equal((await request("/mcp",{token:env.WORKER_TOKEN,body:{jsonrpc:"2.0",id:1,method:"tools/list"}})).status,401);
async function call(method,params,id=1){
 const res=await request("/mcp",{token:env.MCP_TOKEN,body:{jsonrpc:"2.0",id,method,params}});
 assert.equal(res.status,200,await res.clone().text());const data=await res.json();assert.ok(!data.error,JSON.stringify(data));return data.result;
}
const init=await call("initialize",{protocolVersion:"2025-03-26",capabilities:{},clientInfo:{name:"test",version:"1"}});
assert.equal(init.serverInfo.name,"novela-ai-studio");
const list=await call("tools/list",{});assert.equal(list.tools.length,3);
const submitted=await call("tools/call",{name:"submit_story",arguments:{request_key:"test-1234567",story}});
assert.equal(submitted.isError,undefined);const first=JSON.parse(submitted.content[0].text);
const duplicate=await call("tools/call",{name:"submit_story",arguments:{request_key:"test-1234567",story}});
assert.equal(JSON.parse(duplicate.content[0].text).id,first.id);
const queue=await (await request("/worker/jobs",{token:env.WORKER_TOKEN})).json();assert.equal(queue.jobs.length,1);
const ack=await request("/worker/ack",{token:env.WORKER_TOKEN,body:{id:first.id,status:"imported",project_id:crypto.randomUUID()}});assert.equal(ack.status,200);
const status=await call("tools/call",{name:"get_story_status",arguments:{id:first.id}});
assert.equal(JSON.parse(status.content[0].text).status,"imported");
assert.equal((await (await request("/worker/jobs",{token:env.WORKER_TOKEN})).json()).jobs.length,0);
console.log("MCP smoke: initialize, tools/list, submit, duplicate, queue, ack, status, auth OK");
