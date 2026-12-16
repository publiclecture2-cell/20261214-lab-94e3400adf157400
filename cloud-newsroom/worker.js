const base = '/admin';
const types = {'image/png':'png','image/jpeg':'jpg','image/webp':'webp'};
const mediaKey = /^(?:seed-[1-4]|[0-9a-f-]{36}\.(?:png|jpg|webp))$/;
const cardId = /^(?:[1-4]|[0-9a-f-]{36})$/;
const color = /^#[a-f0-9]{6}$/i;
const text = new TextEncoder();

function reply(data = '', status = 200, mime = 'text/plain', headers = {}) {
  return new Response(data,{status,headers:{'Content-Type':mime,'Cache-Control':'no-store',
    'X-Content-Type-Options':'nosniff',...headers}});
}
const json = value => reply(JSON.stringify(value),200,'application/json');
const hex = buffer => Array.from(new Uint8Array(buffer), n => n.toString(16).padStart(2,'0')).join('');
const cookie = value => ({'Set-Cookie':'dongne_admin='+value+'; Path=/admin; Secure; HttpOnly; SameSite=Strict'});
const digest = async value => hex(await crypto.subtle.digest('SHA-256',text.encode(value)));
async function hmac(value,secret) {
  const key=await crypto.subtle.importKey('raw',text.encode(secret),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  return hex(await crypto.subtle.sign('HMAC',key,text.encode(value)));
}
function equal(a,b) {
  if(a.length!==b.length)return false;
  let diff=0;
  for(let i=0;i<a.length;i++)diff|=a.charCodeAt(i)^b.charCodeAt(i);
  return diff===0;
}
async function signedIn(request,secret) {
  const match=/(?:^|;\s*)dongne_admin=(\d+)\.([a-f0-9]{64})(?:;|$)/.exec(request.headers.get('Cookie')||'');
  return !!match && Number(match[1])>Date.now()/1000 && equal(match[2],await hmac(match[1],secret));
}

async function readLimited(request, max) {
  if (!request.body || Number(request.headers.get('Content-Length')) > max) throw new Error('invalid payload size');
  const reader=request.body.getReader();
  const chunks=[];
  let count=0;
  while(true) {
    const {value,done}=await reader.read();
    if(done)break;
    count+=value.length;
    if(count>max){await reader.cancel();throw new Error('payload too large');}
    chunks.push(value);
  }
  const bytes=new Uint8Array(count);
  let offset=0;
  for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.length;}
  return bytes;
}
const readJSON = async (request,max) => {
  if(request.headers.get('Content-Type')!=='application/json')throw new Error('content type');
  return JSON.parse(new TextDecoder().decode(await readLimited(request,max)));
};
const string = (value,max) => typeof value==='string' && value.length<=max;
function validProject(project) {
  if (!project || !string(project.title,300) || !string(project.url,1000)
      || (project.url && !['http:','https:'].includes(new URL(project.url).protocol))
      || !Array.isArray(project.cards) || project.cards.length!==4
      || new Set(project.cards.map(card=>card.id)).size!==4)return false;
  for(const card of project.cards) {
    if(!string(card.id,36) || !cardId.test(card.id) || !color.test(card.color)
       || !string(card.background,48) || (card.background&&!mediaKey.test(card.background))
       || !Array.isArray(card.layers) || card.layers.length>24)return false;
    for(const layer of card.layers) {
      const {x,y,w}=layer;
      if(![x,y,w].every(Number.isInteger)||w<80||x<0||x+w>1080||y<0||y>=1350)return false;
      if(layer.type==='image') {
        if(!mediaKey.test(layer.key)||!Number.isInteger(layer.h)||layer.h<60||y+layer.h>1350)return false;
      } else if(layer.type!=='text'||!string(layer.text,1500)
        ||!Number.isInteger(layer.size)||layer.size<18||layer.size>180||!color.test(layer.color)
        ||!['sans','serif','mono'].includes(layer.font)||![400,500,700,900].includes(layer.weight)
        ||!['left','center','right'].includes(layer.align))return false;
    }
  }
  return true;
}
function isImage(bytes, extension) {
  const starts = (...prefix)=>prefix.every((value,i)=>bytes[i]===value);
  return extension==='png' ? starts(137,80,78,71,13,10,26,10)
    : extension==='jpg' ? starts(255,216,255)
    : extension==='webp' && starts(82,73,70,70) && String.fromCharCode(...bytes.slice(8,12))==='WEBP';
}
async function adminAsset(env,url,file) {
  const response = await env.ASSETS.fetch(new URL(base+'/'+file,url));
  return reply(response.body,response.status,response.headers.get('Content-Type')||'application/octet-stream');
}
async function admin(request,env,url) {
  const method=request.method;
  const route=url.pathname.slice(base.length).replace(/^\/|\/$/g,'');
  const secret=env.ADMIN_KEY;
  if(!secret)return reply('관리자 설정이 필요합니다.',503);
  const authorized=await signedIn(request,secret);
  if(route==='login'&&method==='POST') {
    const {password}=await readJSON(request,4096);
    if(!string(password,512)||!equal(await digest(password),secret))return reply('',401);
    const deadline=String(Math.floor(Date.now()/1000)+28800);
    return reply('',200,'text/plain',cookie(deadline+'.'+await hmac(deadline,secret)+'; Max-Age=28800'));
  }
  if(!route&&method==='GET')return adminAsset(env,url,authorized?'index.html':'login.html');
  if(!authorized)return reply('',401);
  if(route==='logout'&&method==='POST')return reply('',200,'text/plain',cookie('; Max-Age=0'));
  if(['style.css','editor.js','seed.json'].includes(route)&&method==='GET')return adminAsset(env,url,route);
  if(route==='project') {
    if(method==='GET') {
      const row=await env.DB.prepare('SELECT project FROM cardnews WHERE id=1').first();
      return row ? reply(row.project,200,'application/json') : adminAsset(env,url,'seed.json');
    }
    if(method==='PUT') {
      const project=await readJSON(request,500000);
      if(!validProject(project))return reply('Invalid project',400);
      await env.DB.prepare('INSERT INTO cardnews (id,project) VALUES (1,?) ON CONFLICT(id) DO UPDATE SET project=excluded.project')
        .bind(JSON.stringify(project)).run();
      return json({saved:true});
    }
  }
  if(route==='upload'&&method==='POST') {
    const mime=request.headers.get('Content-Type');
    const extension=types[mime];
    if(!extension)return reply('Unsupported image',415);
    const bytes=await readLimited(request,8000000);
    if(!isImage(bytes,extension))return reply('Invalid image',400);
    const key=crypto.randomUUID()+'.'+extension;
    await env.MEDIA.put('media/'+key,bytes,{httpMetadata:{contentType:mime}});
    return json({key});
  }
  const [action,id,...rest]=route.split('/');
  if(!rest.length && action==='export' && cardId.test(id) && method==='PUT') {
    const bytes=await readLimited(request,8000000);
    if(!isImage(bytes,'png'))return reply('Invalid PNG',400);
    await env.MEDIA.put('export/'+id,bytes,{httpMetadata:{contentType:'image/png'}});
    return json({saved:true});
  }
  if(!rest.length && method==='GET' &&
      ((action==='media'&&mediaKey.test(id))||(action==='export'&&cardId.test(id)))) {
    const file=await env.MEDIA.get(action+'/'+id);
    return file ? reply(file.body,200,file.httpMetadata?.contentType||'application/octet-stream') : reply('',404);
  }
  return reply('',404);
}

export default {
  async fetch(request,env) {
    const url=new URL(request.url);
    if(url.pathname===base||url.pathname.startsWith(base+'/')) {
      try {return await admin(request,env,url);}
      catch(error) {
        if(error instanceof SyntaxError || error instanceof TypeError || error.message.startsWith('invalid payload')
          || error.message==='payload too large' || error.message==='content type')return reply('Invalid request',400);
        console.error('Admin request failed',error.message);
        return reply('Storage unavailable',500);
      }
    }
    const path=url.pathname;
    if(path.endsWith('/')) {
      url.pathname=path+'index.html';
      return env.ASSETS.fetch(new Request(url,request));
    }
    return env.ASSETS.fetch(request);
  }
};
