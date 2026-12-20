// Exercise the production evidence renderer with mixed records and untrusted links.
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";

const dataUrl = code => "data:text/javascript;base64,"+Buffer.from(code).toString("base64");
const lab = (await readFile(new URL("../xuheng/desk/lab.js",import.meta.url),"utf8"))
  .replace(/^import .*;\n/gm, "").replace(/^export \{rank\};\n/m, "");
const source = (await readFile(new URL("../xuheng/desk/assistant.js",import.meta.url),"utf8"))
  .replace('"./lab.js"',JSON.stringify(dataUrl(lab)));
const {sourceLink,sourceView,visibleAnswer,turnView} = await import(dataUrl(source));
const cases = JSON.parse(await readFile(new URL("./assistant_protocol_cases.json",import.meta.url),"utf8"));
for (const text of cases.blocked) {
  assert.notEqual(visibleAnswer(text), text);
  const rendered = turnView({question:"继续查询",answer:text,evidence:[{
    source:"本站数据库",endpoint:"query_site",scope:"已查询",rows:[{值:2}],note:""}]});
  assert.ok(!rendered.includes("DSML") && !rendered.includes("tool_call"));
  assert.ok(rendered.includes("查询格式错误") && rendered.includes("查看数据依据（1）"));
}
for (const text of cases.allowed) assert.equal(visibleAnswer(text),text);

for (const url of ["javascript:alert(1)","data:text/html,bad","https://user:secret@example.com",null])
  assert.ok(!sourceLink(url).includes("<a "));
const good = sourceLink("https://www.sse.com.cn/notice?x=1&y=2");
assert.ok(good.includes('rel="noopener noreferrer"') && good.includes('target="_blank"'));
assert.ok(good.includes("x=1&amp;y=2"));
assert.ok(!sourceLink('<img src=x onerror=alert(1)>').includes("<img"));
const view = sourceView({source:"外部资料 <script>alert(1)</script>",endpoint:"search_web",scope:"核验",
  rows:[{"标题":"公告","链接":"https://example.com/notice"},{"新增字段":{"值":2},"标题":"<img src=x>"}],note:"<script>bad</script>"});
assert.ok(view.includes("新增字段") && view.includes('&quot;值&quot;:2'));
assert.ok(view.includes("查看原文") && !view.includes("[object Object]"));
assert.ok(!view.includes("<script>") && !view.includes("<img"));
assert.ok(sourceView({source:"查询状态",endpoint:"query_site",scope:"无结果",rows:[],note:"未查到"}).includes("未查到"));
const sample={symbol:"000001.SZ",day:"20261218",benchmark:"000300.SH",beta:-0.235312459,rsi12:31.928999,close:11.7};
function display(answer,rows=[sample],question="保留页面精度",source="序衡站内研究库"){
  const evidence=[{source,endpoint:"只读联查",scope:"已查询",rows}];
  const html=turnView({answer,question,evidence});
  assert.ok(html.includes("查看数据依据"));
  return html.split("<details>")[0];
}
for (const number of ["-0.24","−0.24","-0.2353","-0.235312459"]){
  const text="| **交易日** | 收盘价（元） | 12 日 RSI | 相对沪深 300 的 120 日滚动 Beta |\r\n|---|--:|:--:|--:|\r\n| 2026-12-18 | 11.7 | 31.929 | **"+number+"** |";
  const result=display(text,[{...sample,beta:null},sample]);
  assert.ok(result.includes('<th scope="col">交易日</th>'));
  assert.ok(result.includes("<td>11.70</td><td>31.93</td><td><strong>-0.235</strong></td>"));
  assert.ok(!result.includes("|"));
}
assert.ok(display("指标 | 数值\n:-|--:\nβ | -0.24").includes("<td>-0.235</td>"));
const joined={...sample,day:undefined,close:undefined,study_day:sample.day,study_close:11.7,
  tech_day:sample.day,tech_close:11.7,beta_day:sample.day};
