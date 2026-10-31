"""퀴즈 모드 — 알고리즘 문제를 입력하거나 불러와 모델이 빈 파일에서 풀게 한다.

문제 입력·저장·불러오기, 사람의 사이트 판정 입력, 증거 점검. 실행은 run_quiz.py, 화면은 watch_quiz.py.
agent.py가 이 모듈을 불러온 뒤 bind(core)로 공통 부품(core.py)의 이름들을 넘겨준다.
"""
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types

APP = Path(__file__).resolve().parent
RUNNER = APP / "run_quiz.py"
VIEWER = APP / "watch_quiz.py"
FILES = (RUNNER, VIEWER)


def bind(core):
    """core.py의 공개 이름 가운데 이 모듈에 없는 것만 받아 온다 (이 모듈의 RUNNER·VIEWER 등은 그대로)."""
    g = globals()
    for k, v in vars(core).items():
        if not k.startswith("_") and k not in g:
            g[k] = v

# ------------------------------------------------------------------ 문제 입력·저장·불러오기
def ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        raise KeyboardInterrupt


def show_block(title, text, limit=None):
    c = common()
    rows = c.visible_lines(text)
    say(f"   ── {title} ({len(rows)}줄) ──")
    for r in rows if limit is None or len(rows) <= limit else rows[:limit]:
        say(r)
    if limit is not None and len(rows) > limit:
        say(f"      ... ({len(rows) - limit}줄 더 있음)")


def show_quiz(quiz, full=False):
    show_block("문제", quiz["problem"], None if full else 12)
    for i, e in enumerate(quiz["examples"], 1):
        show_block(f"예제 {i} 입력", e["input"], None if full else 8)
        show_block(f"예제 {i} 출력", e["output"], None if full else 8)
    s = quiz["settings"]
    say(f"   ── 설정: 시간제한 {s['시간제한']}초, 메모리 {s['메모리']}MB, 최대턴 {s['최대턴']}, 재시도 {s['재시도']} ──")


def input_example(i):
    c = common()
    inp = c.console_block(f"예제 {i} 입력", ask, say)
    out = ""
    while not out.strip():
        out = c.console_block(f"예제 {i} 출력", ask, say)
        if not out.strip():
            say("   ✗ 출력이 비었습니다. 다시 입력하세요.")
    return dict(input=inp, output=out)


