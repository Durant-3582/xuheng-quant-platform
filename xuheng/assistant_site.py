"""Queryable research relations from the desk's archives and calculation modules."""
from contextlib import closing
from functools import cached_property, lru_cache
import json
import math
from pathlib import Path
import sqlite3
import time

from .assistant_tools import compact, day, evidence, resolve
from .disclosed import latest, revisions
from .factor_studies import analyze, read
from .stock_valuation import valuation_history
from .study_store import bucket, edition


# Column names are the contract presented to the model. Dates are YYYYMMDD except news timestamps.
TECHNICAL_COLUMNS = ("symbol name as_of day price_anchor_day close comparable_close observations "
                     "rsi12 rsi_avg_gain rsi_avg_loss boll_lower boll_middle boll_upper boll_bandwidth_pct "
                     "state_code state_label state_reason trigger_day trigger_rsi12 trigger_comparable_close "
                     "trigger_boll_lower trigger_boll_upper lookback_sessions note")
TABLES = {
    "securities": ("证券目录，行业和名称为当前目录；status=L 上市、D 退市、P 暂停上市。", "symbol name kind exchange industry status listed delisted category"),
    "market_snapshot": ("市场总览最近盘后截面；当日有报价的在市 A 股条件为 kind='stock' AND status='L' AND close IS NOT NULL。涨跌、换手为百分数；成交额千元，总市值万元。", "day symbol name kind exchange industry status close pct amount_thousand pe_ttm pb market_cap_wan turnover_pct"),
    "coverage": ("全目录行情可用状态 ready/empty/denied 与真实覆盖首末日。", "symbol kind status bars first_day last_day"),
    "bars": ("指定 symbols 的全部归档个股和指数日线；个股不复权，参考前收盘用于除权日收益，成交额千元，成交量沿用原表。", "symbol day open high low close pre_close pct volume amount_thousand"),
    "stock_beta": ("指定股票，截至 as_of 最近一组 120 对实际配对单日收益。市场基准默认沪深300价格指数；Beta、相关系数无单位。精确日期加 WHERE day。", "symbol name benchmark window_start day observations beta correlation covariance_pp2 benchmark_variance_pp2 note"),
    "beta_history": ("指定股票相对 benchmark 的全部可估滚动 Beta 日期点，按 SQL 日期筛选；计算使用足够的前置历史。", "symbol name benchmark day beta"),
    "stock_study": ("指定股票，与个股研究共用算法。价格以元计，百分位、收益、回撤、模拟、仓位、波动率以百分数计，relative_median_pp 是百分点。历史非月末可能缺估值，position_basis 说明实际口径。一年相对表现用对应全收益指数。", "symbol name benchmark day close ma20 ma60 ma200 trend_score rating position_basis pe_ttm pe_percentile_pct pb pb_percentile_pct ref_low ref_high atr14 risk_line cap_pct volatility_1y_pct drawdown_1y_pct return_20d_pct relative_20d_pp amount_change_pct sim_win_pct sim_median_pct sim_paths relative_rating relative_months relative_wins relative_median_pp sim_p05_pct sim_p25_pct sim_p75_pct sim_p95_pct sim_drawdown_p05_pct valuation_samples valuation_start valuation_end relative_independent_periods note"),
    "stock_technicals": ("指定股票截至 as_of 的 RSI12、布林带20日/2倍总体标准差及短期状态，直接使用个股页面算法。价格和平均涨跌额为元；RSI是0–100指标值，带宽为百分数。day 是实际观测日，as_of 是请求截止日；当期无成交状态为 paused。可与 stock_study 联查主评级。", TECHNICAL_COLUMNS),
    "technical_history": ("指定股票连续可比区间的逐日 RSI、布林带及短期状态。可按 state_code='hot'/'cold'/'cooling'/'repair' 查真实触发实例，normal 未触发、insufficient 样本不足。close 为当日原始收盘；comparable_close、轨道和触发日价格以 price_anchor_day 为锚，历史比较须使用同口径列。精确查询历史日建议指定 as_of 并 WHERE day=。", TECHNICAL_COLUMNS),
    "valuations": ("指定股票的月末 PE_TTM / PB 归档，最新日估值见 market_snapshot。", "symbol day pe_ttm pb"),
    "reports": ("指定股票截至 as_of 已公告的各报告期财报。ROE 年初至期末累计，增速同比；eps 元，其余百分数。", "symbol name period announced eps roe gross_margin debt_ratio revenue_yoy profit_yoy"),
    "financial_snapshot": ("全市场当前研究截面，用于自由筛选、排序或与行情联查。period 参数指定报告期，默认各公司最新一期。ROE 为累计值，增速同比。", "symbol period announced eps roe gross_margin debt_ratio revenue_yoy profit_yoy"),
    "factor_values": ("全市场最近完整因子截面。60日动量与20日年化波动率、ROE、换手为百分数，PB和PE为倍。", "symbol day momentum volatility pb annual_roe pe_ttm turnover_pct"),
    "breadth": ("200 日均线市场宽度；above / eligible 为站上均线家数与有效样本数，quoted 为当日报价家数，hs300_close 为指数收盘点位。", "day above eligible quoted hs300_close"),
    "industries": ("31个申万一级行业轮动排名；12减1月动量、历史价格分位和动量分位均为百分数。", "symbol name day momentum price_percentile momentum_percentile observations"),
    "industry_bars": ("申万官方行业指数开盘和收盘，支持全31行业与逐日对比。", "symbol name day open close"),
    "index_members": ("指定指数截至 as_of 可查的最近一期成分及权重（%），day 为真实权重日期。", "index_code day symbol name weight_pct"),
    "news": ("东方财富快讯页面当前样本，时间为北京时间，score 为页面情绪分（>52.5正面，<47.5负面）。", "article_id published title score"),
    "news_stocks": ("快讯编号与网站识别的相关股票，多对多。", "article_id symbol"),
    "news_sectors": ("快讯编号与新闻行业标签，多对多。", "article_id industry"),
}
TEXT = set("symbol name kind exchange industry status listed delisted category day first_day last_day benchmark "
           "window_start valuation_start valuation_end note rating position_basis relative_rating period announced index_code article_id published title "
           "as_of price_anchor_day state_code state_label state_reason trigger_day".split())
