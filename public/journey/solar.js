// Compressed orbital distances keep the whole system readable on a phone.
export function solarSystem(T,root){
  const system=new T.Group();
  root.add(system);
  const plane=new T.Group();
  system.add(plane);
  const sun=new T.Mesh(new T.SphereGeometry(.126,64,40),new T.ShaderMaterial({
    uniforms:{clock:{value:0}},
    vertexShader:`varying vec3 local,n,v;
      void main(){
        local=position*8.;
        n=normalMatrix*normal;
        vec4 pos=modelViewMatrix*vec4(position,1.);
        v=-pos.xyz;
        gl_Position=projectionMatrix*pos;
      }`,
    fragmentShader:`varying vec3 local,n,v;uniform float clock;
      void main(){
        vec3 p=local*13.;
        float f=0.;
        for(int i=0;i<4;i++){
          p+=sin(p.yzx+clock*.3);
          f+=sin(p.x)*sin(p.y)*sin(p.z)*.25;
          p=p.zxy*1.83;
        }
        float edge=pow(1.-max(0.,dot(normalize(n),normalize(v))),.6);
        gl_FragColor=vec4(1.,.89+.46*f-.41*edge,.39+.48*f-.32*edge,1.);
      }`
  }));
  const glow=new T.Mesh(new T.PlaneGeometry(1.45,1.45),new T.ShaderMaterial({
    transparent:true,blending:T.AdditiveBlending,depthWrite:false,
    uniforms:{clock:{value:0}},
    vertexShader:`varying vec2 p;
      void main(){
        p=uv*2.-1.;
        vec4 center=modelViewMatrix*vec4(0.,0.,0.,1.);
        center.xy+=position.xy*length(modelMatrix[0].xyz);
        gl_Position=projectionMatrix*center;
      }`,
    fragmentShader:`varying vec2 p;uniform float clock;
      void main(){
        float d=length(p),a=atan(p.y,p.x+.00001);
        float ray=.76+.14*sin(37.*a+clock)+.1*sin(81.*a-clock*.6);
        float haze=ray*exp(-7.*max(0.,d-.165))*(1.-smoothstep(.6,1.,d));
        float streak=exp(-abs(p.y)*124.)*pow(max(0.,1.-abs(p.x)),2.);
        gl_FragColor=vec4(vec3(1.,.45,.12)*haze+vec3(1.,.76,.39)*streak,1.);
      }`
  }));
  system.add(sun,glow);
  const loader=new T.TextureLoader();
  const planets=[
    [.20,.014,0xb9a898,2.6], [.28,.023,0xffd397,.4],
    [.37,.027,0x479ff5,4.1], [.46,.021,0xff744b,1.25],
    [.62,.071,0xffc292,3.32], [.79,.057,0xffdb99,5.84],
    [.98,.039,0x91ebf2,2.35], [1.14,.038,0x5389ff,.74]
  ].map(([radius,size,color,phase],i)=>{
    const points=Array.from({length:160},(_,j)=>{
      const a=j*Math.PI/80;
      return new T.Vector3(radius*Math.cos(a),0,radius*Math.sin(a));
    });
    const orbit=new T.LineLoop(new T.BufferGeometry().setFromPoints(points),
      new T.LineBasicMaterial({color:0xb6d6ff,transparent:true,opacity:.29,depthWrite:false}));
    const map=[null,'venus',null,'mars','sat','sat','ice','vio'][i];
    const ball=new T.Mesh(new T.SphereGeometry(size,36,24),new T.ShaderMaterial({
      uniforms:{tint:{value:new T.Color(color)},surface:{value:map?loader.load('./maps/'+map+'.png'):null},
        light:{value:new T.Vector3()}},
      vertexShader:`varying vec3 n;varying vec2 st;
        void main(){st=uv;n=normal;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
      fragmentShader:`uniform vec3 tint,light; uniform sampler2D surface; varying vec3 n;varying vec2 st;
        void main(){
          vec3 albedo=${map?'mix(texture2D(surface,st).rgb,tint,.46)':'tint'};
          float day=max(0.,dot(normalize(n),light));
          gl_FragColor=vec4(albedo*(.17+1.27*pow(day,.68)),1.);
        }`
    }));
    if(i===5){
      const rings=new T.Mesh(new T.RingGeometry(size*1.26,size*2.03,80),
        new T.MeshBasicMaterial({color:0xe0bd85,side:T.DoubleSide,transparent:true,opacity:.72}));
      rings.rotation.x=Math.PI/2;
      ball.add(rings);
    }
    plane.add(orbit,ball);
    return {orbit,ball,radius,phase};
  });
  const earthOrbit={position:new T.Vector3(),scale:1};
  const {smoothstep,lerp}=T.MathUtils;
  return (travel,t,a,mobile)=>{
    const enter=smoothstep(travel,2,3);
    const exit=smoothstep(travel,3,4.45);
    const wide=enter*(1-exit);
    system.visible=travel<4.45;
    if(!system.visible) return;
    const depth=lerp(18,6,enter)+exit*13;
    const x=lerp(mobile?.315:.37,mobile?0:.234,enter)-exit*.036;
    const y=lerp(mobile?-.045:.263,mobile?-.215:-.015,enter)+exit*.041;
    system.position.set(x*a*.689*depth,y*.689*depth,-depth);
    const scale=Math.min(mobile?.92:1.31,a*(mobile?1.47:.81));
    system.scale.setScalar(scale*(1-.99*exit));
    sun.scale.setScalar(lerp(1.4,1,enter));
    glow.scale.copy(sun.scale);
    glow.material.uniforms.clock.value=sun.material.uniforms.clock.value=t;
    plane.visible=wide>0;
    if(!plane.visible) return;
    plane.rotation.set(.55+.16*enter+.14*exit,0,-.21,'ZXY');
    plane.updateMatrix();
    planets.forEach(({orbit,ball,radius,phase},i)=>{
      const theta=phase+t*.053/Math.pow(radius,1.15);
      const show=smoothstep(wide,i*.042,.5+i*.045);
      ball.position.set(radius*Math.cos(theta),0,radius*Math.sin(theta));
      // Keep the actual landing globe on the third orbit, never a second Earth.
      if(i===2){
        ball.visible=false;
        earthOrbit.position.copy(ball.position).applyMatrix4(plane.matrix)
          .multiplyScalar(system.scale.x).add(system.position);
        earthOrbit.scale=.027*system.scale.x;
      }
      ball.scale.setScalar(show);
      ball.material.uniforms.light.value.copy(ball.position).normalize().negate();
      orbit.material.opacity=.31*show*smoothstep(enter,.32,.88);
    });
    return earthOrbit;
  };
}
