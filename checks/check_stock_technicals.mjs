import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {technicalSeries,technicalPosition} from "../xuheng/desk/stock-technicals.js";
import {researchPrices} from "../xuheng/desk/stock-analysis.js";

const near=(a,b,tolerance=1e-9)=>assert.ok(Number.isFinite(a)&&Math.abs(a-b)<=tolerance,`${a} != ${b}`);
const points=values=>values.map((adj,i)=>({d:String(i).padStart(8,"0"),adj}));
const rising=technicalSeries(points(Array.from({length:30},(_,i)=>100+i)));
assert.equal(rising[11].rsi,null);near(rising[12].rsi,100);
assert.equal(rising[18].boll,null);
near(rising[19].boll.middle,109.5);
near(rising[19].boll.upper,109.5+2*Math.sqrt(33.25));
near(rising[19].boll.lower,109.5-2*Math.sqrt(33.25));
const reversal=technicalSeries(points([...Array.from({length:13},(_,i)=>100+i),111]));
near(reversal.at(-1).rsi,100*11/12);
const flat=technicalSeries(points(Array(30).fill(50))).at(-1);
near(flat.rsi,50);near(flat.boll.lower,50);near(flat.boll.upper,50);
near(technicalPosition(flat,50).bandwidth,0);
const falling=technicalSeries(points(Array.from({length:30},(_,i)=>100-i)));
near(falling.at(-1).rsi,0);
assert.equal(technicalPosition(falling.at(-1),70).strength,"低位");

const observations=points(Array.from({length:250},(_,i)=>100+.1*i+Math.sin(i/3)*5));
const full=technicalSeries(observations),prefix=technicalSeries(observations.slice(0,170));
assert.deepEqual(full.slice(0,170),prefix); // Future observations never change past indicators.
const scaled=technicalSeries(observations.map(p=>({...p,adj:p.adj*3})));
for(let i=20;i<full.length;i++){
  near(full[i].rsi,scaled[i].rsi);
  near(full[i].boll.lower*3,scaled[i].boll.lower);
}
const broken=technicalSeries([...observations.slice(0,30),{d:"missing",adj:NaN},...observations.slice(30,50)]);
assert.equal(broken[31].rsi,null);assert.equal(broken[42].rsi,null);
assert.ok(Number.isFinite(broken[43].rsi));assert.equal(broken[49].boll,null);assert.ok(broken[50].boll);
const dates=Array.from({length:35},(_,i)=>new Date(Date.UTC(2026,0,i+1)).toISOString().slice(0,10).replaceAll("-",""));
const bars=dates.map((day,i)=>({day,volume:100,close:i<20?100:50,pre_close:i<20?100:50,high:i<20?100:50,low:i<20?100:50}));
const split=technicalSeries(researchPrices(bars,dates).points).at(-1);
near(split.rsi,50);near(split.boll.middle,50); // Split-adjusted flat price is not an RSI selloff.
const paused=researchPrices(bars.map((b,i)=>i===23?{...b,volume:0}:b),dates);
assert.equal(technicalSeries(paused.points).length,34);

// Optional independent reference: official technical values downloaded for three stocks.
if(process.argv[2]){
  for(const symbol of ["600519.SH","000001.SZ","300750.SZ"]){
    const raw=JSON.parse(readFileSync(`${process.argv[2]}/${symbol}-tushare.json`,"utf8"));
    const official=raw.items.map(row=>Object.fromEntries(raw.fields.map((f,i)=>[f,row[i]]))).sort((a,b)=>a.trade_date.localeCompare(b.trade_date));
    const calculated=technicalSeries(official.map(r=>({d:r.trade_date,adj:r.close_qfq})));
    const comparisons=official.slice(-100).map((r,i)=>{
      const c=calculated[calculated.length-100+i];
      return {rsi:Math.abs(c.rsi-r.rsi_qfq_12),lower:Math.abs(c.boll.lower-r.boll_lower_qfq),middle:Math.abs(c.boll.middle-r.boll_mid_qfq),upper:Math.abs(c.boll.upper-r.boll_upper_qfq)};
    });
    const maxError=Object.fromEntries(["rsi","lower","middle","upper"].map(k=>[k,Math.max(...comparisons.map(r=>r[k]))]));
    console.log(JSON.stringify({symbol,referenceRows:official.length,compared:comparisons.length,maxError,latest:calculated.at(-1)}));
    assert.ok(maxError.rsi<0.002,`${symbol}: RSI differs from the independent reference`);
    assert.ok(Math.max(maxError.lower,maxError.middle,maxError.upper)<0.002,`${symbol}: BOLL differs from the independent reference`);
    const local=JSON.parse(readFileSync(`${process.argv[2]}/${symbol}-local.json`,"utf8"));
    const bars=local.rows.map(row=>Object.fromEntries(local.fields.map((f,i)=>[f,row[i]])));
    const price=researchPrices(bars,local.calendar), localValues=technicalSeries(price.points);
    const reference=new Map(official.map(r=>[r.trade_date,r]));
    const localEnd=localValues.at(-1), endReference=reference.get(localEnd.d);
    const scale=price.end.adj/endReference.close_qfq;
    near(localEnd.rsi,endReference.rsi_qfq_12,0.002);
    for(const key of ["lower","middle","upper"]){
      const field=key==="middle"?"mid":key;
      near(localEnd.boll[key],endReference[`boll_${field}_qfq`]*scale,0.002);
    }
    console.log(JSON.stringify({symbol,siteDate:localEnd.d,siteRSI:localEnd.rsi,referenceRSI:endReference.rsi_qfq_12,siteBoll:localEnd.boll,referenceBollRescaled:{lower:endReference.boll_lower_qfq*scale,middle:endReference.boll_mid_qfq*scale,upper:endReference.boll_upper_qfq*scale}}));
  }
}
console.log("PASS: RSI boundaries, Wilder recurrence, population BOLL, warmup, missing data, split adjustment, scale invariance, and no future data.");
