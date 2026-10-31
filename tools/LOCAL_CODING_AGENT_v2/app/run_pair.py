"""대화형 실행기 — 사람과 함께 빈 파일에서 작은 명령줄 프로그램을 '기능 하나씩' 만든다. 표준 라이브러리만 사용한다.

기능 하나 = 사이클 하나:
  ① 요구 대화  모델 도구: read_file(spec.dat·program.py), ask_user(질문), propose(요구사항 + 예시)
               모델은 모호한 점을 사람에게 묻고(최대 3개), 요구사항 한 문장과 예시 입출력을 제안한다.
  ② 사람 승인  사람이 예시를 고치거나 빼거나 더하고 승인한다(반려하면 사유가 모델에게 간다). 승인한 기준은 잠긴다.
  ③ 빨강 확인  새 예시를 지금 프로그램에 돌려 하나 이상 틀리는지 확인한다.
  ④ 구현       새 대화로 시작한다(대화 길이 절약). 모델 도구: read_file, replace_file(program.py), run_examples
               run_examples는 이번 기능과 이전 기능의 예시를 모두 돌린다(회귀 확인).
  ⑤ 최종 확인  모델의 말과 관계없이 실행기가 모든 예시를 직접 돌린다.
  ⑥ 직접 실행  사람이 아무 입력이나 넣어 본다. 결과가 틀렸다고 하면 그 입력과 사람이 적은 기대 출력이 새 예시가 되고 ④로 돌아간다.
  ⑦ 저장       projects\\<이름>\\에 program.py와 spec.json을 저장한다.
사람의 입력은 모두 질문 파일(ask) → 답변 파일(answer)로 주고받고 결과 폴더에 남는다(기록 재생·점검용).
모델이 쓴 코드는 algo-v2(완화) 검사를 통과해야 저장되고, 실행은 매번 새 빈 폴더·별도 프로세스·시간·출력·메모리 제한으로 한다.
"""
import argparse
import copy
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request


