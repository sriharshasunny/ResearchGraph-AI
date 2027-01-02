import { solarSystem } from './solar.js';
// All distances use the same camera space as the explorer. Scrubbing the
// timeline in reverse retraces the flight, including individual foreground stars.
export function deepSpace(T,root,random){
  function group(){
    const g=new T.Group();
    root.add(g);
    return g;
  }
  const solar=solarSystem(T,root);
  const galaxy=group();
  const vertexShader=`
    varying vec2 coord;
    void main(){
      coord=uv*2.-1.;
      gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
    }`;
  function veil(parent,scale,fragmentShader){
    const material=new T.ShaderMaterial({
      vertexShader,fragmentShader:'varying vec2 coord; uniform float reveal;\n'+fragmentShader,
      transparent:true,depthWrite:false,uniforms:{reveal:{value:0}}
    });
    const mesh=new T.Mesh(new T.PlaneGeometry(scale,scale),material);
    parent.add(mesh);
    return mesh;
  }
  // The solar neighborhood is already around us at the start of the pullback.
  // Perspective compresses the same points into the galactic disk as we leave.
  const local=new T.BufferGeometry(), xyz=[], light=[], sizes=[];
  const palette=[[.66,.81,1],[1,.79,.51],[.86,.92,1],[.52,.7,1]];
  for(let j=0;j<1250;j++){
    const phi=random()*Math.PI*2, d=.18+random()**.73*1.35;
    const thickness=.28*(random()+random()-1);
    xyz.push(d*Math.cos(phi),.52*d*Math.sin(phi)+thickness,.85*(random()-.5));
    light.push(...palette[j%4]);
    sizes.push(j<12?18+random()*26:1.8+random()**5*11);
  }
  local.setAttribute('position',new T.Float32BufferAttribute(xyz,3));
  local.setAttribute('tint',new T.Float32BufferAttribute(light,3));
  local.setAttribute('diameter',new T.Float32BufferAttribute(sizes,1));
  const neighbors=new T.Points(local,new T.ShaderMaterial({
    uniforms:{strength:{value:0},resolution:{value:1}},
    transparent:true,depthWrite:false,blending:T.AdditiveBlending,
    vertexShader:`attribute vec3 tint;attribute float diameter;
      varying vec3 colorV; uniform float resolution;
      void main(){
        colorV=tint;
        vec4 view=modelViewMatrix*vec4(position,1.);
        gl_Position=projectionMatrix*view;
        gl_PointSize=max(1.2,diameter*resolution*40./max(.25,-view.z));
      }`,
    fragmentShader:`varying vec3 colorV;uniform float strength;
      void main(){
        vec2 p=gl_PointCoord*2.-1.;
        float r=length(p);
        float glow=exp(-5.*r)+2.*exp(-95.*r*r);
        gl_FragColor=vec4(colorV*glow,strength*(1.-smoothstep(.65,1.,r)));
      }`
  }));
  root.add(neighbors);
  // A tilted stellar disk, with a warm core and four loosely wound arms.
  const core=veil(galaxy,2.8,`
    void main(){
      float r=length(coord);
      float a=atan(coord.y,coord.x+.00001);
      float arm=pow(.5+.5*cos(4.*a-18.*sqrt(r)),3.);
      vec3 col=vec3(.24,.34,.95)*(.36+.55*arm)*exp(-3.*r)
              +vec3(1.,.54,.31)*exp(-10.*r)+vec3(1.)*exp(-26.*r);
      gl_FragColor=vec4(col,reveal*(1.-smoothstep(.61,1.,r)));
    }`);
  core.material.blending=T.AdditiveBlending;
  const stars=[],colors=[];
  for(let j=0;j<24000;j++){
    const r=random()**1.32;
    const a=j%4*Math.PI/2+9*Math.sqrt(r/1.4)+(random()+random()-1)*.68;
    const d=.028+.083*r;
    stars.push(r*Math.cos(a)+(random()-.5)*d,r*Math.sin(a)+(random()-.5)*d,(random()-.5)*(.055+.12*Math.exp(-r*10)));
    const l=.27+random()*.7;
    colors.push(l*(1-.54*r),l*(.72+.11*r),l*(.48+1.18*r));
  }
  const disk=new T.BufferGeometry();
  disk.setAttribute('position',new T.Float32BufferAttribute(stars,3));
  disk.setAttribute('color',new T.Float32BufferAttribute(colors,3));
  const swarm=new T.Points(disk,new T.PointsMaterial({vertexColors:true,transparent:true,
    depthWrite:false,blending:T.AdditiveBlending,size:2.1,sizeAttenuation:false,opacity:.67}));
  galaxy.add(swarm);

  // A distant cloud moves more slowly than the nearby flight particles.
  const nebula=new T.Sprite(new T.SpriteMaterial({
    map:new T.TextureLoader().load('./maps/neb11.png'),depthWrite:false,
    blending:T.AdditiveBlending,transparent:true
  }));
  nebula.scale.setScalar(14);
  root.add(nebula);
  const streaks=[];
  for(let i=0;i<2200;i++){
    const x=(random()-.5)*10,y=(random()-.5)*6,z=-random()*16;
    streaks.push(x,y,z,x,y,z);
  }
  const field=new T.BufferGeometry();
  field.setAttribute('position',new T.Float32BufferAttribute(streaks,3));
  field.setAttribute("end",new T.Float32BufferAttribute(Array.from({length:4400},(_,i)=>i%2),1));
  const dust=new T.LineSegments(field,new T.ShaderMaterial({
    uniforms:{distanceZ:{value:0},stretch:{value:0}},transparent:true,depthWrite:false,
    blending:T.AdditiveBlending,
    vertexShader:`attribute float end;uniform float distanceZ,stretch;varying float glow;
      void main(){
        vec3 p=position;
        float depth=mod(-p.z-distanceZ,16.);
        float tail=end;
        p.z=-depth-tail*(.007+stretch*.12);
        glow=(1.-tail*.92)*smoothstep(.2,1.,depth)*(1.-smoothstep(5.,16.,depth));
        gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.);
      }`,
    fragmentShader:`varying float glow;void main(){gl_FragColor=vec4(.57,.8,1.,glow*.74);}`
  }));
  dust.frustumCulled=false;
  root.add(dust);
  const {smoothstep}=T.MathUtils;
  return (travel,t,a,mobile,speed)=>{
    const earthOrbit=solar(travel,t,a,mobile);
    const flight=Math.max(0,travel-2);
    nebula.visible=dust.visible=flight>0;
    nebula.position.set(mobile?0:2.5*a,mobile?-2.25:-.45,-15);
    nebula.material.opacity=smoothstep(flight,0,.7)*(.48+.67*Math.exp(-5*(travel-4)**2));
    nebula.material.rotation=.27+t*.009;
    dust.material.uniforms.distanceZ.value=-flight*3.1;
    dust.material.uniforms.stretch.value=Math.min(1,Math.abs(speed)*.33);
    dust.position.x=.32*Math.sin(flight*1.3);
    // The Sun recedes into a field of nearby stars. Turn away from the
    // disk plane only after its central bulge comes into view.
    const nearby=smoothstep(travel,3,4);
    const diskView=smoothstep(travel,4,5);
    const overhead=smoothstep(travel,5,6);
    const cx=mobile?0:.234, cy=mobile?-.215:-.015;
    const span=Math.min(mobile?.89:1.24,a*(mobile?1.58:.92));
    const distance=2.55+nearby*1.55+diskView*6;
    neighbors.visible=travel>3 && travel<5;
    neighbors.position.set(cx*a*distance*.689,cy*distance*.689,-distance);
    neighbors.scale.setScalar(span*.92);
    neighbors.rotation.z=.24;
    neighbors.material.uniforms.strength.value=nearby*(1-diskView);
    neighbors.material.uniforms.resolution.value=Math.min(1.8,innerHeight/660);
    galaxy.visible=travel>3.45;
    const depth=2.45+diskView*1.05+overhead*1.1;
    galaxy.position.set(cx*a*depth*.689,cy*depth*.689,-depth);
    galaxy.scale.setScalar(span*(.91-.36*diskView+.05*overhead));
    galaxy.rotation.set(1.49-.17*diskView-.67*overhead,0,.24,'ZXY');
    const visible=smoothstep(travel,3.45,4.95);
    core.material.uniforms.reveal.value=visible;
    const density=Math.min(1,innerHeight*span/850);
    swarm.material.size=1.1+.7*density;
    swarm.material.opacity=visible*(.14+.26*density)*(.34+.66*overhead);
    swarm.rotation.z=core.rotation.z=.36+t*.002;
    return earthOrbit;
  };
}
