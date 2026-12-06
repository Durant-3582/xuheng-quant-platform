// Compute on the complete comparable-price history, then crop for display.
// Both indicators use only information available through each observation.
export const RSI_PERIOD=12, BOLL_PERIOD=20, BOLL_WIDTH=2;

export function technicalSeries(points){
  let previous=null, changes=0, gain=0, loss=0, window=[];
  return points.map(({d,adj})=>{
    const row={d,rsi:null,boll:null,gain:null,loss:null};
    if(!Number.isFinite(adj)||adj<=0){
      previous=null;changes=0;gain=0;loss=0;window=[];
      return row;
    }
    window.push(adj);
    if(window.length>BOLL_PERIOD)window.shift();
    if(window.length===BOLL_PERIOD){
      const middle=window.reduce((a,b)=>a+b,0)/BOLL_PERIOD;
      const variance=window.reduce((a,b)=>a+(b-middle)**2,0)/BOLL_PERIOD;
      const width=BOLL_WIDTH*Math.sqrt(variance);
      row.boll={lower:middle-width,middle,upper:middle+width};
    }
    if(previous!==null){
      const change=adj-previous, up=Math.max(change,0), down=Math.max(-change,0);
      changes++;
      if(changes<=RSI_PERIOD){
        gain+=up/RSI_PERIOD;loss+=down/RSI_PERIOD;
      }else{
        gain=(gain*(RSI_PERIOD-1)+up)/RSI_PERIOD;
        loss=(loss*(RSI_PERIOD-1)+down)/RSI_PERIOD;
      }
      if(changes>=RSI_PERIOD){
        row.rsi=gain+loss===0?50:Math.max(0,Math.min(100,100*gain/(gain+loss)));
        row.gain=gain;row.loss=loss;
      }
    }
    previous=adj;
    return row;
  });
}

export function technicalPosition(reading,close){
  const rsi=reading?.rsi, boll=reading?.boll;
  return {
    strength:!Number.isFinite(rsi)?null:rsi>=70?"高位":rsi<=30?"低位":"中间区间",
    location:!boll||!Number.isFinite(close)?null:close>boll.upper?"高于上轨":close<boll.lower?"低于下轨":"轨道内",
    bandwidth:boll?.middle>0?(boll.upper-boll.lower)/boll.middle:null
  };
}

// A descriptive overlay only: never used by trend, rating or one-year studies.
// Session offsets are market trading days, so a long suspension cannot revive
// an old extreme as a recent signal. Prices and bands share the same scale.
export const SHORT_TERM_LOOKBACK=5;
export function shortTermState(points,readings){
  const end=points.at(-1), byDay=new Map(readings.map(r=>[r.d,r]));
  const observation=p=>{
    const r=byDay.get(p.d),b=r?.boll;
    const ready=Number.isFinite(p.adj)&&p.adj>0&&Number.isFinite(r?.rsi)&&r.rsi>=0&&r.rsi<=100&&
      b&&[b.lower,b.middle,b.upper].every(Number.isFinite)&&b.middle>0&&b.lower<=b.middle&&b.middle<=b.upper;
    const width=ready?b.upper-b.lower:null;
    const flat=ready&&width<=1e-12*b.middle;
    const extreme=!ready||flat?null:r.rsi>=70&&p.adj>=b.upper?"hot":r.rsi<=30&&p.adj<=b.lower?"cold":null;
    return {d:p.d,session:p.session,close:p.adj,rsi:r?.rsi??null,boll:b??null,ready:Boolean(ready),flat:Boolean(flat),extreme};
  };
  if(!end)return {code:"insufficient",label:"样本不足",reason:"尚无可核对的成交收盘。",observations:[],current:null,trigger:null};
  const current=observation(end);
  const observations=points.filter(p=>Number.isInteger(p.session)&&Number.isInteger(end.session)&&
    p.session>=end.session-SHORT_TERM_LOOKBACK&&p.session<=end.session&&p.d<=end.d).map(observation);
  if(!observations.some(p=>p.d===end.d))observations.push(current);
  const result=(code,label,reason,trigger=null)=>({code,label,reason,asOf:end.d,current,trigger,observations});
  if(!current.ready)return result("insufficient","样本不足","联合判断需要 RSI（12 日）与布林带（20 日）均有效，至少需 20 个连续可比成交收盘。");
  if(current.extreme==="hot")return result("hot","偏热","RSI 处于高位，收盘达到或超过上轨；短期上行偏离较大，触轨本身不代表趋势反转。",current);
  if(current.extreme==="cold")return result("cold","超跌","RSI 处于低位，收盘达到或低于下轨；短期下跌压力集中，尚不能据此确认反转。",current);
  // Use the most recent joint extreme, never choose an older opposite signal.
  const prior=observations.filter(p=>p.session<end.session);
  const trigger=prior.findLast(p=>p.extreme);
  const inside=!current.flat&&current.close>=current.boll.lower&&current.close<=current.boll.upper;
  if(inside&&trigger?.extreme==="hot"&&current.rsi<70)
    return result("cooling","动能回落","近期偏热后，收盘回到轨道内且 RSI 降至 70 以下；短期上行动能回落。",trigger);
  if(inside&&trigger?.extreme==="cold"&&current.rsi>30)
    return result("repair","出现修复","近期超跌后，收盘回到轨道内且 RSI 升至 30 以上；短期出现修复。",trigger);
  const reason=current.flat?"布林上下轨重合，近期价格变化很小，暂不判断偏热或超跌。":
    current.close>=current.boll.upper?"收盘达到或超过上轨，但 RSI 尚未达到 70，未同时满足偏热条件。":
    current.close<=current.boll.lower?"收盘达到或低于下轨，但 RSI 尚未降至 30，未同时满足超跌条件。":
    current.rsi>=70?"RSI 处于高位，但收盘仍低于上轨，未同时满足偏热条件。":
    current.rsi<=30?"RSI 处于低位，但收盘仍高于下轨，未同时满足超跌条件。":
    "当前未同时满足偏热、超跌或近期回落、修复条件。";
  return result("normal","未触发联合信号",reason);
}
