"""관찰 창 (대화형 모드). 대화형 실행기가 만드는 결과 폴더를 읽기만 하며 진행 과정을 화면에 표시한다.

- 실행기, llama-server, 결과 파일을 만들거나 바꾸지 않는다. (사람의 입력은 시작 프로그램 agent.py가 받는다)
- 결과 폴더의 모든 기록 파일은 '순번-종류' 이름이라, 순번대로 읽으면 일어난 순서 그대로다.
- 화면 표시는 설명용이다. 판정 근거는 결과 폴더의 원 기록이다.
"""
import datetime
import difflib
import json
from pathlib import Path
import re
import sys
import time

RULE = "=" * 72
SUB = "-" * 72
EVENT = re.compile(r"^(\d{4})-(request|response\.raw|tool-result|ask|answer|phase|check|commit|revert|info)\.json$|^(\d{4})-(http-error)\.dat$")
STATUS = {
    "PASS": "만든 기능이 있고, 마지막에 모든 예시를 통과함",
    "STOPPED": "중간에 그만둠 (그 전까지 저장한 기능은 프로젝트에 남아 있음)",
    "NOTHING_DONE": "완성해 저장한 기능이 없음",
    "FAIL": "오류로 끝남",
}
KIND_TITLE = {"feature": "만들 기능", "question": "모델의 질문", "proposal": "모델의 제안 — 사람 승인", "give_up": "진행 확인",
              "red_none": "빨강 확인 실패 — 사람 선택", "impl_failed": "구현 실패 — 사람 선택", "try": "직접 실행", "try_check": "직접 실행 결과 확인"}


def say(line=""):
    print(line, flush=True)


def clock(path):
    return datetime.datetime.fromtimestamp(path.stat().st_mtime).strftime("%H:%M:%S")


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def numbered(text, indent="      "):
    for i, line in enumerate(text.splitlines() or [""], 1):
        say(f"{indent}{i:>2} | {line}")


def limited(text, full=False, indent="      ", limit=14):
    lines = (text or "").strip().splitlines()
    shown = lines if full or len(lines) <= limit else lines[:limit]
    for line in shown:
        say(indent + line)
    if len(shown) < len(lines):
        say(f"{indent}... ({len(lines) - len(shown)}줄 생략)")


def one_line(text, n=60):
    t = " / ".join(s for s in (text or "").strip().splitlines())
    return t if len(t) <= n else t[:n] + "…"


def short(h):
    return (h or "-")[:8]


def block(title, text, indent="      "):
    say(f"{indent}{title}")
    for line in (text.split("\n") if text else ["(빈 입력)"]):
        say(f"{indent}  | {line}")


def example_table(results, indent="      "):
    for r in results:
        say(f"{indent}{r['id']:>4} ({r['req']}, {r['scope']}): {r['verdict']}")
        if r["verdict"] == "오답":
            say(f"{indent}       기대: {one_line(r['expected'])}   실제: {one_line(r['actual']) or '(출력 없음)'}")
        elif r["verdict"] in ("런타임 에러", "메모리 초과"):
            last = [s for s in (r.get("stderr") or "").strip().splitlines() if s.strip()]
            say(f"{indent}       오류: {last[-1] if last else '(메시지 없음)'}")
        if r.get("limit_note"):
            say(f"{indent}       ※ {r['limit_note']}")


