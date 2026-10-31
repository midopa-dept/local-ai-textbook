"""관찰 창 (퀴즈 모드). 퀴즈 실행기가 만드는 결과 폴더를 읽기만 하며 진행 과정을 화면에 표시한다.

- 실행기, llama-server, 결과 파일을 만들거나 바꾸지 않는다. (사람의 판정 입력은 시작 프로그램 agent.py가 받는다)
- 표준 라이브러리만 사용한다. 네트워크에 접속하지 않는다.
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
EVENT = re.compile(r"^(\d{2})-(?:(request\.json)|(response\.raw\.json)|(http-error\.dat)|(\d{3})-(tool-result|final-check|ask|answer)\.json)$")
STATUS = {
    "PASS": "예제 통과 + 사이트(숨김 테스트) 정답",
    "EXAMPLES_PASS": "예제만 통과 — 사이트(숨김 테스트)로는 확인하지 않음",
    "SITE_FAIL": "예제는 통과했지만 사이트(숨김 테스트)에서 정답이 아님",
    "PARTIAL": "풀이를 썼지만 예제를 모두 통과하지 못함",
    "FAIL": "풀이를 완성하지 못함",
}


def say(line=""):
    print(line, flush=True)


def clock(path=None):
    t = path.stat().st_mtime if path is not None else time.time()
    return datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S")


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
    lines = text.splitlines() or [""]
    for i, line in enumerate(lines, 1):
        say(f"{indent}{i:>2} | {line}")


def limited(text, full, indent="      ", limit=14):
    lines = text.strip().splitlines()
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


def show_example_table(results, indent="      "):
    for r in results:
        mem = f", 메모리 {r['peak_memory_mb']}MB" if r.get("peak_memory_mb") else ""
        say(f"{indent}예제 {r['no']:>2}: {r['verdict']:<6} ({r['elapsed_s']:.2f}초{mem})")
        if r["verdict"] == "오답":
            say(f"{indent}         기대 출력: {one_line(r['expected'])}")
            say(f"{indent}         실제 출력: {one_line(r['actual']) or '(출력 없음)'}")
        elif r["verdict"] in ("런타임 에러", "메모리 초과"):
            last = [s for s in (r.get("stderr") or "").strip().splitlines() if s.strip()]
            say(f"{indent}         오류: {last[-1] if last else '(메시지 없음)'}")
        if r.get("limit_note"):
            say(f"{indent}         ※ {r['limit_note']}")


class Watcher:
    def __init__(self, folder, opt):
        self.folder = folder
        self.opt = opt
        self.done = set()
        self.prev_count = 0
        self.calls = []
        self.waiting_since = None
        self.shown_start = False
        self.task = None
        self.pending_ask = None      # (질문 파일 경로, 내용) — 시작 프로그램이 사람에게 묻고 답변 파일을 쓴다
        self.last_solution = ""

    def pause(self, what):
        if self.opt.pause:
            try:
                input(f"   [Enter] {what}")
            except EOFError:
                pass

    # ---------- 시작 상태 ----------
    def show_start(self):
        used = self.folder / "task.used.json"
        prob = self.folder / "work" / "problem.dat"
        task = read_json(used) if used.is_file() else None
        text = read_text(prob) if prob.is_file() else None
        if task is None or text is None:
            return False
        self.task = task
        s = task.get("settings", {})
        say(RULE)
        say(f"문제: {task.get('task_id')}  (예제 {task.get('examples')}개, 시간 제한 {s.get('시간제한')}초, 메모리 {s.get('메모리')}MB, "
            f"최대 {s.get('최대턴')}턴, 사이트 재시도 {s.get('재시도')}회, 검사 정책 {task.get('policy')})")
        say(f"[{clock(used)}] 준비: 실행기가 문제 파일로 problem.dat를 만들고, 빈 solution.py를 준비했습니다")
        say("   모델에게 보여 줄 problem.dat:")
        limited(text, self.opt.full, limit=30)
        say("   solution.py: (빈 파일 — 모델이 처음부터 작성합니다)")
        say(RULE)
        self.shown_start = True
        self.pause("모델과의 대화 시작 보기")
        return True

    # ---------- 이벤트 ----------
    def show_request(self, turn, path):
        body = read_json(path)
        if body is None:
            return False
        msgs = body.get("messages", [])
        say("")
        say(SUB)
        if turn == 0:
            tools = [t.get("function", {}).get("name") for t in body.get("tools", [])]
            say(f"[{clock(path)}] 턴 {turn + 1}: 실행기 → 모델  첫 요청")
            for m in msgs:
                label = {"system": "시스템 지시", "user": "사용자 요청"}.get(m.get("role"), m.get("role"))
                say(f"   {label}:")
                limited(m.get("content") or "", True)
            say(f"   모델이 쓸 수 있는 도구: {', '.join(tools)}")
            say(f"   설정: temperature {body.get('temperature')}, Thinking OFF, 응답 최대 {body.get('max_tokens')}토큰")
        else:
            added = msgs[self.prev_count:]
            tools_back = sum(1 for m in added if m.get("role") == "tool")
            human = [m for m in added if m.get("role") == "user"]
            say(f"[{clock(path)}] 턴 {turn + 1}: 실행기 → 모델  다시 요청")
            say(f"   대화 전체(메시지 {len(msgs)}개)를 다시 보냅니다. 새로 붙은 것: 모델의 직전 응답 1개 + 실행 결과 {tools_back}개"
                + (f" + 사람이 전한 사이트 판정 {len(human)}개" if human else ""))
            for m in human:
                say("   사람 → 모델 (사이트 판정만 전달, 숨김 테스트 내용은 없음):")
                limited(m.get("content") or "", True, indent="      ")
        self.prev_count = len(msgs)
        self.waiting_since = path.stat().st_mtime
        return True

    def show_response(self, turn, path):
        data = read_json(path)
        if data is None:
            return False
        self.end_wait()
        msg = data["choices"][0].get("message", {})
        usage = data.get("usage") or {}
        tm = data.get("timings") or {}
        p_s, g_s = tm.get("prompt_ms", 0) / 1000, tm.get("predicted_ms", 0) / 1000
        say(f"[{clock(path)}] 모델 응답 도착  처리 {p_s + g_s:.1f}초 = 대화 읽기 {p_s:.1f}초({usage.get('prompt_tokens')}토큰) + 답 생성 {g_s:.1f}초({usage.get('completion_tokens')}토큰)")
        if tm.get("cache_n"):
            say(f"   프롬프트 캐시: 대화 {usage.get('prompt_tokens')}토큰 중 앞부분 {tm.get('cache_n')}토큰은 다시 계산하지 않고, 새 {tm.get('prompt_n')}토큰만 읽었습니다")
        say(f"   응답한 모델: {data.get('model')} / 서버 {data.get('system_fingerprint')}")
        text = (msg.get("content") or "").strip()
        if text:
            say("   모델이 쓴 설명:")
            limited(text, self.opt.full)
        self.calls = []
        calls = msg.get("tool_calls") or []
        if not calls:
            say("   >> 도구 요청 없음 → 모델이 작업이 끝났다고 판단한 최종 응답입니다")
        for call in calls:
            fn = call.get("function", {})
            name, raw = fn.get("name"), fn.get("arguments", "")
            self.calls.append((name, raw))
            say(f"   >> 모델의 도구 요청: {name}")
            try:
                args = json.loads(raw)
            except ValueError:
                say(f"      인수(JSON 해석 불가, 원문): {raw}")
                continue
            if name == "replace_file" and isinstance(args, dict):
                say(f"      대상 파일: {args.get('path')}")
                say("      모델이 보낸 새 파일 내용 (받은 그대로):")
                numbered(str(args.get("content", "")), indent="        ")
            elif name == "run_examples":
                say(f"      인수 없음 (예제 {(self.task or {}).get('examples')}개를 실행해 달라는 요청)")
            else:
                say(f"      인수: {raw}")
        self.pause("실행기 처리 결과 보기" if calls else "다음 보기")
        return True

    def show_http_error(self, turn, path):
        text = read_text(path)
        if text is None:
            return False
        self.end_wait()
        say(f"[{clock(path)}] 서버가 오류를 돌려줬습니다 (턴 {turn + 1}):")
        limited(text, self.opt.full)
        return True

    def show_tool_result(self, turn, idx, path):
        res = read_json(path)
        if res is None:
            return False
        name, raw = self.calls.pop(0) if self.calls else ("(알 수 없음)", "")
        if not res.get("accepted"):
            say(f"[{clock(path)}] << 실행기: {name} 거부")
            say(f"      사유: {res.get('error')}")
            say("      파일은 바뀌지 않았습니다. 이 거부 사유가 다음 요청에 담겨 모델에게 전달됩니다.")
        elif "content" in res and "path" in res:
            say(f"[{clock(path)}] << 실행기: {res['path']} 읽기 허용 → 실제 파일 내용을 모델에게 돌려줍니다 ({len(res['content'].splitlines())}줄)")
            if res["path"] == "solution.py":
                numbered(res["content"])
        elif "after_sha256" in res:
            say(f"[{clock(path)}] << 실행기: 문법·허용 범위 검사 통과 → solution.py에 실제로 저장 ({res.get('bytes_written')} bytes)")
            say(f"      파일 해시 {short(res.get('before_sha256'))} → {short(res.get('after_sha256'))}")
            pre = None
            for cand in sorted(self.folder.glob(f"{turn:02d}-*-pre-edit.py")):
                if int(cand.name[3:6]) < idx:
                    pre = cand
            try:
                new = json.loads(raw).get("content", "")
            except (ValueError, AttributeError):
                new = None
            old = read_text(pre) if pre else None
            if old is not None and new is not None and old.strip():
                say("      바뀐 부분 (- 지운 줄, + 추가한 줄):")
                for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=1):
                    if not line.startswith(("---", "+++", "@@")):
                        say("        " + line)
            elif old is not None and not old.strip():
                say("      (빈 파일에 처음 작성)")
            for w in res.get("warnings") or []:
                say(f"      ※ 경고: {w}")
        elif "results" in res:
            say(f"[{clock(path)}] << 실행기: 예제 실행 (격리 실행, 예제마다 새 빈 폴더·별도 프로세스) → {res.get('summary')}")
            show_example_table(res["results"])
            say(f"      실행한 solution.py 해시 {short(res.get('solution_sha256'))}")
            say("      이 결과(예제 입력·기대 출력·실제 출력)가 다음 요청에 담겨 모델에게 전달됩니다.")
        else:
            say(f"[{clock(path)}] << 실행기 결과: {json.dumps(res, ensure_ascii=False)[:300]}")
        self.pause("다음 보기")
        return True

    def show_final_check(self, path):
        res = read_json(path)
        if res is None:
            return False
        self.end_wait()
        say("")
        say(SUB)
        say(f"[{clock(path)}] 실행기의 최종 확인 — 모델의 말과 관계없이, 지금 solution.py를 실행기가 직접 예제로 돌립니다")
        say(f"   결과: {res.get('summary')}   (solution.py 해시 {short(res.get('solution_sha256'))})")
        show_example_table(res.get("results") or [], indent="      ")
        if not res.get("all_passed"):
            say("   → 예제를 모두 통과하지 못해 사이트 제출 단계로 가지 않습니다.")
        sol = self.folder / "work" / "solution.py"
        self.last_solution = read_text(sol) or ""
        self.pause("다음 보기")
        return True

    def show_ask(self, path):
        data = read_json(path)
        if data is None:
            return False
        say("")
        say(RULE)
        say(f"[{clock(path)}] [사람 확인 {data.get('attempt')}회차] 예제는 모두 통과했습니다. 이제 사람이 채점 사이트(숨김 테스트)에 제출해 확인합니다.")
        say(f"   제출할 풀이: solution.py (해시 {short(data.get('solution_sha256'))})")
        say("   " + "-" * 60)
        for line in (data.get("solution") or "").splitlines():
            say("   " + line)
        say("   " + "-" * 60)
        self.pending_ask = (path, data)
        return True

    def show_answer(self, path):
        data = read_json(path)
        if data is None:
            return False
        self.pending_ask = None
        v = data.get("verdict")
        say(f"[{clock(path)}] 사람이 입력한 사이트 판정: {v}" + (f"  ({data.get('note')})" if data.get("note") else ""))
        if v == "정답":
            say("   → 독립된 채점(사이트의 숨김 테스트)에서도 정답입니다.")
        elif v in ("제출 안 함", "중단", None):
            say("   → 사이트로 확인하지 않았습니다. '예제 통과'까지만 확인된 상태입니다.")
        elif data.get("retry"):
            say("   → 이 판정만(숨김 테스트 내용 없이) 모델에게 알려 다시 풀게 합니다.")
        else:
            say("   → 여기서 끝냅니다. 예제는 통과했지만 정답이 아닌 풀이입니다.")
        say(RULE)
        self.pause("다음 보기")
        return True

    def show_summary(self):
        s = read_json(self.folder / "summary.json")
        if s is None:
            return False
        self.end_wait()
        tm = s.get("timings", {})
        reason = {"model_final_response": "모델의 최종 응답", "max_turns": "최대 턴 도달"}.get(s.get("stop_reason"), s.get("stop_reason") or "오류")
        say("")
        say(RULE)
        say(f"[{clock(self.folder / 'summary.json')}] 종료  실행기 판정: {s.get('status')} — {STATUS.get(s.get('status'), '')}")
        say(f"   마지막 라운드가 멈춘 이유: {reason}")
        if s.get("error"):
            say(f"   오류: {s['error']}")
        for a in s.get("site_attempts") or []:
            say(f"   사이트 제출 {a['attempt']}회차: {a['verdict']} (풀이 해시 {short(a['solution_sha256'])})")
        for i, r in enumerate(s.get("rounds") or [], 1):
            say(f"   라운드 {i}: 최종 확인 {r['final_check']}")
        t = tm.get("total_agent_s")
        say(f"   전체 {t:.1f}초 (사람이 판정을 입력한 시간 포함)" if isinstance(t, (int, float)) else "")
        final = read_text(self.folder / "after.py") or ""
        say(f"   최종 solution.py (해시 {short(s.get('final_target_sha256'))}):")
        numbered(final or "(빈 파일)")
        say("   (이 화면은 설명용입니다. 판정 근거는 결과 폴더의 원 기록입니다.)")
        say(RULE)
        return True

    # ---------- 대기 표시 ----------
    def tick_wait(self):
        if self.waiting_since is not None and sys.stdout.isatty():
            n = int(time.time() - self.waiting_since)
            print(f"\r   ... 모델이 답을 만드는 중 {n}초", end="", flush=True)

    def end_wait(self):
        if self.waiting_since is not None and sys.stdout.isatty():
            print("\r" + " " * 40 + "\r", end="", flush=True)
        self.waiting_since = None

    # ---------- 반복 ----------
    def step(self):
        if not self.shown_start:
            return self.show_start()
        if self.pending_ask is not None and not self.opt.pause:
            # 실시간: 사람이 답할 때까지 다음 기록을 보여 주지 않는다 (재생 때는 답변 기록이 이미 있다)
            ans = self.folder / self.pending_ask[1].get("answer_file", "")
            if not ans.is_file():
                return False
        names = []
        for p in self.folder.iterdir():
            m = EVENT.match(p.name)
            if m and p.name not in self.done:
                turn = int(m.group(1))
                if m.group(2):
                    key = (turn, 0, 0, 0)
                elif m.group(3):
                    key = (turn, 1, 0, 0)
                elif m.group(4):
                    key = (turn, 1, 1, 0)
                else:
                    key = (turn, 2, int(m.group(5)), 1 if m.group(6) == "answer" else 0)
                names.append((key, p, m))
        progressed = False
        for key, p, m in sorted(names, key=lambda x: x[0]):
            turn = key[0]
            if key[1] == 0:
                ok = self.show_request(turn, p)
            elif key[1] == 1 and key[2] == 0:
                ok = self.show_response(turn, p)
            elif key[1] == 1:
                ok = self.show_http_error(turn, p)
            else:
                kind = m.group(6)
                ok = (self.show_tool_result(turn, key[2], p) if kind == "tool-result" else
                      self.show_final_check(p) if kind == "final-check" else
                      self.show_ask(p) if kind == "ask" else self.show_answer(p))
            if not ok:
                break  # 쓰는 중인 파일: 순서를 지키기 위해 여기서 멈추고 다음에 다시 읽음
            self.done.add(p.name)
            progressed = True
            if self.pending_ask is not None and not self.opt.pause:
                break  # 사람의 답을 받을 때까지 멈춤
        return progressed
