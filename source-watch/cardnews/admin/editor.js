'use strict';
const $ = id => document.getElementById(id);
const W = 1080, H = 1350;
const frame = $('viewport'), stage = $('card');
const fonts = {sans:'"Noto Sans CJK KR", sans-serif',serif:'"Noto Serif CJK KR", serif',mono:'monospace'};
const media = key => '/admin/media/' + encodeURIComponent(key);
const seedPath = '/admin/seed.json';
const fields = ['font','size','color','align'];
let project, active = 0, selected = -1, ratio = 1;
const history = [];
const current = () => project.cards[active];
const snapshot = () => {
  history.push({project:structuredClone(project),active});
  if (history.length > 60) history.shift();
};
const status = message => { $('status').textContent = message; };
function scale() {
  ratio = frame.clientWidth / W;
  stage.style.transform = 'scale(' + ratio + ')';
}
new ResizeObserver(scale).observe(frame);

async function api(path, options) {
  const response = await fetch('/admin/' + path, {cache:'no-store', ...options});
  if (response.status === 401) location.replace('/admin');
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response;
}

function surface(element, card, url) {
  element.style.cssText = 'width:1080px;height:1350px;position:relative;overflow:hidden';
  element.style.backgroundColor = card.color;
  if (url) {
    element.style.backgroundImage = (card.background.startsWith('seed-')
      ? 'linear-gradient(#101b31d9,transparent 38%,transparent 52%,#101b31ef 80%),'
      : '') + 'url("' + url + '")';
    element.style.backgroundSize = card.background.startsWith('seed-') ? '100% 100%, cover' : 'contain';
    element.style.backgroundRepeat = 'no-repeat';
    element.style.backgroundPosition = 'center';
  }
}
function place(element, layer) {
  Object.assign(element.style,{position:'absolute',left:layer.x+'px',top:layer.y+'px',width:layer.w+'px'});
  if (layer.type === 'image') element.style.height = layer.h+'px';
}
function textStyle(element, layer) {
  Object.assign(element.style,{font:layer.weight+' '+layer.size+'px/1.2 '+fonts[layer.font],
    color:layer.color,textAlign:layer.align,whiteSpace:'pre-wrap',overflowWrap:'anywhere'});
}
function select(index) {
  selected = index;
  [...stage.children].forEach((child,i)=>child.classList.toggle('selected',i===selected));
  const layer = current().layers[index];
  $('format').disabled = layer?.type !== 'text';
  $('remove').disabled = index < 0;
  if (layer?.type === 'text') fields.forEach(name=>{ $(name).value=layer[name]; });
}
const limit = (n,min,max) => Math.min(max,Math.max(min,Math.round(n)));
function handle(node, layer, resize) {
  const grip = document.createElement('button');
  grip.className = 'handle ' + (resize ? 'resize' : 'move');
  grip.textContent = resize ? '↘' : '✥';
  grip.setAttribute('aria-label',resize ? '크기 조절' : '위치 이동');
  grip.onpointerdown = event => {
    event.preventDefault();
    snapshot();
    grip.setPointerCapture(event.pointerId);
    const start = {...layer, pointerX:event.clientX, pointerY:event.clientY};
    grip.onpointermove = pointer => {
      const dx=(pointer.clientX-start.pointerX)/ratio, dy=(pointer.clientY-start.pointerY)/ratio;
      if (resize) {
        layer.w=limit(start.w+dx,80,W-layer.x);
        if (layer.type==='image') layer.h=limit(start.h+dy,60,H-layer.y);
      } else {
        layer.x=limit(start.x+dx,0,W-layer.w);
        layer.y=limit(start.y+dy,0,Math.max(0,H-node.offsetHeight));
      }
      place(node,layer);
    };
    grip.onlostpointercapture=()=>{ grip.onpointermove=null; };
  };
  node.append(grip);
}
function render(index=-1) {
  const card=current();
  surface(stage,card,card.background ? media(card.background) : '');
  stage.style.position='absolute';
  stage.replaceChildren();
  card.layers.forEach((layer,i)=>{
    const node=document.createElement('div');
    node.className='layer';
    place(node,layer);
    node.onclick=()=>select(i);
    if(layer.type==='text') {
      const copy=document.createElement('div');
      copy.className='copy';
      copy.contentEditable='plaintext-only';
      copy.textContent=layer.text;
      textStyle(copy,layer);
      copy.onfocus=()=>select(i);
      copy.onbeforeinput=snapshot;
      copy.oninput=()=>{layer.text=copy.innerText;};
      node.append(copy);
    } else {
      const image=new Image();
      image.src=media(layer.key);
      image.alt='카드에 올린 이미지';
      node.append(image);
    }
    handle(node,layer,false);
    handle(node,layer,true);
    stage.append(node);
  });
  select(index);
  scale();
  $('page').textContent=(active+1)+' / 4 · 1080 × 1350';
  $('prev').disabled=$('earlier').disabled=active===0;
  $('next').disabled=$('later').disabled=active===3;
  $('headline').value=project.title;
  $('source').value=project.url;
  $('background').value=card.color;
}