class Watcher:
    def __init__(self, folder, opt):
        self.folder = folder
        self.opt = opt
        self.done = set()
        self.prev = None
        self.turn = 0
        self.calls = []
        self.waiting_since = None
        self.shown_start = False
        self.pending_ask = None

    def pause(self, what):
        if self.opt.pause:
            try:
                input(f"   [Enter] {what}")
            except EOFError:
                pass

    def show_start(self):
        used = read_json(self.folder / "task.used.json") if (self.folder / "task.used.json").is_file() else None
        spec = read_json(self.folder / "spec.before.json") if (self.folder / "spec.before.json").is_file() else None
        before = read_text(self.folder / "before.py") if (self.folder / "before.py").is_file() else None
        if used is None or spec is None or before is None:
            return False
        say(RULE)
        say(f"프로젝트: {used.get('task_id')}  (프로그램 program.py, 예시 하나당 시간 {used.get('time_limit')}초, 검사 정책 {used.get('policy')})")
        say(f"   지금까지의 기준: 요구사항 {len(spec.get('requirements', []))}개, 예시 {len(spec.get('examples', []))}개")
        for r in spec.get("requirements", []):
            say(f"      {r['id']}. {r['text']}")
        say("   지금 program.py:" + ("" if before.strip() else " (빈 파일 — 처음부터 만듭니다)"))
        if before.strip():
            numbered(before)
        say(RULE)
        self.shown_start = True
        self.pause("시작")
        return True

    def show_phase(self, p):
        d = read_json(p)
        if d is None:
            return False
        self.prev = None
        say("")
        say(RULE)
        if d["phase"] == "A":
            say(f"[{clock(p)}] 기능 {d['cycle']} · ① 요구 정리 — 새 대화를 시작합니다 (모델은 코드를 쓰지 않고, 묻고 제안만 함)")
            say(f"   사람이 말한 기능: {d.get('feature')}")
        else:
            r = d.get("requirement") or {}
            say(f"[{clock(p)}] 기능 {d['cycle']} · ④ 구현 — 새 대화를 시작합니다 (지난 대화는 넘기지 않고 spec.dat·program.py만 읽게 함)")
            say(f"   구현할 요구사항: {r.get('id')}. {r.get('text')}")
        say(RULE)
        return True

    def show_request(self, p):
        body = read_json(p)
        if body is None:
            return False
        msgs = body.get("messages", [])
        self.turn += 1
        say("")
        say(SUB)
        if self.prev is None:
            tools = [t.get("function", {}).get("name") for t in body.get("tools", [])]
            say(f"[{clock(p)}] 턴 {self.turn}: 실행기 → 모델  새 대화의 첫 요청 (도구: {', '.join(tools)})")
            for m in msgs[1:]:
                limited(m.get("content") or "", self.opt.full, limit=12)
        else:
            added = msgs[self.prev:]
            tools_back = sum(1 for m in added if m.get("role") == "tool")
            users = [m for m in added if m.get("role") == "user"]
            say(f"[{clock(p)}] 턴 {self.turn}: 실행기 → 모델  다시 요청 (대화 {len(msgs)}개, 새로 붙은 것: 직전 응답 1 + 실행 결과 {tools_back}"
                + (f" + 사람·실행기 메시지 {len(users)}" if users else "") + ")")
            for m in users:
                say("   실행기 → 모델 메시지:")
                limited(m.get("content") or "", True, indent="      ")
        self.prev = len(msgs)
        self.waiting_since = p.stat().st_mtime
        return True

    def show_response(self, p):
        data = read_json(p)
        if data is None:
            return False
        self.end_wait()
        msg = data["choices"][0].get("message", {})
        usage, tm = data.get("usage") or {}, data.get("timings") or {}
        p_s, g_s = tm.get("prompt_ms", 0) / 1000, tm.get("predicted_ms", 0) / 1000
        say(f"[{clock(p)}] 모델 응답 도착  처리 {p_s + g_s:.1f}초 = 대화 읽기 {p_s:.1f}초({usage.get('prompt_tokens')}토큰) + 답 생성 {g_s:.1f}초({usage.get('completion_tokens')}토큰)")
        if tm.get("cache_n"):
            say(f"   프롬프트 캐시: 앞부분 {tm.get('cache_n')}토큰은 다시 계산하지 않고 새 {tm.get('prompt_n')}토큰만 읽음")
        text = (msg.get("content") or "").strip()
        if text:
            say("   모델이 쓴 설명:")
            limited(text, self.opt.full)
        self.calls = []
        calls = msg.get("tool_calls") or []
        if not calls:
            say("   >> 도구 요청 없음 → 모델이 이 단계가 끝났다고 판단한 응답")
        for call in calls:
            fn = call.get("function", {})
            name, raw = fn.get("name"), fn.get("arguments", "")
            self.calls.append((name, raw))
            say(f"   >> 모델의 도구 요청: {name}")
            try:
                args = json.loads(raw)
            except ValueError:
                say(f"      인수(JSON 해석 불가, 원문): {raw[:300]}")
                continue
            if name == "replace_file" and isinstance(args, dict):
                say("      모델이 보낸 새 program.py (받은 그대로):")
                numbered(str(args.get("content", "")), indent="        ")
            elif name == "ask_user" and isinstance(args, dict):
                say(f"      질문: {args.get('question')}")
            elif name == "propose" and isinstance(args, dict):
                say(f"      요구사항: {args.get('requirement')}")
                for i, e in enumerate(args.get("examples") or [], 1):
                    if isinstance(e, dict):
                        say(f"      예시 {i}: 입력 {one_line(str(e.get('input')), 40) or '(빈 입력)'}  →  출력 {one_line(str(e.get('output')), 40)}")
            elif name == "run_examples":
                say("      인수 없음 (이번 기능과 이전 기능의 예시를 모두 실행해 달라는 요청)")
            else:
                say(f"      인수: {raw[:200]}")
        self.pause("다음")
        return True

    def show_tool_result(self, p):
        res = read_json(p)
        if res is None:
            return False
        name, raw = self.calls.pop(0) if self.calls else ("(알 수 없음)", "")
        if not res.get("accepted") and "decision" not in res:
            say(f"[{clock(p)}] << 실행기: {name} 거부 — {res.get('error')}")
            say("      이 거부 사유가 다음 요청에 담겨 모델에게 전달됩니다.")
        elif name == "ask_user":
            say(f"[{clock(p)}] << 실행기: 사람의 답을 모델에게 돌려줍니다 → \"{one_line(res.get('answer'), 80)}\"")
        elif name == "propose" or "decision" in res:
            if res.get("decision") == "승인":
                say(f"[{clock(p)}] << 실행기: 사람이 승인한 기준을 모델에게 알립니다 (사람이 고친 내용 포함) → ② 승인 완료, 기준 잠금")
            else:
                say(f"[{clock(p)}] << 실행기: 사람이 반려함 → 사유 \"{one_line(res.get('reason'), 80)}\"를 모델에게 전달")
        elif "content" in res:
            say(f"[{clock(p)}] << 실행기: {res['path']} 읽기 허용 → 내용을 모델에게 돌려줌 ({len(res['content'].splitlines())}줄)")
        elif "after_sha256" in res:
            say(f"[{clock(p)}] << 실행기: 검사 통과 → program.py에 실제로 저장 ({res.get('bytes_written')} bytes, 해시 {short(res.get('before_sha256'))} → {short(res.get('after_sha256'))})")
            pre = sorted(self.folder.glob("*-pre-edit.py"))
            pre = [x for x in pre if x.name < p.name]
            old = read_text(pre[-1]) if pre else None
            try:
                new = json.loads(raw).get("content", "")
            except (ValueError, AttributeError):
                new = None
            if old is not None and new is not None and old.strip():
                say("      바뀐 부분 (- 지운 줄, + 추가한 줄):")
                for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=1):
                    if not line.startswith(("---", "+++", "@@")):
                        say("        " + line)
            for w in res.get("warnings") or []:
                say(f"      ※ 경고: {w}")
        elif "results" in res:
            say(f"[{clock(p)}] << 실행기: 모든 예시 실행 (격리 실행) → {res.get('summary')}")
            example_table(res["results"])
        else:
            say(f"[{clock(p)}] << 실행기 결과: {json.dumps(res, ensure_ascii=False)[:300]}")
        self.pause("다음")
        return True

    def show_check(self, p):
        d = read_json(p)
        if d is None:
            return False
        self.end_wait()
        if d["kind"] == "red":
            say(f"[{clock(p)}] ③ 빨강 확인 ({d['requirement']}): {'정상' if d['ok'] else '실패'} — {d['detail']}")
            example_table(d.get("results") or [])
        elif d["kind"] == "final":
            say("")
            say(f"[{clock(p)}] ⑤ 실행기의 최종 확인 — 모델의 말과 관계없이 모든 예시를 직접 실행: {d.get('summary')}")
            example_table(d.get("results") or [])
            if d.get("regressions"):
                say(f"   ※ 회귀: 이전 기능의 예시 {', '.join(d['regressions'])}이(가) 깨졌습니다")
        elif d["kind"] == "try":
            say(f"[{clock(p)}] ⑥ 직접 실행 결과 ({d.get('run_kind')}, {d.get('elapsed_s')}초)")
            block("입력:", d.get("input", ""))
            block("출력:", d.get("stdout", "").rstrip("\n"))
            if d.get("stderr", "").strip():
                block("오류 메시지:", d["stderr"].strip())
        self.pause("다음")
        return True

    def show_ask(self, p):
        d = read_json(p)
        if d is None:
            return False
        self.end_wait()
        say("")
        say(f"[{clock(p)}] [사람 차례] {KIND_TITLE.get(d.get('kind'), d.get('kind'))}")
        k = d.get("kind")
        if k == "question":
            say(f"   모델의 질문 {d.get('number')}/3: {d.get('question')}")
        elif k == "proposal":
            say(f"   요구사항(제안): {d.get('requirement')}")
            for i, e in enumerate(d.get("examples") or [], 1):
                block(f"예시 {i} 입력:", e["input"])
                block(f"예시 {i} 출력:", e["output"])
        elif k in ("give_up",):
            say(f"   {d.get('reason')}")
        elif k == "impl_failed":
            say(f"   최종 확인: {d.get('summary')}")
        elif k == "try_check":
            block("입력:", d.get("input", ""))
            block("출력:", (d.get("stdout") or "").rstrip("\n"))
        self.pending_ask = (p, d)
        return True

    def show_answer(self, p):
        d = read_json(p)
        if d is None:
            return False
        kind = (self.pending_ask[1].get("kind") if self.pending_ask else None)
        self.pending_ask = None
        if d.get("cancel"):
            say(f"[{clock(p)}] 사람: 그만두기")
        elif kind == "feature":
            say(f"[{clock(p)}] 사람: " + ("더 만들 기능 없음 → 끝" if d.get("done") else f"\"{d.get('text')}\""))
        elif kind == "question":
            say(f"[{clock(p)}] 사람의 답: \"{d.get('text')}\"")
        elif kind == "proposal":
            if d.get("decision") == "approve":
                edited = [e for e in d.get("examples", []) if e.get("source") != "model"]
                say(f"[{clock(p)}] 사람: 승인 (예시 {len(d.get('examples', []))}개" + (f", 그중 사람이 고치거나 더한 것 {len(edited)}개" if edited else "") + ")")
                say(f"   승인한 요구사항: {d.get('requirement')}")
                for i, e in enumerate(d.get("examples", []), 1):
                    say(f"   예시 {i} [{e.get('source')}]: 입력 {one_line(e['input'], 40) or '(빈 입력)'}  →  출력 {one_line(e['output'], 40)}")
            else:
                say(f"[{clock(p)}] 사람: 반려 — 사유 \"{d.get('reason')}\"")
        elif kind == "try":
            say(f"[{clock(p)}] 사람: " + ("직접 실행 건너뜀 → 이 기능 완료" if d.get("skip") else "직접 실행해 봄"))
        elif kind == "try_check":
            if d.get("expected") is not None:
                say(f"[{clock(p)}] 사람: 틀림 → 기대 출력을 적음. 이 입력과 기대 출력이 새 예시가 되어 잠기고, 구현을 다시 합니다")
                block("사람이 적은 기대 출력:", d["expected"])
            else:
                say(f"[{clock(p)}] 사람: 맞음")
        else:
            say(f"[{clock(p)}] 사람의 선택: {json.dumps({k: v for k, v in d.items() if k != 'answered_at'}, ensure_ascii=False)}")
        self.pause("다음")
        return True

    def show_commit(self, p):
        d = read_json(p)
        if d is None:
            return False
        say(f"[{clock(p)}] ⑦ 저장: projects 폴더에 program.py(해시 {short(d.get('program_sha256'))})와 spec.json(요구사항 {d.get('requirements')}개, 예시 {d.get('examples')}개)을 저장했습니다")
        return True

    def show_revert(self, p):
        d = read_json(p)
        if d is None:
            return False
        say(f"[{clock(p)}] 되돌림: {d.get('reason')} → 기준과 program.py를 이 기능 전으로 되돌렸습니다 (프로젝트 저장본은 그대로)")
        return True

    def show_info(self, p):
        d = read_json(p)
        if d is None:
            return False
        say(f"[{clock(p)}] ※ {d.get('text')}")
        return True

    def show_http_error(self, p):
        say(f"[{clock(p)}] 서버가 오류를 돌려줬습니다:")
        limited(read_text(p) or "")
        return True

    def show_summary(self):
        s = read_json(self.folder / "summary.json")
        if s is None:
            return False
        self.end_wait()
        say("")
        say(RULE)
        say(f"[{clock(self.folder / 'summary.json')}] 종료  실행기 판정: {s.get('status')} — {STATUS.get(s.get('status'), '')}")
        if s.get("error"):
            say(f"   오류: {s['error']}")
        names = {"done": "완료·저장", "already_works": "이미 동작 — 기준만 저장", "cancelled": "취소(되돌림)", "abandoned": "기준을 정하지 못해 건너뜀"}
        for c in s.get("cycles", []):
            say(f"   기능 {c['cycle']}: {names.get(c['status'], c['status'])}  — \"{c['feature']}\"" + (f"  [{c.get('final')}]" if c.get("final") else ""))
        say(f"   모델이 사람에게 한 질문: {s.get('questions', 0)}개" + ("  ← 0개면 모호한 점을 묻지 않고 추측했을 수 있습니다" if not s.get("questions") else ""))
        if s.get("final_all_examples"):
            say(f"   마지막 전체 예시 확인: {s['final_all_examples']}")
        say(f"   프로젝트에 저장된 program.py (해시 {short(s.get('final_target_sha256'))}):")
        numbered(read_text(self.folder / "after.py") or "(빈 파일)")
        say("   (이 화면은 설명용입니다. 판정 근거는 결과 폴더의 원 기록입니다.)")
        say(RULE)
        return True

    def tick_wait(self):
        if self.waiting_since is not None and sys.stdout.isatty():
            print(f"\r   ... 모델이 답을 만드는 중 {int(time.time() - self.waiting_since)}초", end="", flush=True)

    def end_wait(self):
        if self.waiting_since is not None and sys.stdout.isatty():
            print("\r" + " " * 40 + "\r", end="", flush=True)
        self.waiting_since = None

    def step(self):
        if not self.shown_start:
            return self.show_start()
        if self.pending_ask is not None and not self.opt.pause:
            if not (self.folder / self.pending_ask[1].get("answer_file", "")).is_file():
                return False
        items = []
        for p in self.folder.iterdir():
            m = EVENT.match(p.name)
            if m and p.name not in self.done:
                seq = int(m.group(1) or m.group(3))
                kind = m.group(2) or m.group(4)
                items.append(((seq, 1 if kind == "answer" else 0), p, kind))
        progressed = False
        for _, p, kind in sorted(items, key=lambda x: x[0]):
            handler = {"request": self.show_request, "response.raw": self.show_response, "tool-result": self.show_tool_result,
                       "ask": self.show_ask, "answer": self.show_answer, "phase": self.show_phase, "check": self.show_check,
                       "commit": self.show_commit, "revert": self.show_revert, "info": self.show_info,
                       "http-error": self.show_http_error}[kind]
            if not handler(p):
                break
            self.done.add(p.name)
            progressed = True
            if self.pending_ask is not None and not self.opt.pause:
                break
        return progressed