PERSONAL_SERIES = {"bars","stock_beta","beta_history","stock_study","stock_technicals","technical_history","valuations","reports","index_members"}
STUDY_DATE = {"financial_snapshot","factor_values","industries"}
NEWS = {"news","news_stocks","news_sectors"}
TOOLS_DIR = Path(__file__).parent


def catalog(names=None):
    selected = list(TABLES) if names is None else names
    if not isinstance(selected,list) or any(not isinstance(k,str) or k not in TABLES for k in selected):
        raise ValueError("请使用站内目录列出的数据表名称。")
    rows = [{"表": k, "含义": TABLES[k][0], "列": TABLES[k][1]} for k in selected]
    return evidence("序衡研究数据目录", "数据表与列", "各页面共用的只读数据", rows,
                    "多张表可在同一条 SELECT 中联查。金融日期为 YYYYMMDD 文本，NULL 表示缺失。")


@lru_cache(maxsize=1)
def metric_program():
    # Only repository-owned pure functions enter this runtime. Data is supplied as a function argument.
    modules = [(TOOLS_DIR / "desk" / f).read_text(encoding="utf8").replace("export ", "")
               for f in ("beta.js", "stock-analysis.js", "diagnosis.js", "stock-technicals.js")]
    return "\n".join([*modules,(TOOLS_DIR / "desk" / "assistant-metrics.js").read_text(encoding="utf8")])


