import type { Field } from "./wall.ts";

interface Metadata {
  version: number; points: number; cells: number; nodal: number; element: number;
  motion?: number; principal?: number; vectors?: number; vectorUnit?: string;
  limit?: number; exceeded?: number; violations?: number; peak: number; peakCell: number; peak_m?: number[];
}
export interface Volume {
  meta: Metadata; points: Float32Array; cells: Uint32Array; nodal: Float32Array;
  element: Float32Array; motion?: Float32Array; principal?: Float32Array; exceeded?: Uint32Array; vectors?: Float32Array;
  skin?: Uint32Array;
}
export function decode(meta: Metadata, part: (i: number) => Uint8Array): Volume {
  const block = (i: number, length?: number) => {
    const bytes = part(i);
    if (bytes.byteLength % 4 || (length !== undefined && bytes.byteLength !== 4 * length)) throw Error("Invalid volume size");
    return new Uint32Array(bytes.buffer, bytes.byteOffset, bytes.byteLength / 4);
  };
  const floats = (i: number, length?: number) => {
    const b = block(i, length), a = new Float32Array(b.buffer, b.byteOffset, b.length);
    if (!a.every(Number.isFinite)) throw Error("Nonfinite volume");
    return a;
  };
  const points = floats(meta.points), cells = block(meta.cells), n = points.length / 3, count = cells.length / 4;
  if (meta.version !== 1 || !Number.isInteger(n) || !Number.isInteger(count) || !count ||
      !Number.isInteger(meta.peakCell) || meta.peakCell < 0 || meta.peakCell >= count || !cells.every(i => i < n)) throw Error("Invalid tetrahedra");
  return { meta, points, cells, nodal: floats(meta.nodal,n), element: floats(meta.element,count),
    motion: meta.motion === undefined ? undefined : floats(meta.motion,n*3),
    principal: meta.principal === undefined ? undefined : floats(meta.principal,count),
    vectors: meta.vectors === undefined ? undefined : floats(meta.vectors,count*3),
    exceeded: meta.limit === undefined ? undefined : block(meta.exceeded!,count) };
}
const FACES = [[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]] as const;
/** Boundary faces (occurring once across all tetrahedra), stored as flat [cell, v0, v1, v2, ...]. */
function boundarySkin(v: Volume): Uint32Array {
  if (v.skin) return v.skin;
  const { cells, points } = v, n = points.length / 3, count = cells.length / 4;
  const numeric = n <= 131072;
  const seen = new Map<number | string, number>();
  for (let i = 0; i < count; i++) {
    const base = 4 * i;
    for (let f = 0; f < 4; f++) {
      let a = cells[base + FACES[f][0]], b = cells[base + FACES[f][1]], c = cells[base + FACES[f][2]];
      if (a > b) [a, b] = [b, a];
      if (b > c) [b, c] = [c, b];
      if (a > b) [a, b] = [b, a];
      const key = numeric ? a * 17179869184 + b * 131072 + c : `${a},${b},${c}`;
      seen.set(key, seen.has(key) ? -1 : i * 4 + f);
    }
  }
  const out: number[] = [];
  for (const tag of seen.values()) {
    if (tag < 0) continue;
    const cell = tag >>> 2, f = tag & 3, base = 4 * cell;
    out.push(cell, cells[base + FACES[f][0]], cells[base + FACES[f][1]], cells[base + FACES[f][2]]);
  }
  v.skin = new Uint32Array(out);
  return v.skin;
}
const sub = (a:number[],b:number[]) => a.map((x,i)=>x-b[i]);
const add = (a:number[],b:number[],k:number) => a.map((x,i)=>x+b[i]*k);
const dot = (a:number[],b:number[]) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const cross = (a:number[],b:number[]) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const unit = (a:number[]) => { const n=Math.hypot(...a); return a.map(x=>x/(n||1)); };
export function inspect(base:Field, mode:string, level:number, deform:number):Field | null {
  const v=base.volume;
  if (!v || !["x","y","z","i","c","p","e","v"].includes(mode) || (mode==="p"&&!v.principal) || (mode==="v"&&!v.vectors)) return null;
  const {points,cells,nodal,meta}=v;
  const axis="xzy".indexOf(mode);
  let name=base.fact.name, units=base.fact.unit, method="Cell maxima · no averaging";
  const data=mode==="p"?v.principal!:mode==="i"||axis>=0?nodal:mode==="v"?v.element.map((_,i)=>Math.hypot(...v.vectors!.subarray(3*i,3*i+3))):v.element;
  let low=Infinity, high=-Infinity;
  for(const x of data){low=Math.min(low,x); high=Math.max(high,x);}
  const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
  for(let j=0;j<points.length;j++){const a=j%3;min[a]=Math.min(min[a],points[j]);max[a]=Math.max(max[a],points[j]);}
  const diag=Math.hypot(...sub(max,min))||1;
  const iso=low+(high-low)*level/100;
  const pos=min[axis]+(max[axis]-min[axis])*(axis===2?100-level:level)/100;
  if (axis>=0) method=mode.toUpperCase()+" section · "+level+"% · nodal interpolation";
  if (mode==="i") method="Isosurface · "+iso.toPrecision(6)+" "+units;
  if (mode==="p") name="Maximum principal stress";
  if (mode==="v"){name="Vector magnitude";units=meta.vectorUnit??"";method="Sampled cell vectors";}
  if (mode==="c") method="Peak "+meta.peak.toPrecision(7)+" "+units+(meta.peak_m?" at ("+meta.peak_m.map(x=>(x*1000).toFixed(4)).join(", ")+") mm":"")+
    (meta.limit!==undefined?" · "+meta.violations+" cells above "+meta.limit+" "+units:"");
  const xyz:number[]=[], values:number[]=[], normals:number[]=[];
  const emit=(p:number[][],s:number[])=>{
    const n=unit(cross(sub(p[1],p[0]),sub(p[2],p[0])));
    if(!Math.hypot(...n))return;
    xyz.push(...p[0],...p[1],...p[2]);normals.push(...n,...n,...n);values.push(...s);
  };
  const vertex=(j:number)=>[0,1,2].map(a=>points[3*j+a]+(v.motion?.[3*j+a]??0)*deform);
  if(mode==="e"||mode==="p"){
    const skin=boundarySkin(v);
    for(let k=0;k<skin.length;k+=4){
      const val=data[skin[k]];
      emit([vertex(skin[k+1]),vertex(skin[k+2]),vertex(skin[k+3])],[val,val,val]);
    }
  }else{
  const stride=mode==="v"?Math.ceil(data.length/240):1;
  let peakVec=-1;
  if(mode==="v"){let best=-1;for(let i=0;i<data.length;i++)if(data[i]>best){best=data[i];peakVec=i;}}
  for(let i=0;i<cells.length/4;i++){
    if(mode==="v" && i%stride!==0 && i!==peakVec)continue;
    if(mode==="c" && i!==meta.peakCell && !v.exceeded?.[i])continue;
    const ids=Array.from(cells.subarray(4*i,4*i+4));
    const p=ids.map(vertex);
    const val=data[i];
    if(mode==="v"){
      if(!val)continue;
      const q=Array.from(v.vectors!.subarray(3*i,3*i+3)), dir=unit(q);
      const length=diag*0.032*(0.4+0.6*val/high);
      const mid=[0,1,2].map(a=>p.reduce((x,y)=>x+y[a]/4,0));
      const root=add(mid,dir,-0.5*length), tip=add(mid,dir,0.5*length), neck=add(root,dir,length*0.62);
      const side=unit(cross(dir,Math.abs(dir[0])<0.9?[1,0,0]:[0,1,0]));
      for(const d of [side,cross(dir,side)]){
        emit([add(neck,d,length*0.18),add(neck,d,-length*0.18),tip],[val,val,val]);
        emit([add(root,d,length*0.07),add(root,d,-length*0.07),neck],[val,val,val]);
        emit([add(root,d,length*0.07),neck,add(neck,d,length*0.07)],[val,val,val]);
        emit([add(root,d,-length*0.07),add(neck,d,-length*0.07),neck],[val,val,val]);
      }
    }else if(axis>=0||mode==="i"){
      const s=ids.map(j=>nodal[j]), d=p.map((a,j)=>axis>=0?a[axis]-pos:s[j]-iso);
      let a=[0,1,2,3].filter(j=>d[j]>=0), b=[0,1,2,3].filter(j=>d[j]<0);
      if(!a.length||!b.length)continue;
      if(a.length===3)[a,b]=[b,a];
      let grad:number[]|null=null;
      if(mode==="i"){
        const e1=sub(p[1],p[0]),e2=sub(p[2],p[0]),e3=sub(p[3],p[0]),det=dot(e1,cross(e2,e3));
        if(Math.abs(det)>1e-24){
          const c1=cross(e2,e3),c2=cross(e3,e1),c3=cross(e1,e2),d1=s[1]-s[0],d2=s[2]-s[0],d3=s[3]-s[0];
          grad=[0,1,2].map(k=>(c1[k]*d1+c2[k]*d2+c3[k]*d3)/det);
        }
      }
      const cut=(j:number,k:number)=>{const t=d[j]/(d[j]-d[k]);return {p:add(p[j],sub(p[k],p[j]),t),s:s[j]+t*(s[k]-s[j])};};
      const emitCut=(r:{p:number[];s:number}[])=>{
        const pts=r.map(c=>c.p), sc=r.map(c=>c.s);
        if(grad && dot(cross(sub(pts[1],pts[0]),sub(pts[2],pts[0])),grad)<0){[pts[1],pts[2]]=[pts[2],pts[1]];[sc[1],sc[2]]=[sc[2],sc[1]];}
        emit(pts,sc);
      };
      const q=[cut(a[0],b[0]),cut(a[0],b[1]),a.length===2?cut(a[1],b[1]):cut(a[0],b[2])];
      emitCut(q);
      if(a.length===2){q[1]=cut(a[1],b[0]);emitCut(q);}
    }else for(const face of FACES) emit(face.map(j=>p[j]),[val,val,val]);
  }
  }
  if(!values.length)return null;
  if(mode==="i"){
    const center=[0,1,2].map(k=>0.5*(min[k]+max[k]));
    let outward=0;
    for(let t=0;t<xyz.length;t+=9){
      const c=[0,1,2].map(k=>(xyz[t+k]+xyz[t+3+k]+xyz[t+6+k])/3);
      outward+=dot(sub(c,center),[normals[t],normals[t+1],normals[t+2]]);
    }
    const flip=outward<0?-1:1, inv=1/(diag*1e-4);
    const acc=new Map<string,number[]>();
    const key=(o:number)=>`${Math.round(xyz[o]*inv)},${Math.round(xyz[o+1]*inv)},${Math.round(xyz[o+2]*inv)}`;
    for(let t=0;t<xyz.length;t+=9){
      const p0=xyz.slice(t,t+3), p1=xyz.slice(t+3,t+6), p2=xyz.slice(t+6,t+9);
      const an=cross(sub(p1,p0),sub(p2,p0)).map(x=>x*flip);
      for(const o of [t,t+3,t+6]){
        const k=key(o), prev=acc.get(k);
        if(prev){prev[0]+=an[0];prev[1]+=an[1];prev[2]+=an[2];} else acc.set(k,[an[0],an[1],an[2]]);
      }
    }
    for(let o=0;o<xyz.length;o+=3){
      const sum=acc.get(key(o));
      if(sum && Math.hypot(...sum)>0){const u=unit(sum);normals[o]=u[0];normals[o+1]=u[1];normals[o+2]=u[2];}
    }
  }
  return {fact:{...base.fact,name,unit:units,low,high,method,note:method,magnify:undefined},points:new Float32Array(xyz),
    normals:new Float32Array(normals),order:Uint32Array.from({length:values.length},(_,i)=>i),
    values:[new Float32Array(values)],moves:[],shapes:[],film:[]};
}
