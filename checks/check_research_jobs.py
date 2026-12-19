"""Server tests for tab recovery, selection facts, date fences and selective calculation."""
from pathlib import Path
from unittest.mock import Mock, patch
from threading import Event
import unittest
import hmac
import secrets
import time

from xuheng.archive import Archive
from xuheng.assistant import handle,request_answer
from xuheng.assistant_candidates import reconcile,prepare,growth20,MOM,RET,VOL,YEAR,DRAWDOWN,broad_momentum,order_conflict
from xuheng.assistant_clients import ServiceError
from xuheng.assistant_site import query_site
from xuheng import assistant_jobs as jobs

PROMPT="给我推荐三个股票，动量表现好"


class Jobs(unittest.TestCase):
    def setUp(self):
        self.token=secrets.token_hex(10)
        self.store=Mock(day="20261218")
        self.done=Event()
        self.begun=Event()
        def model(messages,tools,choice):
            self.begun.set()
            self.done.wait(4)
            return {"content":"测试完成"}
        self.model=Mock(side_effect=model)
        self.turn={"receipt":secrets.token_hex(32),"turnId":secrets.token_hex(16)}
        self.first=self.login()
        self.addCleanup(self.done.set)
        self.addCleanup(jobs.discard,self.first,None)

    def api(self,state,action,**args):
        return handle(self.store,{"action":action,**args},state,"test","test",
                      self.model,client_factory=Mock(),password=self.token)

    def login(self):
        state={}
        ch=self.api(state,"history")["challenge"]
        proof=hmac.digest(self.token.encode(),("xuheng-ai:"+ch).encode(),"sha256").hex()
        self.assertEqual(self.api(state,"unlock",proof=proof)["access"],"unlocked")
        return state

    def begin(self):
        data=self.api(self.first,"start",question="什么是动量？",**self.turn)
        self.assertEqual(data["status"],"running")
        self.assertTrue(self.begun.wait(1))
        self.assertIn("分析",self.api(self.first,"poll",**self.turn)["stage"])

    def poll(self,state):
        for _ in range(200):
            r=self.api(state,"poll",**self.turn)
            if r["status"]!="running":
                return r
            time.sleep(.01)
        self.fail("job did not finish")

    def test_resume_after_session_loss_no_rebill(self):
        self.begin()
        self.assertEqual(self.api({},"poll",**self.turn)["access"],"locked")
        second=self.login()
        self.assertEqual(self.api(second,"poll",turnId=self.turn["turnId"],receipt=secrets.token_hex(32))["status"],"missing")
        self.assertEqual(self.api(second,"start",question="什么是动量？",**self.turn)["status"],"running")
        with self.assertRaises(ValueError):
            self.api(second,"start",question="另一个问题",**self.turn)
        self.done.set()
        self.assertEqual(self.poll(second)["turn"]["answer"],"测试完成")
        self.assertEqual(self.poll(second)["turn"]["answer"],"测试完成")
        self.assertEqual(len(self.api(second,"history")["turns"]),1)
        self.assertEqual(self.model.call_count,1)
        self.api(second,"clear")
        self.assertEqual(self.api(second,"poll",**self.turn)["status"],"missing")

    def test_lock_and_cancel_running(self):
        self.begin()
        self.api(self.first,"lock",receipt=self.turn["receipt"])
        self.done.set()
        self.assertEqual(self.api(self.first,"poll",**self.turn)["access"],"locked")
        self.assertEqual(self.api(self.login(),"poll",**self.turn)["status"],"missing")

    def test_expiry_and_no_auto_restart(self):
        self.begin()
        self.done.set()
        self.assertEqual(self.poll(self.first)["status"],"done")
        with patch.object(jobs,"TTL",0):
            self.assertEqual(self.poll(self.login())["status"],"missing")
        self.assertEqual(self.model.call_count,1)

    def test_no_cross_password_pending_access(self):
        self.begin()
        self.token=secrets.token_hex(10)
        self.assertEqual(self.api(self.login(),"poll",**self.turn)["status"],"missing")
        self.assertEqual(self.api(self.first,"history")["access"],"locked")
        self.done.set()

    def test_bad_ticket_will_not_spend(self):
        for r in ["123","g"*64,None]:
            with self.assertRaises(ValueError):
                self.api(self.first,"start",turnId=self.turn["turnId"],receipt=r,question="问题")
        self.model.assert_not_called()