class Sources:
    def __init__(self, store, client, args):
        self.store, self.client, self.params = store, client, args
        self.cutoff = compact(day(args["as_of"])) if "as_of" in args else store.day
        if self.cutoff > store.day:
            raise ValueError("所选日期晚于网站行情库截止日 "+store.day+"。")
        self.items = list({s[0]:s for s in (resolve(store,n) for n in args.get("symbols",[]))}.values())
        self.symbols = {item[0] for item in self.items}
        self.notes = []
        self.reader = getattr(store, "service", "")
        self._series = {}
        self.columns = {}

    @cached_property
    def study(self):
        return edition(self.store)

    @cached_property
    def news(self):
        from .news_store import cache
        return cache.get(self.store)

    @cached_property
    def benchmark(self):
        item = resolve(self.store, self.params.get("benchmark", "000300.SH"))
        if item[2] != "index":
            raise ValueError("市场基准需要指数名称或完整指数代码。")
        return item

    @cached_property
    def js(self):
        import quickjs
        context = quickjs.Context()
        context.set_memory_limit(96 * 1024 * 1024)
        context.set_time_limit(15)
        context.eval(metric_program())
        return context

    def series(self, code, *, cache=False):
        if code not in self._series:
            series = self.store.series(code)
            selected = (series["status"], [b for b in series["bars"] if b[0] <= self.cutoff])
            if not cache:
                return selected
            self._series[code] = selected
        return self._series[code]

    def metrics(self, key, item):
        code,name = item[:2]
        bench = self.benchmark
        status,bars = self.series(code)
        market_status,market = self.series(bench[0],cache=True)
        mode = {"stock_beta":"beta", "beta_history":"beta_history", "stock_study":"study"}[key]
        payload = dict(mode=mode, code=code, bars=bars, index=market, launch=bench[6],
                       stockStatus=status, marketStatus=market_status)
        if mode == "study":
            cols = self.columns.get(key, set())
            # SQL reads include expressions, ordering, filters and joins. Only
            # skip optional calculations whose results are never observed.
            full = not cols
            rating = bool({"rating","cap_pct"} & cols) or full
            relative = full or any(c.startswith("relative_") and c != "relative_20d_pp" for c in cols)
            simulation = rating or any(c.startswith("sim_") for c in cols)
            payload.update(needRating=rating, needRelative=relative, needSimulation=simulation)
            ret = json.loads(self.js.eval("JSON.stringify(totalReturnCodes)")).get(bench[0])
            values = valuation_history(self.store,code)
            self.notes.append("月末估值版本 "+str(values["edition"] or "无"))
            historical = self.cutoff != self.store.day
            payload.update(listed=max(item[6] or "20000101","20211115" if code.endswith(".BJ") else "20000101"),
                last=item[7] or self.cutoff, asOf=self.cutoff, historical=historical,
                active=(not item[7] or self.cutoff < item[7]) if historical else item[5]=="L",
                calendar=[d for d in self.store.daily["dates"] if bars and bars[0][0] <= d <= bars[-1][0]],
                valuations=[r for r in values["rows"] if r[0]<=self.cutoff],
                quote=None if historical else dict(d=self.cutoff,close=item[9],pe=item[12],pb=item[13]),
                totalLaunch=self.store.catalog[ret][6] if ret in self.store.catalog else None,
                total=self.series(ret,cache=True)[1] if relative and ret in self.store.catalog else [])
        result = self.js.get("assistantStockData")(json.dumps(payload,separators=(",",":"),allow_nan=False))
        for row in json.loads(result):
            yield (code,name,bench[0],*row)

    def technicals(self, key, item):
        code,name = item[:2]
        status,bars = self.series(code)
        historical = self.cutoff != self.store.day
        payload = dict(mode="technicals" if key=="stock_technicals" else "technical_history", code=code,
            bars=bars, stockStatus=status, asOf=self.cutoff, historical=historical,
            listed=max(item[6] or "20000101","20211115" if code.endswith(".BJ") else "20000101"),
            last=item[7] or self.cutoff,
            active=(not item[7] or self.cutoff < item[7]) if historical else item[5]=="L",
            calendar=[d for d in self.store.daily["dates"] if bars and bars[0][0] <= d <= bars[-1][0]],
            quote=None if historical else dict(d=self.cutoff,close=item[9]))
        self.notes.append("RSI12 与布林带20日/2倍总体标准差、短期状态直接共用个股页面算法；仅描述短期状态，不改变主评级、仓位上限或一年相对表现。")
        self.notes.append("联合条件：RSI≥70且可比收盘≥上轨为偏热，RSI≤30且可比收盘≤下轨为超跌；上下轨重合不判极端。回落/修复使用此前5个市场交易日最近一次联合极端，随后回轨且RSI分别<70/>30，停牌不延长期限。")
        self.notes.append("价格与轨道须用同口径比较。先计算完整历史指标，再按SQL选日期；短期状态仅用当日及此前观测。")
        if status != "ready": self.notes.append(code+" 日线状态 "+status)
        result=self.js.get("assistantStockData")(json.dumps(payload,separators=(",",":"),allow_nan=False))
        yield from ((code,name,*row) for row in json.loads(result))

    def selected_rows(self, key):
        if not self.items:
            raise ValueError(key+" 需要 symbols。可先用 securities、因子排名或财务筛选查找证券。")
        for item in self.items:
            code,name,kind = item[:3]
            if key not in ("bars","index_members") and kind != "stock":
                raise ValueError(key+" 适用于个股；"+name+" 的证券类别为 "+kind+"。")
            if key in ("stock_beta","beta_history","stock_study"):
                yield from self.metrics(key,item)
            elif key in ("stock_technicals","technical_history"):
                yield from self.technicals(key,item)
            elif key == "bars":
                status,bars = self.series(code)
                self.notes.append(code+" 日线状态 "+status)
                yield from ((code,*row) for row in bars)
            elif key == "valuations":
                values=valuation_history(self.store,code)
                self.notes.append("月末估值版本 "+str(values["edition"] or "无"))
                yield from ((code,*r) for r in values["rows"] if r[0]<=self.cutoff)
            elif key == "reports":
                raw=read(self.study,"reports/"+str(bucket(code)),self.reader).get(code,[])
                self.notes.append("财报归档 "+self.study["day"])
                yield from ((code,name,*r) for r in latest(revisions(raw),min(self.cutoff,self.study["day"])))
            else:
                from .details import extra
                if kind != "index":
                    raise ValueError("查询成分需要指数。")
                data=extra(self.store,"members",code,self.cutoff,getattr(self.client,"token",""))
                yield from ((code,data["day"],*r) for r in data["items"])

    def rows(self, key):
        if key in PERSONAL_SERIES:
            yield from self.selected_rows(key)
            return
        if key in STUDY_DATE:
            if "as_of" in self.params and self.cutoff != self.study["day"]:
                raise ValueError(key+" 为完整研究截面 "+self.study["day"]+"，不能用于其他日期的截面。")
            self.notes.append("研究截面 "+self.study["day"])
        if key == "securities":
            yield from (item[:9] for item in (self.items or self.store.catalog.values()))
        elif key == "coverage":
            if self.cutoff != self.store.day: raise ValueError("覆盖清单为当前库版本。")
            yield from (r for r in self.store.coverage if not self.symbols or r[0] in self.symbols)
        elif key == "market_snapshot":
            if self.cutoff != self.store.day: raise ValueError("市场快照仅对应 "+self.store.day+"。指定历史日请查 bars。")
            yield from ((self.cutoff,*r[:6],*r[9:16]) for r in (self.items or self.store.catalog.values()))
        elif key == "financial_snapshot":
            period=self.params.get("period","latest")
            if period != "latest":
                period=compact(day(period))
            if period not in ("latest",*self.study["periods"]): raise ValueError("研究库没有该报告期。")
            self.notes.append("报告期 "+period)
            yield from ((code,*r) for code,r in read(self.study,"fin/"+period,self.reader).items()
                        if not self.symbols or code in self.symbols)
        elif key == "factor_values":
            yield from ((r[0],self.study["day"],*r[1:]) for r in read(self.study,"current",self.reader)
                        if not self.symbols or r[0] in self.symbols)
        elif key == "breadth":
            yield from (r for r in analyze(self.store,{"action":"breadth"})["rows"] if r[0]<=self.cutoff)
        elif key == "industries":
            yield from ((code,name,self.study["day"],*rest) for code,name,*rest in analyze(self.store,{"action":"sectors"})["rows"])
        elif key == "industry_bars":
            self.notes.append("申万行业归档 "+self.study["day"])
            for sector in read(self.study,"industries",self.reader):
                yield from ((sector["code"],sector["name"],*r) for r in sector["bars"] if r[0]<=self.cutoff)
        elif key in NEWS:
            if "as_of" in self.params: raise ValueError("新闻页保存当前快讯批次。请按 published 筛选该批次内的发布时间。")
            self.notes.append("东方财富快讯采集于 "+self.news["checked"]+"，北京时间")
            for article in self.news["articles"]:
                if key=="news":
                    yield (article["id"],article["time"],article["title"],article["score"])
                else:
                    yield from ((article["id"],v) for v in article["stocks" if key=="news_stocks" else "sectors"])