const newText = (text,x,y,size) => ({type:'text',text,x,y,w:880,h:160,size,color:'#fff8e9',weight:700,align:'left',font:'sans'});
$('existing').onclick=async()=>{
  try {
    const seed=await (await fetch(seedPath)).json();
    snapshot();
    project=seed;
    active=0;
    render();
    status('기존 카드 원본을 불러왔습니다.');
  } catch {status('기존 카드를 불러오지 못했습니다.');}
};
$('new').onclick=()=>{
  snapshot();
  project={title:'',url:'',cards:Array.from({length:4},()=>({
    id:crypto.randomUUID(),color:'#101b31',background:'',
    layers:[newText('카드 제목',100,155,90),newText('본문을 입력하세요.',100,950,55)]
  }))};
  active=0;
  render();
};
$('undo').onclick=()=>{const previous=history.pop(); if(previous){({project,active}=previous);render();}};
for(const [id,step] of [['prev',-1],['next',1],['earlier',-1],['later',1]]) {
  $(id).onclick=()=>{
    if (id==='earlier'||id==='later') {
      snapshot();
      const cards=project.cards;
      [cards[active],cards[active+step]]=[cards[active+step],cards[active]];
    }
    active+=step;
    render();
  };
}
for(const [id,key] of [['headline','title'],['source','url']]) {
  $(id).onchange=()=>{snapshot();project[key]=$(id).value.trim();};
}
$('background').onchange=()=>{snapshot();current().color=$('background').value;render(selected);};
for(const name of fields) {
  $(name).onchange=()=>{
    if (current().layers[selected]?.type!=='text') return;
    snapshot();
    const layer=current().layers[selected];
    layer[name]=name==='size'?limit(Number($(name).value),18,180):$(name).value;
    textStyle(stage.children[selected].firstElementChild,layer);
    select(selected);
  };
}
$('add-text').onclick=()=>{
  if(current().layers.length>=24) return status('한 카드에는 요소를 24개까지 올릴 수 있습니다.');
  snapshot();
  const length=current().layers.push(newText('새 글자',100,650,57));
  render(length-1);
};
$('remove').onclick=()=>{
  if(selected<0)return;
  snapshot();
  current().layers.splice(selected,1);
  render();
};

