"""관찰 창. 과제 실행기가 만드는 결과 폴더를 읽기만 하며 진행 과정을 화면에 표시한다.

- 실행기, llama-server, 결과 파일을 만들거나 바꾸지 않는다.
- 표준 라이브러리만 사용한다. 네트워크에 접속하지 않는다.
- 화면 표시는 설명용이다. 판정 근거는 결과 폴더의 원 기록이다.

사용 예 (프로그램 폴더에서):
  실시간 관찰: python -I -B -X utf8 watch.py --out results\\<결과 폴더>
  기록 재생  : python -I -B -X utf8 watch.py --out results\\<결과 폴더> --pause
"""
import argparse
import datetime
import difflib
import json
from pathlib import Path
import re
import sys
import time

RULE = "=" * 72
SUB = "-" * 72
EVENT = re.compile(r"^(\d{2})-(?:(request\.json)|(response\.raw\.json)|(http-error\.dat)|(\d{3})-(tool-result\.json))$")
TEST_LINE = re.compile(r"(\.\.\. (ok|ERROR|FAIL)$)|(^[A-Za-z_]*(Error|Exception)\b)|(^Ran \d+ test)|(^OK\b)|(^FAILED\b)")


def say(line=""):
    print(line, flush=True)


def clock(path=None):
    t = path.stat().st_mtime if path is not None else time.time()
    return datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S")


def read_json(path):
    # 실행기가 아직 쓰는 중이면 실패한다. 그 경우 다음 확인 때 다시 읽는다.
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
        say(f"{indent}... ({len(lines) - len(shown)}줄 생략, 전체는 --full)")


def short(h):
    return (h or "-")[:8]


