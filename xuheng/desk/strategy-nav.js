import {title} from "./lab.js";

export function strategyHeader(active="portfolio") {
  const selected=active.startsWith("factors")?"factors":active;
  const tabs=[["portfolio","组合回测"],["factors","选股与因子"],["portfolio/research","参数比较与样本外检验"]];
  return title("策略研究","筛选股票、检验因子、构建组合，并用历史数据比较规则的表现。")
    +'<div class="pf-tabs" role="navigation" aria-label="策略研究视图">'+tabs.map(([route,label])=>
      '<a href="#'+route+'" '+(route===selected?'aria-current="page"':'')+'>'+label+'</a>').join("")+'</div>';
}
