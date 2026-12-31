import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { decode, inspect } from "../src/lib/inspection.ts";

test("tetrahedral interpolation, unaveraged peak and deformation", () => {
  const arrays = [
    new Float32Array([0,0,0, 1,0,0, 0,1,0, 0,0,1]),
    new Uint32Array([0,1,2,3]), new Float32Array([0,1,0,0]), new Float32Array([10]),
    new Float32Array([0,0,0, 0.1,0,0, 0,0,0, 0,0,0]), new Float32Array([11])
  ];
  const meta = {version:1,points:0,cells:1,nodal:2,element:3,peak:10,peakCell:0,motion:4,principal:5};
  const part = i => new Uint8Array(arrays[i].buffer);
  const f = {fact:{name:"Stress", unit:"MPa"}, volume:decode(meta,part)};
  const plane = inspect(f,"x",50,0);
  assert.deepEqual([...plane.values[0]],[0.5,0.5,0.5]);
  assert.equal(inspect(f,"c",50,0).fact.high,10);
  assert.equal(inspect(f,"p",50,0).fact.high,11);
  assert.ok(Math.max(...inspect(f,"e",50,1).points)>1);
  assert.ok(inspect(f,"i",50,0).values[0].every(v=>v===0.5));
  assert.equal(inspect(f,"v",50,0),null);
  arrays[1][0]=4;
  assert.throws(()=>decode(meta,part),/tetrahedra/);
});

test("real ovsolid sleeve exports", {skip: !process.env.OV_VIEW_FIXTURE}, () => {
  for(const kind of ["temperature","stress"]){
    const data = readFileSync(process.env.OV_VIEW_FIXTURE+"/simulation_"+kind+".glb");
    const size = data.readUInt32LE(12);
    const doc = JSON.parse(data.subarray(20,20+size).toString());
    const fact = doc.asset.extras.field;
    const volume = decode(fact.volume, i=>{
      const {byteOffset,byteLength}=doc.bufferViews[i];
      return data.subarray(28+size+byteOffset,28+size+byteOffset+byteLength);
    });
    for(const k of (kind==="temperature"?"ecvxyzi":"ecpxyzi")){
      const result=inspect({fact,volume},k,50,1);
      assert.ok(result?.points.length && result.points.every(Number.isFinite), k);
      assert.ok(result.normals.every(Number.isFinite));
      assert.equal(result.values[0].length*3,result.points.length);
    }
  }
});
