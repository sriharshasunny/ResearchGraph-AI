import { deepSpace } from './flight.js';
import { explorer } from './explorer.js';

function manuscript(T) {
  const sheet = document.createElement('canvas');
  sheet.width=256;
  sheet.height=352;
  const ctx=sheet.getContext('2d');
  ctx.fillStyle='#f9f7ee';
  ctx.fillRect(0,0,256,352);
  ctx.fillStyle='#192943';
  ctx.font='bold 19px Georgia';
  ctx.fillText('Attention Is All You Need',17,41);
  ctx.fillRect(18,57,218,2);
  for(let i=0;i<31;i++) {
    for(let col=0;col<2;col++) {
      if(col && i<10) continue;
      ctx.fillRect(18+col*116,74+i*8,i%6 ? 98 : 59,2);
    }
  }
  ctx.fillStyle='#3865ac';
  for(let i=0;i<7;i++) ctx.fillRect(136+i*14,140,10,-(12+7*i));
  const geo=new T.PlaneGeometry(.062,.086,10,10);
  const pos=geo.attributes.position;
  for(let i=0;i<pos.count;i++) pos.setZ(i,5*pos.getX(i)**2+pos.getY(i)*pos.getX(i)*3);
  geo.computeVertexNormals();
  const ink=new T.CanvasTexture(sheet);
  return new T.Mesh(geo,new T.MeshPhongMaterial({
    map:ink,color:0x858585,emissiveMap:ink,emissive:0x929baa,side:T.DoubleSide,transparent:true
  }));
}

