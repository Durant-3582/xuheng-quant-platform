import {api,box,date,esc,fmt,note,table,title} from "./lab.js";

const call = body => api("/api/assistant", ["poll","start"].includes(body.action)?8000:18000,
  {body:JSON.stringify(body)});
let turns = [], draft = "", pending = "", failure = "", ready = false;
let access = "", challenge = "", activeView;
const RECEIPT = "xuheng.research.pending.v1";
function readTicket(){
  try{
    const t=JSON.parse(sessionStorage.getItem(RECEIPT));
    if (/^[a-f0-9]{64}$/.test(t?.receipt)&&/^[a-f0-9-]{32,36}$/.test(t?.turnId)) return t;
  } catch {}
  return null;
}
let ticket=readTicket(), timer, checking=false, stage="", retries=0, unsent="";
function remember(t){
  ticket=t;
  if(!t)unsent="";
  try{
    if(t)sessionStorage.setItem(RECEIPT,JSON.stringify(t));
    else sessionStorage.removeItem(RECEIPT);
  }catch{} // Browsers with disabled storage still support live polling.
}
function randomId(n) {
  return Array.from(crypto.getRandomValues(new Uint8Array(n)),b=>b.toString(16).padStart(2,"0")).join("");
}
function schedule(delay){
  clearTimeout(timer);
  if(!ticket||access!=="unlocked"||!activeView?.current()||document.hidden)return;
  timer=setTimeout(()=>track(),delay);
}
function completed(t,reply){
  if(ticket!==t)return;
  if(reply.status==="running"){
    stage=reply.stage+" · "+Math.floor(reply.elapsed)+" 秒";
    pending="ask";
    activeView?.progress();
    return;
  }
  if(reply.status==="done" && reply.turn?.id===t.turnId){
    turns=[...turns.filter(previous=>previous.id!==t.turnId),reply.turn].slice(-12);
    failure="";draft="";
  }else{
    failure=reply.message || "没有找到该问题的记录。请检查对话记录，确认后再发送。";
  }
  remember(null);pending="";stage="";activeView?.render();
  if(!failure)activeView?.showAnswer();
}
async function track(question){
  const t=ticket;
  if(checking||!t||access!=="unlocked"||pending==="lock")return;
  if(navigator.onLine===false){
    if(question)unsent=question;
    stage="网络已断开，联网后会继续取回回答";activeView?.progress();schedule(3000);return;
  }
  checking=true;
  question=question || unsent;unsent="";
  try{
    const reply=await call(question?{action:"start",...t,question}:{action:"poll",...t});
    if(ticket!==t||pending==="lock")return;
    retries=0;
    if(!applyAccess(reply)){
      pending="";failure="请重新解锁，继续取回上一条回答。";
      activeView?.render();return;
    }
    if(document.hidden||!activeView?.current())return;
    completed(t,reply);
  }catch(err){
    if(ticket!==t||pending==="lock")return;
    if(!/读取数据超时|连接中断|网络已断开|加载失败/.test(err.message)){
      completed(t,{status:"failed",message:err.message});return;
    }
    retries++;
    stage="正在重新连接并取回回答，无需重复发送";
    activeView?.progress();
  }finally{
    checking=false;
    if(ticket===t&&pending==="ask"&&access==="unlocked"){
      schedule(retries?Math.min(12000,1000*retries):850);
    }else if(ticket&&ticket!==t)schedule(0);
  }
}
function resume(){
  if(!ticket||access!=="unlocked"||!activeView?.current()||pending==="lock")return;
  if(turns.some(t=>t.id===ticket.turnId)){
    remember(null);pending="";draft="";stage="";activeView.render();return;
  }
  if(pending!=="ask"){
    pending="ask";stage="正在取回上一条研究回答";activeView.render();
  }
  schedule(0);
}
if(typeof window!=="undefined"){
  window.addEventListener("online",resume);
  window.addEventListener("pageshow",resume);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)resume()});
}

function applyAccess(reply) {
  access = reply?.access || "";
  challenge = reply?.challenge || "";
  if (access !== "unlocked") {
    turns = []; draft = ""; ready = false;
  } else if ("ready" in reply) ready = reply.ready;
  if (Array.isArray(reply?.turns) && access === "unlocked") turns = reply.turns;
  return access === "unlocked";
}

