// Local +Y is up, +Z faces the viewer. Arm and knee pivots are in suit space.
export function explorer(T) {
  const suit = new T.Group();
  const shell = new T.MeshStandardMaterial({color:0xe1eafa, roughness:.59});
  const joint = new T.MeshStandardMaterial({color:0x222f46, roughness:.5});
  const trim = new T.MeshStandardMaterial({color:0x778798, metalness:.65});
  const signal = new T.MeshBasicMaterial({color:0x85eaff});
  const band = new T.MeshStandardMaterial({color:0xde5417});
  const glass = new T.MeshStandardMaterial({color:0x9d5723,metalness:.93,roughness:.15,envMapIntensity:1.9});
  const sphere = new T.SphereGeometry(1,28,18);
  const box = new T.BoxGeometry();
  function part(parent,material,x,y,z,w,h,d,geo=sphere) {
    const mesh = new T.Mesh(geo,material);
    mesh.position.set(x,y,z);
    mesh.scale.set(w,h,d);
    parent.add(mesh);
    return mesh;
  }
  function pivot(parent,x,y,z) {
    const node = new T.Group();
    parent.add(node);
    node.position.set(x,y,z);
    return node;
  }
  part(suit,shell,0,0,0,.42,.57,.31);
  part(suit,trim,0,.08,-.34,.81,1.11,.35,box);
  part(suit,shell,0,.08,-.4,.77,1.06,.37,box);
  part(suit,joint,0,-.32,0,.422,.13,.314);
  part(suit,shell,0,-.43,0,.405,.22,.31);
  part(suit,trim,0,.13,.285,.51,.34,.14,box);
  part(suit,joint,0,.13,.35,.44,.27,.06,box);
  part(suit,signal,0,.19,.384,.31,.045,.01,box);
  for (let j=-1;j<=1;j++) part(suit,j?trim:band,j*.12,.065,.39,.037,.037,.02);
  const head=pivot(suit,0,.45,0);
  part(head,joint,0,0,0,.39,.11,.36);
  part(head,shell,0,.34,0,.448,.45,.427);
  part(head,joint,0,.328,.151,.429,.383,.367);
  part(head,glass,0,.33,.192,.406,.36,.35);
  part(head,signal,-.18,.557,.402,.081,.013,.012).rotation.z=.36;
  const limbs = [-1,1].map(side=>{
    part(head,trim,side*.428,.32,.01,.048,.119,.11);
    part(head,signal,side*.37,.566,.13,.049,.038,.045);
    const shoulder=pivot(suit,side*.407,.264,0);
    part(shoulder,joint,0,0,0,.193,.19,.19);
    part(shoulder,shell,0,-.2,0,.179,.299,.181);
    part(shoulder,band,0,-.245,0,.183,.063,.185);
    const elbow=pivot(shoulder,0,-.457,0);
    part(elbow,joint,0,0,0,.144,.132,.147);
    part(elbow,shell,0,-.207,0,.152,.241,.15);
    for(let i=0;i<3;i++) part(elbow,shell,0,-.094-i*.062,0,.159,.051,.16);
    part(elbow,trim,0,-.4,0,.131,.078,.139);
    const palm=pivot(elbow,0,-.51,0);
    part(palm,shell,0,0,0,.107,.15,.115);
    part(palm,shell,-side*.089,-.025,.08,.05,.092,.044);
    const fingers=pivot(palm,0,-.084,0);
    for(let i=0;i<4;i++) part(fingers,joint,0,-.052,(i-1.5)*.046,.062,.068,.024);
    const hip=pivot(suit,side*.208,-.47,0);
    part(hip,shell,0,-.24,0,.198,.353,.21);
    part(hip,band,0,-.3,0,.2,.053,.21);
    const knee=pivot(hip,0,-.517,0);
    part(knee,joint,0,0,0,.17,.127,.18);
    part(knee,shell,0,-.255,0,.167,.297,.184);
    part(knee,trim,0,-.45,0,.163,.092,.173);
    part(knee,shell,0,-.564,.068,.174,.169,.257);
    part(knee,joint,0,-.674,.07,.181,.077,.262);
    const hose=new T.CatmullRomCurve3([
      new T.Vector3(side*.33,-.22,-.37),new T.Vector3(side*.53,-.48,0),
      new T.Vector3(side*.35,-.47,.26),new T.Vector3(side*.205,-.212,.258)]);
    part(suit,trim,0,0,0,1,1,1,new T.TubeGeometry(hose,22,.035,8,false));
    return {shoulder,elbow,palm,fingers,hip,knee};
  });
  return {
    suit, glove:limbs[1].palm,
    pose(reach,grip,wind,cast,coast,t,wave=0) {
      const load=wind-cast;
      const extend=cast-coast;
      head.rotation.set(.08+.26*cast+.08*grip,.49*reach-.31*load+.07*Math.sin(t*.54),-.1+.15*load);
      limbs.forEach(({shoulder,elbow,palm,fingers,hip,knee},i)=>{
        const drift=Math.sin(t*.65+i*3);
        const follow=Math.sin(t*.65+i*3-.64);
        // Curl the load towards the shoulder, then unfold elbow and wrist.
        shoulder.rotation.z=i ? .84+.96*reach-.85*grip+.61*load+.57*extend : -.59-.19*drift+.32*load-.64*extend;
        shoulder.rotation.x=i ? -.33-.15*drift-.38*grip+.53*extend : -.22-.33*load-.18*follow;
        elbow.rotation.x=i ? -.82+.49*reach-1.12*grip+1.25*extend : -.85+.24*follow-.36*load;
        elbow.rotation.z=i ? .28+.66*grip+.62*load-.88*extend : -.24;
        palm.rotation.z=i ? -.46*load-.25*cast : .16*follow;
        fingers.rotation.z=i ? -1.1*(grip-cast) : .23;
        if(i && wave>0){
          const salute=Math.sin(t*6.4);
          shoulder.rotation.z=T.MathUtils.lerp(shoulder.rotation.z,1.72,wave);
          shoulder.rotation.x*=1-wave;
          elbow.rotation.x*=1-wave;
          elbow.rotation.z=T.MathUtils.lerp(elbow.rotation.z,1.31+salute*.42,wave);
          palm.rotation.z+=wave*(.24+.22*salute);
          head.rotation.y*=1-wave;
          head.rotation.z+=wave*.12;
        }
        hip.rotation.z=(i?1:-1)*(.23+.076*drift+.12*extend);
        hip.rotation.x=i ? -.64+.21*follow-.38*load : -.12-.42*extend+.12*follow;
        knee.rotation.x=i ? .78+.34*load-.15*follow : .55+.21*follow+.39*extend;
      });
    }
  };
}