def new_quiz():
    """사이트의 문제를 옮겨 넣는다: 문제 텍스트(메모장) → 예제 입력·출력(콘솔) → 확인 → 저장."""
    c = common()
    QUIZZES.mkdir(exist_ok=True)
    say("")
    say("[새 문제 입력] 채점 사이트의 문제 영역을 복사해 옮겨 넣습니다.")
    say("")
    say("① 문제 텍스트")
    tmp = QUIZZES / ".new-problem.dat"     # '.'으로 시작해 목록에 나오지 않는다
    tmp.write_text("", encoding="utf-8")
    try:
        problem = ""
        while not problem.strip():
            c.edit_in_notepad(tmp, "문제 텍스트", ask, say)
            try:
                problem = tmp.read_text(encoding="utf-8-sig").strip("\n")
            except (UnicodeDecodeError, Rejected) as exc:
                for ln in (exc.args[0] if isinstance(exc, Rejected) else ["파일이 UTF-8이 아닙니다."]):
                    say(f"   ✗ {ln}")
                say("   → 메모장 '다른 이름으로 저장'에서 인코딩 UTF-8, 같은 .dat 이름으로 다시 저장한 뒤 Enter를 누르세요.")
                problem = ""
                continue
            if not problem.strip():
                say("   ✗ 문제 텍스트가 비었습니다.")
        say(f"   ✓ 문제 텍스트 {len(problem.splitlines())}줄")
        say("")
        say("② 예제 입력·출력을 차례로 넣습니다. 사이트의 예제 칸을 복사해 붙여넣으세요.")
        examples = [input_example(1)]
        while True:
            v = ask("   예제를 더 넣을까요? [Enter = 추가 / n = 끝]: ").strip().lower()
            if v == "n":
                break
            examples.append(input_example(len(examples) + 1))
        quiz = dict(problem=problem, examples=examples, settings=c.default_settings())
        while True:
            say("")
            say("③ 확인 — 입력한 그대로입니다. 줄 끝 공백은 ·, 빈 줄은 (빈 줄)로 표시합니다.")
            show_quiz(quiz, full=True)
            v = ask("   y = 확정 / p = 문제 다시 / 숫자 = 그 예제 다시 / a = 예제 추가 / d숫자 = 예제 지우기(예: d2) / q = 그만: ").strip().lower()
            if v == "y":
                break
            if v == "q":
                raise KeyboardInterrupt
            if v == "p":
                tmp.write_text(quiz["problem"] + "\n", encoding="utf-8")
                c.edit_in_notepad(tmp, "문제 텍스트", ask, say)
                try:
                    quiz["problem"] = tmp.read_text(encoding="utf-8-sig").strip("\n") or quiz["problem"]
                except (UnicodeDecodeError, Rejected):
                    say("   ✗ 저장한 파일을 읽지 못해(인코딩 또는 DRM) 이전 문제 텍스트를 그대로 둡니다.")
            elif v == "a":
                quiz["examples"].append(input_example(len(quiz["examples"]) + 1))
            elif v.isdigit() and 1 <= int(v) <= len(quiz["examples"]):
                quiz["examples"][int(v) - 1] = input_example(int(v))
            elif v.startswith("d") and v[1:].isdigit() and 1 <= int(v[1:]) <= len(quiz["examples"]):
                if len(quiz["examples"]) == 1:
                    say("   ✗ 예제는 하나 이상 있어야 합니다.")
                else:
                    quiz["examples"].pop(int(v[1:]) - 1)
        say("")
        say("④ 시간 제한 (사이트의 시간 제한과 같게 하면 좋습니다)")
        while True:
            v = ask("   예제 하나당 시간 제한(초) 0.5~10 [Enter = 2]: ").strip()
            try:
                if not v:
                    break
                t = float(v)
                if 0.5 <= t <= 10:
                    quiz["settings"]["시간제한"] = t
                    break
            except ValueError:
                pass
            say("   ✗ 0.5~10 사이 숫자를 입력하세요.")
        say("   (메모리·최대턴·재시도는 기본값입니다. 바꾸려면 저장된 파일의 ===설정=== 부분을 메모장으로 고치세요)")
        say("")
        say("⑤ 저장 — quizzes 폴더에 저장하면 다음부터 목록에서 바로 불러올 수 있습니다.")
        while True:
            default = "quiz-" + stamp()
            name = ask(f"   저장할 이름 (영문 소문자·숫자·-·_) [Enter = {default}]: ").strip() or default
            if not c.TASK_NAME.match(name):
                say("   ✗ 영문 소문자나 숫자로 시작하고, 소문자·숫자·-·_만 써서 2~41자로 지어 주세요.")
            elif (QUIZZES / (name + c.QUIZ_SUFFIX)).exists():
                say(f"   ✗ '{name}'은(는) 이미 있습니다. 다른 이름을 쓰세요.")
            else:
                break
        path = QUIZZES / (name + c.QUIZ_SUFFIX)
        text = c.format_quiz(quiz)
        _, errors = c.parse_quiz(text)
        if errors:   # 저장한 형식을 다시 읽어 같은지 확인 (예: 예제 안에 ===...=== 줄이 있는 경우)
            raise Rejected(["저장 형식 확인 실패: " + "; ".join(m for _, m in errors) +
                            " — 문제나 예제에 '===...===' 모양의 줄이 있으면 그 줄을 조금 바꿔 주세요"])
        path.write_bytes(text.encode("utf-8"))
        say(f"   ✓ 저장했습니다: quizzes\\{path.name}")
        return path
    finally:
        tmp.unlink(missing_ok=True)


def load_quiz(path):
    c = common()
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise Rejected([f"{path.name}이(가) UTF-8이 아닙니다. 메모장 '다른 이름으로 저장'에서 UTF-8로 저장하세요"])
    quiz, errors = c.parse_quiz(raw)
    if errors:
        raise Rejected([f"{path.name} {n}번째 줄: {m}" if n else f"{path.name}: {m}" for n, m in errors] +
                       ["→ 메모장으로 고친 뒤 다시 실행하세요 (GUIDE_QUIZ.md 2절)"])
    return quiz


