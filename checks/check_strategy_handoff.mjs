// A ranking transfers its rule, not today's winners or an old result.
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
const saved=new Map();
globalThis.sessionStorage={getItem:k=>saved.get(k)??null,setItem:(k,v)=>saved.set(k,v),removeItem:k=>saved.delete(k)};
const source=await readFile(new URL("../xuheng/desk/multifactor.js",import.meta.url),"utf8");
const moduleSource=source.replace('import {esc,fmt} from "./lab.js";','const esc=String,fmt=String;');
const {defaults,sendRule,sendSingleRule,takeRule}=await import("data:text/javascript;base64,"+Buffer.from(moduleSource).toString("base64"));
const storage="xuheng.pending-factor-rule.v1";
for(const factor of ["mom","vol","pb","pe","turn"]){
  sendSingleRule(factor,"BJ");
  const rule=takeRule();
  assert.equal(rule.model,["mom","vol","pb"].includes(factor)?factor:"multi");
  assert.equal(rule.venue,"BJ");
  assert.equal(rule.weights[factor],100);
  assert.equal(Object.values(rule.weights).reduce((a,b)=>a+b,0),100);
  assert.equal("symbols" in rule,false);
  assert.equal(takeRule(),null);
  assert.equal(saved.has(storage),false);
}
const weights={...defaults};
sendRule(weights,"SH");weights.mom=99;
assert.deepEqual(takeRule(),{model:"multi",venue:"SH",weights:defaults});
saved.set(storage,JSON.stringify({weights:defaults,venue:"SZ"}));
assert.deepEqual(takeRule(),{model:"multi",venue:"SZ",weights:defaults});
for(const value of ["bad JSON",JSON.stringify({weights:defaults,venue:"invalid"}),JSON.stringify({weights:defaults,venue:"",model:"mom"})]){
  saved.set(storage,value);assert.equal(takeRule(),null);assert.equal(saved.has(storage),false);
}
sendSingleRule("missing","");assert.equal(takeRule(),null);
const headerSource=await readFile(new URL("../xuheng/desk/strategy-nav.js",import.meta.url),"utf8");
const {strategyHeader}=await import("data:text/javascript;base64,"+Buffer.from(headerSource.replace('import {title} from "./lab.js";','const title=()=>"";')).toString("base64"));
for(const [route,target] of [["portfolio","portfolio"],["factors","factors"],["factors/multi","factors"],["factors/test","factors"],["portfolio/research","portfolio/research"]]){
  const html=strategyHeader(route);
  assert.equal((html.match(/aria-current=/g)||[]).length,1);
  assert.ok(html.includes('href="#'+target+'" aria-current="page"'));
}
console.log("PASS: single/multiple factor handoff, market and weights, one-time import, legacy saved rules and active tabs.");
