import { buildScene } from './scene.js';
import { guide } from './guide.js';

const chapters=[...document.querySelectorAll('main section')];
const steps=[...document.querySelectorAll('.steps a, header nav a')];
const last=chapters.length-1;
const lenses={
  aim:['Turn one sequence into another.','Learn what a word means in context.'],
  method:['Use attention in an encoder and decoder.','Train a Transformer encoder to predict masked words.'],
  task:['Translate a sentence from English to German.','Find the answer to a question in a passage.']
};
const sources=[
  ['based solely on attention mechanisms, dispensing with recurrence and convolutions entirely','Vaswani et al. · 2017','1706.03762'],
  ['jointly conditioning on both left and right context in all layers','Devlin et al. · 2018','1810.04805']
];
for(const group of document.querySelectorAll('.switch')){
  group.addEventListener('click',event=>{
    const button=event.target.closest('button');
    if(!button || button.getAttribute('aria-pressed')==='true') return;
    for(const item of group.children) item.setAttribute('aria-pressed',String(item===button));
    const {lens,source}=button.dataset;
    if(lens){
      document.querySelectorAll('.pair p').forEach((p,i)=>p.textContent=lenses[lens][i]);
    }else{
      const [quote,by,id]=sources[source];
      document.querySelector('blockquote').textContent='“'+quote+'”';
      document.querySelector('figcaption').textContent=by+' · Abstract';
      document.querySelector('figure a').href='https://arxiv.org/abs/'+id;
    }
    if(!reduce.matches) group.nextElementSibling.animate([{transform:'translateY(6px)'},{transform:'none'}],{duration:260,easing:'ease-out'});
  });
}
const reduce=matchMedia('(prefers-reduced-motion: reduce)');
const next=document.querySelector('#next');
const modal=document.querySelector('dialog');
const send=(type,payload)=>parent.postMessage({type,payload},location.origin);
document.querySelector('[role="search"]').onsubmit=event=>{
  event.preventDefault();
  send('SEARCH',document.querySelector('#askInput').value.trim());
};
document.addEventListener('click',event=>{
  const button=event.target.closest('button');
  if(!button) return;
  if(button.hasAttribute('data-register')) send('NAVIGATE_AUTH','REGISTER');
  if(button.hasAttribute('data-login')) send('NAVIGATE_AUTH','LOGIN');
  if(button.hasAttribute('data-launch')) send('LAUNCH_COCKPIT');
  if(button.dataset.panel) guide(modal,button.dataset.panel);
});
document.querySelector('#close').onclick=()=>modal.close();
modal.onclick=event=>{ if(event.target===modal) modal.close(); };

