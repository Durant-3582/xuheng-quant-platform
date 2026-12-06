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