def pick_quiz():
    c = common()
    QUIZZES.mkdir(exist_ok=True)
    files = sorted(p for p in QUIZZES.glob("*" + c.QUIZ_SUFFIX) if not p.name.startswith("."))
    say("")
    say("[1단계] 문제를 고르세요.")
    say("  1. 새 문제 입력  (사이트의 문제를 옮겨 넣고 저장)")
    for i, p in enumerate(files, 2):
        try:
            q, err = c.parse_quiz(p.read_text(encoding="utf-8-sig"))
            preview = "※ 형식 오류 — 고르면 이유를 보여 줍니다" if err else f"예제 {len(q['examples'])}개 — {q['problem'].strip().splitlines()[0][:50]}"
        except (OSError, UnicodeDecodeError, Rejected):
            preview = "※ 읽을 수 없음 (DRM 암호화 의심 — 고르면 고치는 법을 보여 줍니다)"
        say(f"  {i}. {p.name[:-len(c.QUIZ_SUFFIX)]}  {preview}")
    v = ask("번호 [Enter = 1]: ").strip() or "1"
    if v == "1":
        path = new_quiz()
    elif v.isdigit() and 2 <= int(v) <= len(files) + 1:
        path = files[int(v) - 2]
    else:
        raise Rejected([f"목록에 없는 번호: {v!r}"])
    quiz = load_quiz(path)
    say("")
    say(f"  ✓ 문제 {path.name}: 예제 {len(quiz['examples'])}개, 시간 제한 {quiz['settings']['시간제한']}초")
    show_block("문제 (앞부분)", quiz["problem"], 6)
    return path, quiz


# ------------------------------------------------------------------ 사람의 사이트 판정
SITE_CHOICES = {"1": "정답", "2": "오답", "3": "시간 초과", "4": "런타임 에러", "5": "그 밖의 오류", "0": "제출 안 함"}


def copy_to_clipboard(text):
    if not IS_WIN:
        return False
    try:   # clip.exe는 BOM이 붙은 UTF-16을 유니코드로 받아들인다
        r = subprocess.run(["clip"], input=text.encode("utf-16"), timeout=10)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def answer_site(out, tag, ask_path, data):
    """질문 파일을 보고 사람에게 사이트 판정을 받아 답변 파일을 쓴다."""
    copy = RESULTS / f"{tag}.site-attempt-{data.get('attempt')}.py"
    copy.write_bytes((data.get("solution") or "").encode("utf-8"))
    copied = copy_to_clipboard(data.get("solution") or "")
    say(f"   {'✓ 풀이를 클립보드에 복사했습니다. 사이트 답안 칸에 Ctrl+V로 붙여넣으세요.' if copied else '※ 클립보드 복사를 하지 못했습니다. 위 코드를 복사하거나 아래 파일을 메모장으로 여세요.'}")
    say(f"     같은 내용 파일: results\\{copy.name}")
    say("   사이트에 제출한 뒤 판정을 입력하세요:")
    say("     1 정답   2 오답   3 시간 초과   4 런타임 에러   5 그 밖의 오류(컴파일 오류 등)   0 제출하지 않음")
    while True:
        v = ask("   판정 번호: ").strip()
        if v in SITE_CHOICES:
            break
        say("   ✗ 0~5 중 하나를 입력하세요.")
    verdict, retry = SITE_CHOICES[v], False
    if verdict not in ("정답", "제출 안 함"):
        if data.get("retries_left", 0) > 0:
            v = ask(f"   이 판정을 모델에게 알려 다시 풀게 할까요? (판정만 전하고 숨김 테스트 내용은 전하지 않음, 남은 재시도 {data['retries_left']}회) [y = 다시 / Enter = 여기서 끝]: ")
            retry = v.strip().lower() == "y"
        else:
            say("   재시도 횟수를 다 써서 여기서 끝냅니다.")
    write_answer(out, data, dict(verdict=verdict, retry=retry, answered_at=datetime.datetime.now().isoformat(timespec="seconds")))