SQL_FUNCTIONS = set(("abs avg coalesce count cume_dist date dense_rank first_value glob ifnull instr lag last_value "
                     "lead length like lower ltrim max min nullif ntile percent_rank rank replace round row_number "
                     "rtrim sign sqrt stdev substr substring sum total trim upper").split())


class Stddev:
    def __init__(self):
        self.n=0
        self.mean=self.m2=0.

    def step(self, value):
        if not isinstance(value,(int,float)):
            return
        self.n+=1
        delta=value-self.mean
        self.mean+=delta/self.n
        self.m2+=delta*(value-self.mean)

    def finalize(self):
        return math.sqrt(max(0,self.m2)/(self.n-1)) if self.n>1 else None


def select_rows(db,tables,sql,*,plan=None):
    source_reads = set()
    def authorize(action, arg, column, database, trigger):
        if action==sqlite3.SQLITE_READ and arg in tables:
            source_reads.add(arg)
            if plan is not None:
                plan.setdefault(arg,set()).add(column or "")
            return sqlite3.SQLITE_OK
        if action==sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action==sqlite3.SQLITE_FUNCTION and (column or "").lower() in SQL_FUNCTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    db.execute("PRAGMA query_only=ON")
    db.set_authorizer(authorize)
    deadline=time.monotonic()+3
    db.set_progress_handler(lambda:time.monotonic()>deadline,2000)
    try:
        cur=db.execute(("EXPLAIN " if plan is not None else "")+sql)
        if plan is not None and source_reads:
            return
        if not cur.description or not source_reads:
            raise ValueError("请用 FROM 引用已选择的站内研究表。")
        columns=[c[0] for c in cur.description]
        if len(set(columns))!=len(columns):
            raise ValueError("输出列名重复，请用 AS 指定不同名称。")
        rows=[]
        size=0
        for values in cur:
            if any(isinstance(v,bytes) for v in values):
                raise ValueError("查询结果须为数值、文本或空值。")
            row=dict(zip(columns,values))
            size+=len(json.dumps(row,ensure_ascii=False))
            if len(rows)==50 or size>24000:
                if not rows: raise ValueError("单行超出展示大小，请只选需要的列。")
                return rows, True
            if any(type(v) is float and not math.isfinite(v) for v in values):
                raise ValueError("结果包含无穷值，请检查运算或分母。")
            rows.append(row)
        return rows,False
    except sqlite3.Error as exc:
        raise ValueError("站内只读查询未完成："+str(exc)[:220]+"。可先查看数据目录，再调整 SQL。") from None