class Watcher:
    def __init__(self, folder, opt):
        self.folder = folder
        self.opt = opt
        self.done = set()
        self.prev_count = 0
        self.calls = []          # 마지막 모델 응답의 도구 요청 (순서대로 결과와 짝지음)
        self.waiting_since = None
        self.shown_start = False
        self.target = "arithmetic.py"   # 단일 과제 실행기 결과 폴더의 기본값
        self.test_count = 2
        self.task = None

    def pause(self, what):
        if self.opt.pause:
            try:
                input(f"   [Enter] {what}")
            except EOFError:
                pass

    # ---------- 시작 상태 ----------
    def show_start(self):
        before = self.folder / "before.py"
        base = self.folder / "baseline-test.json"
        src = read_text(before) if before.is_file() else None
        rec = read_json(base) if base.is_file() else None
        if src is None or rec is None:
            return False
        used = self.folder / "task.used.json"
        if used.is_file():  # run_task.py 결과 폴더: 과제 정보를 함께 표시
            task = read_json(used)
            if task is None:
                return False
            self.task = task
            self.target = task.get("target", self.target)
            self.test_count = len(task.get("tests", [])) or self.test_count
        say(RULE)
        if self.task:
            say(f"과제: {self.task.get('task_id')}  (대상 {self.target}, 테스트 {self.test_count}건, 검사 정책 {self.task.get('policy')}, 지시 파일 {self.task.get('instruction_file')})")
        # before.py는 원본 seed의 수정 시각을 그대로 복사하므로, 시각은 기준 테스트 기록에서 가져온다.
        say(f"[{clock(base)}] 준비: 실행기가 원본 파일을 작업 폴더에 복사했습니다")
        say(f"   원본 {self.target}:")
        numbered(src)
        examples = (self.task or {}).get("examples") or []
        if examples:
            say(f"   사람이 정한 예시 입출력 (examples.dat) → 실행기가 만든 테스트 {self.task.get('test')}  [잠금: 모델은 읽기만 가능]")
            for i, (ex, name) in enumerate(zip(examples, self.task.get("tests", [])), 1):
                say(f"      예시 {i:>2} ({ex.get('line_no')}번째 줄)  {ex.get('text')}")
                say(f"               → {name.rsplit('.', 1)[-1]}")
        rc = rec.get("returncode")
        say(f"   수정 전 기준 테스트 (실행기가 자동 실행): 종료 코드 {rc} → {'통과' if rc == 0 else '실패'}")
        for line in self.test_lines(rec.get("stderr", "")):
            say("      " + line)
        red = rec.get("red_check")
        if red:
            say(f"   빨강 확인: {'정상' if red.get('ok') else '실패'} — {red.get('detail')}")
            if not red.get("ok"):
                say("      → 모델을 부르지 않고 끝냅니다. 예시가 고쳐야 할 점을 드러내야 시작할 수 있습니다.")
        say(RULE)
        self.shown_start = True
        self.pause("모델과의 대화 시작 보기")
        return True

    @staticmethod
    def test_lines(stderr):
        return [s.strip() for s in stderr.splitlines() if TEST_LINE.search(s.strip())]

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
            say(f"[{clock(path)}] 턴 {turn + 1}: 실행기 → 모델  다시 요청")
            say(f"   대화 전체(메시지 {len(msgs)}개)를 다시 보냅니다. 새로 붙은 것: 모델의 직전 응답 1개 + 실행 결과 {tools_back}개")
        self.prev_count = len(msgs)
        self.waiting_since = path.stat().st_mtime
        return True

    def show_response(self, turn, path):
        data = read_json(path)
        if data is None:
            return False
        self.end_wait()
        choice = data["choices"][0]
        msg = choice.get("message", {})
        usage = data.get("usage") or {}
        tm = data.get("timings") or {}
        p_s, g_s = tm.get("prompt_ms", 0) / 1000, tm.get("predicted_ms", 0) / 1000
        say(f"[{clock(path)}] 모델 응답 도착  처리 {p_s + g_s:.1f}초 = 대화 읽기 {p_s:.1f}초({usage.get('prompt_tokens')}토큰) + 답 생성 {g_s:.1f}초({usage.get('completion_tokens')}토큰)")
        if tm.get("cache_n"):
            say(f"   프롬프트 캐시: 대화 {usage.get('prompt_tokens')}토큰 중 앞부분 {tm.get('cache_n')}토큰은 이미 읽은 것이라 다시 계산하지 않고, 새 {tm.get('prompt_n')}토큰만 읽었습니다")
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
            elif name == "run_tests":
                src = "예시에서 만든" if (self.task or {}).get("examples") else "실행기에 고정된"
                say(f"      인수 없음 ({src} 테스트 {self.test_count}건을 돌려 달라는 요청)")
            else:
                say(f"      인수: {raw}")
        self.pause("실행기 처리 결과 보기" if calls else "종료 요약 보기")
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
            say(f"[{clock(path)}] << 실행기: {res['path']} 읽기 허용 → 실제 파일 내용을 모델에게 돌려줍니다")
            numbered(res["content"])
        elif "after_sha256" in res:
            say(f"[{clock(path)}] << 실행기: 문법·허용 범위 검사 통과 → {res.get('path', self.target)}에 실제로 저장 ({res.get('bytes_written')} bytes)")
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
            if res.get("before_sha256") == res.get("after_sha256"):
                say("      내용이 저장 전과 같습니다 (같은 내용을 한 번 더 저장).")
            elif old is not None and new is not None:
                say("      바뀐 부분 (- 지운 줄, + 추가한 줄):")
                for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=1):
                    if line.startswith(("---", "+++", "@@")):
                        continue
                    say("        " + line)
        elif "returncode" in res:
            rc = res["returncode"]
            py = (res.get("python") or "").split(" ")[0]
            label = "예시 테스트" if (self.task or {}).get("examples") else "고정 테스트"
            say(f"[{clock(path)}] << 실행기: {label} 실행 (Python {py}, {res.get('elapsed_s', 0):.2f}초) → 종료 코드 {rc} → {'통과' if rc == 0 else '실패'}")
            for line in self.test_lines(res.get("stderr", "")):
                say("      " + line)
            c = res.get("counts")
            if c:
                say(f"      집계: 실행 {c.get('run')}건 / 실패 {len(c.get('failures', []))}건 / 오류 {len(c.get('errors', []))}건")
            key = next((k for k in res if k.endswith("_sha256") and k != "test_sha256"), None)
            say(f"      검사한 {self.target} 해시 {short(res.get(key))}")
            say("      이 결과가 다음 요청에 담겨 모델에게 전달됩니다.")
        else:
            say(f"[{clock(path)}] << 실행기 결과: {json.dumps(res, ensure_ascii=False)[:300]}")
        self.pause("다음 요청 보기")
        return True

    def show_summary(self):
        s = read_json(self.folder / "summary.json")
        if s is None:
            return False
        self.end_wait()
        tm = s.get("timings", {})
        reason = {"model_final_response": "모델의 최종 응답", "max_turns": "최대 턴 도달",
                  "red_check_failed": "빨강 확인 실패 — 모델을 부르지 않음"}.get(s.get("stop_reason"), s.get("stop_reason") or "오류")
        say("")
        say(RULE)
        say(f"[{clock(self.folder / 'summary.json')}] 종료  실행기 판정: {s.get('status')}  (멈춘 이유: {reason})")
        if s.get("error"):
            say(f"   오류: {s['error']}")

        def f(k):
            v = tm.get(k)
            return f"{v:.1f}초" if isinstance(v, (int, float)) else "-"
        say(f"   전체 {f('total_agent_s')} | 첫 응답 {f('first_complete_response_s')} | 마지막 저장 {f('last_edit_completed_s')} | 마지막 테스트 {f('last_test_completed_s')}")
        final = s.get("final_target_sha256") or s.get("final_arithmetic_sha256")
        say(f"   최종 {s.get('final_target', self.target)} 해시 {short(final)} | 테스트 파일 변경: {'없음' if s.get('unchanged_tests') else '있음 (확인 필요)'}")
        diff = read_text(self.folder / "change.diff")
        if diff:
            say("   최종 변경 내용 (change.diff):")
            limited(diff, True, indent="      ")
        else:
            say("   최종 변경 내용: 없음")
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
        names = []
        for p in self.folder.iterdir():
            m = EVENT.match(p.name)
            if m and p.name not in self.done:
                turn = int(m.group(1))
                if m.group(2):
                    key = (turn, 0, 0)
                elif m.group(3):
                    key = (turn, 1, 0)
                elif m.group(4):
                    key = (turn, 1, 1)
                else:
                    key = (turn, 2, int(m.group(5)))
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
                ok = self.show_tool_result(turn, key[2], p)
            if not ok:
                break  # 쓰는 중인 파일: 순서를 지키기 위해 여기서 멈추고 다음에 다시 읽음
            self.done.add(p.name)
            progressed = True
        return progressed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="관찰할 결과 폴더 (실행기의 --out과 같은 값)")
    ap.add_argument("--interval", type=float, default=0.3, help="폴더 확인 간격(초)")
    ap.add_argument("--pause", action="store_true", help="항목마다 Enter를 기다림 (화면만 멈추며 실행기는 계속 진행)")
    ap.add_argument("--full", action="store_true", help="긴 설명을 생략하지 않음")
    opt = ap.parse_args()
    folder = Path(opt.out).resolve()
    say(f"관찰 창 — 대상 결과 폴더: {folder.name}")
    say("이 창은 결과 폴더를 읽기만 합니다. 실행기와 서버에는 아무 영향이 없습니다. 끝내려면 Ctrl+C.")
    try:
        if not folder.is_dir():
            say("결과 폴더가 아직 없습니다. 다른 창에서 실행기를 실행하면 자동으로 따라갑니다...")
            while not folder.is_dir():
                time.sleep(opt.interval)
        w = Watcher(folder, opt)
        while True:
            if w.shown_start and not w.calls and (folder / "summary.json").is_file():
                w.step()  # 요약 직전에 남은 이벤트를 모두 표시
                if w.show_summary():
                    return 0
            if not w.step():
                w.tick_wait()
                time.sleep(opt.interval)
    except KeyboardInterrupt:
        print()
        say("관찰을 끝냅니다. (실행기와 서버에는 영향 없음)")
        return 130


if __name__ == "__main__":
    sys.exit(main())
