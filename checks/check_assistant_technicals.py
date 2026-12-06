"""AI technical queries must reproduce page indicators, states, dates and evidence."""
from datetime import date, timedelta
import json
from math import sqrt
import unittest

from xuheng.assistant import request_answer
from xuheng.assistant_site import TABLES
from xuheng.assistant_tools import execute


class TechnicalSample:
    def __init__(self, values=None):
        values=values if values is not None else [100.0]*220+[115.0,108.0]
        dates=[]; d=date(2025,1,2)
        while len(dates)<len(values):
            if d.weekday()<5: dates.append(d.strftime("%Y%m%d"))
            d+=timedelta(days=1)
        self.day=dates[-1]
        self.daily={"dates":dates}
        self.snapshot={"aliases":{}}
        self.catalog={"600519.SH":["600519.SH","贵州茅台","stock","SSE","白酒","L",dates[0],None,"A股",values[-1],0,200,10,2,3000,1]}
        self.bars=[[day,value,max(value,values[max(i-1,0)]),min(value,values[max(i-1,0)]),value,values[max(i-1,0)],0,100,200]
                   for i,(day,value) in enumerate(zip(dates,values))]
        self.status="ready"

    def series(self,code):
        assert code=="600519.SH", "Technical queries must not fetch a benchmark or valuations"
        return {"status":self.status,"bars":self.bars}


def query(store,table="stock_technicals",sql=None,**params):
    return execute("query_site",dict(tables=[table],sql=sql or "SELECT * FROM "+table,symbols=["贵州茅台"],**params),store,None)


def oracle(prices):
    gains=[max(b-a,0) for a,b in zip(prices,prices[1:])]
    losses=[max(a-b,0) for a,b in zip(prices,prices[1:])]
    up=sum(gains[:12])/12; down=sum(losses[:12])/12
    for a,b in zip(gains[12:],losses[12:]): up=(up*11+a)/12; down=(down*11+b)/12
    rsi=50 if up+down==0 else 100*up/(up+down)
    window=prices[-20:];mean=sum(window)/20
    sd=sqrt(sum((v-mean)**2 for v in window)/20)
    return rsi,mean-2*sd,mean,mean+2*sd


class TechnicalTests(unittest.TestCase):
    def test_current_and_history_share_values_and_evidence(self):
        store=TechnicalSample();packet=query(store);r=packet["rows"][0]
        self.assertEqual(list(r),TABLES["stock_technicals"][1].split())
        self.assertEqual((r["state_code"],r["state_label"]),("cooling","动能回落"))
        self.assertEqual(r["trigger_day"],store.daily["dates"][-2])
        self.assertEqual(r["lookback_sessions"],5)
        for key,value in zip(("rsi12","boll_lower","boll_middle","boll_upper"),oracle([b[4] for b in store.bars])):
            self.assertAlmostEqual(r[key],value,places=9)
        self.assertEqual((r["day"],r["as_of"],r["price_anchor_day"]),(store.day,)*3)
        history=query(store,"technical_history","SELECT * FROM technical_history ORDER BY day DESC LIMIT 1")["rows"][0]
        for key in r:
            if key!="note": self.assertEqual(r[key],history[key],key)
        self.assertIn("同口径",packet["note"])
        self.assertIn("RSI≥70",packet["note"])
        self.assertIn("不改变主评级",packet["note"])

    def test_historical_cutoff_uses_only_past_prices(self):
        store=TechnicalSample();cutoff=store.daily["dates"][-2]
        r=query(store,as_of=cutoff)["rows"][0]
        self.assertEqual((r["day"],r["state_code"],r["close"]),(cutoff,"hot",115))
        self.assertEqual(r["rsi12"],100)
        store.bars[-1][4]=1e6
        self.assertEqual(r,query(store,as_of=cutoff)["rows"][0])
        rows=query(store,"technical_history","SELECT day,state_code FROM technical_history WHERE state_code='hot' ORDER BY day DESC",as_of=cutoff)["rows"]
        self.assertEqual(rows,[{"day":cutoff,"state_code":"hot"}])

    def test_cold_and_repair(self):
        store=TechnicalSample([100.0]*220+[85.0,92.0])
        cold=query(store,as_of=store.daily["dates"][-2])["rows"][0]
        repair=query(store)["rows"][0]
        self.assertEqual(cold["state_code"],"cold")
        self.assertEqual(repair["state_code"],"repair")
        self.assertEqual(repair["trigger_rsi12"],0)
        self.assertAlmostEqual(repair["trigger_comparable_close"],85)

    def test_suspension_stale_delisted_and_warmup(self):
        store=TechnicalSample([100.0]*220+[115.0]*6+[108.0])
        for b in store.bars[221:226]: b[7]=0
        self.assertEqual(query(store)["rows"][0]["state_code"],"normal","Five market days must not become five quoted days")
        store=TechnicalSample();store.bars.pop()
        r=query(store)["rows"][0]
        self.assertEqual(r["state_code"],"paused")
        self.assertIsNone(r["trigger_day"])
        self.assertNotEqual(r["day"],r["as_of"])
        store=TechnicalSample();store.catalog["600519.SH"][5]="D"
        self.assertEqual(query(store)["rows"][0]["state_code"],"paused")
        store=TechnicalSample([100.0]*8)
        r=query(store)["rows"][0]
        self.assertEqual(r["state_code"],"insufficient");self.assertIsNone(r["rsi12"])
        self.assertIsNone(r["boll_upper"])
        store=TechnicalSample([100.0]*30)
        self.assertEqual(query(store)["rows"][0]["state_code"],"normal")
        store.bars[-1][5]=None
        self.assertEqual(query(store)["rows"][0]["observations"],1)

    def test_empty_and_denied_data_are_explicit(self):
        store=TechnicalSample();store.bars=[];store.status="denied"
        r=query(store)["rows"][0]
        self.assertEqual((r["observations"],r["state_code"]),(0,"insufficient"))
        self.assertIsNone(r["day"]);self.assertIn("权限",r["note"])
        self.assertEqual(query(store,"technical_history")["rows"],[])

    def test_model_loop_discovers_and_returns_inspectable_evidence(self):
        store=TechnicalSample()
        def call(name,args,i):
            return {"tool_calls":[{"id":str(i),"type":"function","function":{"name":name,"arguments":json.dumps(args)}}]}
        def model(messages,tools,choice):
            last=messages[-1]
            if last["role"]=="user": return call("describe_site_data",{"tables":["stock_technicals"]},1)
            packet=json.loads(last["content"])
            if last["tool_call_id"]=="1":
                self.assertIn("trigger_boll_upper",packet["rows"][0]["列"])
                return call("query_site",{"tables":["stock_technicals"],"symbols":["贵州茅台"],"sql":"SELECT name,day,rsi12,comparable_close,boll_upper,state_label,trigger_day,trigger_rsi12,trigger_comparable_close,trigger_boll_upper FROM stock_technicals"},2)
            r=packet["rows"][0]
            return {"content":f"{r['name']}截至{r['day']}的短期状态为{r['state_label']}，RSI为{r['rsi12']:.2f}，原触发日为{r['trigger_day']}。"}
        answer,sources=request_answer("茅台的RSI和短期状态是什么？给我依据。",[],store,None,model)
        self.assertIn("动能回落",answer);self.assertEqual(len(sources),1)
        self.assertIn("trigger_boll_upper",sources[0]["rows"][0])


if __name__=="__main__": unittest.main()