def load_common():
    spec = importlib.util.spec_from_file_location("lca_common", Path(__file__).resolve().parent / "common.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


C = load_common()
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _load_remote():
    """같은 폴더의 remote.py (공유 서버 접속 부품). -I 실행이라 경로로 직접 불러온다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("lca_remote", Path(__file__).resolve().parent / "remote.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CHAT_URL, HDRS = None, {"Content-Type": "application/json"}   # main()에서 정한다 (직접 실행 = 127.0.0.1:포트, 공유 서버 = --base-url)
POLICY = C.PAIR_POLICY
TIME_LIMIT, MEMORY_MB = 2.0, 1024
TURNS_A, TURNS_B, MAX_QUESTIONS, MAX_PROPOSALS, MAX_FIX_LOOPS = 8, 10, 3, 3, 3
ANSWER_WAIT_S = 3 * 3600
MODULES = "sys, math, collections, heapq, bisect, itertools, functools, string"

SYSTEM_A = ("사용자와 함께 작은 Python 명령줄 프로그램을 기능 하나씩 만드는 로컬 코딩 도우미입니다. 지금은 '요구 정리' 단계이며 코드를 쓰지 않습니다. "
            "프로그램은 표준 입력으로 입력을 받고 표준 출력으로 답을 출력합니다. "
            "사용자가 말한 기능에서 입력 형식·출력 형식·경계 경우가 모호하면 추측하지 말고 ask_user로 질문하세요(기능 하나에 최대 3개). "
            "정리되면 propose 도구로 요구사항 한 문장과 예시 입출력 1~5개를 제안하세요. 예시는 이 기능을 확인할 수 있어야 합니다. "
            "사용자가 반려하면 사유를 반영해 다시 제안하세요. 허용된 도구만 사용하세요.")
SYSTEM_B = ("작은 Python 명령줄 프로그램을 고치는 로컬 코딩 도우미입니다. 허용된 도구만 사용하고 실제 반환 결과에 근거해 판단하세요. "
            "spec.dat의 요구사항과 예시는 사람이 승인한 기준이며 바꿀 수 없습니다. 이전 기능의 예시도 계속 통과해야 합니다(회귀 금지). "
            f"프로그램은 표준 입력(input 또는 sys.stdin)으로 받고 print로 출력합니다. import는 {MODULES}만 쓸 수 있습니다. "
            "답변에 코드만 적으면 파일은 바뀌지 않습니다. 도구 거부·실패는 숨기지 마세요.")
NEED_PROPOSAL = "propose 도구로 요구사항 한 문장과 예시 입출력을 제안해 주세요. 모호한 점이 있으면 ask_user로 먼저 질문하세요."
RED_NONE = ("지금 프로그램이 제안한 예시를 이미 모두 통과합니다. 이 기능이 아직 없다는 것이 드러나도록, "
            "지금 프로그램이 틀리는 예시를 넣어 propose로 다시 제안하세요.")
RETRY = ("실행기 최종 확인에서 아직 통과하지 못한 예시가 있습니다. 사용자가 한 번 더 시도하라고 했습니다. "
         "run_examples로 결과를 확인하고 program.py를 고친 뒤 종료하세요.")


def relay_user_example(ex):
    return (f"사용자가 프로그램을 직접 실행해 보고 결과가 틀렸다고 하여 새 예시 {ex['id']}를 추가했습니다 (요구사항 {ex['req']}).\n"
            f"[입력]\n{ex['input']}\n[기대 출력]\n{ex['output']}\n"
            "spec.dat에 반영되었습니다. program.py를 고치고 run_examples로 모든 예시를 확인한 뒤 종료하세요.")


def spec_text(spec):
    if not spec["requirements"]:
        return "(아직 없음 — 첫 기능)\n"
    out = ["[요구사항과 예시 — 사람이 승인한 기준. 바꿀 수 없음]"]
    for r in spec["requirements"]:
        out.append(f"{r['id']}. {r['text']}")
        for e in spec["examples"]:
            if e["req"] == r["id"]:
                out += [f"  {e['id']} 입력:", *["    " + s for s in (e["input"].split("\n") if e["input"] else ["(빈 입력)"])],
                        f"  {e['id']} 출력:", *["    " + s for s in e["output"].split("\n")]]
    return "\n".join(out) + "\n"


def tools_a():
    return [
        {"type": "function", "function": {"name": "read_file", "description": "지금까지 정해진 기준(spec.dat) 또는 현재 프로그램(program.py)을 읽는다.", "parameters": {"type": "object", "properties": {"path": {"type": "string", "enum": ["spec.dat", "program.py"]}}, "required": ["path"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "ask_user", "description": "모호한 점을 사용자에게 질문하고 답을 받는다. 기능 하나에 최대 3개.", "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "propose", "description": "요구사항 한 문장과 예시 입출력(1~5개)을 사용자에게 제안한다. 사용자가 승인·수정·반려한다.", "parameters": {"type": "object", "properties": {"requirement": {"type": "string"}, "examples": {"type": "array", "items": {"type": "object", "properties": {"input": {"type": "string"}, "output": {"type": "string"}}, "required": ["input", "output"], "additionalProperties": False}}}, "required": ["requirement", "examples"], "additionalProperties": False}}},
    ]


def tools_b():
    return [
        {"type": "function", "function": {"name": "read_file", "description": "기준(spec.dat) 또는 현재 프로그램(program.py)을 읽는다.", "parameters": {"type": "object", "properties": {"path": {"type": "string", "enum": ["spec.dat", "program.py"]}}, "required": ["path"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "replace_file", "description": "program.py 전체를 content로 교체한다. 허용된 모듈만 import할 수 있고 파일·네트워크 접근은 금지된다.", "parameters": {"type": "object", "properties": {"path": {"type": "string", "enum": ["program.py"]}, "content": {"type": "string"}}, "required": ["path", "content"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "run_examples", "description": "현재 program.py를 모든 예시(이번 기능과 이전 기능)로 실행하고 예시마다 판정·기대 출력·실제 출력을 반환한다. 인수는 받지 않는다.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    ]


class Cancelled(Exception):
    pass


class Pair:
    def __init__(self, opt, out, project):
        self.opt, self.out, self.project = opt, out, project
        self.work = out / "work"
        self.seq = 0
        self.turn = 0
        self.box = 0
        self.start = time.monotonic()
        self.spec = json.loads((project / "spec.json").read_text(encoding="utf-8"))
        self.summary = dict(model=opt.model, mode="pair", project=project.name, policy=POLICY,
                            started_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                            status="FAIL", cycles=[], timings={}, questions=0, conversations=0)
        self.messages, self.read_seen = [], set()

    # ------------------------------------------------ 기록 파일 (모든 파일에 하나의 순번)
    def path(self, kind, ext="json"):
        self.seq += 1
        return self.out / f"{self.seq:04d}-{kind}.{ext}"

    def note(self, kind, obj):
        C.save(self.path(kind), obj)

    def ask(self, payload):
        ask = self.path("ask")
        answer = ask.with_name(ask.name.replace("-ask.json", "-answer.json"))
        C.save(ask, payload | dict(answer_file=answer.name))
        t = time.monotonic()
        while time.monotonic() - t < ANSWER_WAIT_S:
            if answer.is_file():
                try:
                    data = json.loads(answer.read_text(encoding="utf-8"))
                except ValueError:
                    time.sleep(0.2)
                    continue
                if data.get("cancel"):
                    raise Cancelled()
                return data, answer.name
            time.sleep(0.3)
        raise Cancelled()

    def sync_spec_file(self):
        (self.work / "spec.dat").write_bytes(spec_text(self.spec).encode("utf-8"))

    # ------------------------------------------------ 실행
    def run_one(self, stdin_text):
        self.box += 1
        box = self.out / "sandbox" / f"{self.box:04d}"
        try:
            return C.run_program(self.work / "program.py", stdin_text, TIME_LIMIT, MEMORY_MB, box)
        finally:
            shutil.rmtree(box, ignore_errors=True)

    def run_examples(self, examples=None, current_req=None):
        code = (self.work / "program.py").read_text(encoding="utf-8")
        exs = self.spec["examples"] if examples is None else examples
        results = []
        for e in exs:
            if not code.strip():
                verdict, r = "오답", dict(stdout="", stderr="", elapsed_s=0.0, peak_memory=None, limit_note=None, returncode=None)
            else:
                r = self.run_one(e["input"])
                verdict = C.judge(r, e["output"])
            results.append(dict(id=e["id"], req=e["req"], scope="이번 기능" if e["req"] == current_req else "이전 기능",
                                verdict=verdict, elapsed_s=round(r["elapsed_s"], 3), input=C.clip(e["input"]),
                                expected=C.clip(e["output"]), actual=C.clip(r["stdout"]), stderr=C.clip(r["stderr"][-1500:], 1500),
                                limit_note=r.get("limit_note")))
        ok = sum(1 for r in results if r["verdict"] == "정답")
        old_bad = [r["id"] for r in results if r["scope"] == "이전 기능" and r["verdict"] != "정답"]
        return dict(program_sha256=C.sha(self.work / "program.py"), passed=ok, total=len(results),
                    all_passed=ok == len(results), regressions=old_bad,
                    summary=f"예시 {ok}/{len(results)} 정답" + (f", 이전 기능 깨짐 {len(old_bad)}개({', '.join(old_bad)})" if old_bad else ""),
                    results=results)

    # ------------------------------------------------ 모델 호출 한 번
    def call_model(self, tools):
        body = dict(model=self.opt.model, messages=self.messages, tools=tools, tool_choice="auto",
                    temperature=0, seed=7, max_tokens=4096, stream=False,
                    parallel_tool_calls=False, chat_template_kwargs={"enable_thinking": False})
        C.save(self.path("request"), body)
        req = urllib.request.Request(CHAT_URL,
                                     data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers=HDRS)
        try:
            with HTTP.open(req, timeout=600) as res:
                raw = res.read()
        except urllib.error.HTTPError as exc:
            self.path("http-error", "txt").write_bytes(exc.read())
            raise
        self.path("response.raw").write_bytes(raw)
        data = json.loads(raw)
        self.turn += 1
        msg = data["choices"][0]["message"]
        self.messages.append(msg)
        return msg

    def tool_reply(self, call, result, extra_summary=None):
        C.save(self.path("tool-result"), result)
        self.messages.append(dict(role="tool", tool_call_id=call["id"], content=json.dumps(result, ensure_ascii=False)))

    # ------------------------------------------------ ① 요구 대화 + ② 승인
    def phase_a(self, cycle, feature):
        self.note("phase", dict(phase="A", cycle=cycle, title="요구 정리", feature=feature))
        self.summary["conversations"] += 1
        self.sync_spec_file()
        code = (self.work / "program.py").read_text(encoding="utf-8")
        self.messages = [{"role": "system", "content": SYSTEM_A},
                         {"role": "user", "content": f"[만들 기능]\n{feature}\n\n[지금까지 정해진 기준]\n{spec_text(self.spec)}\n"
                                                     f"[현재 program.py]\n{code if code.strip() else '(빈 파일)'}\n"}]
        questions = proposals = 0
        for _ in range(TURNS_A):
            msg = self.call_model(tools_a())
            calls = msg.get("tool_calls") or []
            if not calls:
                self.messages.append({"role": "user", "content": NEED_PROPOSAL})
                continue
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = C.parse_tool_args(call["function"]["arguments"])
                    if not isinstance(args, dict):
                        raise ValueError("인수는 객체여야 함")
                    if name == "read_file" and set(args) == {"path"} and args["path"] in {"spec.dat", "program.py"}:
                        result = dict(accepted=True, path=args["path"], content=(self.work / args["path"]).read_text(encoding="utf-8"))
                    elif name == "ask_user" and set(args) == {"question"} and isinstance(args["question"], str) and args["question"].strip():
                        if questions >= MAX_QUESTIONS:
                            raise ValueError(f"질문은 기능 하나에 최대 {MAX_QUESTIONS}개입니다. 지금까지의 답으로 propose 하세요")
                        questions += 1
                        self.summary["questions"] += 1
                        ans, fname = self.ask(dict(kind="question", cycle=cycle, question=args["question"][:1000], number=questions))
                        result = dict(accepted=True, answer=ans["text"], answer_file=fname)
                    elif name == "propose" and set(args) == {"requirement", "examples"}:
                        proposals += 1
                        req_text, exs = self.check_proposal(args)
                        ans, fname = self.ask(dict(kind="proposal", cycle=cycle, requirement=req_text, examples=exs, number=proposals))
                        if ans.get("decision") == "approve":
                            result = dict(accepted=True, decision="승인", requirement=ans["requirement"], examples=ans["examples"], answer_file=fname)
                            self.tool_reply(call, result)
                            return ans, fname
                        if proposals >= MAX_PROPOSALS:
                            ans2, fname2 = self.ask(dict(kind="give_up", cycle=cycle, reason=f"제안이 {MAX_PROPOSALS}번 반려됨"))
                            if not ans2.get("continue"):
                                result = dict(accepted=False, decision="반려", reason=ans.get("reason", ""), answer_file=fname)
                                self.tool_reply(call, result)
                                return None, fname2
                            proposals = 0
                        result = dict(accepted=False, decision="반려", reason=ans.get("reason", ""), answer_file=fname)
                    else:
                        raise ValueError("허용되지 않은 도구/경로/인수 (이 단계에서는 코드를 쓰지 않습니다)")
                except (ValueError, TypeError, KeyError) as exc:
                    result = dict(accepted=False, error=str(exc))
                self.tool_reply(call, result)
        ans, fname = self.ask(dict(kind="give_up", cycle=cycle, reason=f"요구 정리 {TURNS_A}턴 안에 승인된 제안이 없음"))
        if ans.get("continue"):
            return self.phase_a(cycle, feature)
        return None, fname

    @staticmethod
    def check_proposal(args):
        text = args["requirement"]
        exs = args["examples"]
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            raise ValueError("requirement는 1~500자 문장이어야 함")
        if not isinstance(exs, list) or not 1 <= len(exs) <= 5:
            raise ValueError("examples는 1~5개여야 함")
        clean = []
        for i, e in enumerate(exs, 1):
            if not isinstance(e, dict) or set(e) != {"input", "output"} or not all(isinstance(e[k], str) for k in e):
                raise ValueError(f"예시 {i}: input·output 문자열이 필요함")
            if not e["output"].strip() or len(e["input"]) > 2000 or len(e["output"]) > 2000:
                raise ValueError(f"예시 {i}: 출력이 비었거나 너무 김")
            clean.append(dict(input=e["input"].strip("\n"), output=e["output"].strip("\n")))
        return text.strip(), clean

    # ------------------------------------------------ ④ 구현
    def phase_b_start(self, cycle, req):
        self.note("phase", dict(phase="B", cycle=cycle, title="구현", requirement=req))
        self.summary["conversations"] += 1
        self.sync_spec_file()
        self.read_seen = set()
        self.messages = [{"role": "system", "content": SYSTEM_B},
                         {"role": "user", "content": f"요구사항 {req['id']}를 program.py에 구현하세요: {req['text']}\n"
                                                     "먼저 read_file로 spec.dat와 program.py를 읽고, replace_file로 program.py 전체를 저장한 뒤, "
                                                     "run_examples로 모든 예시(이전 기능 포함)를 실행해 확인하세요. 모두 통과하면 종료하세요."}]

    def phase_b_turns(self, req):
        for _ in range(TURNS_B):
            msg = self.call_model(tools_b())
            calls = msg.get("tool_calls") or []
            if not calls:
                return "model_final_response"
            for call in calls:
                name = call["function"]["name"]
                prog = self.work / "program.py"
                try:
                    args = C.parse_tool_args(call["function"]["arguments"])
                    if not isinstance(args, dict):
                        raise ValueError("인수는 객체여야 함")
                    if name == "read_file" and set(args) == {"path"} and args["path"] in {"spec.dat", "program.py"}:
                        result = dict(accepted=True, path=args["path"], content=(self.work / args["path"]).read_text(encoding="utf-8"))
                        self.read_seen.add(args["path"])
                    elif name == "replace_file" and set(args) == {"path", "content"} and args["path"] == "program.py":
                        if "program.py" not in self.read_seen:
                            raise ValueError("저장 전 program.py 읽기 필요")
                        C.POLICIES[POLICY](args["content"])
                        prev = prog.read_bytes()
                        self.path("pre-edit", "py").write_bytes(prev)
                        prog.write_bytes(args["content"].encode("utf-8"))
                        result = dict(accepted=True, path="program.py", before_sha256=hashlib.sha256(prev).hexdigest(),
                                      after_sha256=C.sha(prog), bytes_written=len(args["content"].encode("utf-8")),
                                      warnings=C.algo_warnings(args["content"], self.spec["examples"]))
                    elif name == "run_examples" and not args:
                        if not prog.read_text(encoding="utf-8").strip():
                            raise ValueError("program.py가 비었습니다. 먼저 replace_file로 저장하세요")
                        C.POLICIES[POLICY](prog.read_text(encoding="utf-8"))
                        result = dict(accepted=True, **self.run_examples(current_req=req["id"]))
                    else:
                        raise ValueError("허용되지 않은 도구/경로/인수")
                except (ValueError, SyntaxError, TypeError, KeyError, RecursionError, subprocess.TimeoutExpired) as exc:
                    result = dict(accepted=False, error=str(exc))
                self.tool_reply(call, result)
        return "max_turns"

    def final_check(self, req_id):
        try:
            prog = (self.work / "program.py").read_text(encoding="utf-8")
            if prog.strip():
                C.POLICIES[POLICY](prog)
            res = self.run_examples(current_req=req_id)
        except (ValueError, SyntaxError) as exc:
            res = dict(all_passed=False, passed=0, total=len(self.spec["examples"]), summary=f"실행 불가: {exc}",
                       results=[], regressions=[], program_sha256=C.sha(self.work / "program.py"))
        self.note("check", dict(kind="final", requirement=req_id) | res)
        return res

    # ------------------------------------------------ 사이클 하나
    def cycle(self, k, feature):
        before_spec = copy.deepcopy(self.spec)
        before_prog = (self.work / "program.py").read_bytes()
        rec = dict(cycle=k, feature=feature, status="cancelled")
        self.summary["cycles"].append(rec)
        ans, fname = self.phase_a(k, feature)
        while True:
            if ans is None:
                rec["status"] = "abandoned"
                return
            rid = f"R{len(self.spec['requirements']) + 1}"
            req = dict(id=rid, text=ans["requirement"], cycle=k, approved_by=fname)
            n0 = len(self.spec["examples"])
            new = [dict(id=f"E{n0 + i}", req=rid, input=e["input"], output=e["output"], source=e.get("source", "model"),
                        approved_by=fname) for i, e in enumerate(ans["examples"], 1)]
            self.spec["requirements"].append(req)
            self.spec["examples"].extend(new)
            # ③ 빨강 확인
            red = self.run_examples(examples=new, current_req=rid)
            ok = not red["all_passed"]
            self.note("check", dict(kind="red", requirement=rid, ok=ok,
                                    detail="새 예시 중 지금 프로그램이 틀리는 것이 있음 → 정상" if ok else "지금 프로그램이 새 예시를 이미 모두 통과함") | red)
            if ok:
                break
            choice, _ = self.ask(dict(kind="red_none", cycle=k, requirement=req))
            if choice.get("action") == "already":
                final = self.final_check(rid)
                rec.update(status="already_works", requirement=rid, final=final["summary"])
                self.commit(k)
                return
            # 다시 제안: 추가한 기준을 되돌리고 같은 요구 대화를 이어 간다
            self.spec = copy.deepcopy(before_spec)
            self.messages.append({"role": "user", "content": RED_NONE})
            ans, fname = self.continue_a(k)
        # ④~⑥ 구현 → 최종 확인 → 직접 실행
        self.phase_b_start(k, req)
        fixes = 0
        while True:
            reason = self.phase_b_turns(req)
            final = self.final_check(rid)
            if not final["all_passed"]:
                choice, _ = self.ask(dict(kind="impl_failed", cycle=k, summary=final["summary"], stop_reason=reason,
                                          regressions=final["regressions"]))
                if choice.get("action") == "retry":
                    self.messages.append({"role": "user", "content": RETRY})
                    continue
                self.spec = before_spec
                (self.work / "program.py").write_bytes(before_prog)
                self.sync_spec_file()
                rec.update(status="cancelled", requirement=rid, final=final["summary"])
                self.note("revert", dict(cycle=k, reason="사용자가 이 기능을 취소함", program_sha256=C.sha(self.work / "program.py")))
                return
            added = None
            while added is None:
                t, _ = self.ask(dict(kind="try", cycle=k, program=(self.work / "program.py").read_text(encoding="utf-8")))
                if t.get("skip"):
                    break
                r = self.run_one(t.get("input", ""))
                self.note("check", dict(kind="try", input=t.get("input", ""), stdout=C.clip(r["stdout"], 4000),
                                        stderr=C.clip(r["stderr"][-1500:], 1500), run_kind=r["kind"], elapsed_s=round(r["elapsed_s"], 3)))
                v, vname = self.ask(dict(kind="try_check", cycle=k, input=t.get("input", ""), stdout=C.clip(r["stdout"], 4000),
                                         stderr=C.clip(r["stderr"][-1500:], 1500), run_kind=r["kind"]))
                if v.get("expected") is not None:
                    if fixes >= MAX_FIX_LOOPS:
                        self.note("info", dict(text=f"직접 실행으로 고치기는 기능 하나에 최대 {MAX_FIX_LOOPS}번입니다. 이 예시는 기록만 하고 넘어갑니다."))
                        continue
                    added = dict(id=f"E{len(self.spec['examples']) + 1}", req=rid, input=t.get("input", "").strip("\n"),
                                 output=v["expected"].strip("\n"), source="user-try", approved_by=vname)
            if added is None:
                rec.update(status="done", requirement=rid, final=final["summary"])
                self.commit(k)
                return
            fixes += 1
            self.spec["examples"].append(added)
            self.sync_spec_file()
            self.messages.append({"role": "user", "content": relay_user_example(added)})

    def continue_a(self, k):
        """빨강 확인 실패 뒤 같은 요구 대화를 이어서 다시 제안받는다."""
        for _ in range(TURNS_A):
            msg = self.call_model(tools_a())
            calls = msg.get("tool_calls") or []
            if not calls:
                self.messages.append({"role": "user", "content": NEED_PROPOSAL})
                continue
            for call in calls:
                name = call["function"]["name"]
                try:
                    args = C.parse_tool_args(call["function"]["arguments"])
                    if name == "propose" and isinstance(args, dict) and set(args) == {"requirement", "examples"}:
                        req_text, exs = self.check_proposal(args)
                        ans, fname = self.ask(dict(kind="proposal", cycle=k, requirement=req_text, examples=exs, number=0))
                        if ans.get("decision") == "approve":
                            self.tool_reply(call, dict(accepted=True, decision="승인", requirement=ans["requirement"], examples=ans["examples"], answer_file=fname))
                            return ans, fname
                        result = dict(accepted=False, decision="반려", reason=ans.get("reason", ""), answer_file=fname)
                    elif name == "read_file" and isinstance(args, dict) and args.get("path") in {"spec.dat", "program.py"} and set(args) == {"path"}:
                        result = dict(accepted=True, path=args["path"], content=(self.work / args["path"]).read_text(encoding="utf-8"))
                    else:
                        raise ValueError("이 단계에서는 propose로 다시 제안해야 합니다")
                except (ValueError, TypeError, KeyError) as exc:
                    result = dict(accepted=False, error=str(exc))
                self.tool_reply(call, result)
        return None, None

    def commit(self, k):
        """⑦ 프로젝트 폴더에 저장한다(덮어쓰기 전 이전 판은 결과 폴더에 남는다)."""
        (self.project / "program.py").write_bytes((self.work / "program.py").read_bytes())
        C.save(self.project / "spec.json", self.spec)
        self.note("commit", dict(cycle=k, program_sha256=C.sha(self.project / "program.py"),
                                 spec_sha256=C.sha(self.project / "spec.json"),
                                 requirements=len(self.spec["requirements"]), examples=len(self.spec["examples"])))

    def run(self):
        while True:
            k = len(self.summary["cycles"]) + 1
            ans, _ = self.ask(dict(kind="feature", cycle=k, spec=spec_text(self.spec),
                                   program=(self.work / "program.py").read_text(encoding="utf-8")))
            if ans.get("done"):
                break
            self.cycle(k, ans["text"].strip()[:1000])
        done = [c for c in self.summary["cycles"] if c["status"] in ("done", "already_works")]
        final = self.run_examples() if self.spec["examples"] else dict(all_passed=True, summary="예시 없음")
        self.summary["final_all_examples"] = final["summary"]
        self.summary["status"] = "PASS" if done and final["all_passed"] else "NOTHING_DONE" if not done else "FAIL"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--project", required=True, help="프로젝트 폴더 (projects\\이름)")
    p.add_argument("--model", required=True)
    p.add_argument("--port", type=int, default=18077)
    p.add_argument("--base-url", help="공유 서버 주소 (키는 환경 변수 LCA_API_KEY, CA는 LCA_CA_FILE)")
    p.add_argument("--out", required=True)
    opt = p.parse_args()
    global CHAT_URL, HTTP, HDRS
    CHAT_URL, HTTP, HDRS = _load_remote().runner_target(opt.port, opt.base_url)
    project, out = Path(opt.project).resolve(), Path(opt.out).resolve()
    for label, path in (("프로젝트 폴더", project), ("결과 폴더", out)):
        if not str(path).isascii():
            p.error(f"{label} 경로에는 영문·숫자만 쓰세요: {path}")
    if not (project / "spec.json").is_file() or not (project / "program.py").is_file():
        p.error("프로젝트 폴더에 spec.json·program.py가 없음")
    out.mkdir(parents=True, exist_ok=False)
    work = out / "work"
    work.mkdir()
    shutil.copy2(project / "program.py", work / "program.py")
    shutil.copy2(project / "program.py", out / "before.py")
    shutil.copy2(project / "spec.json", out / "spec.before.json")
    r = Pair(opt, out, project)
    r.sync_spec_file()
    C.save(out / "task.used.json", dict(mode="pair", task_id=project.name, target="program.py", policy=POLICY,
                                        time_limit=TIME_LIMIT, memory_mb=MEMORY_MB, turns_a=TURNS_A, turns_b=TURNS_B,
                                        spec_before_sha256=C.sha(out / "spec.before.json"), program_before_sha256=C.sha(out / "before.py"),
                                        runner_sha256=C.sha(Path(__file__).resolve()),
                                        common_sha256=C.sha(Path(__file__).resolve().parent / "common.py")))
    try:
        r.run()
    except Cancelled:
        r.summary["stop_reason"] = "cancelled_by_user"
        done = [c for c in r.summary["cycles"] if c["status"] in ("done", "already_works")]
        r.summary["status"] = "STOPPED" if done else "NOTHING_DONE"
    except Exception as exc:
        r.summary["error"] = repr(exc)
        r.summary["status"] = "FAIL"
    finally:
        s = r.summary
        s["timings"]["total_s"] = time.monotonic() - r.start
        s.update(final_target="program.py", final_target_sha256=C.sha(project / "program.py"),
                 saved_spec_sha256=C.sha(project / "spec.json"))
        shutil.copy2(project / "program.py", out / "after.py")
        shutil.copy2(project / "spec.json", out / "spec.after.json")
        shutil.rmtree(out / "sandbox", ignore_errors=True)
        C.save(out / "summary.json", s)
    print(json.dumps({k: r.summary.get(k) for k in ["task_id", "model", "status", "error", "cycles"]}, ensure_ascii=False))
    return 0 if r.summary["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
