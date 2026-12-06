import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {alignIndices, indexCodes} from "../xuheng/desk/index-math.js";

const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-9, `${a} != ${b}`);
const calendar=["20260105","20260106","20260107","20260108","20260109"];
const bars=values=>values.map((close,i)=>({day:calendar[i],close}));
const a={code:"a",name:"A",bars:bars([100,110,88,99,108.9])};
const entry=(code,values)=>({code,name:code,bars:bars(values)});
const five=[a,entry("b",[200,220,176,198,217.8]),entry("c",[10,11,8.8,9.9,10.89]),
  entry("d",[1000,1100,880,990,1089]),entry("e",[50,55,44,49.5,54.45])];
const window={from:calendar[0],to:calendar.at(-1),calendar};
const out=alignIndices(five,window);
assert.equal(out.traces.length,5);assert.deepEqual(out.dates,calendar);
for(const t of out.traces){
  near(t.data[0][1],100);near(t.data.at(-1)[1],108.9);near(t.total,8.9);near(t.drawdown,-20);
  // Independent sample SD of [10%, -20%, 12.5%, 10%].
  const r=[.1,-.2,.125,.1],mean=.03125;
  near(t.volatility, Math.sqrt(r.reduce((s,v)=>s+(v-mean)**2,0)/3)*Math.sqrt(252)*100);
  assert.equal(t.returnSamples,4);
}
assert.equal(new Set(out.traces.map(t=>t.color)).size,5);
assert.deepEqual(indexCodes("a",["a","b","b","c","d","e","f"]),["a","b","c","d","e"]);
assert.throws(()=>alignIndices([...five,entry("f",[1,2])],window));
assert.throws(()=>alignIndices([a,a],window));

// Different inception dates and interior gaps: no fill, no multi-day return annualization.
const gap=entry("b",[null,220,null,198,217.8]);
const g=alignIndices([a,gap],window);
assert.deepEqual(g.dates,[calendar[1],calendar[3],calendar[4]]);
near(g.traces[0].total,-1);near(g.traces[0].drawdown,-10);
assert.equal(g.skipped,1);assert.equal(g.skippedReturns,1);
assert.equal(g.traces[0].returnSamples,1);assert.equal(g.traces[0].volatility,null);
assert.equal(g.traces[0].data[0][1],100);
const one=alignIndices([a,entry("b",[null,null,40,null,null])],window);
assert.equal(one.dates.length,1);assert.equal(one.traces[0].total,null);assert.equal(one.traces[0].drawdown,null);
assert.equal(alignIndices([a,entry("b",[])],window).dates.length,0);
const flat=alignIndices([entry("flat",[10,10,10,10,10])],window);
assert.equal(flat.traces[0].volatility,0);assert.equal(flat.traces[0].drawdown,0);
assert.equal(alignIndices([a],{...window,calendar:[]}).traces[0].volatility,null);

// Invalid and conflicting quotes are missing, unsorted ISO dates are normalized.
const invalid=entry("x",[100,0,Infinity,99,108.9]);
invalid.bars.push({day:"2026-01-05",close:101},{day:"20260230",close:10});
invalid.bars.reverse();
assert.deepEqual(alignIndices([a,invalid],window).dates,calendar.slice(3));
const clipped=alignIndices(five,{...window,from:"2026-01-06",to:"2026-01-08"});
assert.deepEqual(clipped.dates,calendar.slice(1,4));
near(clipped.traces[0].total,-10);
assert.throws(()=>alignIndices([a],{...window,from:"20260230"}));

// Optional production data exported independently by the Python verification.
if(process.argv[2]){
  const fixture=JSON.parse(readFileSync(process.argv[2],"utf8"));
  for(const c of fixture.cases){
    const actual=alignIndices(c.entries,c.window);
    assert.deepEqual(actual.dates,c.expected.dates);
    actual.traces.forEach((t,i)=>{
      for(const key of ["total","drawdown","volatility"]){
        if(c.expected.metrics[i][key]===null)assert.equal(t[key],null);
        else near(t[key],c.expected.metrics[i][key]);
      }
      assert.equal(t.returnSamples,c.expected.metrics[i].returnSamples);
    });
    console.log("REAL DATA PASS:",c.name,actual.dates.length,actual.dates[0],actual.dates.at(-1));
  }
}
console.log("PASS: five series, common dates, normalization, independent risk metrics, gaps, short history, empty data, invalid/duplicate prices, and selection limit.");
