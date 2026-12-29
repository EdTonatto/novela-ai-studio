
'use strict';
const surface=document.querySelector('#screen'),canvas=document.querySelector('#gl'),ctx=surface.getContext('2d'),gl=canvas.getContext('webgl',{antialias:true,preserveDrawingBuffer:true,alpha:false});
const software=!gl,soft=software?(canvas.getContext('2d')):null;let queued=[],softVP=null,softEye=null;
const P=Math.PI,clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x)),ease=x=>{x=clamp(x);return x*x*(3-2*x)},mix=(a,b,t)=>a+(b-a)*t,lerp=(a,b,t)=>a.map((v,i)=>mix(v,b[i],t));
const id=()=>[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1],mul=(a,b)=>{let o=Array(16).fill(0);for(let c=0;c<4;c++)for(let r=0;r<4;r++)for(let k=0;k<4;k++)o[c*4+r]+=a[k*4+r]*b[c*4+k];return o};
const tr=(x,y,z)=>{let m=id();m[12]=x;m[13]=y;m[14]=z;return m},sc=(x,y,z)=>[x,0,0,0,0,y,0,0,0,0,z,0,0,0,0,1],rx=a=>[1,0,0,0,0,Math.cos(a),Math.sin(a),0,0,-Math.sin(a),Math.cos(a),0,0,0,0,1],ry=a=>[Math.cos(a),0,-Math.sin(a),0,0,1,0,0,Math.sin(a),0,Math.cos(a),0,0,0,0,1],rz=a=>[Math.cos(a),Math.sin(a),0,0,-Math.sin(a),Math.cos(a),0,0,0,0,1,0,0,0,0,1];
const sub=(a,b)=>a.map((x,i)=>x-b[i]),dot=(a,b)=>a.reduce((s,x,i)=>s+x*b[i],0),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],norm=a=>{let l=Math.hypot(...a)||1;return a.map(x=>x/l)};
function look(eye,center){const z=norm(sub(eye,center)),x=norm(cross([0,1,0],z)),y=cross(z,x);return [x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-dot(x,eye),-dot(y,eye),-dot(z,eye),1]}
function perspective(fov,aspect,n,f){let t=1/Math.tan(fov/2);return [t/aspect,0,0,0,0,t,0,0,0,0,(f+n)/(n-f),-1,0,0,2*f*n/(n-f),0]}
const vs='attribute vec3 aPos;attribute vec3 aNormal;uniform mat4 model,vp;varying vec3 N,W;void main(){vec4 p=model*vec4(aPos,1.);W=p.xyz;mat3 basis=mat3(model);vec3 weights=vec3(dot(basis[0],basis[0]),dot(basis[1],basis[1]),dot(basis[2],basis[2]));N=normalize(basis*(aNormal/max(weights,vec3(.00001))));gl_Position=vp*p;}';
const fs='precision mediump float;uniform vec4 tint;uniform vec3 eye;varying vec3 N,W;void main(){vec3 n=normalize(N);float key=max(0.,dot(n,normalize(vec3(-.55,.8,.55))));float rim=max(0.,dot(n,normalize(vec3(.65,.42,-.7))));float ao=.78+.22*clamp(W.y,0.,1.);float grain=fract(sin(dot(floor(W*145.),vec3(12.9898,78.233,37.719)))*43758.5453);vec3 col=tint.rgb*(.46+.59*key)*ao+vec3(.10,.16,.24)*rim+.035*vec3(1.,.7,.4)*key;col*=.96+.08*grain;float fog=smoothstep(12.,30.,distance(eye,W));gl_FragColor=vec4(mix(col,vec3(.18,.25,.35),fog),tint.a);}';
function shader(type,s){let x=gl.createShader(type);gl.shaderSource(x,s);gl.compileShader(x);if(!gl.getShaderParameter(x,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(x));return x}
let prog=null,loc=null;if(gl){prog=gl.createProgram();gl.attachShader(prog,shader(gl.VERTEX_SHADER,vs));gl.attachShader(prog,shader(gl.FRAGMENT_SHADER,fs));gl.linkProgram(prog);if(!gl.getProgramParameter(prog,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(prog));gl.useProgram(prog);
loc={p:gl.getAttribLocation(prog,'aPos'),n:gl.getAttribLocation(prog,'aNormal'),m:gl.getUniformLocation(prog,'model'),vp:gl.getUniformLocation(prog,'vp'),t:gl.getUniformLocation(prog,'tint'),eye:gl.getUniformLocation(prog,'eye')};}
function mesh(vertices){if(software)return {vertices};let b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STATIC_DRAW);return {b,count:vertices.length/6}}
function roundCube(){let v=[],N=software?3:12;const vert=(face,u,w)=>{let p=face===0?[.5,u,w]:face===1?[-.5,u,w]:face===2?[u,.5,w]:face===3?[u,-.5,w]:face===4?[u,w,.5]:[u,w,-.5];let q=p.map(x=>clamp(x,-.37,.37)),n=norm(sub(p,q));return [...q.map((x,i)=>x+.13*n[i]),...n]};for(let f=0;f<6;f++)for(let i=0;i<N;i++)for(let j=0;j<N;j++){let a=i/N-.5,b=j/N-.5,c=a+1/N,d=b+1/N;v.push(...vert(f,a,b),...vert(f,c,b),...vert(f,c,d),...vert(f,a,b),...vert(f,c,d),...vert(f,a,d))}return mesh(v)}
function sphere(){let v=[],U=software?10:32,V=software?6:20;const a=(u,w)=>{let p=[Math.sin(w)*Math.cos(u),Math.cos(w),Math.sin(w)*Math.sin(u)];return [...p.map(x=>x*.5),...p]};for(let i=0;i<U;i++)for(let j=0;j<V;j++){let x=i/U*2*P,y=j/V*P,X=(i+1)/U*2*P,Y=(j+1)/V*P;v.push(...a(x,y),...a(X,y),...a(X,Y),...a(x,y),...a(X,Y),...a(x,Y))}return mesh(v)}
const box=roundCube(),ball=sphere();
const hex=h=>{if(typeof h!=='string')return h;return [parseInt(h.slice(1,3),16)/255,parseInt(h.slice(3,5),16)/255,parseInt(h.slice(5,7),16)/255,1]};
function draw(shape,m,c){if(software){queued.push({shape,m,c:hex(c)});return}gl.bindBuffer(gl.ARRAY_BUFFER,shape.b);gl.enableVertexAttribArray(loc.p);gl.enableVertexAttribArray(loc.n);gl.vertexAttribPointer(loc.p,3,gl.FLOAT,false,24,0);gl.vertexAttribPointer(loc.n,3,gl.FLOAT,false,24,12);gl.uniformMatrix4fv(loc.m,false,m);gl.uniform4fv(loc.t,hex(c));gl.drawArrays(gl.TRIANGLES,0,shape.count)}
function part(parent,pos,size,c,shape=box,rotation=id()){draw(shape,mul(mul(mul(parent,tr(...pos)),rotation),sc(...size)),c)}
function transform(m,p,w=1){return [m[0]*p[0]+m[4]*p[1]+m[8]*p[2]+m[12]*w,m[1]*p[0]+m[5]*p[1]+m[9]*p[2]+m[13]*w,m[2]*p[0]+m[6]*p[1]+m[10]*p[2]+m[14]*w,m[3]*p[0]+m[7]*p[1]+m[11]*p[2]+m[15]*w]}
function softwareRender(){
 const w=canvas.width,h=canvas.height;const grad=soft.createLinearGradient(0,0,0,h);grad.addColorStop(0,'#243b55');grad.addColorStop(.53,'#617f91');grad.addColorStop(.54,'#687c7a');grad.addColorStop(1,'#b8aa93');soft.fillStyle=grad;soft.fillRect(0,0,w,h);const faces=[];
 for(const {shape,m,c} of queued){
   const mv=mul(softVP,m),v=shape.vertices;
   for(let j=0;j<v.length;j+=18){
     let world=transform(m,v.slice(j,j+3)),n=norm(transform(m,v.slice(j+3,j+6),0).slice(0,3)),view=sub(softEye,world.slice(0,3));
     if(dot(n,view)<=0)continue;
     let p=[0,6,12].map(k=>transform(mv,v.slice(j+k,j+k+3)));
     if(p.some(x=>x[3]<.06))continue;
     let pts=p.map(x=>[(x[0]/x[3]+1)*w/2,(-x[1]/x[3]+1)*h/2]);
     if(pts.every(x=>x[0]<0)||pts.every(x=>x[0]>w)||pts.every(x=>x[1]<0)||pts.every(x=>x[1]>h))continue;
     let key=Math.max(0,dot(n,[-.49,.72,.49])),rim=Math.max(0,dot(n,[.61,.39,-.66])),ao=.78+.22*clamp(world[1]);
     const col=c.slice(0,3).map((x,i)=>Math.round(clamp(x*(.46+.59*key)*ao+[.10,.16,.24][i]*rim+.035*[1,.7,.4][i]*key)*255));
     faces.push({pts,z:p.reduce((s,x)=>s+x[3],0)/3,col:'rgba('+col.join(',')+','+c[3]+')'});
   }
 }
 faces.sort((a,b)=>b.z-a.z);soft.lineWidth=.6;soft.lineJoin='round';
 for(const f of faces){soft.fillStyle=soft.strokeStyle=f.col;soft.beginPath();soft.moveTo(...f.pts[0]);soft.lineTo(...f.pts[1]);soft.lineTo(...f.pts[2]);soft.closePath();soft.fill();soft.stroke()}
}
const I=id(),B=(p,s,c,r)=>part(I,p,s,c,box,r),S=(p,s,c)=>part(I,p,s,c,ball);
function shadow(x,z,r){if(gl)gl.depthMask(false);part(I,[x,.015,z],[r,.023,r*.54],[.08,.10,.14,.35],ball);if(gl)gl.depthMask(true)}
function tree(x,z){B([x,.83,z],[.17,1.65,.17],'#835b47');S([x,1.9,z],[1.3,1.5,1.25],'#72998c');S([x-.37,1.65,z+.17],[.85,1.1,.86],'#4c8177');S([x+.34,1.85,z+.13],[.9,1.05,.9],'#83a890')}
function setting(){
 if(!software){B([0,-.18,0],[24,.34,25],'#657c79');B([0,-.028,0],[8,.14,10],'#c8b9a3');}
 for(let x=-4;x<=4;x+=.8)for(let z=-3.8;z<=3.8;z+=.8)B([x,-.006,z],[.76,.045,.76],(Math.round(x*10+z*10)%2?'#b9ada0':'#c4b9a8'));
 B([0,.06,-4.0],[10,.15,.36],'#847c70');
 for(let i=0;i<5;i++){let x=-6+i*3.0,z=-5.6+(i%2)*.2,h=3.3+(i%3)*.5;B([x,h/2,z],[2.8,h,1.5],['#b27e7a','#8497aa','#d1b59a','#7d9d9b','#ae9bb0'][i]);B([x,h+.11,z],[2.98,.26,1.69],'#34495a');for(let j=-1;j<=1;j++){B([x+j*.76,1.9,z+.76],[.56,.88,.11],'#e1cfaa');B([x+j*.76,1.9,z+.83],[.43,.72,.08],'#496e84');B([x+j*.76,1.9,z+.89],[.04,.75,.04],'#c5d3db')}B([x,.57,z+.8],[.77,1.1,.12],'#534a47')}
 for(let x of [-3.5,3.5]){tree(x,-2.7);B([x,.32,-2.6],[1.25,.55,1.25],'#936b51');B([x,2.15,-1],[.08,4.3,.08],'#405967');S([x,4.31,-1],[.40,.48,.40],'#ffe2a2')}
 B([2.75,.58,-.8],[1.65,.15,.43],'#80574c');B([2.75,.95,-1.03],[1.65,.64,.12],'#966859');for(let x of [2.1,3.4])B([x,.28,-.8],[.13,.55,.35],'#4a5962');
}
const kid={skin:'#e7b48e',hair:'#483533',shirt:'#e8ae52',pants:'#34677b',shoe:'#e3e1cc',s:.88},mom={skin:'#bd815f',hair:'#51342b',shirt:'#ba647a',pants:'#615a76',shoe:'#f2d9bc',s:1.10};
function actor(p,x,z,yaw,kneel,walk,reach,emotion,t,act="idle",mouth="rest",energy=1){
 let phase=t*(act==="run"?17:12), bob=walk*.035*(1-Math.cos(phase*2)),root=mul(mul(tr(x,-.37*kneel+bob,z),ry(yaw)),sc(p.s,p.s,p.s));
 shadow(x,z,.97*p.s);
 const drawp=(m,pos,size,color,shape=box,rot=id())=>part(m,pos,size,color,shape,rot);
 let torso=mul(root,tr(0,.8,0)); torso=mul(torso,rx(-.12*kneel+reach*.05));
 drawp(torso,[0,.38,0],[.79,.78,.44],p.shirt);
 if(p.clothing==="hoodie"||p.clothing==="sweater"){drawp(torso,[0,.14,.245],[.41,.22,.065],p.shirt);for(let side of [-1,1])drawp(torso,[side*.11,.58,.245],[.028,.25,.025],"#ded8cd")}
 if(p.clothing==="jacket"||p.clothing==="uniform"){drawp(torso,[0,.37,.235],[.045,.65,.035],"#ded8cd");for(let i=0;i<3;i++)drawp(torso,[.06,.21+i*.16,.256],[.07,.07,.04],"#c2a372",ball)}
 if(p.clothing==="dress")drawp(torso,[0,.03,0],[.87,.42,.54],p.shirt);
 drawp(torso,[0,.65,.23],[.16,.12,.07],'#e9d7ae');drawp(torso,[0,.79,0],[.20,.21,.20],p.skin,ball);
 let head=mul(mul(torso,tr(0,1.05,0)),rz(.04*Math.sin(t*1.8)*(1-reach)));head=mul(head,rx(.12*kneel-.07*reach));
 drawp(head,[0,.04,0],[.78,.76,.67],p.skin,p.style==="fruit"||p.style==="stylized"?ball:box);
 if(p.style==="fruit"){drawp(head,[0,.48,0],[.10,.26,.12],"#657447",box,rz(.22));drawp(head,[.15,.47,0],[.30,.095,.17],"#719455",ball,rz(.35))}
 else if(p.hairstyle!=="bald"){drawp(head,[0,.38,-.04],[.85,.27,.76],p.hair);drawp(head,[0,.16,-.28],[.83,.74,.23],p.hair);if(p.hairstyle==="long")drawp(head,[0,-.23,-.34],[.81,.58,.24],p.hair);if(p.hairstyle==="bun")drawp(head,[0,.40,-.40],[.42,.41,.36],p.hair,ball);if(p.hairstyle==="curly")for(let i=-2;i<=2;i++)drawp(head,[i*.16,.41,.13],[.24,.24,.28],p.hair,ball)}
 if(p.accessory==="hat")drawp(head,[0,.47,.02],[.89,.15,.82],p.shirt);

 for(const side of [-1,1]){drawp(head,[side*.39,.01,0],[.15,.21,.19],p.skin,ball);if(p.style!=="fruit"&&p.hairstyle!=="bald")drawp(head,[side*.28,.25,.30],[.24,.18,.15],p.hair,box,rz(side*.09));let blink=Math.abs(Math.sin(t*1.47+.5))>.996?.10:1;
 const ey=emotion==='happy'?.075:.115;drawp(head,[side*.15,.09,.345],[.115,ey*blink,.035],'#263345',ball);drawp(head,[side*.15-.014,.115,.366],[.035,.035*blink,.02],'#fdf9ed',ball);drawp(head,[side*.24,-.025,.327],[.12,.06,.02],'#d88379',ball);drawp(head,[side*.15,.232,.34],[.135,.036,.025],p.hair,box,rz(side*(emotion==='sad'?.22:-.05)))}
 drawp(head,[0,.005,.355],[.10,.105,.10],p.skin,ball);
 if(p.accessory==="glasses"){for(let side of [-1,1]){drawp(head,[side*.15,.17,.385],[.21,.027,.025],"#4b4241");drawp(head,[side*.15,.02,.385],[.21,.027,.025],"#4b4241");for(let k of [-1,1])drawp(head,[side*.15+k*.095,.095,.385],[.025,.15,.025],"#4b4241")}drawp(head,[0,.095,.39],[.12,.025,.025],"#4b4241")}
 if(mouth!=="rest"&&mouth!=="closed"){let h=mouth==="open"?.115:mouth==="round"?.09:.04;drawp(head,[0,-.11,.365],[mouth==="round"?.075:.15,h,.025],"#633942",ball)}
 else
 if(emotion==='happy'){for(let i=-3;i<=3;i++)drawp(head,[i*.032,-.103+i*i*.0025,.356],[.046,.022,.024],'#633942',ball)}else{for(let i=-2;i<=2;i++)drawp(head,[i*.037,-.10-i*i*.0025,.356],[.05,.024,.025],'#633942',ball)}
 for(const side of [-1,1]){
 let leg=mul(mul(root,tr(side*.20,.79,0)),rx(side*.52*Math.sin(phase)*walk-.55*kneel));drawp(leg,[0,-.21,0],[.32,.43,.34],p.pants);let knee=mul(mul(leg,tr(0,-.40,0)),rx(Math.max(0,-side*Math.sin(phase))*walk*.6+1.02*kneel));drawp(knee,[0,-.17,0],[.29,.37,.32],p.pants);drawp(knee,[0,-.36,.07],[.35,.19,.47],p.shoe);
 let lift=act==="wave"&&side===1?1.7:act==="celebrate"?1.35:act==="talk"?.38*(.5+.5*Math.sin(t*4+side))*energy:1.20*reach;
 let arm=mul(mul(mul(torso,tr(side*.47,.66,0)),rz(side*(.10+.36*reach+(act==="wave"&&side===1?.8:0)))),rx(-lift-side*.35*Math.sin(phase)*walk));drawp(arm,[0,-.17,0],[.29,.37,.30],p.shirt);
 let elbow=mul(mul(arm,tr(0,-.32,0)),rx(-.15-.66*reach));elbow=mul(elbow,rz(-side*.17*reach));drawp(elbow,[0,-.15,0],[.245,.32,.24],p.skin);drawp(elbow,[0,-.33,.01],[.26,.23,.25],p.skin,ball);
 }
}
function kiosk(t){B([0,.68,-.35],[.67,1.34,.51],'#364d62');B([0,1.33,-.35],[.77,.54,.55],'#d8b06c');B([0,1.34,-.055],[.51,.31,.06],'#283c51');B([0,1.35,-.013],[.27,.055,.025],'#e6b767');B([0,.9,-.06],[.27,.12,.04],'#748a93');let inserted=ease((t-4.2)/1.0);if(t>=3.6&&t<5.35){let coin=mul(mul(tr(.04,1.65-.31*inserted,.24-.25*inserted),ry(t*2)),rx(.12));part(coin,[0,0,0],[.26,.26,.055],'#ffce68',ball);part(coin,[0,0,.026],[.16,.16,.02],'#c88b39',ball)}}
// The timeline contains already synchronized frame ranges, camera shots, actors and visemes.
const plan=window.NOVELA_PLAN,profiles=Object.fromEntries(plan.characters.map(c=>[c.id,c.profile]));
let lastScene=null;
const roomLocations=new Set(["home","room","bedroom","kitchen","hospital","school","shop"]);
function settingFor(d){
 if(!roomLocations.has(d.location)){setting();if(d.location==="park"||d.location==="forest"||d.location==="playground")for(let x of [-2.8,2.8])tree(x,-1.8);return}
 if(!software)B([0,-.16,0],[16,.3,16],"#bca68f");
 for(let x=-4;x<=4;x++)for(let z=-3;z<=3;z++)B([x,-.025,z],[.96,.045,.96],"#bca68f");
 B([0,2,-3.4],[10,4,.3],"#b9c7c7");B([0,.16,-3.19],[10,.32,.07],"#7d8f91");
 B([-2,2.3,-3.17],[2.2,1.8,.13],"#f5e4c9");B([-2,2.3,-3.07],[2,1.6,.12],"#7197b4");B([-2,2.3,-2.98],[.06,1.7,.06],"#e9e2ca");
 if(d.location==="school"||d.location==="shop"){B([2.1,1.05,-2.5],[2.2,.12,.75],"#98664a");for(let x of [1.2,3.1])B([x,.5,-2.5],[.16,1,.5],"#51616b");B([2,2.6,-3.16],[2.4,1.2,.16],"#526f64")}
 else{B([2.2,.50,-2.1],[2.3,.8,.92],"#9a8caa");B([2.2,.96,-2.49],[2.3,.72,.24],"#a798b1");B([2.2,.90,-2.21],[.56,.3,.35],"#e4bb82")}
 for(let i=0;i<3;i++){B([.35+i*.55,2.75,-3.15],[.44,.5,.1],"#876f5c");B([.35+i*.55,2.75,-3.08],[.36,.42,.06],["#91adb3","#dfb68c","#89a593"][i])}
}
function propAt(name,x,z,t){
 const m=tr(x,.35,z);
 if(name==="coin"){part(m,[0,.3,0],[.27,.27,.07],"#e9b34b",ball,ry(t*.8))}
 else if(name==="books"){for(let i=0;i<3;i++)part(m,[0,i*.13,0],[.50,.13,.35],["#b85f66","#3e8294","#d7b377"][i])}
 else if(name==="ball"||name==="heart"){part(m,[0,.15,0],[.4,.4,.4],name==="heart"?"#c75567":"#e9b566",ball)}
 else if(name==="clock"){part(m,[0,.25,0],[.47,.47,.10],"#ddd8bd",ball);part(m,[0,.32,.06],[.027,.22,.027],"#455261",box,rz(t*.4))}
 else if(name==="flower"){part(m,[0,.1,0],[.06,.6,.06],"#428275");part(m,[0,.4,0],[.30,.30,.19],"#d87e93",ball)}
 else if(name==="teddy"||name==="dog"){part(m,[0,.14,0],[.35,.36,.3],"#ae825e",ball);part(m,[0,.43,0],[.40,.36,.35],"#bd9671",ball);for(let side of [-1,1])part(m,[side*.16,.57,0],[.17,.17,.16],"#ae825e",ball)}
 else if(name==="lemonade"){part(m,[0,.15,0],[.22,.35,.23],"#e4ce73");part(m,[.04,.42,0],[.025,.25,.025],"#eae8d7")}
 else if(name==="umbrella"){part(m,[0,.38,0],[.038,.76,.038],"#52656c");part(m,[0,.77,0],[.6,.22,.6],"#c77586",ball)}
 else {part(m,[0,.17,0],[name==="phone"?.23:.42,name==="phone"?.42:.42,name==="phone"?.065:.42],name==="gift"?"#d57991":"#516b81");if(name==="gift")part(m,[0,.4,0],[.14,.08,.4],"#e0b96b")}
}
const emotionMap={joy:"happy",tender:"happy",happy:"happy",sad:"sad",worried:"sad",surprised:"surprised"};
const sceneProgress=(f,a,b)=>clamp((f-a)/Math.max(1,b-a));
function currentActor(s,shot,cid,i,f){
 const cast=s.direction.cast,n=cast.length,t=sceneProgress(f,s.frame_start,s.frame_end),u=sceneProgress(f,shot.start_frame,shot.end_frame),a=(shot.actors||[]).find(a=>a.character_id===cid);
 const baseX=(i-(n-1)*.5)*(s.direction.action==="hug"?1.15:1.4),baseZ=(i%2)*.18;
 let x=baseX,z=baseZ,yaw=n>1?(i<n/2?.36:-.36):0,act=s.direction.action,emotion=s.direction.expression,energy=1,kneel=0,walk=0,reach=0;
 if(a){x=mix(a.x,a.end_x??a.x,ease(u));z=-mix(a.y,a.end_y??a.y,ease(u));act=a.action;emotion=a.emotion;energy=a.energy;
 if(a.look_at){const other=(shot.actors||[]).find(b=>b.character_id===a.look_at);if(other){const ox=mix(other.x,other.end_x??other.x,ease(u)),oz=-mix(other.y,other.end_y??other.y,ease(u));if(Math.hypot(ox-x,oz-z)>.05)yaw=Math.atan2(ox-x,oz-z)}}
 }else if(act==="hug"&&n>=2&&i<2){let k=ease(t*2);x+=i===0?.24*k:-.24*k;yaw=i===0?1.10:-1.10}
 if(act==="walk"||act==="run"){walk=.85*energy;if(!a)x+=Math.sin(t*3.14)*.38}
 if(act==="hug")reach=.85*ease(u*3);if(act==="give"||act==="pick_up"||act==="react")reach=.63*ease(u*3);if(act==="kneel")kneel=ease(u*3);
 if(act==="hug"&&profiles[cid].body==="adult")kneel=.6*ease(u*3);
 const perf=s.performance?.[cid]||{};const em=[...(perf.expressions||[])].reverse().find(e=>e.frame<=f);if(!a&&em)emotion=em.emotion;
 const mouth=[...(perf.visemes||[])].reverse().find(e=>e.frame<=f)?.shape||"rest";
 // Non-speakers keep natural idle motion rather than repeating speech gestures.
 if(act==="talk"&&mouth==="rest")act="idle";
 return {x,z,yaw,act,emotion:emotionMap[emotion]||"neutral",kneel,walk,reach,energy,mouth};
}
function renderFrame(f){
 f=Math.max(1,Math.min(plan.frame_end,Math.round(f)));
 const s=plan.scenes.find(s=>f>=s.frame_start&&f<=s.frame_end);if(!s)throw Error("Frame outside timeline");
 const shot=s.shots.find(q=>f>=q.start_frame&&f<=q.end_frame)||s.shots[0];const t=(f-s.frame_start)/plan.fps,u=ease(sceneProgress(f,shot.start_frame,shot.end_frame)),cast=s.direction.cast;
 const actors=cast.map((cid,i)=>({cid,...currentActor(s,shot,cid,i,f)})),focus=actors.find(a=>a.cid===shot.focus)||actors[0],mode=shot.mode;
 let target=[0,1.20,0],dist=8.0,fov=.78;
 if(actors.length){target[0]=actors.reduce((a,b)=>a+b.x,0)/actors.length;target[2]=actors.reduce((a,b)=>a+b.z,0)/actors.length;dist=Math.max(7.1,(Math.max(...actors.map(a=>a.x))-Math.min(...actors.map(a=>a.x))+1.6)*2.15)}
 if(mode==="close"&&focus){target=[focus.x,profiles[focus.cid].body==="adult"?2.05:1.65,focus.z];dist=3.3;fov=.58}
 if(mode==="medium"||mode==="two_shot"){dist=Math.max(5.6,dist*.82);fov=.70}
 if(mode==="detail"&&s.direction.props.length){target=[0,.65,.3];dist=2.6;fov=.53}
 if(mode==="over_shoulder"&&focus){target=[focus.x,profiles[focus.cid].body==="adult"?1.98:1.62,focus.z];dist=4.5;fov=.55}
 let angle=(shot.angle??1)*.35;if(shot.motion==="orbit")angle+=.38*(u-.5);
 if(shot.motion==="push")dist*=1-.12*u;if(shot.motion==="pull")dist*=1+.12*u;
 let eye=[target[0]+Math.sin(angle)*dist+(shot.motion==="track"?.7*(u-.5):0),target[1]+.46,target[2]+Math.cos(angle)*dist];
 const vp=mul(perspective(fov,canvas.width/canvas.height,.08,55),look(eye,target));if(software){queued=[];softVP=vp;softEye=eye}else{gl.viewport(0,0,canvas.width,canvas.height);gl.enable(gl.DEPTH_TEST);gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);let tint={day:[.27,.36,.44],warm:[.34,.30,.32],cool:[.19,.28,.40],dramatic:[.14,.20,.31]}[s.direction.mood]||[.27,.36,.44];gl.clearColor(...tint,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.uniformMatrix4fv(loc.vp,false,vp);gl.uniform3fv(loc.eye,eye)}
 settingFor(s.direction);
 for(let i=0;i<s.direction.props.length;i++)propAt(s.direction.props[i],(i%2?1:-1)*(i?1.45:0),.27,t);
 for(const a of actors){const p=profiles[a.cid];const skin=p.style==="fruit"?({apple:"#c96061",orange:"#e29b49",pear:"#a2bb65",banana:"#e5c450",strawberry:"#ca6d83"}[p.fruit]||p.skin):p.skin;actor({...p,skin,shoe:"#e4dbcb",s:p.body==="adult"?1.10:.88},a.x,a.z,a.yaw,a.kneel,a.walk,a.reach,a.emotion,t,a.act,a.mouth,a.energy)}
 if(s.rule_effect==="barrier"){if(gl)gl.depthMask(false);B([0,1.25,.35],[.05,2.4,2],[.91,.25,.35,.26]);if(gl)gl.depthMask(true)}
 if(s.rule_effect==="coins"&&!s.direction.props.includes("coin"))propAt("coin",0,.3,t);
 if(software)softwareRender();ctx.drawImage(canvas,0,0);
 // Export is intentionally visual-only; existing assembly adds captions, voice and sound.
 lastScene=s.id;return {scene:s.id,frame:f,software};
}
window.novelaRenderFrame=renderFrame;
window.novelaReady=true;