async function passwordProof(password, nonce) {
  if (!crypto.subtle) throw new Error("当前浏览器无法安全验证密码，请用 HTTPS 课程链接打开。");
  const encode = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", encode.encode(password),
    {name:"HMAC",hash:"SHA-256"}, false, ["sign"]);
  const signature = await crypto.subtle.sign("HMAC", key, encode.encode("xuheng-ai:"+nonce));
  return Array.from(new Uint8Array(signature), b=>b.toString(16).padStart(2,"0")).join("");
}

export function sourceView(item) {
  const fields = [...new Set(item.rows.flatMap(row => Object.keys(row)))];
  const records = item.rows.map(row => fields.map(field => field === "链接" ? sourceLink(row[field]) :
    esc(row[field] != null && typeof row[field] === "object" ? JSON.stringify(row[field]) : row[field] ?? "缺失")));
  return '<section class="answer-source"><h3>'+esc(item.source)+' · '+esc(item.endpoint)+'</h3>'+
    '<p>'+esc(item.scope)+'</p>'+(records.length ? table(fields, records) : note("本次查询没有数据行。"))+
    (item.note ? note(item.note) : "")+'</section>';
}

export function sourceLink(value) {
  try {
    const url = new URL(value);
    if (["https:","http:"].includes(url.protocol) && url.hostname && !url.username && !url.password)
      return '<a href="'+esc(url.href)+'" target="_blank" rel="noopener noreferrer">查看原文 · '+esc(url.hostname)+'</a>';
  } catch (_) {}
  return esc(value ?? "缺失");
}

