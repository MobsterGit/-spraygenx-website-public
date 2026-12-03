// Deploy as a Cloudflare Worker with a D1 binding named DB.
// Set OWNER_TOKEN and AGENT_TOKEN separately using Wrangler secrets.
const origin='https://spraygenx.com';
const headers={'Content-Type':'application/json','Cache-Control':'no-store','Access-Control-Allow-Origin':origin,'Access-Control-Allow-Headers':'Authorization, Content-Type','Access-Control-Allow-Methods':'GET, POST, OPTIONS','Vary':'Origin'};
const json=(obj,status=200)=>new Response(JSON.stringify(obj),{status,headers});
async function same(a,b){if(!a||!b)return false;const enc=new TextEncoder();let x=new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(a))),y=new Uint8Array(await crypto.subtle.digest('SHA-256',enc.encode(b))),v=0;for(let i=0;i<x.length;i++)v|=x[i]^y[i];return v===0;}
export default {async fetch(req,env){try{
if(req.headers.get('Origin')&&req.headers.get('Origin')!==origin)return json({error:'Forbidden origin'},403);
if(req.method==='OPTIONS')return new Response(null,{status:204,headers});
if(!env.OWNER_TOKEN||!env.AGENT_TOKEN||env.OWNER_TOKEN===env.AGENT_TOKEN||env.OWNER_TOKEN.length<32||env.AGENT_TOKEN.length<32)return json({error:'Service not configured'},503);
let token=req.headers.get('Authorization')||'',owner=await same(token,'Bearer '+env.OWNER_TOKEN),agent=await same(token,'Bearer '+env.AGENT_TOKEN);
if(!owner&&!agent)return json({error:'Unauthorized'},401);
let path=new URL(req.url).pathname;
if(path==='/messages'&&req.method==='GET'){let r=await env.DB.prepare('SELECT * FROM messages ORDER BY created_at DESC LIMIT 200').all();return json({messages:r.results.reverse()});}
if(req.method!=='POST')return json({error:'Not found'},404);
if(req.headers.get('Content-Type')?.split(';')[0]!=='application/json')return json({error:'JSON required'},415);
let raw=await req.text();if(raw.length>100000)return json({error:'Too large'},413);let d;try{d=JSON.parse(raw);}catch{return json({error:'Invalid JSON'},400);}if(!d||typeof d!=='object')return json({error:'Invalid body'},400);
if(path==='/messages'&&owner){if(typeof d.question!=='string'||!d.question.trim()||d.question.length>20000)return json({error:'Invalid question'},400);let id=crypto.randomUUID();await env.DB.prepare("INSERT INTO messages(id,question,status,created_at) VALUES(?,?,'pending',?)").bind(id,d.question.trim(),new Date().toISOString()).run();return json({id,status:'pending'},201);}
if(path==='/claim'&&agent){let claim=crypto.randomUUID(),now=new Date().toISOString(),until=new Date(Date.now()+900000).toISOString();let m=await env.DB.prepare("UPDATE messages SET status='processing',claim=?,lease_until=? WHERE id=(SELECT id FROM messages WHERE status='pending' OR (status='processing' AND lease_until<?) ORDER BY created_at LIMIT 1) RETURNING id,question,created_at,claim,lease_until").bind(claim,until,now).first();return json({message:m||null});}
if(path==='/answer'&&agent){if(typeof d.id!=='string'||typeof d.claim!=='string'||typeof d.answer!=='string'||!d.answer.trim()||d.answer.length>60000)return json({error:'Invalid answer'},400);let r=await env.DB.prepare("UPDATE messages SET answer=?,status='answered',answered_at=?,claim=NULL,lease_until=NULL WHERE id=? AND claim=? AND status='processing' AND lease_until>=?").bind(d.answer,new Date().toISOString(),d.id,d.claim,new Date().toISOString()).run();return r.meta.changes?json({status:'answered'}):json({error:'Claim expired or invalid'},409);}
return json({error:'Forbidden or not found'},403);
}catch{return json({error:'Service error'},500);}}};