// The research assistant calls this adapter alongside the stock page's calculation modules.
function assistantStockData(raw) {
  const p = JSON.parse(raw);
  const bars = rows => rows.map(([day, open, high, low, close, pre_close, pct, volume, amount]) =>
    ({day, open, high, low, close, pre_close, pct, volume, amount}));
  const stock = bars(p.bars);
  const market = p.launch ? bars(p.index).filter(b => b.day >= p.launch) : [];
  const percent = value => Number.isFinite(value) ? value * 100 : null;
  if (p.mode === "beta" || p.mode === "beta_history") {
    const {latest, points, pairs} = rollingBeta(stock, market);
    if (p.mode === "beta_history") return JSON.stringify(points);
    const reason = !p.launch ? "基准缺少发布日期" : p.marketStatus === "denied" ? "基准日线权限不足" :
      p.stockStatus === "denied" ? "个股日线权限不足" : !latest ? "有效配对不足 120 日" :
      latest.value === null ? "基准收益方差不足" : null;
    return JSON.stringify([[latest?.start, latest?.end, latest ? latest.observations.length : pairs,
      latest?.value, latest?.correlation, latest ? latest.covariance * 10000 : null,
      latest ? latest.variance * 10000 : null, reason]]);
  }
  const prices = researchPrices(stock.filter(b => b.day >= p.listed && b.day <= p.last), p.calendar);
  if (p.mode === "year_risk") {
    const risk = prices.end?.d === p.asOf ? yearRisk(prices) : null;
    return JSON.stringify([percent(risk?.vol), percent(risk?.worst)]);
  }
  if (p.mode === "technicals" || p.mode === "technical_history") {
    const readings=technicalSeries(prices.points);
    const history=p.mode==="technical_history";
    const active=p.active&&prices.end?.d===p.asOf&&(p.historical||
      (Number.isFinite(p.quote?.close)&&Math.abs(p.quote.close-prices.end.close)<.005));
    const one=i=>{
      const point=prices.points[i],reading=readings[i],boll=reading?.boll;
      // RSI/BOLL were computed on all preceding prices. Only state matching
      // needs this short slice; absolute session IDs preserve suspension gaps.
      const start=Math.max(0,i-SHORT_TERM_LOOKBACK);
      const state=shortTermState(prices.points.slice(start,i+1),readings.slice(start,i+1));
      const paused=!history&&Boolean(point)&&!active;
      const trigger=paused?null:state.trigger;
      const position=technicalPosition(reading,point?.adj);
      const note=p.stockStatus==="denied"?"个股日线权限不足":!point?"没有有效成交收盘":
        paused?"当期没有可核对的成交收盘，仅展示末次成交指标":
        history||p.historical?"历史状态，仅使用该观测日及此前数据；可比价格以 price_anchor_day 为锚":"与个股研究页面同一截止日和算法";
      return [p.asOf,point?.d,prices.end?.d,point?.close,point?.adj,i+1,
        reading?.rsi,reading?.gain,reading?.loss,boll?.lower,boll?.middle,boll?.upper,percent(position.bandwidth),
        paused?"paused":state.code,paused?"暂停":state.label,paused?note:state.reason,
        trigger?.d,trigger?.rsi,trigger?.close,trigger?.boll?.lower,trigger?.boll?.upper,SHORT_TERM_LOOKBACK,note];
    };
    return JSON.stringify(history?prices.points.map((_,i)=>one(i)):[one(prices.points.length-1)]);
  }
  if (!prices.end) return "[]";
  const {end} = prices;
  const profile = valuationProfile(prices, p.valuations, p.quote);
  const active = p.active && end.d === p.asOf && (p.historical ||
    (Number.isFinite(p.quote?.close) && Math.abs(p.quote.close - end.close) < .005));
  const result = assessment(prices, profile), risk = yearRisk(prices);
  const history = p.needRating !== false || p.needRelative !== false ? signalHistory(prices, profile, result) : null;
  const sim = active && p.needSimulation !== false ? simulateYear(prices, p.code) : null;
  const rating = p.needRating === false ? {} : signalRating(result, history, sim, prices, active);
  const relative = active && p.needRelative !== false && p.totalLaunch ? relativeHistory(history, bars(p.total), p.totalLaunch) : null;
  const outlook = relative?.direction == null ? null :
    relative.direction > 0 ? "相对偏强" : relative.direction < 0 ? "相对偏弱" : "相对持平";
  const recent = stockWindows(stock);
  const strength = relativeStrength(recent, {launch:p.launch,bars:market});
  return JSON.stringify([[end.d, end.close, ...end.ma, result.trend, rating.label, result.basis,
    profile.metrics.pe.value, percent(profile.metrics.pe.position), profile.metrics.pb.value, percent(profile.metrics.pb.position),
    result.low, result.high, prices.atr, prices.stop, percent(rating.cap), percent(risk?.vol), percent(risk?.worst),
    percent(recent.growth), percent(strength.difference), percent(recent.turnover?.change),
    percent(sim?.win), percent(sim?.quantiles[2]), sim?.n, outlook, relative?.n, relative?.wins,
    percent(relative?.median), percent(sim?.quantiles[0]), percent(sim?.quantiles[1]),
    percent(sim?.quantiles[3]), percent(sim?.quantiles[4]), percent(sim?.dd),
    result.n, result.from, result.to, relative?.nonoverlap, active ? null : "末次成交或历史回顾"]]);
}
