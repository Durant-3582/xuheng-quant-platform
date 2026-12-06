// Run with node --experimental-vm-modules checks/check_technical_charts.mjs.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createContext,SourceTextModule,SyntheticModule} from "node:vm";

const calls=[],tip={style:{},offsetWidth:140,offsetHeight:50,hidden:true};
const ctx={};
for(const name of ["scale","fillRect","beginPath","moveTo","lineTo","closePath","fill","stroke","fillText","setLineDash","arc"]){
  ctx[name]=(...args)=>calls.push([name,...args]);
}
const wrap={querySelector:()=>tip,innerHTML:""};
const canvas={parentElement:wrap,isConnected:true,clientWidth:600,clientHeight:165,
  getContext:()=>ctx,getBoundingClientRect:()=>({left:0})};
let disconnected=0;
const context=createContext({document:{getElementById:()=>canvas},window:{devicePixelRatio:1},
  ResizeObserver:class{observe(){}disconnect(){disconnected++;}}});
const root=new URL("../xuheng/desk/",import.meta.url);
// Compile the actual browser modules as ESM, including template-building code.
for(const name of ["stock-view.js","stock-technicals.js"]){
  new SourceTextModule(readFileSync(new URL(name,root),"utf8"),{context});
}
const module=new SourceTextModule(readFileSync(new URL("lab.js",root),"utf8"),{context});
await module.link(specifier=>new SyntheticModule(specifier.includes("bridge")?["request"]:["rank"],function(){
  this.setExport(specifier.includes("bridge")?"request":"rank",()=>{});
},{context}));
await module.evaluate();
const {draw}=module.namespace;
const dates=Array.from({length:13},(_,i)=>"202601"+String(i+1).padStart(2,"0"));
const cleanup=draw("test",[{name:"RSI",data:dates.map((d,i)=>[d,i===12?48:null])}],
  {yRange:[0,100],ticks:[0,30,50,70,100],guides:[30,70],dates});
assert.equal(calls.filter(c=>c[0]==="arc").length,1,"First valid RSI must remain visible as a point");
assert.equal(calls.find(c=>c[0]==="arc")[1],588,"RSI must use the same date domain as the price chart");
for(const tick of ["0","30","50","70","100"])assert.ok(calls.some(c=>c[0]==="fillText"&&c[1]===tick));
for(const call of calls)for(const value of call.slice(1))if(typeof value==="number")assert.ok(Number.isFinite(value));
canvas.onkeydown({key:"ArrowRight",preventDefault(){}});
assert.match(tip.textContent,/2026-01-13\nRSI 48.00/);
cleanup();assert.equal(disconnected,1);

calls.length=0;
draw("test",[{name:"price",data:[["20260101",10],["20260102",12]]},
  {name:"upper",data:[["20260101",11],["20260102",13]],dash:[4,3]}],
  {envelope:{data:[["20260101",9,11],["20260102",11,13]]}})();
assert.ok(calls.some(c=>c[0]==="closePath"),"BOLL envelope should be filled");
assert.ok(calls.some(c=>c[0]==="setLineDash"&&c[1].join(",")==="4,3"));
draw("test",[{name:"empty",data:[["20260101",null]]}]);
assert.match(wrap.innerHTML,/没有共同的有效数据/);
console.log("PASS: browser modules parse, RSI 0–100 scale, shared date axis, first valid point, keyboard readings, BOLL envelope, empty data, and observer cleanup.");
