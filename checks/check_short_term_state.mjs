import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {shortTermState,technicalSeries} from "../xuheng/desk/stock-technicals.js";
import {assessment,researchPrices,signalHistory,signalRating,simulateYear,relativeHistory} from "../xuheng/desk/stock-analysis.js";

const point=(session,close=100)=>({session,d:`202601${String(session+1).padStart(2,"0")}`,adj:close});
const reading=(p,rsi=50,lower=90,upper=110)=>({d:p.d,rsi,boll:{lower,middle:(lower+upper)/2,upper}});
const sample=(rows)=>{
  const points=rows.map(([session,close])=>point(session,close));
  return [points,points.map((p,i)=>reading(p,rows[i][2]))];
};
assert.equal(shortTermState([],[]).code,"insufficient");
assert.equal(shortTermState([point(0)],[]).code,"insufficient");
for(const [close,rsi,code] of [[110,70,"hot"],[90,30,"cold"],[110,69.999,"normal"],[109.999,70,"normal"],[90,30.001,"normal"],[90.001,30,"normal"]]){
  const p=point(0,close);
  assert.equal(shortTermState([p],[reading(p,rsi)]).code,code,`boundary ${close}, ${rsi}`);
}
assert.equal(shortTermState(...sample([[0,110,75],[1,105,65]])).code,"cooling");
assert.equal(shortTermState(...sample([[0,90,25],[1,95,35]])).code,"repair");
assert.equal(shortTermState(...sample([[0,110,75],[1,115,75]])).code,"hot","Strong continuation is not reversed by overbought readings");
assert.equal(shortTermState(...sample([[0,90,25],[1,85,25]])).code,"cold","Oversold alone must not become repair");
assert.equal(shortTermState(...sample([[0,110,75],[1,115,65]])).code,"normal","RSI easing alone is insufficient");
assert.equal(shortTermState(...sample([[0,90,25],[1,95,30]])).code,"normal","Repair requires crossing above 30");
assert.equal(shortTermState(...sample([[0,110,75],[1,105,70]])).code,"normal","Cooling requires crossing below 70");
assert.equal(shortTermState(...sample([[0,110,75],[5,105,65]])).code,"cooling");
assert.equal(shortTermState(...sample([[0,110,75],[6,105,65]])).code,"normal","A suspension cannot extend the five-market-session window");
assert.equal(shortTermState(...sample([[0,90,25],[1,110,75],[2,105,65]])).code,"cooling","Latest joint extreme wins");
assert.equal(shortTermState(...sample([[0,110,75],[1,90,25],[2,95,35]])).code,"repair");
const flat=point(0,100);
assert.equal(shortTermState([flat],[reading(flat,100,100,100)]).code,"normal","Zero width is not a breakout");
const invalid=reading(flat);invalid.rsi=NaN;
assert.equal(shortTermState([flat],[invalid]).code,"insufficient");

// End-to-end price histories: flat, a jump after consolidation, then a retreat.
const raw=Array(220).fill(100).concat([115,108]);
const calendar=raw.map((_,i)=>new Date(Date.UTC(2025,0,i+1)).toISOString().slice(0,10).replaceAll("-",""));
const bars=raw.map((close,i)=>({day:calendar[i],close,pre_close:raw[Math.max(0,i-1)],volume:100,high:close,low:close}));
const beforeJump=researchPrices(bars.slice(0,220),calendar);
assert.equal(shortTermState(beforeJump.points,technicalSeries(beforeJump.points)).code,"normal");
const afterJump=researchPrices(bars.slice(0,221),calendar);
assert.equal(shortTermState(afterJump.points,technicalSeries(afterJump.points)).code,"hot");
const price=researchPrices(bars,calendar),technical=technicalSeries(price.points);
assert.equal(shortTermState(price.points,technical).code,"cooling");
const prefix=shortTermState(price.points.slice(0,-1),technical.slice(0,-1));
assert.equal(prefix.code,"hot");
assert.deepEqual(prefix,shortTermState(price.points.slice(0,-1),technical),"Future readings must not enter an earlier diagnosis");
const scaled=price.points.map(p=>({...p,adj:p.adj*2}));
assert.equal(shortTermState(scaled,technicalSeries(scaled)).code,"cooling");
const result=assessment(price,null),history=signalHistory(price,null,result),scenario=simulateYear(price,"test");
const rating=signalRating(result,history,scenario,price,true),relative=relativeHistory(history,[],null);
const snapshot=JSON.stringify({price,technical,result,history,scenario,rating,relative});
shortTermState(price.points,technical);
assert.equal(JSON.stringify({price,technical,result,history,scenario,rating,relative}),snapshot,"Overlay must not mutate prices, ratings or one-year study inputs");
assert.deepEqual(signalRating(result,history,scenario,price,true),rating);
assert.deepEqual(relativeHistory(history,[],null),relative);
// Optional acceptance against real archived bars (not included in source control).
if(process.argv[2]){
  for(const [symbol,cutoff,expected] of [
    ["600519.SH","20261103","hot"],["600519.SH","20261110","cooling"],
    ["300750.SZ","20261126","cold"],["300750.SZ","20261203","repair"],
    ["300750.SZ","20261204","normal"],["600519.SH","20261204","normal"],
    ["000001.SZ","20261204","normal"],["000858.SZ","20261204","normal"]
  ]){
    const input=JSON.parse(readFileSync(`${process.argv[2]}/${symbol}.json`,"utf8"));
    const records=input.rows.filter(r=>r[0]<=cutoff).map(r=>Object.fromEntries(input.fields.map((f,i)=>[f,r[i]])));
    const p=researchPrices(records,input.calendar.filter(d=>d<=cutoff));
    const state=shortTermState(p.points,technicalSeries(p.points));
    assert.equal(state.asOf,cutoff);assert.equal(state.code,expected,`${symbol} ${cutoff}`);
    console.log(JSON.stringify({symbol,day:cutoff,label:state.label,rsi:state.current.rsi,close:state.current.close,trigger:state.trigger?.d}));
  }
}
console.log("PASS: joint thresholds, continued extremes, return-inside requirements, latest trigger, five market sessions, suspension, flat/missing prices, full-history calculation, scale invariance, no future readings, and unchanged ratings.");
