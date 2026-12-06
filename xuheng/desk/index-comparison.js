import {esc, fmt, pct, date, note, empty, table, line, series} from "./lab.js";
import {searchField} from "./search.js";
import {INDEX_LIMIT, indexCodes, alignIndices} from "./index-math.js";

export function indexCompareControls() {
  return '<div class="index-comparison"><div class="controls"><b id="index-count">比较指数</b>'
    + '<button type="button" class="quiet" id="index-clear">仅看当前指数</button></div>'
    + '<div id="index-selected" class="index-selected"></div>'
    + searchField("index-add", "搜索名称或代码添加比较指数（最多五个，含当前指数）")
    + '<p class="note" id="index-select-note" role="status"></p></div>';
}

export function bindIndexComparison({primary, state, name, exists, wireInput, day, current, chart, retry}) {
  const $ = id => document.getElementById(id);
  let primaryData, primaryPrices, bounds, revision = 0, aligned;
  const codes = () => indexCodes(primary, state.codes);
  state.codes = codes().filter(c => c !== primary);

  function choices(message = "") {
    const selected = codes();
    $("index-count").textContent = "比较指数 · " + selected.length + " / " + INDEX_LIMIT;
    $("index-selected").innerHTML = selected.map(c => '<span class="index-chip"><span>' + esc(name(c))
      + ' <small>' + esc(c) + '</small></span>' + (c === primary ? '<small>当前</small>'
      : '<button type="button" class="index-remove" data-index-remove="' + esc(c) + '" aria-label="移除'
        + esc(name(c)) + '">×</button>') + '</span>').join("");
    $("index-add").disabled = selected.length >= INDEX_LIMIT;
    $("index-clear").disabled = selected.length === 1;
    $("index-select-note").textContent = message || (selected.length >= INDEX_LIMIT ? "已选满五个；移除一个后可继续添加。" : "");
    $("index-selected").querySelectorAll("[data-index-remove]").forEach(button => button.onclick = () => {
      state.codes = state.codes.filter(c => c !== button.dataset.indexRemove);
      state.hidden.delete(button.dataset.indexRemove);
      choices(); refresh(); $("index-add").focus({preventScroll:true});
    });
  }

  function reset(message) {
    chart("sec-chart", []);
    $("security-plot").innerHTML = empty(message);
    $("sec-legend").replaceChildren();
    $("index-statistics").replaceChildren();
  }

  function paint() {
    const visible = aligned.traces.filter(t => !state.hidden.has(t.code));
    if (!visible.length) {
      chart("sec-chart", []);
      $("security-plot").innerHTML = empty("所有曲线已隐藏，勾选下方图例即可恢复。");
      return;
    }
    if (!$("sec-chart")) $("security-plot").innerHTML = line("sec-chart");
    // A single index keeps its original points. Comparisons always start at 100.
    const traces = aligned.traces.length === 1
      ? visible.map(t => ({...t, data: t.data.map(([d]) => [d, primaryPrices.get(d)])}))
      : visible;
    chart("sec-chart", traces);
  }

  function display() {
    const {dates, traces} = aligned;
    if (!dates.length) {
      reset("这些指数在所选区间没有共同有效报价，请移除缺数据的指数或扩大行情区间。");
      $("index-statistics").innerHTML = table(["指数", "区间内有效报价", "最早报价", "最晚报价"],
        traces.map(t => [esc(t.name), fmt(t.available,0), date(t.first), date(t.last)]));
      return;
    }
    $("sec-legend").innerHTML = '<div class="legend index-legend">' + traces.map(t => '<label><input type="checkbox" data-index-visible="'
      + esc(t.code) + '" ' + (state.hidden.has(t.code) ? "" : "checked") + '><i style="background:' + t.color + '"></i>'
      + esc(t.name) + '</label>').join("") + '</div>';
    $("sec-legend").querySelectorAll("[data-index-visible]").forEach(input => input.onchange = () => {
      if (input.checked) state.hidden.delete(input.dataset.indexVisible); else state.hidden.add(input.dataset.indexVisible);
      paint();
    });
    const changed = dates[0] !== aligned.from || dates.at(-1) !== aligned.to;
    let summary = (traces.length > 1 ? "共同可比区间：" : "统计区间：") + date(dates[0]) + " 至 " + date(dates.at(-1))
      + "，共 " + fmt(dates.length,0) + " 个有效收盘日。" + (traces.length > 1 ? "各指数从首日 100 起算。" : "图表显示指数点位。")
      + "隐藏曲线不改变比较区间或指标。";
    if (changed) summary += "部分指数可用历史不同，已从所选区间 " + date(aligned.from) + " 至 " + date(aligned.to) + " 调整为上述共同区间。";
    if (aligned.skipped) summary += "区间内有 " + aligned.skipped + " 个市场交易日缺少共同报价；不补值，跨缺口收益不计入日波动率。";
    if (dates.length === 1) summary += "仅一个共同收盘日，无法评估区间收益和风险。";
    $("index-statistics").innerHTML = note(summary)
      + table(["指数", "区间涨跌幅", "最大回撤", "年化波动率", "日收益样本"], traces.map(t => [
        '<span class="index-name"><i style="background:' + t.color + '"></i>' + esc(t.name) + ' <small>' + esc(t.code) + '</small></span>',
        pct(t.total), pct(t.drawdown), Number.isFinite(t.volatility) ? fmt(t.volatility) + "%" : "—", fmt(t.returnSamples,0)]))
      + '<details class="index-method"><summary>查看比较口径与数据覆盖</summary>'
      + note("收益与回撤均使用所有已选指数共同报价日的收盘值；最大回撤为共同区间内收盘峰值至随后低点的最大跌幅。年化波动率使用相邻市场交易日简单收益的样本标准差 × √252，少于两个日收益样本显示空值。不同指数沿用各自价格或全收益口径，未扣交易成本；发布前的指数回溯序列不代表当时已有可投资产品。")
      + table(["指数", "区间内有效报价", "最早报价", "最晚报价"], traces.map(t => [esc(t.name), fmt(t.available,0), date(t.first), date(t.last)]))
      + '</details>';
    paint();
  }

  async function refresh() {
    const turn = ++revision;
    if (!primaryData || !current()) return;
    const selected = codes();
    reset("正在读取 " + selected.length + " 个指数并对齐交易日…");
    const replies = await Promise.allSettled(selected.map(c => c === primary ? Promise.resolve(primaryData) : series(c, day)));
    if (!current() || turn !== revision) return;
    const failed = replies.flatMap((r,i) => r.status === "rejected" ? [i] : []);
    if (failed.length) {
      const error = replies[failed[0]].reason;
      retry($("security-plot"), error, refresh, "index-retry", "重试指数比较");
      $("index-statistics").innerHTML = note("未能读取：" + failed.map(i => name(selected[i])).join("、") + "。本次比较尚未完成。");
      return;
    }
    const entries = replies.map((r,i) => ({code:selected[i], name:name(selected[i]), bars:r.value.bars}));
    aligned = alignIndices(entries, {...bounds, calendar:replies.flatMap(r => r.value.calendar || [])});
    display();
    const denied = replies.flatMap((r,i) => r.value.status === "denied" ? [name(selected[i])] : []);
    if (denied.length) $("index-statistics").insertAdjacentHTML("afterbegin", note(denied.join("、") + "：当前账号缺少该指数日线权限。"));
  }

  wireInput("index-add", "index", code => {
    if (!current()) return;
    if (codes().includes(code)) { choices("该指数已在比较列表中。"); return; }
    if (codes().length >= INDEX_LIMIT) { choices("最多比较五个指数，请先移除一个。"); return; }
    if (!exists(code)) { choices("该指数不在当前目录中。"); return; }
    state.codes.push(code); state.hidden.delete(code);
    choices(); refresh();
    if (!$("index-add").disabled) $("index-add").focus({preventScroll:true});
  });
  $("index-clear").onclick = () => { state.codes = []; state.hidden.clear(); choices(); refresh(); };
  choices();
  return {show(data, visible) {
    primaryData = data;
    primaryPrices = new Map(data.bars.map(b => [b.day.replaceAll("-", ""), b.close]));
    bounds = {from:visible[0].day, to:visible.at(-1).day};
    return refresh();
  }};
}