def write_answer(out, data, answer):
    final = out / data["answer_file"]
    tmp = out / (data["answer_file"] + ".tmp")
    tmp.write_text(json.dumps(answer, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, final)   # 실행기가 쓰다 만 파일을 읽지 않도록 한 번에 바꾼다


# ------------------------------------------------------------------ 실행·점검
def verify_run(out, alias):
    """결과 폴더를 읽기만 하며 증거 연결을 점검한다. 같은 시스템의 자동 점검이며 독립 감사는 아니다.
    결과: [(항목, True/False/None(해당 없음), 설명)]"""
    c = common()
    rq = load_module("run_quiz_verify", RUNNER)
    summary, used = read_json(out / "summary.json") or {}, read_json(out / "task.used.json") or {}
    checks = []
    try:
        quiz, errs = c.parse_quiz((out / "quiz.used.dat").read_bytes().decode("utf-8-sig"))
        same = not errs and c.sha_text(c.problem_text_for_model(quiz)) == used.get("problem_file_sha256") \
            and c.sha(out / "work" / "problem.dat") == used.get("problem_file_sha256") and bool(summary.get("unchanged_problem"))
        detail = f"예제 {len(quiz['examples'])}개, 문제 파일 해시 {'일치' if same else '불일치'}"
    except (OSError, ValueError) as exc:
        same, detail = False, f"확인 불가: {exc}"
    checks.append(("모델에게 보여 준 문제가 불러온 문제 파일과 같은가", same, detail))
    reqs = sorted(out.glob("[0-9][0-9]-request.json"))
    datas = [read_json(p) for p in sorted(out.glob("[0-9][0-9]-response.raw.json"))]
    fps = {d.get("system_fingerprint") for d in datas if d}
    models = {d.get("model") for d in datas if d}
    checks.append(("응답이 지정한 서버의 지정 모델에서 왔는가", bool(datas) and models == {alias} and len(fps) == 1, f"model {sorted(models)}, 서버 {sorted(fps)}"))
    answers = [read_json(p) or {} for p in sorted(out.glob("*-answer.json"))]
    relays = [rq.relay_message(a.get("verdict")) for a in answers if a.get("retry")]
    ok, detail, used_relays = True, f"요청 {len(reqs)}개", 0
    for i in range(len(reqs) - 1):
        a, b, r = read_json(reqs[i]), read_json(reqs[i + 1]), datas[i] if i < len(datas) else None
        if not (a and b and r):
            ok, detail = False, f"{i:02d} 파일 읽기 실패"
            break
        msg, k = r["choices"][0]["message"], len(a["messages"])
        extra = b["messages"][k + 1:]
        ids = [x["id"] for x in msg.get("tool_calls") or []]
        tools_part = [m for m in extra if m.get("role") == "tool"]
        human = extra[len(tools_part):]
        good = (b["messages"][:k] == a["messages"] and b["messages"][k] == msg
                and {x: y for x, y in a.items() if x != "messages"} == {x: y for x, y in b.items() if x != "messages"}
                and extra[:len(tools_part)] == tools_part and [m.get("tool_call_id") for m in tools_part] == ids)
        if good and human:
            good = (len(human) == 1 and human[0].get("role") == "user" and used_relays < len(relays)
                    and human[0].get("content") == relays[used_relays])
            used_relays += 1
        if not good:
            ok, detail = False, f"턴 {i + 1}→{i + 2} 연결 불일치"
            break
    if ok and used_relays != len(relays):
        ok, detail = False, f"기록된 재시도 {len(relays)}회 중 {used_relays}회만 대화에 들어감"
    checks.append(("모델 응답·실행 결과가 그대로 이어졌고, 사람 메시지는 기록된 사이트 판정 전달문뿐인가", ok,
                   detail + (f", 사람이 전한 판정 {used_relays}개" if used_relays else ", 사람 메시지 없음")))
    calls = [x["function"]["name"] for d in datas if d for x in (d["choices"][0]["message"].get("tool_calls") or [])]
    results = [read_json(p) for p in sorted(out.glob("*-tool-result.json"))]
    edits = [r for r in results if r and r.get("accepted") and "after_sha256" in r]
    checks.append(("모델이 읽기·작성·예제 실행을 도구로 요청했는가", {"read_file", "replace_file", "run_examples"} <= set(calls),
                   f"도구 요청 {len(calls)}개, 거부 {sum(1 for r in results if r and not r.get('accepted'))}개"))
    final_hash = summary.get("final_target_sha256")
    after = hashlib.sha256((out / "after.py").read_bytes()).hexdigest() if (out / "after.py").is_file() else None
    checks.append(("실행기가 실제로 풀이를 저장했는가 (빈 파일 → 작성)", bool(edits) and bool((out / "after.py").is_file() and (out / "after.py").read_bytes().strip()),
                   f"수락된 저장 {len(edits)}회"))
    fc = [read_json(p) or {} for p in sorted(out.glob("*-final-check.json"))]
    last = fc[-1] if fc else {}
    checks.append(("실행기 최종 확인: 최종 풀이가 예제를 모두 통과했는가 (모델의 말과 별개)",
                   bool(last.get("all_passed")) and last.get("solution_sha256") == final_hash == after, last.get("summary", "최종 확인 기록 없음")))
    asks = [read_json(p) or {} for p in sorted(out.glob("*-ask.json"))]
    if asks:
        checks.append(("사람이 사이트에 낸 풀이 = 최종 풀이인가", asks[-1].get("solution_sha256") == final_hash,
                       f"제출 {len(asks)}회, 마지막 제출 해시 {str(asks[-1].get('solution_sha256'))[:8]}"))
    else:
        checks.append(("사람이 사이트에 낸 풀이 = 최종 풀이인가", None, "사이트 제출 없음 (예제를 모두 통과하지 못함)"))
    v = answers[-1].get("verdict") if answers else None
    checks.append(("독립 채점(사이트의 숨김 테스트)에서 정답인가", v == "정답",
                   f"사람이 입력한 마지막 판정: {v}" if v else
                   "사이트로 확인하지 않음 — 예제 통과까지만 확인됨" if last.get("all_passed") else "사이트로 확인하지 않음 (예제부터 통과하지 못함)"))
    fm = datas[-1]["choices"][0]["message"] if datas and datas[-1] else {}
    checks.append(("모델이 결과를 받은 뒤 스스로 종료 응답을 냈는가", bool(datas) and not fm.get("tool_calls") and summary.get("stop_reason") == "model_final_response",
                   f"멈춘 이유 {summary.get('stop_reason')}"))
    return checks


def show_checks(checks):
    counted = [c for c in checks if c[1] is not None]
    okc = sum(1 for _, o, _ in counted if o)
    say(f"증거 연결 자동 점검: {okc}/{len(counted)} 통과  (같은 시스템의 자동 점검이며 독립 감사는 아님. 사이트 판정은 사람이 입력한 값)")
    for n, o, d in checks:
        say(f"  [{'해당 없음' if o is None else '통과' if o else '확인 필요'}] {n} — {d}")
    return okc == len(counted)


def run(quiz_path, server, out, tag):
    viewer = load_module("watch", VIEWER)
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(RUNNER), "--quiz", str(quiz_path), "--model", server.model["alias"],
           *server.runner_args(), "--out", str(out)]
    log = (out.parent / f"{out.name}.runner.dat").open("w", encoding="utf-8")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=server.env())
    w = viewer.Watcher(out, types.SimpleNamespace(pause=False, full=False, interval=0.3))
    exited_at, interrupted = None, False
    try:
        while True:
            if proc.poll() is not None and exited_at is None:
                exited_at = time.time()
            if out.is_dir():
                if w.shown_start and not w.calls and w.pending_ask is None and (out / "summary.json").is_file():
                    w.step()
                    if w.show_summary():
                        break
                progressed = w.step()
                if w.pending_ask is not None and not (out / w.pending_ask[1]["answer_file"]).is_file():
                    answer_site(out, tag, *w.pending_ask)
                    continue
                if not progressed:
                    w.tick_wait()
                    time.sleep(0.3)
            else:
                time.sleep(0.3)
            if exited_at and time.time() - exited_at > 2 and not (out / "summary.json").is_file():
                break
    except KeyboardInterrupt:
        interrupted = True
        say("\n  Ctrl+C: 실행을 중단합니다.")
        if w.pending_ask is not None and not (out / w.pending_ask[1]["answer_file"]).is_file():
            write_answer(out, w.pending_ask[1], dict(verdict="중단", note="Ctrl+C"))
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    log.close()
    if interrupted and (out / "summary.json").is_file():
        w.pending_ask = None
        while w.step():
            pass
        w.show_summary()
    return proc.returncode, interrupted