class Windows(unittest.TestCase):
    item={"source":"序衡研究库（Tushare）","endpoint":"动量排名与候选股对照","scope":"2026-12-18 · 全市场",
          "rows":[{"证券代码":"002268.SZ","证券名称":"电科网安",MOM:87.55102,RET:134.040747},
                  {"证券代码":"002242.SZ","证券名称":"九阳股份",MOM:249.1,RET:109.1},
                  {"证券代码":"002086.SZ","证券名称":"东方海洋",MOM:210.2,RET:98.5}]}

    def test_direct_and_table(self):
        for text in ["九阳股份 60 日 +249%、东方海洋 +210%、电科网安 +134%","电科网安60日动量+134.04%",
                     "股票|20日涨幅|60日动量\n---|---|---\n002268.SZ|+134.04%|+134.04%"]:
            answer,checks=reconcile(text,[self.item])
            self.assertIn("+87.55%",answer)
            self.assertEqual(len(checks),1)
        self.assertIn("134.04%",reconcile("电科网安20日涨幅87.55%",[self.item])[0])

    def test_transposed_and_longer_windows(self):
        text="|指标|电科网安 002268|东方海洋|\n|---|---|---|\n|60 日动量|+134.04%|+210.2%|\n|20 日涨幅|+87.55%|+98.5%|\n|20日波动率|+87.55%|54.6%|"
        answer,edits=reconcile(text,[self.item])
        self.assertEqual(len(edits),2)
        self.assertIn("|60 日动量|+87.55%|+210.2%|",answer)
        self.assertIn("|20 日涨幅|+134.04%|+98.5%|",answer)
        self.assertTrue(answer.endswith("|20日波动率|+87.55%|54.6%|"))
        for text in ("电科网安120日涨幅87.55%","电科网安260日涨幅134.04%"):
            self.assertEqual(reconcile(text,[self.item]),(text,[]))

    def test_preserve_units_forecasts_and_correct_values(self):
        for text in ["电科网安 20日年化波动率 87.55%","电科网安60日动量87.55%，20日涨幅134.04%",
                     "电科网安 60日涨幅87.55%，预期未来20日上涨87.55%","个股|20日波动率|60日换手率\n电科网安|87.55%|134.04%",
                     "我认为电科网安依然有风险。","2026-12-18，电科网安60日动量为+87.55%。"]:
            self.assertEqual(reconcile(text,[self.item]),(text,[]))

    def test_unit_in_header_only(self):
        for text in ("|指标|电科网安 002268|\n|60 日动量 %|134.04|\n|20 日涨幅 %|87.55|",
                     "股票|60日动量（%）|20日涨幅（%）\n电科网安|134.04|87.55"):
            answer,checks=reconcile(text,[self.item])
            self.assertEqual(len(checks),2)
            self.assertLess(answer.index("87.55"),answer.index("134.04"))
            no_units=text.replace("%","")
            self.assertEqual(reconcile(no_units,[self.item]),(no_units,[]))

    def test_simulation_period_from_site_only(self):
        data = [{"source":"序衡站内研究库","scope":"行情库 20261218 · stock_study",
                 "rows":[{"symbol":"688489.SH","name":"三未信安","day":"20261218","sim_win_pct":50.74999999999999},
                         {"symbol":"002268.SZ","name":"电科网安","day":"20261218","sim_win_pct":49.8}]}]
        text = "三未信安和电科网安近 20 日涨幅较高，站内模拟的 20 日持有胜率仅为 50.75% 和 49.8%，接近随机。"
        corrected, checks = reconcile(text,data)
        self.assertEqual(corrected,text.replace("站内模拟的 20 日持有胜率","站内一年模拟盈利占比"))
        self.assertEqual(len(checks),2)
        for keep in (corrected,text.replace("站内","自行"),text.replace("49.8%","48.8%"),
                     text.replace("20 日持有","252 个交易日持有"),text.replace("站内","回测中")):
            self.assertEqual(reconcile(keep,data),(keep,[]))
        self.assertEqual(reconcile(text,[]),(text,[]))

    def test_valuation_horizon_requires_both_numbers(self):
        data = [{"source":"序衡站内研究库","scope":"行情库 20261218 · stock_study",
                 "rows":[{"symbol":"300473.SZ","name":"德尔股份","day":"20261218","pe_ttm":47.7896,
                          "pe_percentile_pct":22.222222,"pb":4.377,"pb_percentile_pct":98.3333}]}]
        text = "德尔股份\n估值：PE 47.8 倍，处于自身近一年 22% 分位，说明相对自身历史不算贵。"
        answer, checks = reconcile(text,data)
        self.assertIn("此前60个月的有效月末估值中处于第22百分位",answer)
        self.assertEqual(len(checks),1)
        self.assertTrue(answer.endswith("说明相对自身历史不算贵。"))
        for keep in (answer,"自行计算的"+text,text.replace("47.8","47.3"),text.replace("22%","25%"),
                     text.replace("德尔股份","其他公司"),"德尔股份 PB 4.38 处于自身 98% 分位，近一年最大回撤 -47%。"):
            self.assertEqual(reconcile(keep,data),(keep,[]))
        self.assertIn("第98百分位",reconcile("德尔股份 PB 4.38 倍，处于自身近一年 98% 分位",data)[0])

    def test_growth_chain_and_suspensions(self):
        bars=[[f"202601{i:02}",0,0,0,101,100,0,1,0] for i in range(1,22)]
        self.assertAlmostEqual(growth20(bars,"20260121"),(1.01**20-1)*100,places=5)
        self.assertIsNone(growth20(bars,"20260120"))
        bars[5][5]=None
        self.assertIsNone(growth20(bars,"20260121"))
        bars[5][7]=0
        self.assertIsNone(growth20(bars,"20260121"))

    def test_explicit_scope(self):
        self.assertTrue(broad_momentum(PROMPT))
        for question in ["帮我推荐近5日动量股","给我找2024年动量最好的股票","动量策略如何计算","选取20日动量排名",
                         "推荐 2019-01-01 的动量股","推荐不看动量的股票"]:
            self.assertFalse(broad_momentum(question))


