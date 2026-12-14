"use strict";
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),{pipeline}=require('node:stream/promises'),{Transform}=require('node:stream');
const root=path.resolve(__dirname,'..'),exe=path.join(root,'runtime','Blender','blender.exe'),max=512*1024*1024;
let busy=false;
async function convert(src,dir,mode,level){
 const out=path.join(dir,'output.json');
 if(!fs.existsSync(exe))throw Error('缺少内置 Blender，请使用完整便携版');
 await new Promise((resolve,reject)=>{
  const p=cp.spawn(exe,['--background','--factory-startup','--disable-autoexec','--offline-mode','--python-exit-code','7','--python',path.join(__dirname,'read_blend.py'),'--',src,out,mode,level],{cwd:dir,windowsHide:true,stdio:['ignore','pipe','pipe']});
  let msg='',expired=false;const timer=setTimeout(()=>{expired=true;p.kill()},240000);
  for(const s of [p.stdout,p.stderr])s.on('data',x=>msg=(msg+x).slice(-4096));
  p.on('error',()=>{clearTimeout(timer);reject(Error('无法启动包内 Blender'))});
  p.on('close',code=>{clearTimeout(timer);if(!code&&fs.existsSync(out))return resolve();if(process.env.FS_BLEND_TEST==='1')console.error(msg);reject(Error(expired?'解析超时，请简化文件或使用轻量档':msg.includes('FS_EMPTY')?'当前场景没有可见网格，请检查视图层或外链资源':msg.includes('FS_LIMIT')?'场景过大，请拆分场景后导入':'读取失败，请检查文件是否损坏，并确认与 Blender 4.5 兼容'))});
 });
 if(fs.statSync(out).size>64*1024*1024)throw Error('转换后超过 64 MiB');
 return JSON.parse(fs.readFileSync(out,'utf8'));
}
function temp(){const base=path.join(root,'Work');fs.mkdirSync(base,{recursive:true});return fs.mkdtempSync(path.join(base,'blend-'))}
function cleanup(dir){if(!dir)return;for(const n of ['source.blend','output.json']){try{fs.unlinkSync(path.join(dir,n))}catch{}}try{fs.rmdirSync(dir)}catch{}}
module.exports=async function upload(req,reply,origin,url,check){
 if(req.headers.origin!==origin||req.headers['content-type']!=='application/octet-stream'||req.headers['x-frustum-import']!=='blend')return reply(403,{error:'请从本机 Studio 打开'});
 if(busy)return reply(409,{error:'已有文件正在导入'});
 const length=Number(req.headers['content-length']);if(!Number.isSafeInteger(length)||length<12||length>max)return reply(413,{error:'请选择 12 字节至 512 MiB 的 .blend 文件'});
 const mode=url.searchParams.get('view')==='fit'?'fit':'camera',level=['light','fine'].includes(url.searchParams.get('quality'))?url.searchParams.get('quality'):'normal';
 busy=true;let dir;try{
  dir=temp();const src=path.join(dir,'source.blend');let count=0;
  await pipeline(req,new Transform({transform(data,enc,cb){count+=data.length;cb(count>max?Error('文件超过 512 MiB'):null,data)}}),fs.createWriteStream(src,{flags:'wx'}));
  if(count!==length)throw Error('文件传输不完整');
  const p=await convert(src,dir,mode,level);check(p);reply(200,p);
 }catch(e){reply(422,{error:e.code?'读取临时文件失败，请检查磁盘空间和权限':e.message})}finally{cleanup(dir);busy=false}
};
if(require.main===module)(async()=>{
 const [from,to,view,quality]=process.argv.slice(2);if(!from||!to||!from.toLowerCase().endsWith('.blend')||!to.toLowerCase().endsWith('.project'))throw Error('blend.cjs input.blend output.project [camera|fit] [light|normal|fine]');
 const dir=temp();try{const p=await convert(path.resolve(from),dir,view==='fit'?'fit':'camera',['light','fine'].includes(quality)?quality:'normal');fs.writeFileSync(to,JSON.stringify(p),{flag:'wx'});console.log(JSON.stringify(p.blendReport))}finally{cleanup(dir)}
})().catch(e=>{console.error(e.message);process.exitCode=1});