INTRO = """
이 프로그램은 '코딩 에이전트'가 알고리즘 문제를 푸는 과정을 한 단계씩 보여 줍니다. (퀴즈 모드)

  ■ 무엇을 하나요?
    채점 사이트의 문제(문제 텍스트 + 예제 입출력)를 옮겨 넣으면, 이 컴퓨터 안의 AI 모델이
    빈 solution.py에서 시작해 풀이 프로그램을 씁니다. 프로그램은 표준 입력으로 받고 print로 답합니다.
    옮겨 넣은 문제는 quizzes 폴더에 저장되어 다음부터 목록에서 바로 불러올 수 있습니다.

    AI는 세 가지 도구를 '요청'만 할 수 있습니다.
      - read_file   : 문제(problem.dat)나 자기 풀이 읽기
      - replace_file: 풀이 저장 (안전 검사를 통과한 코드만)
      - run_examples: 예제 입력으로 풀이를 실행해 판정 받기 (예제마다 새 빈 폴더, 시간·메모리 제한)

  ■ 예제 통과 ≠ 정답
    예제는 몇 개뿐입니다. 예제를 모두 통과하면 사람이 풀이를 채점 사이트에 제출해
    숨김 테스트로 확인합니다(풀이는 클립보드에 복사해 드립니다). 판정을 입력하면 기록에 남고,
    원하면 판정만(숨김 테스트 내용 없이) AI에게 알려 다시 풀게 할 수 있습니다.

  ■ 알아 둘 점
    - 인터넷과 채점 사이트에 접속하지 않습니다. 제출은 사람이 합니다.
    - 그래픽카드가 없는 컴퓨터에서는 한 번 실행에 수 분~수십 분 걸립니다.
    - AI가 처음에 틀리는 것은 정상입니다. 결과를 보고 고쳐 가는 과정을 보는 것이 목적입니다.
    - 중간에 멈추려면 Ctrl+C를 누르세요. 실행 기록은 results 폴더에 남습니다.
"""