class Comparison(unittest.TestCase):
    item = {"source":"序衡研究库（Tushare）","endpoint":"动量排名与候选股对照","scope":"2026-12-18 · 沪深北",
            "rows":[{"证券代码":"002164.SZ","证券名称":"宁波东力",VOL:106.40192},
                    {"证券代码":"301252.SZ","证券名称":"同星科技",VOL:138.73926},
                    {"证券代码":"300473.SZ","证券名称":"德尔股份",VOL:123.73438}]}
    draft = ("### 宁波东力\n| 20 日年化波动率 | 106.40% |\n### 同星科技\n| 20 日年化波动率 | 138.74% |\n"
             "### 德尔股份\n| 20 日年化波动率 | 123.73%（三个里最低）|\n我看好它的前景。")
    corrected = draft.replace("三个里最低","三只中居中")

    def test_same_day_explicit_rank_only(self):
        proof = order_conflict(self.draft,[self.item])
        self.assertIn("宁波东力 106.4%、德尔股份 123.73%、同星科技 138.74%",proof)
        for text in (self.corrected,self.draft.replace("三个","四个"),self.draft.replace("20 日","120 日",1),
                     self.draft.replace("三个里最低","预计未来最低"),self.draft.replace("106.40%","106.60%"),
                     self.draft.replace("三个里最低","").replace("138.74%","138.74%（三只中最高）")):
            self.assertFalse(order_conflict(text,[self.item]))

    def test_annualization_and_year_window(self):
        rows = [{"证券代码":str(i),"证券名称":f"样本{i}",VOL:115 if i<14 else 76,YEAR:80} for i in range(20)]
        packet = dict(self.item,rows=rows)
        text = "榜单前列动辄一年波动率超过 100%、20 日涨幅翻倍。"
        proof = order_conflict(text,[packet])
        self.assertIn("超过100%的有14只",proof)
        self.assertIn("超过100%的有0只",proof)
        for s in ("如果"+text, text.replace("一年","20日"), "榜单前列一年波动率超过100%的有0只。"):
            self.assertFalse(order_conflict(s,[packet]))
        rows[0][YEAR]=None
        self.assertFalse(order_conflict(text,[packet]))

    def run_answer(self, draft, revision):
        model = Mock(side_effect=[{"content":draft},revision])
        with patch("xuheng.assistant.prepare",return_value=self.item):
            answer,sources=request_answer(PROMPT,[],Mock(day="20261218"),None,model)
        self.assertEqual(sources,[self.item])
        self.assertEqual(model.call_args_list[0].args[2],"auto")
        return answer, model.call_count - 1

    def test_one_optional_review(self):
        self.assertEqual(self.run_answer(self.corrected,None),(self.corrected,0))
        self.assertEqual(self.run_answer(self.draft,{"content":self.corrected}),(self.corrected,1))

    def test_invalid_revision_keeps_verified_order_in_front(self):
        for revision in (ServiceError("timeout"),{"content":self.draft},{"content":"<｜DSML｜calls>"}):
            answer,n = self.run_answer(self.draft,revision)
            self.assertEqual(n,1)
            self.assertTrue(answer.startswith("**数据复核**"))
            self.assertNotIn("DSML",answer)
            self.assertIn("我看好它的前景",answer)


