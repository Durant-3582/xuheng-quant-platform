// Shared-date index comparisons. Missing quotes never become zero returns.
export const INDEX_LIMIT = 5;
export const INDEX_COLORS = ["#176552", "#b28c4a", "#6375a3", "#a25949", "#865a99"];

export function indexCodes(primary, others = []) {
  return [...new Set([primary, ...others])].filter(Boolean).slice(0, INDEX_LIMIT);
}

function dayKey(value) {
  const key = String(value || "").replaceAll("-", "");
  if (!/^\d{8}$/.test(key)) return null;
  const iso = key.slice(0,4) + "-" + key.slice(4,6) + "-" + key.slice(6);
  const time = Date.parse(iso + "T00:00:00Z");
  return Number.isFinite(time) && new Date(time).toISOString().slice(0,10) === iso ? key : null;
}

function prices(bars, from, to) {
  const out = new Map(), conflicts = new Set();
  for (const bar of bars) {
    const day = dayKey(bar.day), close = bar.close;
    if (!day || day < from || day > to || !Number.isFinite(close) || close <= 0 || conflicts.has(day)) continue;
    if (out.has(day) && out.get(day) !== close) { out.delete(day); conflicts.add(day); }
    else out.set(day, close);
  }
  return out;
}

export function alignIndices(entries, {from, to, calendar = []}) {
  if (!entries.length || entries.length > INDEX_LIMIT || new Set(entries.map(e => e.code)).size !== entries.length) {
    throw new Error("请选择一至五个不同的指数。");
  }
  from = dayKey(from); to = dayKey(to);
  if (!from || !to || from > to) throw new Error("比较日期无效。");
  const maps = entries.map(e => prices(e.bars, from, to));
  const dates = [...maps[0].keys()].filter(d => maps.every(m => m.has(d))).sort();
  const common = new Set(dates);
  // Use the market calendar, not the distance between available observations.
  const sessions = [...new Set(calendar.map(dayKey).filter(Boolean))].sort();
  const positions = new Map(sessions.map((d, i) => [d, i]));
  const adjacent = dates.map((d, i) => i > 0 && positions.has(d) && positions.has(dates[i-1])
    && positions.get(d) === positions.get(dates[i-1]) + 1);
  const traces = entries.map((entry, i) => {
    const values = dates.map(d => maps[i].get(d));
    const base = values[0];
    let peak = base, drawdown = 0;
    for (const v of values) { peak = Math.max(peak, v); drawdown = Math.min(drawdown, v / peak - 1); }
    const returns = values.slice(1).flatMap((v, j) => adjacent[j+1] ? [v / values[j] - 1] : []);
    const mean = returns.reduce((s, v) => s + v, 0) / returns.length;
    const variance = returns.reduce((s, v) => s + (v - mean) ** 2, 0) / (returns.length - 1);
    return {code: entry.code, name: entry.name, color: INDEX_COLORS[i],
      data: dates.map((d, j) => [d, 100 * values[j] / base]),
      total: values.length > 1 ? (values.at(-1) / base - 1) * 100 : null,
      drawdown: values.length > 1 ? drawdown * 100 : null,
      volatility: returns.length > 1 ? Math.sqrt(variance * 252) * 100 : null,
      returnSamples: returns.length,
      available: maps[i].size,
      first: [...maps[i].keys()].sort()[0] || null,
      last: [...maps[i].keys()].sort().at(-1) || null};
  });
  const within = sessions.filter(d => dates.length && d >= dates[0] && d <= dates.at(-1));
  return {dates, traces, from, to, skipped: within.filter(d => !common.has(d)).length,
    skippedReturns: Math.max(0, dates.length - 1 - adjacent.filter(Boolean).length)};
}
