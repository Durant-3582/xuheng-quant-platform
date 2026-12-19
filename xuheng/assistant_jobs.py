"""Single-process work queue. Only an authenticated tab with the random receipt can resume."""
from dataclasses import dataclass
import hmac
import logging
import re
from threading import Lock, Thread, Timer
from time import monotonic

from .assistant_access import _SESSION_KEY

TTL = 20 * 60
_jobs = {}
_guard = Lock()
_cleanup = None
_log = logging.getLogger(__name__)


@dataclass
class Job:
    turn: str
    question: str
    started: float
    stage: str = "正在准备研究数据"
    result: dict | None = None
    error: str = ""
    ended: float = 0.
    cancelled: bool = False


def _key(receipt, grant):
    if not isinstance(receipt, str) or not re.fullmatch(r"[0-9a-f]{64}", receipt):
        raise ValueError("问题凭据已失效，请在原页面重新提问。")
    return hmac.digest(_SESSION_KEY, grant + receipt.encode(), "sha256")


def discard(state, receipt):
    keys = set(state.pop("_jobs", ()))
    if receipt and state.get("grant"):
        keys.add(_key(receipt, state["grant"]))
    with _guard:
        for k in keys:
            job = _jobs.pop(k, None)
            if job:
                job.cancelled = True
                job.question, job.result = "", None


def _sweep():
    global _cleanup
    with _guard:
        _cleanup = None
        _expire(monotonic())
        _schedule()


def _schedule():
    global _cleanup
    if _cleanup is None:
        end = min((j.ended for j in _jobs.values() if j.ended),default=None)
        if end is not None:
            _cleanup = Timer(max(.1,end+TTL-monotonic()),_sweep)
            _cleanup.daemon = True
            _cleanup.start()


def _work(job, run, permit):
    def report(label):
        with _guard:
            if job.cancelled:
                raise InterruptedError()
            job.stage = label
    result, error = None, ""
    try:
        result = run(report)
    except InterruptedError:
        error = "研究已停止。"
    except ValueError as exc:
        error = str(exc) if re.search(r"[\u3400-\u9fff]", str(exc)) else "请核对研究条件后重试。"
    except Exception as exc:
        _log.warning("assistant_job_error type=%s", type(exc).__name__)
        error = "本次研究未能完成，请稍后重试。"
    finally:
        permit.__exit__(None, None, None)
        with _guard:
            job.ended = monotonic()
            if not job.cancelled:
                job.result, job.error = result, error
                # No network traffic is needed for expiry on an idle site.
                _schedule()


def _expire(now):
    for k, j in list(_jobs.items()):
        if j.ended and now - j.ended >= TTL:
            del _jobs[k]


def dispatch(state, body, identifier, question, run, allowance):
    """Never store the browser password, provider keys, or Streamlit objects in a Job."""
    key = _key(body.get("receipt"), state["grant"])
    with _guard:
        now = monotonic()
        _expire(now)
        job = _jobs.get(key)
        if job and (job.turn != identifier or question and job.question != question):
            raise ValueError("本次问题与原记录不一致。")
        if job is None:
            if body["action"] == "poll":
                return {"access":"unlocked", "status":"missing"}
            if any(_jobs[k].ended == 0 for k in state.get("_jobs", ()) if k in _jobs):
                raise ValueError("上一条问题仍在研究中，请先取回回答。")
            # Bound memory. Keep running requests and evict the oldest completed one first.
            if len(_jobs) >= 48:
                oldest = min((k for k in _jobs if _jobs[k].ended),key=lambda k:_jobs[k].ended,default=None)
                if oldest:
                    old = _jobs.pop(oldest)
                    old.result, old.question = None, ""
            permit = allowance(state)
            permit.__enter__()
            try:
                job = _jobs[key] = Job(identifier, question, now)
                Thread(target=_work, args=(job,run,permit), name="research-turn",daemon=True).start()
            except BaseException:
                _jobs.pop(key, None)
                permit.__exit__(None, None, None)
                raise
        state["_jobs"] = {k for k in state.get("_jobs", ()) if k in _jobs} | {key}
        reply = dict(access="unlocked", elapsed=round((job.ended or now)-job.started,2))
        if job.error:
            return dict(reply, status="failed", message=job.error)
        if job.result is None:
            return dict(reply, status="running", stage=job.stage)
        turn = job.result
        turns = state.get("turns", [])
        if not any(t["id"] == identifier for t in turns):
            state["turns"] = [*turns[-11:], turn]
        return dict(reply, status="done", turn=turn)