export function visibleAnswer(value) {
  if (typeof value !== "string") return "未收到完整回答，请重新发送问题。";
  // Last rendering guard, including old session responses. This never executes
  // markup: query execution and recovery belong to the server tool-call loop.
  const normalized = value.normalize("NFKC").replace(/[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/g, "")
    .replace(/&(?:amp;)*(?:lt|#0*60|#x0*3c);/gi, "<")
    .replace(/&(?:amp;)*(?:#0*124|#x0*7c|vert|VerticalLine);/gi, "|");
  return /<\s*\/?\s*(?:[|∣│]\s*)+(?:DSML\b|tool[▁_\s]*(?:calls?|sep)(?:\b|[▁_]))/i.test(normalized)
    ? "这条回答出现了查询格式错误，未形成完整结论。原有数据依据仍可查看，请重新发送问题。" : value;
}

// Keep the query evidence unrounded. Recover digits only from a matching observation
// in this turn. Numbers in forecasts, percentages and ambiguous rows are left alone.
function figureFormat(evidence,question) {
  const fields = {beta:3,rsi:2,close:2};
  const readings = [];
  if (!/保留\s*[零一二两三四五六七八九十\d]+\s*位|原始精度|不[要做]*四舍五入/.test(question)) {
    for (const item of evidence) {
      if (item.source!=="序衡站内研究库" && item.endpoint!=="query_site") continue;
      // SQL aliases may have no semantic name at all, e.g. a UNION with v1/v2.
      // Prefer the original typed observations retained by query_site. Legacy
      // turns and historical series can still have named evidence columns.
      for (const row of item.page_values ?? item.rows) {
        for (const [key,value] of Object.entries(row)) {
          if (!Number.isFinite(value)) continue;
          // A join may select study_close and tech_close side by side. Keep the
          // observation date from the same source instead of using the query date.
          const canonical=key.toLowerCase();
          const prefix=canonical.match(/^(?:stock_study|stock_technicals|stock_beta|technical|technicals|tech|study|bars?|quote|stock|market|daily|s|t|b|m)_/)?.[0]||"";
          const label=canonical.slice(prefix.length).replace(/[_\s]/g,"");
          const field=/^(?:120[日d]?)?(?:滚动)?(?:beta|β|贝塔)(?:120[日d]?)?$/.test(label)?"beta":
            /^(?:12日?)?rsi(?:12日?)?$/.test(label)?"rsi":/^(?:[st]?close|收盘价?)$/.test(label)?"close":null;
          if (field) readings.push({field,value,symbol:String(row.symbol??row.ts_code??""),name:row.name,
            day:(prefix && row[prefix+"day"]) || (field==="beta" && (row.beta_day || row.bday)) ||
              (field==="rsi" && row.tech_day) || row.day || row.trade_date,benchmark:row.benchmark});
        }
      }
    }
  }
  return (label,token,context)=>{
    if (!readings.length || /预测|情景|假设|目标|预期|变化|变动|增长|涨跌|收益|差值|分位|排名|[%％]/.test(label)) return token;
    const field=/(?:beta|β|贝塔)/i.test(label)?"beta":/rsi/i.test(label)?"rsi":/收盘|close/i.test(label)?"close":null;
    if (!field) return token;
    const value=Number(token.replace("−","-").replaceAll(",",""));
    const places=(token.split(".")[1]||"").length;
    if (!Number.isFinite(value) || places>12 || (!places && field!=="close")) return token;
    const day=context.match(/\b(20\d\d)[-/.年]?(\d{2})[-/.月]?(\d{2})\b/);
    let candidates=readings.filter(r=>r.field===field);
    const codes=context.match(/\b\d{6}\.(?:SZ|SH|BJ)\b/gi) || [];
    const named=candidates.filter(r=>(r.symbol && context.includes(r.symbol.slice(0,6))) || (r.name && context.includes(r.name)));
    if (named.length) candidates=named;
    else if (codes.some(c=>!candidates.some(r=>r.benchmark===c))) return token;
    if (day) candidates=candidates.filter(r=>!r.day || String(r.day).replace(/\D/g,"")===day.slice(1).join(""));
    const matches=new Set(candidates.filter(r=>Number(r.value.toFixed(places))===value)
      .map(r=>fmt(r.value,fields[field])));
    if (matches.size!==1) return token;
    const [display]=matches;
    return (token.startsWith("+") && value>0?"+":"")+display;
  };
}

function tradingDate(label,cell) {
  if (!/交易日|日期|行情日|收盘日|观测日|截止日|^(?:trade_?)?(?:date|day)$/i.test(label)) return "";
  const value=cell.replace(/[*\x60]/g,"").trim();
  const m=value.match(/^((?:19|20)\d\d)(\d{2})(\d{2})$/) ||
    value.match(/^((?:19|20)\d\d)[-/.年](\d\d?)[-/.月](\d\d?)日?$/);
  if (!m) return "";
  const iso=m[1]+"-"+m[2].padStart(2,"0")+"-"+m[3].padStart(2,"0");
  const d=new Date(iso+"T00:00:00Z");
  return Number.isFinite(+d) && d.toISOString().startsWith(iso) ? '<time>'+iso+'</time>' : "";
}

function renderResearchAnswer({answer,evidence,question}) {
  const lines = visibleAnswer(answer).replace(/\r\n?/g,"\n").split("\n");
  const format=figureFormat(evidence,question);
  const inline = s => esc(s).replace(/\*\*([^*\n]+)\*\*/g,"<strong>$1</strong>").replace(/\x60([^\x60\n]+)\x60/g,"<code>$1</code>");
  const prose = s => inline(/假设|如果|预测|预期|目标|举例|估计值/.test(s)?s:
    s.replace(/((?:\bbeta|β|贝塔|rsi(?:12|[（(]12[）)])?|收盘价?)[\s*：:=]*(?:为|是|约为|约)?[\s*]*)([+−-]?\d+\.\d+)(?![\d.％%]|\s*[%％])/gi,
      (_,label,value)=>label+format(label,value,s)));
  const cells = line => {
    const s=line.trim().replace(/^\|/,""), values=[];
    let cell="";
    for (let k=0;k<s.length;k++) {
      if(s[k]==="\\" && s[k+1]==="|") {cell+="|";k++;}
      else if(s[k]==="|") {values.push(cell.trim());cell="";}
      else cell+=s[k];
    }
    if (cell || !s.endsWith("|")) values.push(cell.trim());
    return values;
  };
  const html=[];
  for (let i=0;i<lines.length;) {
    const text=lines[i].trim();
    if (!text) {i++;continue;}
    const cols=cells(text), divider=cells(lines[i+1]||"");
    if (cols.length>1 && cols.length===divider.length && divider.every(x=>/^:?-+:?$/.test(x))) {
      let j=i+2, rows=[];
      while(j<lines.length && lines[j].includes("|")) {
        const r=cells(lines[j]);
        if (r.length!==cols.length) break;
        rows.push(r.map((cell,k)=>{
          const label=k>0 && /^(?:指标|项目|字段|名称)$/.test(cols[0])?r[0]+" "+cols[k]:cols[k];
          return tradingDate(label,cell) || inline(cell.replace(/^([\s*\x60]*)([+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)([\s*\x60]*(?:元|点)?[\s*\x60]*)$/,
            (_,before,value,after)=>before+format(label,value,lines[j])+after));
        }));j++;
      }
      if(rows.length){
        html.push(table(cols.map(h=>h.replace(/\*\*([^*]+)\*\*/g,"$1")),rows));i=j;continue;
      }
    }
    if (/^#{1,6}\s/.test(text)) html.push("<h3>"+inline(text.replace(/^#{1,6}\s+/,""))+"</h3>");
    else if (/^[-*+]\s+/.test(text)) {
      const items=[];
      while(i<lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        items.push("<li>"+prose(lines[i].trim().replace(/^[-*+]\s+/,""))+"</li>");i++;
      }
      html.push("<ul>"+items.join("")+"</ul>");continue;
    } else html.push("<p>"+prose(text)+"</p>");
    i++;
  }
  return html.join("");
}

export function turnView(turn) {
  return '<article class="answer-turn"><h2>'+esc(turn.question)+'</h2><div class="answer-text">'+renderResearchAnswer(turn)+'</div>'+
    (turn.evidence.length ? '<details><summary>查看数据依据（'+turn.evidence.length+'）</summary>'+
      turn.evidence.map(sourceView).join("")+'</details>' : note("本轮未查询数据"))+'</article>';
}

export async function assistantPage({panel,day,current}) {
  let checked = false, loadError = "";
  function progress(){
    if(!current()||pending!=="ask")return;
    const status=panel.querySelector(".chat-status");
    if(status)status.textContent=stage || "正在提交研究问题…";
  }
  function showAnswer(){
    if(current())panel.querySelector(".answer-turn:last-child")?.scrollIntoView({block:"start"});
  }
  activeView={current,render,progress,showAnswer};
  const examples = ["从全 A 股推荐 3 只值得研究的股票，说说你为什么选它们、各有什么风险。","对比贵州茅台与五粮液相对沪深300的120日滚动 Beta，列出窗口和数据依据。",
    date(day)+"，沪深300收盘多少点？","最近有多少只 A 股站上了 200 日均线？"];
  const head = title("研究问答","与 DeepSeek V4.1 Flash 讨论 A 股。优先查询本站和 Tushare，缺少的信息可检索外部资料，并查看数据依据与原文。");
  function render(focus=false) {
    if (!current()) return;
    if (!checked || !access) {
      panel.innerHTML = head+box("访问权限",note(loadError || (!checked ? "正在检查问答权限…" : "问答权限正在更新，请重新连接。"))+
        (loadError || checked ? '<button type="button" class="quiet" id="retry-chat">重新连接</button>' : ""));
      const retry=panel.querySelector("#retry-chat");
      if(retry)retry.onclick=()=>assistantPage({panel,day,current});
      return;
    }
    if (access !== "unlocked") {
      if(access !== "locked" || !challenge) {
        panel.innerHTML=head+box("研究问答暂未开放",note("管理员设置问答密码后，即可使用此功能。"));
        return;
      }
      panel.innerHTML=head+box("解锁研究问答",'<form id="chat-access"><label class="chat-label" for="chat-password">问答密码</label>'+
        '<div class="actions"><input type="password" id="chat-password" autocomplete="current-password" required>'+
        '<button type="submit" class="primary">解锁问答</button></div></form>'+
        '<p class="chat-status" role="status"></p>'+note("密码由课程负责人提供，仅用于研究问答。"));
      const form=panel.querySelector("#chat-access"), input=form.querySelector("input"), submit=form.querySelector("button");
      input.disabled=submit.disabled=!!pending;
      const status=panel.querySelector(".chat-status");
      status.textContent=pending==="unlock"?"正在验证密码…":failure || (ticket?"解锁后将继续取回上一条回答，无需重复发送。":"");
      status.classList.toggle("error",!!failure);
      form.onsubmit=async e=>{
        e.preventDefault();if(pending||!input.value)return;
        const proof=passwordProof(input.value,challenge);
        input.value="";pending="unlock";failure="";render();
        try {
          const reply=await call({action:"unlock",proof:await proof});
          applyAccess(reply);failure=reply.message || "";
        } catch(err) {failure=err.message;}
        finally {pending="";render(!ticket);resume();}
      };
      if(focus)input.focus({preventScroll:true});
      return;
    }
    const disabled = pending || !ready;
    panel.innerHTML = head+'<div id="research-chat"><div id="answer-list">'+turns.map(turnView).join("")+'</div>'+
      box("研究问题",'<form id="research-chat-form"><label class="chat-label" for="research-question">问题或追问</label>'+
        '<textarea id="research-question" rows="3" maxlength="900" placeholder="向研究助手提问，例如：有哪些低估值的股票值得关注？"></textarea>'+
        '<div class="actions"><button class="primary" type="submit" '+(disabled?'disabled':'')+'>发送问题</button>'+
        (turns.length?'<button class="quiet" type="button" id="clear-chat" '+(pending?'disabled':'')+'>清空对话</button>':'')+
        '<button class="quiet" type="button" id="lock-chat" '+(pending&&pending!=="ask"?'disabled':'')+'>'+
        (pending==="ask" ? "停止并锁定，清空对话" : turns.length || draft ? '锁定并清空本次对话' : '锁定问答')+'</button></div></form>'+
        '<p class="chat-status" role="status"></p>'+
        (!turns.length?'<div class="chat-examples">'+examples.map((q,i)=>'<button class="quiet" data-example="'+i+'" type="button">'+esc(q)+'</button>').join("")+'</div>':""))+'</div>';
    const input=panel.querySelector("textarea"), form=panel.querySelector("form");
    input.value=draft; input.readOnly=!!pending;
    const send=form.querySelector('[type="submit"]');
    send.disabled=disabled || !draft.trim();
    const status=panel.querySelector(".chat-status");
    status.textContent=({ask:stage || "正在提交研究问题…",clear:"正在清空对话…",lock:"正在锁定问答…"})[pending] ||
      failure || (!ready ? "问答所需的网站密钥尚未配置齐全。" : "");
    status.classList.toggle("error",!!failure);
    function setDraft() {draft=input.value;send.disabled=disabled || !draft.trim();}
    input.oninput=setDraft;
    input.onkeydown=e=>{if(e.key==="Enter" && (e.metaKey||e.ctrlKey) && !e.isComposing) {
      e.preventDefault(); if(!send.disabled)form.requestSubmit();
    }};
    for(const button of panel.querySelectorAll("[data-example]")) {
      button.disabled=!!pending;
      button.onclick=()=>{input.value=examples[Number(button.dataset.example)];setDraft();input.focus();};
    }
    form.onsubmit=async e=>{
      e.preventDefault();if(pending || !ready || !input.value.trim()) return;
      const question=input.value.trim();
      remember({turnId:randomId(16),receipt:randomId(32)});
      draft=question;pending="ask";stage="正在提交研究问题…";failure="";retries=0;render();
      await track(question);
    };
    const reset=async action=>{
      if(pending&&!(pending==="ask"&&action==="lock"))return;
      clearTimeout(timer);pending=action;failure="";render();
      try{
        const reply=await call({action,receipt:ticket?.receipt});
        applyAccess(reply);remember(null);draft="";stage="";
      }catch(err){failure=err.message;}
      finally{pending="";render(true);resume();}
    };
    const clear=panel.querySelector("#clear-chat");
    if(clear)clear.onclick=()=>reset("clear");
    panel.querySelector("#lock-chat").onclick=()=>reset("lock");
    if(focus) input.focus({preventScroll:true});
  }
  render();
  try{
    const state=await call({action:"history"});
    if(!current())return;
    applyAccess(state);checked=true;
    if(access!=="unlocked"&&pending==="ask")pending="";
    if(!pending)failure="";
  }catch(err){loadError=err.message;}
  render();resume();
}