for(const day of ["20261218","2026-12-18","2026/12/18","2026年12月18日"]){
  const result=display("交易日 | 收盘价 | 12 日 RSI | 120 日滚动 Beta\n---|---|---|---\n"+day+" | 11.7 | 31.93 | -0.24",[joined]);
  assert.ok(result.includes("<td><time>2026-12-18</time></td><td>11.70</td><td>31.93</td><td>-0.235</td>"));
}
assert.ok(display("交易日 | 代码\n---|---\n20260230 | 20261218").includes("<td>20260230</td><td>20261218</td>"));
assert.ok(display("交易日 | 收盘价\n---|---\n20261217 | 11.7",[joined]).includes("<td>11.7</td>"));
const union={source:"序衡站内研究库",endpoint:"只读联查",scope:"stock_technicals, stock_beta",
  rows:[{src:"tech",d:sample.day,v1:11.7,v2:sample.rsi12},{src:"beta",d:sample.day,v1:sample.beta,v2:-0.2653668694042641}],
  page_values:[{symbol:sample.symbol,day:sample.day,close:11.7,rsi12:sample.rsi12},
    {symbol:sample.symbol,day:sample.day,benchmark:sample.benchmark,beta:sample.beta}]};
for (const number of ["-0.24","-0.2353","-0.235"]) {
  const html=turnView({question:"保留页面精度",evidence:[union],
    answer:"交易日 | 收盘价 | 12 日 RSI | 120 日滚动 Beta\n---|---|---|---\n20261218 | 11.7 | 31.929 | "+number});
  assert.ok(html.includes("<td><time>2026-12-18</time></td><td>11.70</td><td>31.93</td><td>-0.235</td>"));
  assert.ok(html.includes("<td>-0.235312459</td>") && html.includes("<td>-0.2653668694042641</td>"));
}
assert.ok(display("Beta 为 -0.24，收盘价 11.7 元，RSI12 为 31.929。").includes("Beta 为 -0.235，收盘价 11.70 元，RSI12 为 31.93。"));
assert.ok(display("股票 | Beta\n---|---\n000001.SZ | -0.24\n600000.SH | -0.24",
  [sample,{...sample,symbol:"600000.SH",beta:-0.2443}]).includes("<td>-0.235</td></tr><tr><td>600000.SH</td><td>-0.244</td>"));
for (const [s,rows,q,src] of [
  ["Beta 为 -0.24",[sample,{...sample,beta:-0.242}]],["Beta 为 -0.24",[]],
  ["Beta 为 -0.24",[sample],"保留两位小数"],["Beta 为 -0.24",[sample],"", "外部资料"],
  ["如果 Beta 为 -0.24"],["收盘价 11.7%"],["Beta 为 -0.25"],["2026-12-17 Beta 为 -0.24"],
  ["600000.SH Beta 为 -0.24"],["Beta 为 -0.24%"]]) assert.ok(display(s,rows,q,src).includes(s),s);
const escaped=display("| 标题 | A\\|B |\n|---|---|\n| <img src=x> | **<script>bad</script>** |");
assert.ok(escaped.includes("A|B") && escaped.includes("&lt;img") && !escaped.includes("<script>") && !escaped.includes("<img"));
assert.ok(!display("注释 | 选项\nA | B").includes("<table>"));
assert.equal(sample.beta,-0.235312459);
const studies=(await readFile(new URL("../xuheng/desk/studies.js",import.meta.url),"utf8"))
  .replace(/^import .*;\n/gm,"");
const {formatIC}=await import(dataUrl('import {fmt} from '+JSON.stringify(dataUrl(lab))+';\nconst defaults={};\n'+studies));
for(const [v,want] of [[0,"0.000"],[-0,"0.000"],[null,"—"],[NaN,"—"],[0.000481077,"0.000481"],
  [-0.000481077,"-0.000481"],[0.013498,"0.013"],[-1e-8,"-1.00e-8"],[0.001,"0.001"]])
  assert.equal(formatIC(v),want);
console.log("PASS: answer tables, precision from matching observations only and small signed Rank IC.");
console.log("PASS: external source links, mixed evidence columns, nested values, empty results and HTML escaping.");
