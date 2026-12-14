const fs=require('node:fs'),path=require('node:path'),{randomBytes}=require('node:crypto');
const root=path.resolve(__dirname,'..'),dir=path.join(root,'Work'),token=()=>randomBytes(24).toString('hex');
const ops=['state','catalog','inspect','scene.clone','scene.switch','project.open','select','camera.set','layer.set','layer.move','actor.add','actor.pose','framing.set','scene.set','batch','probe','checkpoint','restore','preview','compile','save','release'];
function file(id){if(!/^[0-9a-f]{12}$/.test(id))throw Error('Invalid session');return path.join(dir,'session-'+id+'.local')}
function init(){
 const sessions=new Map();let launch=process.argv.includes('--agent')?token():null;
 function close(s){if(!sessions.delete(s.id))return;clearTimeout(s.timer);if(s.wait)s.wait(410,{error:'OFFLINE'});if(s.pending)s.pending.finish(410,{error:'REVOKED'});try{fs.unlinkSync(file(s.id))}catch{}}
 function tick(s){clearTimeout(s.timer);s.timer=setTimeout(()=>close(s),90000);s.timer.unref()}
 function send(s){if(!s.wait||!s.pending||s.pending.sent)return;const w=s.wait;s.wait=null;s.pending.sent=true;w(200,s.pending.cmd)}
 async function handle(req,res,reply,origin,u){
 const route=u.pathname.slice('/__frustum/agent/'.length),ui=route!=='rpc';
 if(req.method!=='POST'||req.headers['content-type']!=='application/json'||(ui?req.headers.origin!==origin||req.headers['x-studio-page']!=='1':!!req.headers.origin))return reply(403,{error:'FORBIDDEN'});
 let session;if(route!=='attach'){
  session=sessions.get(req.headers['x-studio-session']);if(!session||req.headers.authorization!=='Bearer '+(ui?session.page:session.secret))return reply(403,{error:'NOT_AUTHORIZED'});
 }
 const limit=route==='result'?80*1024*1024:256*1024;let chunks=[],n=0;for await(const part of req){n+=part.length;if(n>limit)return reply(413,{error:'TOO_LARGE'});chunks.push(part)}
 let b;try{b=JSON.parse(Buffer.concat(chunks).toString('utf8'));if(!b||typeof b!=='object'||Array.isArray(b))throw Error()}catch{return reply(400,{error:'INVALID_JSON'})}
 if(route==='attach'){
  if(b.nonce!==undefined){if(!launch||b.nonce!==launch)return reply(403,{error:'启动授权已用过，请手动开启'});launch=null}
  if(sessions.size>=8)return reply(409,{error:'TOO_MANY_SESSIONS'});
  const s={id:token().slice(0,12),secret:token(),page:token(),port:req.socket.localPort};fs.mkdirSync(dir,{recursive:true});
  fs.writeFileSync(file(s.id),JSON.stringify({id:s.id,port:s.port,secret:s.secret}),{flag:'wx',mode:0o600});sessions.set(s.id,s);tick(s);return reply(200,{id:s.id,page:s.page});
 }
 const s=session;if(!sessions.has(s.id))return reply(410,{error:'OFFLINE'});
 if(ui)tick(s);
 if(route==='detach'){close(s);return reply(200,{ok:true})}
 if(route==='next'){
  if(s.wait)return reply(409,{error:'ALREADY_WAITING'});
  const finish=(code,msg)=>{clearTimeout(timer);if(s.wait===finish)s.wait=null;if(!res.destroyed)reply(code,msg)};
  const timer=setTimeout(()=>finish(200,{idle:true}),15000);s.wait=finish;res.once('close',()=>{clearTimeout(timer);if(s.wait===finish)s.wait=null});send(s);return;
 }
 if(route==='result'){
  if(!s.pending||s.pending.cmd.requestId!==b.requestId)return reply(409,{error:'EXPIRED'});
  s.pending.finish(b.ok?200:409,b);return reply(200,{ok:true});
 }
 if(route==='rpc'){
  if(b.action==='ping')return reply(200,{ok:true,session:s.id,busy:!!s.pending});
  if(!ops.includes(b.action))return reply(400,{error:'UNKNOWN_ACTION'});
  if(s.pending)return reply(409,{error:'BUSY'});
  const cmd={action:b.action,params:b.params??{},revision:b.revision,requestId:token(),deadline:Date.now()+45000};
  const finish=(code,msg)=>{clearTimeout(timer);if(s.pending?.cmd===cmd)s.pending=null;if(!res.destroyed)reply(code,msg)};
  const timer=setTimeout(()=>finish(504,{error:'TIMEOUT_RECHECK_STATE'}),45000);s.pending={cmd,finish};res.once('close',()=>{if(s.pending?.cmd===cmd)finish(499,{error:'CANCELLED'})});send(s);return;
 }
 return reply(404,{error:'UNKNOWN_ROUTE'});
 }
 return {handle,fragment:()=>launch?'#agent='+launch:'',dispose:()=>[...sessions.values()].forEach(close)};
}
module.exports=init;
async function rpc(s,cmd,timeout=52000){
 if(!Number.isInteger(s.port)||s.port<1||s.port>65535||!/^[a-f0-9]{48}$/.test(s.secret))throw Error('Invalid connection');
 const r=await fetch('http://127.0.0.1:'+s.port+'/__frustum/agent/rpc',{method:'POST',redirect:'error',headers:{'Content-Type':'application/json','X-Studio-Session':s.id,Authorization:'Bearer '+s.secret},body:JSON.stringify(cmd),signal:AbortSignal.timeout(timeout)});const v=await r.json();if(!r.ok||!v.ok)throw Error(v.error||'Bridge error');return v;
}
async function main(){
 let args=process.argv.slice(2),i=args.indexOf('--session'),id;if(i>=0){id=args[i+1];args.splice(i,2);file(id)}
 const [action,arg,rev]=args;
 if(!action||action==='help'){console.log(JSON.stringify({usage:'--session ID state | call request.json | stdin | preview | compile | save',actions:ops}));return}
 const available=[];
 if(fs.existsSync(dir))for(const name of fs.readdirSync(dir)){
  const m=/^session-([a-f0-9]{12})\.local$/.exec(name);if(!m||(id&&id!==m[1]))continue;
  try{const s=JSON.parse(fs.readFileSync(file(m[1]),'utf8'));if(s.id!==m[1])continue;await rpc(s,{action:'ping'},1800);available.push(s)}catch{}
 }
 if(action==='sessions'){console.log(JSON.stringify(available.map(x=>x.id)));return}
 if(available.length!==1)throw Error(available.length?'MULTIPLE_SESSIONS: use --session ID':'OFFLINE: StartAgent.cmd or authorize in Studio');
 const s=available[0];let v=action==='call'||action==='stdin'?JSON.parse(fs.readFileSync(action==='call'?arg:0,'utf8').replace(/^\uFEFF/,'')):{action,params:arg?JSON.parse(arg):{},revision:rev};
 const seq=Array.isArray(v)?v:[v];if(!seq.length||seq.length>40)throw Error('Expected 1..40 operations');
 let previous,folder;
 for(const item of seq){
  if(item.revision==='$prev'){if(!previous)throw Error('Missing previous revision');item.revision=previous}
  const r=await rpc(s,item);previous=r.revision;
  if(['save','preview','compile'].includes(item.action)){
   if(!folder){const output=path.join(root,'Output');fs.mkdirSync(output,{recursive:true});folder=fs.mkdtempSync(path.join(output,'Agent-'))}
   const kind=item.action,ext=kind==='preview'?'.png':kind==='save'?'.project':'.json',dest=path.join(folder,kind+'-'+r.requestId.slice(0,8)+ext);
   const data=kind==='preview'?Buffer.from(r.data,'base64'):Buffer.from(JSON.stringify(r.data));fs.writeFileSync(dest,data,{flag:'wx'});r.data={file:dest,bytes:data.length};
  }
  console.log(JSON.stringify(r));
 }
}
if(require.main===module)main().catch(e=>{console.error(JSON.stringify({ok:false,error:e.message}));process.exitCode=1});
