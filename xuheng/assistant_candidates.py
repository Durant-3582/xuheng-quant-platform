"""Build a dated starting comparison from the existing daily research snapshot."""
import math
import re

from .assistant_tools import stock_selection, FACTOR_LABELS

MOM = FACTOR_LABELS["mom"]
RET = "20 日涨幅（%）"
VOL = FACTOR_LABELS["vol"]
WEEK = "5 日涨幅（%）"
PREFILL = re.compile("推荐|挑|筛|选|找|哪[些几]|给[我出].*[只个]")
EXPLICIT = re.compile(r"\d{4}[-年/.]|\d{8}|\d{6}(?!\d)|上周|昨天|昨日|上月|去年|历史|回测|复盘|过去|截至|当时|行业|板块|港股|美股|指数|ETF|基金|不[用要看按选]动量|排除动量",re.I)


def broad_momentum(question):
    if "动量" not in question or not PREFILL.search(question) or EXPLICIT.search(question):
        return False
    requested = re.findall(r"(\d+|[一二三四五六七八九十百]+)\s*(?:个?交易)?[日天周月年]",question)
    return all(x in ("60","六十") for x in requested) and not re.search(r"(?:60|六十)\s*[周月年]", question)


def recent_returns(bars, day, count=20):
    # Mirror diagnosis.js stockWindows: skip suspensions, require a preceding
    # traded close and a complete chain of 20 valid reference closes.
    returns = []
    for b in reversed(bars):
        if b[0] > day or b[7] == 0:
            continue
        if not returns and b[0] != day:
            return None
        if not all(v is not None and math.isfinite(v) and v > 0 for v in (b[4],b[7])):
            return None
        if len(returns) == count:
            return round((math.prod(reversed(returns))-1)*100,5)
        if not b[5] or b[5] <= 0 or not math.isfinite(b[5]):
            return None
        returns.append(b[4]/b[5])
    return None


def growth20(bars,day):
    return recent_returns(bars,day,20)


def prepare(store):
    from .factor_studies import read,edition
    index = edition(store)
    if index["day"] != store.day:
        return None
    item = stock_selection("rank_stocks", {"weights":{"mom":100}, "limit":20}, store)
    if not item["rows"] or not item["scope"].startswith(f"{store.day[:4]}-{store.day[4:6]}-{store.day[6:]}"):
        return None
    reader = getattr(store,"service","")
    snapshots = {r[0]:r for r in read(index,"current",reader)}
    financial = read(index,"fin/latest",reader)
    if hasattr(store,"prefetch"):
        store.prefetch(["series/"+r["证券代码"] for r in item["rows"]])
    for row in item["rows"]:
        code = row["证券代码"]
        snap,quote = snapshots[code],store.catalog[code]
        bars = store.series(code)
        growth = growth20(bars["bars"],store.day) if bars["status"]=="ready" else None
        week = recent_returns(bars["bars"],store.day,5) if bars["status"]=="ready" else None
        row.update({RET:growth, WEEK:week,VOL:snap[2], "收盘（元）":quote[9],
                    "当日涨跌（%）":quote[10], "换手率（%）":snap[6],"滚动市盈率（倍）":snap[5],
                    "市净率（倍）":snap[3]})
        r = financial.get(code)
        if r and r[1] and r[1] <= store.day:
            row.update({"报告期":r[0],"公告日":r[1],"累计ROE（%）":r[3],"毛利率（%）":r[4],"资产负债率（%）":r[5],
                        "营收同比（%）":r[6],"归母净利润同比（%）":r[7]})
    item["endpoint"] = "动量排名与候选股对照"
    item["note"] += (" 按60日动量排名，另列近5和20个成交日的涨幅。各期收益均按参考前收盘衔接。"
                     "20日波动率已年化。财报为截至该日最新已公告记录，各公司报告期可能不同。")
    return item


_EXTREME = re.compile(r"([两二三四五六七八九2-9])(?:个|只|家|者)(?:之?中|里|里面)?(?:波动率?)?最([低小高大])")
_MEASURES = {k.split("（")[0].replace(" ",""):k for k in (VOL, WEEK, RET, MOM)}
_FIELD = re.compile(r"^\|?(" + "|".join(map(re.escape,_MEASURES)) +
                    r")(?:[（(][%％][）)])?(?:\||[:：])([+−-]?\d+(?:\.\d+)?)[%％](.*)$")


def order_conflict(answer, evidence):
    """Prove an explicit group comparison against same-day, individually matched figures.
    Ignore uncertain scopes, ties, unlabeled volatility windows and forecasts.
    """
    lines = [s.strip().replace("\t","|").replace(" ","").replace("*","") for s in answer.splitlines()]
    if not any(_EXTREME.search(s) for s in lines):
        return ""
    for item in evidence:
        if item.get("source") != "序衡研究库（Tushare）" or item.get("endpoint") != "动量排名与候选股对照":
            continue
        rows = [r for r in item["rows"] if r.get("证券代码") and r.get("证券名称")]
        groups, claims, ambiguous = {}, [], set()
        for line in lines:
            m = _FIELD.match(line)
            if not m:
                continue
            field = _MEASURES[m[1]]
            value = float(m[2].replace("−","-"))
            precision = len(m[2].partition(".")[2])
            match = [r for r in rows if isinstance(r.get(field),(int,float))
                     and abs(value-r[field]) <= .5*10**(-precision)+1e-5
                     and (r["证券代码"][:6] in answer or r["证券名称"] in answer)]
            if len(match) != 1:
                ambiguous.add(field)
                continue
            groups.setdefault(field, []).append((value,match[0]["证券名称"]))
            claim = _EXTREME.fullmatch(m[3].strip("（()）|。"))
            if claim:
                count = int(claim[1]) if claim[1].isdigit() else "零一二三四五六七八九".index(claim[1].replace("两","二"))
                claims.append((field,count,value,claim[2]))
        for field,count,value,kind in claims:
            data = sorted(groups[field])
            if field in ambiguous or len(data) != count or len({name for _,name in data}) != count:
                continue
            if value != data[0 if kind in "低小" else -1][0]:
                ordered = "、".join(f"{name} {v:g}%" for v,name in data)
                return f"截至 {item['scope'][:10]}，{field.split('（')[0]}从低到高依次为{ordered}。"
    return ""