_DESK_FIELDS = {"stock_beta": ("beta",), "stock_study": ("close",),
                "stock_technicals": ("close","rsi12")}


def _page_values(sources,rows):
    """Retain observed values under their page names even across SQL aliases/UNIONs."""
    returned = {v for row in rows for v in row.values() if type(v) in (int,float)}
    result = []
    for fields,observation in sources:
        # Never infer a Beta from another nearby number (such as correlation),
        # a rounded SQL expression, or a stock filtered out of the result.
        values = {k: observation[k] for k in fields if observation[k] in returned}
        if values:
            result.append({**{k: observation[k] for k in ("symbol","name","day","benchmark")
                              if k in observation}, **values})
    return result


def query_site(store,client,p):
    names=p["tables"]
    if not names or any(not isinstance(k,str) or k not in TABLES for k in names):
        raise ValueError("请在 tables 使用目录中的表名，可选："+"、".join(TABLES)+"。")
    names=list(dict.fromkeys(names))
    if not p["sql"].lstrip().lower().startswith(("select","with")):
        raise ValueError("站内数据查询使用 SELECT 或 WITH。")
    inputs=Sources(store,client,p)
    display_sources=[]
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=FILE")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 128000)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 80)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 60)
        db.create_aggregate("stdev",1,Stddev)
        for key in names:
            columns=TABLES[key][1].split()
            definitions=",".join('"'+c+'" '+("TEXT" if c in TEXT else "NUMERIC") for c in columns)
            db.execute(f'CREATE TABLE "{key}" ({definitions})')
        # Validate the actual read-only statement on empty relations before fetching
        # any daily series or running expensive stock simulations.
        select_rows(db,names,p["sql"],plan=inputs.columns)
        db.set_authorizer(None)
        db.set_progress_handler(None,0)
        db.execute("PRAGMA query_only=OFF")
        for key in names:
            if key not in inputs.columns:
                continue
            columns=TABLES[key][1].split()
            marks=",".join("?" for _ in columns)
            records=inputs.rows(key)
            # Only current, single-row-per-symbol views are retained. Histories
            # and whole-market relations continue to stream directly to SQLite.
            fields=set(_DESK_FIELDS.get(key,())) & inputs.columns[key]
            if fields:
                records=list(records)
                display_sources.extend((fields,dict(zip(columns,record))) for record in records)
            db.executemany(f'INSERT INTO "{key}" VALUES ({marks})',records)
        rows,more=select_rows(db,names,p["sql"])
    scope="行情库 "+store.day+" · "+", ".join(names)
    if "as_of" in p: scope+=" · 截至 "+inputs.cutoff
    if inputs.items and (PERSONAL_SERIES | {"securities","coverage","market_snapshot","financial_snapshot","factor_values"}).intersection(names):
        scope+=" · "+", ".join(r[1]+" "+r[0] for r in inputs.items)
    if {"stock_beta","stock_study","beta_history"}.intersection(names):
        scope+=" · 基准 "+inputs.benchmark[1]+" "+inputs.benchmark[0]
    notes=list(dict.fromkeys(inputs.notes))
    fields = inputs.columns.get("stock_study",set())
    if fields.intersection({"pe_percentile_pct","pb_percentile_pct"}):
        notes.append("pe_percentile_pct 和 pb_percentile_pct 比较当前估值与此前60个月内的有效月末正值。"
                     "不含当月，至少要有24个有效月末。")
    if any(f.startswith("sim_") for f in fields):
        notes.append("个股研究中 sim_ 开头的指标均为未来一年（252 个交易日）的模拟结果。"
                     "sim_win_pct 表示 2000 条路径中期末收益为正的比例，sim_median_pct 表示一年收益中位数。")
    if fields.intersection({"return_20d_pct","relative_20d_pp","relative_rating","volatility_1y_pct","drawdown_1y_pct"}):
        notes.append("return_20d_pct 和 relative_20d_pp 分别为近20日实际涨幅和相对收益差（百分点）。"
                     "relative_rating 评价未来一年相对表现，volatility_1y_pct 和 drawdown_1y_pct 为近一年年化波动率和最大回撤。")
    if "volatility" in inputs.columns.get("factor_values",set()):
        notes.append("factor_values.volatility 由最近20个有效交易日收益计算并年化。")
    if more: notes.append("结果还有后续行。需要全体统计时请在 SQL 内聚合，查看明细可用 ORDER BY 与 LIMIT/OFFSET。")
    notes.append("查询语句："+p["sql"])
    result=evidence("序衡站内研究库","只读联查",scope,rows," · ".join(notes))
    if display_sources:
        result["page_values"]=_page_values(display_sources,rows)
    return result