async function upload(data) {
  const response=await api('upload',{method:'POST',headers:{'Content-Type':data.type},body:data});
  return (await response.json()).key;
}
for (const [id,isBackground] of [['upload-background',true],['upload-layer',false]]) {
  $(id).onchange=async()=>{
    const file=$(id).files[0], card=current(), index=selected;
    if(!file)return;
    $(id).value='';
    try {
      const key=await upload(file);
      if(!project.cards.includes(card)) return;
      snapshot();
      if(isBackground) card.background=key;
      else if(card.layers[index]?.type==='image') card.layers[index].key=key;
      else if(card.layers.length<24) card.layers.push({type:'image',key,x:180,y:415,w:720,h:440});
      else return status('한 카드에는 요소를 24개까지 올릴 수 있습니다.');
      render();
      status('이미지를 올렸습니다. 저장을 누르면 배치도 보관됩니다.');
    } catch {status('이미지를 올리지 못했습니다. PNG·JPEG·WebP와 8MB 이하인지 확인해 주세요.');}
  };
}

function overflow() {
  return [...stage.children].some(node=>node.offsetTop+node.offsetHeight>H+1);
}
$('save').onclick=async()=>{
  if (!$('source').checkValidity()) return status('원문 주소를 확인해 주세요.');
  const initial=active;
  for (let i=0;i<4;i++) {
    active=i;
    render();
    if (overflow()) return status((i+1)+'번째 카드에서 글자가 아래로 넘칩니다. 글자를 줄이거나 옮겨 주세요.');
  }
  active=initial;
  render();
  try {
    await api('project',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(project)});
    status('카드 4장과 기사 정보를 저장했습니다.');
  } catch {status('카드를 저장하지 못했습니다.');}
};

async function dataURL(url) {
  const response=await fetch(url);
  if(!response.ok) throw new Error('media');
  const blob=await response.blob();
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result);
    reader.onerror=reject;
    reader.readAsDataURL(blob);
  });
}
async function makePNG(card) {
  const ns='http://www.w3.org/1999/xhtml';
  const output=document.createElementNS(ns,'div');
  surface(output,card,card.background ? await dataURL(media(card.background)) : '');
  for(const layer of card.layers) {
    const node=document.createElementNS(ns,'div');
    place(node,layer);
    if(layer.type==='text'){textStyle(node,layer);node.textContent=layer.text;}
    else {
      const image=document.createElementNS(ns,'img');
      image.src=await dataURL(media(layer.key));
      image.style.cssText='width:100%;height:100%;object-fit:contain';
      node.append(image);
    }
    output.append(node);
  }
  const svg='<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1350"><foreignObject width="1080" height="1350">'+
     new XMLSerializer().serializeToString(output)+'</foreignObject></svg>';
  const image=new Image();
  image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg);
  await image.decode();
  const canvas=document.createElement('canvas');
  canvas.width=W;canvas.height=H;
  canvas.getContext('2d').drawImage(image,0,0);
  return new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
}
$('png').onclick=async()=>{
  if(overflow())return status('카드 밖으로 나가는 글자를 먼저 옮기거나 줄여 주세요.');
  const card=structuredClone(current()), number=active+1;
  $('png').disabled=true;
  try {
    const blob=await makePNG(card);
    await api('export/'+card.id,{method:'PUT',headers:{'Content-Type':'image/png'},body:blob});
    const link=document.createElement('a');
    link.href=URL.createObjectURL(blob);
    link.download='dongne-card-'+number+'.png';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
    status('PNG를 내려받고 관리자 보관함에 저장했습니다.');
  } catch {status('PNG를 만들거나 보관하지 못했습니다.');}
  finally {$('png').disabled=false;}
};
$('saved-png').onclick=async()=>{
  try {
    const response=await api('export/'+current().id);
    const link=document.createElement('a');
    link.href=URL.createObjectURL(await response.blob());
    link.download='dongne-card-'+(active+1)+'.png';
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  } catch {status('이 카드에 보관한 PNG가 없습니다.');}
};
$('logout').onclick=async()=>{await api('logout',{method:'POST'});location.replace('/admin');};
api('project').then(response=>response.json()).then(data=>{project=data;render();})
  .catch(()=>status('카드뉴스를 열지 못했습니다.'));