// Only the camera follows the scroll position. Headings settle at full contrast
// even when the user stops between chapters. No wheel or touch interception.
let active=-1, target=0, position=0, speed=0, length=1;
function chapter(index){
  if(index===active) return;
  active=index;
  chapters.forEach((section,i)=>{
    section.classList.toggle('current',i===index);
    section.inert=i!==index;
  });
  steps.forEach(link=>{
    if(link.hash==='#'+chapters[index].id) link.setAttribute('aria-current','step');
    else link.removeAttribute('aria-current');
  });
  next.href='#'+chapters[(index+1)%chapters.length].id;
  next.textContent=['Scroll to explore ↓','Send papers to Earth ↓','Zoom out ↓','Compare papers ↓','Check sources ↓','Ask a question ↓','Back to top ↑'][index];
  document.body.dataset.chapter=chapters[index].id;
}
function readScroll(){
  target=Math.min(1,Math.max(0,scrollY/length));
  if(reduce.matches || !stage) chapter(Math.round(target*last));
}
let stage,renderer,camera,scene,frame=0,previous=0;
function layout(){
  length=Math.max(1,document.documentElement.scrollHeight-innerHeight);
  readScroll();
  if(camera){
    camera.aspect=innerWidth/innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(innerWidth,innerHeight,false);
    const h=Math.tan(camera.fov*Math.PI/360);
    scene.background.repeat.set(h*camera.aspect,h);
    scene.background.offset.set((1-h*camera.aspect)/2,(1-h)/2);
  }
}
function tick(now){
  frame=0;
  if(document.hidden || modal.open || !stage || reduce.matches) return;
  const dt=previous ? Math.min(.08,(now-previous)/1000) : 0;
  previous=now;
  const gap=position-target;
  const rate=23, decay=Math.exp(-rate*dt), drive=speed+rate*gap;
  speed=(speed-rate*drive*dt)*decay;
  position=target+(gap+drive*dt)*decay;
  // Keep the explorer clear of the incoming copy and complete the graph
  // before the final question appears.
  const x=Math.max(0,Math.min(1,position));
  const travel=x*last;
  const p=travel<1 ? travel*.34 : travel<2 ? .34+(travel-1)*.39 : .73+(travel-2)*.09;
  const index=travel<.625?0:Math.round(travel);
  if(index!==active){
    document.body.classList.toggle('reversing',index<active);
    chapter(index);
  }
  stage.update(p,dt,travel,speed*last);
  renderer.render(scene,camera);
  frame=requestAnimationFrame(tick);
}
function resume(){
  cancelAnimationFrame(frame);
  previous=0;
  speed=0;
  position=target;
  if(!document.hidden && !modal.open && !reduce.matches && stage) frame=requestAnimationFrame(tick);
  else chapter(Math.round(target*last));
}
function init(){
  if(stage || reduce.matches || !window.THREE) return;
  const T=window.THREE;
  try {
    renderer=new T.WebGLRenderer({canvas:document.querySelector('canvas'),antialias:true,powerPreference:'high-performance'});
  } catch { return; }
  renderer.setPixelRatio(Math.min(devicePixelRatio,navigator.deviceMemory<=4?1.25:1.5));
  camera=new T.PerspectiveCamera(38,1,1,250);
  scene=new T.Scene();
  const loader=new T.TextureLoader();
  function map(path){
    const texture=loader.load(path);
    texture.anisotropy=Math.min(8,renderer.capabilities.getMaxAnisotropy());
    return texture;
  }
  const E={day:map('/earth_atmos_2048.jpg'),cloud:map('/earth_clouds_1024.png'),
    spec:map('./maps/spec.png'),night:map('./maps/night.png')};
  scene.background=map('./maps/sky.png');
  scene.background.wrapS=T.MirroredRepeatWrapping;
  // Soft studio reflections on the visor, rendered once.
  const reflections=new T.Scene();
  reflections.background=new T.Color(0x1f3251);
  for(const [x,y,z,r,color] of [[55,-5,-83,30,0x92cfff],[55,40,74,10,0xfff3dc],[0,76,0,38,0xb9d4ff],[0,-86,0,40,0x516d99]]){
    const light=new T.Mesh(new T.SphereGeometry(r,24,16),new T.MeshBasicMaterial({color}));
    light.position.set(x,y,z);
    reflections.add(light);
  }
  const env=new T.WebGLCubeRenderTarget(128,{generateMipmaps:true,minFilter:T.LinearMipmapLinearFilter});
  new T.CubeCamera(1,500,env).update(renderer,reflections);
  scene.environment=env.texture;
  reflections.children.forEach(o=>{o.geometry.dispose();o.material.dispose();});
  stage=buildScene(T,{S:scene,C:camera,E});
  document.body.classList.add('webgl');
  layout();
  addEventListener('pagehide',event=>{
    cancelAnimationFrame(frame);
    if(event.persisted) return;
    scene.traverse(o=>{o.geometry?.dispose(); o.material?.map?.dispose();o.material?.uniforms?.surface?.value?.dispose();o.material?.dispose();});
    Object.values(E).forEach(t=>t.dispose());
    scene.background.dispose();
    env.dispose();
    renderer.dispose();
  });
}
layout();
init();
resume();
addEventListener('scroll',readScroll,{passive:true});
addEventListener('resize',layout);
document.addEventListener('visibilitychange',resume);
modal.addEventListener('close',resume);
reduce.addEventListener('change',()=>{init();layout();resume();});
addEventListener('pageshow',e=>{if(e.persisted) resume();});