def reconcile(answer, evidence):
    """Check direct percentage claims, including an implicit horizon in a list.
    Correct an unambiguous window swap only. Never rewrite opinions or forecasts.
    """
    from collections import defaultdict
    records = defaultdict(dict)
    aliases = {}
    for item in evidence:
        if item.get("source") != "序衡研究库（Tushare）" or item.get("endpoint") not in ("多因子选股","动量排名与候选股对照"):
            continue
        day = item["scope"][:10].replace("-","")
        for row in item.get("rows",[]):
            code = row.get("证券代码")
            if code and MOM in row:
                aliases[code] = aliases[code[:6]] = code
                if row.get("证券名称"):
                    aliases[row["证券名称"]] = code
                    aliases["".join(row["证券名称"].split())] = code
                records[code].update({60:row[MOM],20:row.get(RET,records[code].get(20)),"date":day})
    if not records:
        return answer, []
    for item in evidence:
        if item.get("source")!="序衡站内研究库" or "stock_study" not in item.get("scope",""):
            continue
        for r in item.get("rows",[]):
            a = records.get(r.get("symbol"))
            if a and r.get("day")==a["date"] and a.get(20) is None:
                a[20]=r.get("return_20d_pct")
    aliases = {s:c for s,c in aliases.items() if all(isinstance(records[c].get(w),(float,int)) for w in (20,60))}
    if not aliases:
        return answer, []
    names = re.compile("|".join(map(re.escape, sorted(aliases,key=len,reverse=True))))
    horizon = re.compile(r"(?<![\d.])(20|60)\s*(?:个?交易)?[天日](?!\s*(?:均线|年化|波动|换手|回撤|胜率|排名|分位))")
    pct = re.compile(r"([+＋−-]?\d+(?:\.\d+)?)\s*[%％]")
    checks, edits = [], []
    def verify(match,code,window,offset):
        n = match[1].replace("＋","+").replace("−","-")
        v = float(n)
        expected, other = records[code][window], records[code][80-window]
        tol = .5 * 10 ** -len(n.partition(".")[2]) + .00001
        if abs(v-expected)<=tol or abs(v-other)>tol:
            return
        value = f"{expected:+.2f}" if n.startswith("+") else f"{expected:.2f}"
        edits.append((offset+match.start(1),offset+match.end(1),value))
        checks.append(dict(证券代码=code,截止日=records[code]["date"],核对项目=f"{window}日",依据值=expected))
    columns, securities = {}, {}
    other_metric = re.compile("波动|回撤|预测|目标|换手|风险|预期|溢价|未来|评分|分位|超额|年化|振幅|均线|成交|胜率|模拟|同比|贡献")
    for line in re.finditer(r"[^\n]+", answer):
        text=line[0]
        if "|" in text:
            cells=list(re.finditer(r"[^|]+",text))
            if not cells or re.fullmatch(r"[\s:|-]+",text):
                continue
            header=cells[0][0]
            if securities and not names.search(text):
                h=horizon.search(header)
                if h and not other_metric.search(header):
                    for i,code in securities.items():
                        if i<len(cells) and (m:=pct.search(cells[i][0])):
                            verify(m,code,int(h[1]),line.start()+cells[i].start())
                if h or pct.search(text):
                    continue
            if not names.search(text):
                columns={i:m for i,c in enumerate(cells) if (m:=horizon.search(c[0])) and not other_metric.search(c[0])}
                if columns:
                    securities={}
                continue
            if not pct.search(text) and not names.search(header):
                securities={}
                for i,c in enumerate(cells):
                    values={aliases[m[0]] for m in names.finditer(c[0])}
                    if len(values)==1:
                        securities[i]=values.pop()
                columns={}
                continue
            codes={aliases[m[0]] for m in names.finditer(text)}
            if len(codes)==1:
                for i,h in columns.items():
                    if i<len(cells) and (m:=pct.search(cells[i][0])):
                        verify(m,next(iter(codes)),int(h[1]),line.start()+cells[i].start())
            continue
        columns,securities={},{}
        for phrase in re.finditer(r"[^。！？；;]+",text):
            window=code=None
            part=phrase[0]
            events=sorted([(m.start(),k,m) for k,rx in enumerate((names,horizon,pct)) for m in rx.finditer(part)], key=lambda e:e[0])
            prev=0
            for pos,k,m in events:
                gap=part[prev:pos]
                if k==0:
                    if code and code!=aliases[m[0]] and not re.fullmatch(r"[\s*、，,（(]*",gap):
                        window=None
                    code=aliases[m[0]]
                elif k==1:
                    window=int(m[1])
                elif code and window:
                    if (re.fullmatch(r"(?:[\s*：:,，()（）=约为达+]|动量|涨幅|收益率?|回报率?|上涨|累计|上升|近)*",gap)
                            and not re.search(r"未来|预计|预测|目标|如果|假如|假设|预期|止损",part[:pos])):
                        verify(m,code,window,line.start()+phrase.start())
                    window = window if re.match(r"\s*(?:\*\*)?\s*[、,，]",part[m.end():]) else None
                    if window is not None:
                        code = None
                prev=m.end()
    for start,end,value in reversed(edits):
        answer=answer[:start]+value+answer[end:]
    return answer, checks