export function buildScene(T,{S,C,E}) {
  const V=(x,y,z)=>new T.Vector3(x,y,z);
  const {lerp,smoothstep}=T.MathUtils;
  const root=new T.Group();
  S.add(root);
  const rig=explorer(T);
  root.add(rig.suit);
  const key=new T.DirectionalLight(0xfff4e8,1.48);
  key.position.set(-3,6,4);
  const rim=new T.DirectionalLight(0x609aff,2);
  rim.position.set(4,2,-5);
  root.add(key,key.target,rim,rim.target,new T.HemisphereLight(0xaacaff,0x23314b,.63));

  const globe=new T.Group();
  root.add(globe);
  const earth=new T.Mesh(new T.SphereGeometry(1,96,64),new T.ShaderMaterial({uniforms:{dayT:{value:E.day},nightT:{value:E.night},specT:{value:E.spec},sun:{value:V(-.48,.86,.07).normalize()}},
vertexShader:'varying vec2 vUv;varying vec3 vN,vP;void main(){vUv=uv;vN=normalize(mat3(modelMatrix)*normal);vec4 w=modelMatrix*vec4(position,1.);vP=w.xyz;gl_Position=projectionMatrix*viewMatrix*w;}',
fragmentShader:`uniform sampler2D dayT,nightT,specT;uniform vec3 sun;varying vec2 vUv;varying vec3 vN,vP;
void main(){vec3 N=normalize(vN),Vv=normalize(cameraPosition-vP);float nd=dot(N,sun),lit=smoothstep(-.12,.35,nd),dif=max(nd,0.);
vec3 day=texture2D(dayT,vUv).rgb,nl=texture2D(nightT,vUv).rgb;float sp=texture2D(specT,vUv).r;
vec3 col=day*(.12+.98*dif)*mix(vec3(.72,.82,1.),vec3(1.,.97,.91),lit);col+=nl*(1.-lit)*1.35;
vec3 H=normalize(sun+Vv);col+=vec3(.8,.9,1.)*pow(max(dot(N,H),0.),260.)*sp*.55*step(0.,nd);
float f=pow(1.-max(dot(N,Vv),0.),3.);col+=vec3(.25,.55,1.)*f*(.2+.9*smoothstep(-.3,.6,nd));col+=vec3(.9,.35,.15)*exp(-pow(nd*5.,2.))*.1;gl_FragColor=vec4(col,1.);}`}));
const clouds=new T.Mesh(new T.SphereGeometry(1.012,64,48),new T.MeshLambertMaterial({map:E.cloud,transparent:true,depthWrite:false,opacity:.63}));
  const haze=new T.Mesh(new T.SphereGeometry(1.18,96,64),new T.ShaderMaterial({
    side:T.BackSide,transparent:true,depthWrite:false,blending:T.AdditiveBlending,
    vertexShader:`varying vec3 n, v;
      void main(){vec4 p=modelViewMatrix*vec4(position,1.);
        n=normalMatrix*normal; v=p.xyz; gl_Position=projectionMatrix*p;}`,
    fragmentShader:`varying vec3 n,v;
      void main(){float d=max(0.,dot(normalize(n),normalize(v)));
        float h=clamp(d/.531,0.,1.);
        gl_FragColor=vec4(vec3(.034,.33,1.)*pow(h,5.)+vec3(.57,.86,1.)*pow(h,37.),1.);}`
  }));
  globe.add(earth,clouds,haze);

  const random=T.MathUtils.seededRandom;
  random(241);
  const sky=new T.Group();
  root.add(sky);
  for(let layer=0;layer<2;layer++){
    const stars=new T.BufferGeometry();
    stars.setAttribute('position',new T.Float32BufferAttribute(
      Array.from({length:layer?320:1800},()=>[(random()-.5)*12,(random()-.5)*6,-4-random()*4]).flat(),3));
    sky.add(new T.Points(stars,new T.PointsMaterial({
      color:layer?0xe1f6ff:0x7caaff,size:layer?1.7:1,sizeAttenuation:false,transparent:true,opacity:layer?.86:.55
    })));
  }

  const net=new T.Group();
  globe.add(net);
  const nodes=Array.from({length:46},(_,i)=>{
    const y=.98-1.96*(i+.5)/46, r=Math.sqrt(1-y*y);
    return V(r*Math.sin(i*2.4),y,r*Math.cos(i*2.4)).multiplyScalar(1.022);
  });
  const links=[];
  nodes.forEach((node,i)=>{
    nodes.slice(i+1).forEach(other=>{
      if(node.distanceTo(other)>.83) return;
      for(let j=0;j<24;j++) {
        for(const k of [j,j+1]) links.push(node.clone().lerp(other,k/24).setLength(1.022+.085*Math.sin(Math.PI*k/24)));
      }
    });
  });
  const lines=new T.LineSegments(new T.BufferGeometry().setFromPoints(links),
    new T.LineBasicMaterial({color:0x56cdff,transparent:true,depthWrite:false}));
  const dots=new T.Points(new T.BufferGeometry().setFromPoints(nodes),
    new T.PointsMaterial({color:0xbcfaff,size:5,sizeAttenuation:false,transparent:true,depthWrite:false}));
  net.add(lines,dots);
  const pulses=new T.BufferAttribute(new Float32Array(3*32),3).setUsage(T.DynamicDrawUsage);
  const sparks=new T.Points(new T.BufferGeometry().setAttribute('position',pulses),
    new T.PointsMaterial({color:0xe5ffff,size:3,sizeAttenuation:false,transparent:true,depthWrite:false}));
  sparks.frustumCulled=false;
  net.add(sparks);
  const page=manuscript(T);
  const sheets=[5,8,13,16,21,26].map((index,i)=>{
    const mesh=page.clone();
    mesh.material=page.material.clone();
    const dust=new T.Points(new T.BufferGeometry().setFromPoints(
      Array.from({length:22},()=>V(random()-.5,random()-.5,random()-.5))),
      new T.PointsMaterial({color:0x73eeff,size:2.3,sizeAttenuation:false,transparent:true,depthWrite:false}));
    const ring=new T.Mesh(new T.RingGeometry(.88,1,48),new T.MeshBasicMaterial({
      color:0x8cffff,transparent:true,depthWrite:false,side:T.DoubleSide,blending:T.AdditiveBlending
    }));
    ring.position.copy(nodes[index]).multiplyScalar(1.017);
    ring.quaternion.setFromUnitVectors(V(0,0,1),nodes[index].clone().normalize());
    net.add(ring);
    const trail=new T.Line(new T.BufferGeometry().setFromPoints(Array.from({length:18},()=>V())),
      new T.LineBasicMaterial({color:0x85eaff,transparent:true,depthWrite:false,blending:T.AdditiveBlending}));
    trail.frustumCulled=false;
    root.add(mesh,dust,trail);
    return {mesh,dust,ring,trail,goal:nodes[index],i};
  });

  const flyBy=deepSpace(T,root,random);
  const start=V(), tail=V(), hand=V(), target=V(), control=V();
  const inverseRoot=new T.Matrix4(), netToRoot=new T.Matrix4();
  let t=0,idleTime=0;
  const landing=V();
  const normal=V(0,0,1), up=V(0,1,0), direction=V();
  function update(p,delta,travel,speed){
    t+=delta;
    const a=C.aspect, mobile=a<=1 || innerWidth<760, s=Math.min(1,a*1.32);
    // The greeting has its own clock. Freeze it as scrolling starts, and
    // cross the short handoff in pose space without moving the page.
    if(travel<.01) idleTime=(idleTime+delta)%18;
    const idle=1-smoothstep(travel,0,.36);
    const beat=(a,b)=>smoothstep(idleTime,a,b);
    const deep=beat(0,2.7)-beat(2.7,5.4);
    const hello=beat(3.1,5.3)-beat(7.4,9.3);
    const sweepIn=beat(7.3,10.8)-beat(14,18);
    const wave=beat(4.8,5.5)-beat(7.1,7.8);
    const pull=beat(10.6,11.6)-beat(14.7,16);
    const load=beat(11.4,12.35)-beat(14.7,16);
    const toss=beat(12.35,12.95)-beat(14.7,16);
    const drift=beat(13,14.6)-beat(14.7,16);
    const departure=smoothstep(travel,2,3);
    const reveal=smoothstep(travel,1.04,1.64);
    // Local units are viewport heights at the explorer's focal plane.
    sky.position.set(-p*.42,p*.31,0);
    root.position.copy(C.position);
    root.quaternion.copy(C.quaternion);
    root.scale.setScalar(10);
    const z=-.5/Math.tan(C.fov*Math.PI/360);
    const radius=lerp(2.06,Math.min(mobile?.53:.76,a*(mobile?.69:.495)),reveal);
    globe.visible=travel<4.45;
    net.visible=travel<2.65;
    globe.scale.setScalar(radius);
    // Pull the same globe back to its orbital coordinates in camera space.
    globe.position.set(mobile?0:a*.515*reveal,
      lerp(-radius-.48,-(mobile?.425:.08),reveal),z*2.4);
    globe.rotation.set(0,.18*p,-.32*departure);
    const orbit=flyBy(travel,t,a,mobile,speed);
    if(orbit){
      globe.position.lerp(orbit.position,departure);
      globe.scale.setScalar(lerp(radius,orbit.scale,departure));
    }
    earth.rotation.set(-.66+.72*reveal,-1.9+p*.32+t*.013,0);
    clouds.rotation.set(-.66+.72*reveal,-1.9+p*.32+t*.016,0);
    // Re-evaluate the release pose for jumps and reverse scrolling. This keeps
    // the flight paths independent of the explorer's recoil and previous frames.
    const launch=1.36;
    function pose(u){
      const approach=smoothstep(u,.04,.88);
      const pass=mobile?0:smoothstep(u,.04,.31)*(1-smoothstep(u,.59,.91));
      const grip=smoothstep(u,.82,1.06);
      const wind=smoothstep(u,1,1.22);
      const cast=smoothstep(u,1.22,launch);
      const coast=smoothstep(u,launch,1.96);
      const recoil=smoothstep(u,1.31,1.67);
      const lift=.013*Math.sin(t*.78)+.006*Math.sin(t*.43);
      const x=lerp(mobile?-.31:-.35,mobile?-.15:.16,approach);
      const y=lerp(mobile?-.155:.063,mobile?-.135:.08,approach);
      rig.suit.position.set(
        a*(x-.035*wind+.018*cast-.045*recoil+(mobile?-1.1:.29)*coast)+.009*Math.sin(t*.53),
        lerp(y+lift,-.208+.007*Math.sin(t*.68),pass)+(mobile?.013:.048)*wind-(mobile?.002:.037)*cast+(mobile?-.18:.95)*coast,
        z-.09*Math.sin(Math.PI*approach)-.14*wind-.65*coast);
      rig.suit.scale.setScalar((.074+.071*approach-.035*recoil-.042*coast)*s*(1-.26*pass));
      rig.suit.rotation.set(.13+.14*wind+.17*cast-.25*coast+.045*Math.sin(t*.61),
        .49-.33*approach-.29*wind+.8*cast+.54*coast,
        -.51+.41*approach+.44*wind-.86*cast+.82*coast+.055*Math.sin(t*.66));
      if(idle>0){
        // Move in perspective, keeping the greeting beside the title on wide
        // screens and under the controls on narrow displays.
        const depth=z-.92*deep+.31*hello-.16*drift;
        const side=mobile?-.25+.15*deep+.10*hello+.14*sweepIn-.14*drift:
          -.35+.12*deep+.009*hello+.43*sweepIn-.15*drift;
        const height=mobile?-.183-.02*hello:
          .055+.06*deep-.265*(beat(7.2,8.6)-beat(16.5,18));
        const ratio=depth/z;
        rig.suit.position.x=lerp(rig.suit.position.x,side*a*ratio+.014*Math.sin(t*.72),idle);
        rig.suit.position.y=lerp(rig.suit.position.y,(height+lift)*ratio,idle);
        rig.suit.position.z=lerp(rig.suit.position.z,depth,idle);
        rig.suit.rotation.z=lerp(rig.suit.rotation.z,-.51+.49*hello+.38*sweepIn+.34*load-.72*toss+.07*Math.sin(t*.66),idle);
        rig.suit.rotation.y=lerp(rig.suit.rotation.y,.49-.49*hello-.32*sweepIn+.46*toss,idle);
        rig.suit.scale.multiplyScalar(1+idle*(.26*hello+.18*sweepIn));
      }
      rig.pose(lerp(smoothstep(u,.32,.79),sweepIn,idle),lerp(grip,pull,idle),
        lerp(wind,load,idle),lerp(cast,toss,idle),lerp(coast,drift,idle),t,wave*idle);
    }
    rig.suit.visible=travel<1.96;
    if(rig.suit.visible) pose(Math.min(travel,launch));
    root.updateMatrixWorld(true);
    inverseRoot.copy(root.matrixWorld).invert();
    netToRoot.multiplyMatrices(inverseRoot,net.matrixWorld);
    hand.setFromMatrixPosition(rig.glove.matrixWorld).applyMatrix4(inverseRoot);
    if(travel>launch && rig.suit.visible) pose(travel);

    sheets.forEach(({mesh,dust,goal,ring,trail,i})=>{
      const arrival=1.68+i*.046;
      const touch=14.02+i*.105;
      const gather=lerp(smoothstep(travel,.38+i*.069,.72+i*.05),
        beat(8.4+i*.24,10.28+i*.19)-beat(14.65,15.3),idle);
      const flight=beat(12.92,touch)-beat(14.65,15.3);
      const fly=lerp(T.MathUtils.clamp((travel-launch)/(arrival-launch),0,1),flight,idle);
      const impact=idle>0?beat(touch,touch+.55):smoothstep(travel,arrival,arrival+.14);
      const lx=(i-2.5)*.084+.042;
      landing.set(lx,Math.sqrt(1-lx*lx-(.24+.036*i)**2),.24+.036*i).multiplyScalar(1.022);
      landing.applyAxisAngle(up,-globe.rotation.y).lerp(goal,smoothstep(travel,.36,.9));
      ring.position.copy(landing).multiplyScalar(1.017);
      ring.quaternion.setFromUnitVectors(normal,direction.copy(landing).normalize());
      ring.visible=(travel>=arrival || (idle>0 && idleTime>=touch)) && impact<1;
      ring.scale.setScalar(.025+.19*impact);
      ring.material.opacity=.95*(1-impact)*(travel>=arrival?1:idle);
      mesh.visible=travel<arrival && !(idle===1 && idleTime>=touch && idleTime<15.3);
      dust.visible=trail.visible=mesh.visible && fly>0 && fly<1;
      if(!mesh.visible) return;
      start.set(a*(mobile?.05+.16*(i%3):.251+.076*(i%3)),
        (mobile?-.207:-.12)+(mobile?.115:.23)*(i%2)+.032*Math.sin(t*.6+i*4),z-.11*i);
      start.x*=1-.11*i/z;
      start.lerp(hand,gather);
      start.x+=gather*s*((i-2.5)*.009+idle*.017);
      start.y+=gather*s*(.044-.004*Math.abs(i-2.5));
      start.z+=gather*(.002*i+.008);
      target.copy(landing).applyMatrix4(netToRoot);
      control.copy(start).lerp(target,.37);
      control.x+=s*(.1+.052*(i-2.5))*(1-.47*idle);
      control.y+=lerp(s*(mobile?.12:.24)+.032*(2.5-i),.018+.012*(2.5-i),idle);
      control.z+=.41;
      function path(out,f){
        return out.copy(start).multiplyScalar((1-f)**2)
          .addScaledVector(control,2*f*(1-f)).addScaledVector(target,f*f);
      }
      path(mesh.position,fly);
      // Sweep under the hero actions until the discovery chapter takes over.
      const sweep=mobile?.012:lerp(lerp(-.098,.04,smoothstep(travel,.62,.76)),-.12,idle);
      mesh.position.y+=sweep*Math.sin(Math.PI*gather);
      mesh.rotation.set(.36*Math.sin(t*.7+i)*(1-gather)+fly*1.13,
        .55*Math.cos(i+t*.47)*(1-gather)+fly*(i%2?1:-1)*1.15,
        (1-gather)*(.6*Math.sin(i*14+t*.41))-.16*(i-2.5)*gather+fly*(i-2)*.48);
      const fade=smoothstep(fly,.84,1);
      mesh.scale.setScalar(s*(.84+.32*gather)*(1-.84*fade)*(1-.18*idle*gather));
      mesh.material.opacity=(1-fade)*(1-idle*(beat(touch-.09,touch)-beat(15.3+i*.13,16.2+i*.13)));
      if(!trail.visible) return;
      const points=trail.geometry.attributes.position;
      for(let j=0;j<points.count;j++){
        path(tail,Math.max(0,fly-.22*j/(points.count-1)));
        points.setXYZ(j,tail.x,tail.y,tail.z);
      }
      points.needsUpdate=true;
      trail.material.opacity=.62*Math.sin(Math.PI*fly)*(travel<launch?idle**4:1);
      dust.position.copy(mesh.position);
      dust.scale.setScalar(.065+.06*fade);
      dust.material.opacity=smoothstep(fly,.24,.87);
    });
    const formation=smoothstep(travel,1.68,2.02);
    const network=1-smoothstep(travel,2,2.65);
    lines.geometry.setDrawRange(0,2*Math.floor(links.length*formation/2));
    lines.material.opacity=.72*reveal*network;
    sparks.visible=formation>.05;
    if(sparks.visible){
      const count=Math.floor(pulses.count*formation);
      const paths=Math.floor(links.length/48);
      for(let j=0;j<count;j++){
        const offset=(t*.32+travel*.46+j*.618)%1*24;
        const k=Math.floor(j*paths/pulses.count)*48+2*Math.floor(offset);
        target.copy(links[k]).lerp(links[k+1],offset%1);
        pulses.setXYZ(j,target.x,target.y,target.z);
      }
      sparks.geometry.setDrawRange(0,count);
      sparks.material.opacity=.94*network;
      pulses.needsUpdate=true;
    }
    dots.material.opacity=smoothstep(travel,1.68,1.97)*network;
  }
  return {update};
}