archive_dir=Path(__file__).resolve().parents[1]/".private"/"database"
@unittest.skipUnless((archive_dir/"manifest.json").exists(),"requires local archive")
class Market(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store=Archive(archive_dir)

    def test_momentum_packet_vs_stock_research(self):
        result=prepare(self.store)
        rows=result["rows"]
        self.assertEqual(len(rows),20)
        args=dict(tables=["stock_study"],symbols=[r["证券代码"] for r in rows],sql="SELECT symbol,day,return_20d_pct,volatility_1y_pct,drawdown_1y_pct FROM stock_study")
        checked={r["symbol"]:r for r in query_site(self.store,None,args)["rows"]}
        for r in rows:
            code=r["证券代码"]
            self.assertEqual(checked[code]["day"],self.store.day)
            self.assertAlmostEqual(checked[code]["return_20d_pct"],r[RET],places=4)
            self.assertAlmostEqual(checked[code]["volatility_1y_pct"],r[YEAR],places=5)
            self.assertAlmostEqual(checked[code]["drawdown_1y_pct"],r[DRAWDOWN],places=5)
            if r.get("公告日"): self.assertLessEqual(r["公告日"],self.store.day)
        model=Mock(return_value={"content":"根据资料给出独立分析。"})
        _,evidence=request_answer(PROMPT,[],self.store,None,model)
        self.assertEqual(evidence[0]["rows"],rows)
        self.assertGreater(len(model.call_args.args[1]),8)
        self.assertEqual(model.call_args.args[2],"auto")
        self.assertIn("*stock_study(symbol",model.call_args.args[0][0]["content"])
        self.assertIn("另传 symbols 数组",model.call_args.args[0][0]["content"])
        self.assertEqual(model.call_args.args[0][-1]["role"],"tool")
        self.assertIn("60 日动量",model.call_args.args[0][-1]["content"])

    def test_model_can_go_beyond_preloaded_ranking(self):
        import json
        req={"tables":["market_snapshot"],"symbols":["贵州茅台"],"sql":"SELECT name, close FROM market_snapshot"}
        model=Mock(side_effect=[{"tool_calls":[{"type":"function","id":"extra",
                     "function":{"name":"query_site","arguments":json.dumps(req)}}]},{"content":"我另查了贵州茅台。"}])
        _,sources=request_answer(PROMPT,[],self.store,None,model)
        self.assertEqual(sources[-1]["rows"][0]["name"],"贵州茅台")
        self.assertEqual(len(sources),2)
        self.assertTrue(all(c.args[2]=="auto" for c in model.call_args_list))

    def test_sql_projection_parity_and_filtering(self):
        sim=query_site(self.store,None,dict(tables=["stock_study"],symbols=["贵州茅台"],
                 sql="SELECT sim_win_pct,return_20d_pct,pe_percentile_pct FROM stock_study"))
        self.assertIn("252 个交易日",sim["note"])
        self.assertIn("近20日实际涨幅",sim["note"])
        self.assertIn("此前60个月",sim["note"])
        def run(sql):
            return query_site(self.store,None,dict(tables=["stock_study"],symbols=["贵州茅台"],sql=sql))["rows"][0]
        full=run("SELECT * FROM stock_study")
        for query in ["SELECT symbol,rating,cap_pct FROM stock_study","SELECT symbol,relative_rating,relative_wins FROM stock_study",
                      "SELECT symbol,volatility_1y_pct,trend_score,return_20d_pct FROM stock_study",
                      "SELECT symbol FROM stock_study WHERE sim_paths=2000",
                      "SELECT sim_p95_pct,sim_win_pct FROM stock_study ORDER BY cap_pct"]:
            subset=run(query)
            self.assertEqual(subset,{k:full[k] for k in subset})
        with patch("xuheng.assistant_site.Sources.metrics",side_effect=AssertionError("should not load quotes")):
            with self.assertRaises(ValueError):
                run("SELECT invalid_column FROM stock_study")