def run_mode(machine):
    """퀴즈 모드 한 번: 문제 고르기 → 모델 → 서버 → 실행 → 점검. 종료 코드를 돌려준다."""
    say(LINE)
    say(INTRO.strip("\n"))
    say(LINE)
    try:
        quiz_path, quiz = pick_quiz()
        server, model = prepare_server({}, machine)
    except Rejected as exc:
        say("이 선택으로는 실행할 수 없어 끝냅니다:")
        for p in exc.args[0]:
            say(f"  ✗ {p}")
        return 1
    except KeyboardInterrupt:
        say("\n  그만둡니다. (입력하던 문제는 저장하지 않았습니다)")
        return 1
    RESULTS.mkdir(exist_ok=True)
    name = quiz_path.name[:-len(common().QUIZ_SUFFIX)]
    tag = f"quiz-{name}-{model['alias']}-{stamp()}"
    session = RESULTS / f"{tag}-server"
    session.mkdir()
    out = RESULTS / tag
    record = dict(mode="quiz", quiz=quiz_path.name, settings=quiz["settings"], examples=len(quiz["examples"]),
                  model=model, started=datetime.datetime.now().isoformat(timespec="seconds"),
                  runner_sha256=sha256_file(RUNNER), viewer_sha256=sha256_file(VIEWER), common_sha256=sha256_file(COMMON),
                  llama_server_sha256=sha256_file(SERVER_EXE), machine=machine["info"], cuda_devices=machine["cuda"])
    code, checks = 1, []
    try:
        server.start(session)
        record.update(server_command=server.command, server_version=server.info.get("version"), mode_device=server.mode,
                      threads=server.threads, threads_source=server.threads_why, port=server.port, server_ready_s=server.ready_s)
        say(LINE)
        rc, interrupted = run(quiz_path, server, out, tag)
        record.update(runner_returncode=rc, interrupted=interrupted)
        if (out / "summary.json").is_file():
            checks = verify_run(out, model["alias"])
            code = 0 if show_checks(checks) else 1
        else:
            say("실행기가 결과를 남기지 못했습니다. 실행기 출력:")
            say((RESULTS / f"{tag}.runner.dat").read_text(encoding="utf-8", errors="replace")[-2000:])
    except Rejected as exc:
        say("실행을 계속할 수 없어 끝냅니다:")
        for p in exc.args[0]:
            say(f"  ✗ {p}")
    except KeyboardInterrupt:
        say("\n  중단했습니다.")
    finally:
        record.update(server_stop=server.stop(), checks=[dict(name=n, ok=o, detail=d) for n, o, d in checks],
                      finished=datetime.datetime.now().isoformat(timespec="seconds"))
        write_json(RESULTS / f"{tag}.launcher.json", record)
    say(LINE)
    say(f"기록: results\\{tag}\\  (서버 로그: results\\{tag}-server\\, 요약: results\\{tag}.launcher.json)")
    return code


def replay_folder(folder):
    viewer = load_module("watch_quiz", VIEWER)
    w = viewer.Watcher(folder, types.SimpleNamespace(pause=True, full=False, interval=0.3))
    w.step()
    w.step()
    w.show_summary()
    show_checks(verify_run(folder, (read_json(folder / "summary.json") or {}).get("model")))
    return 0
