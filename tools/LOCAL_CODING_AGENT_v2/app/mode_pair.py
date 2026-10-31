"""대화형 모드 — 사람과 AI가 빈 파일에서 작은 명령줄 프로그램을 기능 하나씩 만든다.

프로젝트 새로 만들기·이어 하기, 질문 종류별 사람 입력, 증거 점검. 실행은 run_pair.py, 화면은 watch_pair.py.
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
RUNNER = APP / "run_pair.py"
VIEWER = APP / "watch_pair.py"
FILES = (RUNNER, VIEWER)


def bind(core):
    """core.py의 공개 이름 가운데 이 모듈에 없는 것만 받아 온다 (이 모듈의 RUNNER·VIEWER 등은 그대로)."""
    g = globals()
    for k, v in vars(core).items():
        if not k.startswith("_") and k not in g:
            g[k] = v

# ------------------------------------------------------------------ 프로젝트 고르기
def ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        raise KeyboardInterrupt


def new_project():
    c = common()
    PROJECTS.mkdir(exist_ok=True)
    say("")
    say("[새 프로젝트] 만들 프로그램의 이름을 정하세요. 영문 소문자·숫자·-·_ (예: login-report)")
    while True:
        name = ask("   프로젝트 이름 (그만하려면 Enter): ").strip()
        if not name:
            raise KeyboardInterrupt
        if not c.TASK_NAME.match(name):
            say("   ✗ 영문 소문자나 숫자로 시작하고, 소문자·숫자·-·_만 써서 2~41자로 지어 주세요.")
        elif (PROJECTS / name).exists():
            say(f"   ✗ '{name}'은(는) 이미 있습니다. 이어 하려면 목록에서 고르세요.")
        else:
            break
    d = PROJECTS / name
    d.mkdir()
    (d / "program.py").write_bytes(b"")
    write_json(d / "spec.json", dict(name=name, created=datetime.datetime.now().isoformat(timespec="seconds"),
                                     requirements=[], examples=[]))
    say(f"   ✓ projects\\{name}\\ 를 만들었습니다 (빈 program.py, 빈 기준)")
    return d


def pick_project():
    PROJECTS.mkdir(exist_ok=True)
    dirs = sorted(p for p in PROJECTS.iterdir() if p.is_dir() and not p.name.startswith(".") and (p / "spec.json").is_file())
    say("")
    say("[1단계] 프로젝트를 고르세요.")
    say("  1. 새 프로젝트  (빈 파일에서 시작)")
    for i, p in enumerate(dirs, 2):
        spec = read_json(p / "spec.json") or {}
        reqs = spec.get("requirements", [])
        last = f" — 마지막 기능: {reqs[-1]['text'][:40]}" if reqs else ""
        say(f"  {i}. {p.name}  (기능 {len(reqs)}개, 예시 {len(spec.get('examples', []))}개{last})")
    v = ask("번호 [Enter = 1]: ").strip() or "1"
    if v == "1":
        return new_project()
    if v.isdigit() and 2 <= int(v) <= len(dirs) + 1:
        d = dirs[int(v) - 2]
        if not d.name.isascii() or not (d / "program.py").is_file():
            raise Rejected([f"{d.name}: 이름이 영문이 아니거나 program.py가 없음"])
        return d
    raise Rejected([f"목록에 없는 번호: {v!r}"])


# ------------------------------------------------------------------ 사람 차례 (질문 파일 → 답변 파일)
def write_answer(out, data, answer):
    answer = answer | dict(answered_at=datetime.datetime.now().isoformat(timespec="seconds"))
    final = out / data["answer_file"]
    tmp = out / (data["answer_file"] + ".tmp")
    tmp.write_text(json.dumps(answer, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, final)   # 실행기가 쓰다 만 파일을 읽지 않도록 한 번에 바꾼다


def nonempty_line(prompt):
    while True:
        v = ask(prompt).strip()
        if v:
            return v
        say("   ✗ 비어 있습니다.")


def block_input(label, allow_empty=False):
    c = common()
    while True:
        text = c.console_block(label, ask, say).strip("\n")
        if text.strip() or allow_empty:
            return text
        say("   ✗ 비어 있습니다. 다시 입력하세요.")


def show_visible(title, text):
    c = common()
    say(f"   ── {title} ──")
    for r in c.visible_lines(text):
        say(r)


def handle_proposal(d):
    req, exs = d["requirement"], [dict(e, source="model") for e in d["examples"]]
    say("   이 제안을 승인하면 기준으로 잠기고, 모델은 이 예시를 통과하도록 구현합니다. 예시가 맞는지 꼭 확인하세요.")
    while True:
        say("")
        say(f"   요구사항: {req}")
        for i, e in enumerate(exs, 1):
            show_visible(f"예시 {i} 입력 [{e['source']}]", e["input"])
            show_visible(f"예시 {i} 출력", e["output"])
        v = ask("   y = 승인 / r = 요구사항 문장 고치기 / e번호 = 예시 고치기(예: e1) / x번호 = 예시 빼기 / a = 예시 추가 / n = 반려: ").strip().lower()
        if v == "y":
            return dict(decision="approve", requirement=req, examples=exs)
        if v == "n":
            return dict(decision="reject", reason=nonempty_line("   반려 사유 (모델에게 그대로 전달됩니다): "))
        if v == "r":
            req = nonempty_line("   요구사항 한 문장: ")
        elif v == "a":
            if len(exs) >= 8:
                say("   ✗ 예시는 기능 하나에 8개까지입니다.")
                continue
            exs.append(dict(input=block_input("새 예시 입력", allow_empty=True), output=block_input("새 예시 출력"), source="user"))
        elif v[:1] in ("e", "x") and v[1:].isdigit() and 1 <= int(v[1:]) <= len(exs):
            i = int(v[1:]) - 1
            if v[0] == "x":
                if len(exs) == 1:
                    say("   ✗ 예시는 하나 이상 있어야 합니다.")
                else:
                    exs.pop(i)
            else:
                exs[i] = dict(input=block_input(f"예시 {i + 1} 입력", allow_empty=True), output=block_input(f"예시 {i + 1} 출력"), source="user-edited")
        else:
            say("   ✗ 알 수 없는 입력입니다.")


def handle_ask(out, path, d):
    k = d.get("kind")
    say(LINE)
    if k == "feature":
        if d.get("program", "").strip():
            say("   지금 program.py:")
            for i, line in enumerate(d["program"].splitlines(), 1):
                say(f"      {i:>2} | {line}")
        say("   만들 기능을 한두 문장으로 말해 주세요. 입력 형식과 출력 형식을 함께 말하면 AI가 덜 헤맵니다.")
        say("   예: '여러 줄의 로그를 입력받아 FAIL이 들어간 줄의 수를 출력'  /  더 만들 것이 없으면 그냥 Enter")
        v = ask(f"   기능 {d.get('cycle')}: ").strip()
        ans = dict(done=True) if not v else dict(text=v[:1000])
    elif k == "question":
        ans = dict(text=nonempty_line("   답 (AI에게 그대로 전달됩니다): ")[:1000])
    elif k == "proposal":
        ans = handle_proposal(d)
    elif k == "give_up":
        say("   AI가 이 기능의 기준을 정하지 못했습니다.")
        ans = dict(**{"continue": ask("   1 = 한 번 더 시도 / Enter = 이 기능 건너뛰기: ").strip() == "1"})
    elif k == "red_none":
        say("   지금 프로그램이 새 예시를 이미 모두 통과합니다. 이 예시로는 '새 기능이 없던 상태'가 드러나지 않습니다.")
        v = ask("   1 = AI에게 다른 예시로 다시 제안하게 하기 / 2 = 이미 되는 기능으로 보고 기준만 저장: ").strip()
        ans = dict(action="already" if v == "2" else "repropose")
    elif k == "impl_failed":
        if d.get("regressions"):
            say(f"   ※ 이전 기능의 예시 {', '.join(d['regressions'])}이(가) 깨졌습니다 (회귀).")
        v = ask("   1 = AI에게 한 번 더 시도하게 하기 / 2 = 이 기능 취소(이 기능 전 상태로 되돌림): ").strip()
        ans = dict(action="retry" if v == "1" else "cancel")
    elif k == "try":
        say("   예시를 모두 통과했습니다. 직접 입력을 넣어 실행해 볼 수 있습니다. 예시에 없는 경우를 넣어 보세요.")
        if ask("   Enter = 직접 실행해 보기 / s = 건너뛰기(이 기능 완료·저장): ").strip().lower() == "s":
            ans = dict(skip=True)
        else:
            ans = dict(input=block_input("실행할 입력", allow_empty=True))
    elif k == "try_check":
        if d.get("run_kind") != "ok":
            say(f"   ※ 실행 결과: {d.get('run_kind')} (시간 초과·런타임 에러 등)")
        v = ask("   이 결과가 맞나요? Enter = 맞음 / w = 틀림(기대 출력 입력): ").strip().lower()
        ans = dict(expected=block_input("기대 출력 (이 입력의 올바른 출력)")) if v == "w" else dict(ok=True)
    else:
        ans = dict(cancel=True)
    write_answer(out, d, ans)


# ------------------------------------------------------------------ 실행·점검
def verify_run(out, alias):
    """결과 폴더를 읽기만 하며 증거 연결을 점검한다. 같은 시스템의 자동 점검이며 독립 감사는 아니다.
    결과: [(항목, True/False/None(참고·해당 없음), 설명)]"""
    rp = load_module("run_pair_verify", RUNNER)
    summary = read_json(out / "summary.json") or {}
    before, after = read_json(out / "spec.before.json") or {}, read_json(out / "spec.after.json") or {}
    files = sorted(p for p in out.iterdir() if p.name[:4].isdigit() and p.name[4:5] == "-")
    by = lambda kind: [p for p in files if p.name[5:] == kind]
    checks = []
    # 1) 이전 기준이 그대로인가
    b_ex = {e["id"]: e for e in before.get("examples", [])}
    a_ex = {e["id"]: e for e in after.get("examples", [])}
    kept = all(a_ex.get(i) == e for i, e in b_ex.items()) and all(
        r in after.get("requirements", []) for r in before.get("requirements", []))
    checks.append(("이번 실행 전에 승인된 기준(요구사항·예시)이 그대로 남아 있는가", kept, f"이전 예시 {len(b_ex)}개"))
    # 2) 새 기준 = 사람이 승인·입력한 내용
    answers = {p.name: read_json(p) or {} for p in by("answer.json")}
    asks = {p.name: read_json(p) or {} for p in by("ask.json")}
    new = [e for i, e in a_ex.items() if i not in b_ex]
    bad = []
    for e in new:
        a = answers.get(e.get("approved_by"), {})
        if e.get("source") == "user-try":
            q = asks.get(e["approved_by"].replace("-answer.json", "-ask.json"), {})
            good = (a.get("expected") or "").strip("\n") == e["output"] and (q.get("input") or "").strip("\n") == e["input"]
        else:
            good = a.get("decision") == "approve" and any(x["input"] == e["input"] and x["output"] == e["output"] for x in a.get("examples", []))
        if not good:
            bad.append(e["id"])
    for r in after.get("requirements", []):
        if r not in before.get("requirements", []):
            if (answers.get(r.get("approved_by"), {}).get("requirement")) != r["text"]:
                bad.append(r["id"])
    checks.append(("새 기준(요구사항·예시)이 모두 사람이 승인하거나 직접 입력한 내용과 같은가", not bad,
                   f"새 요구사항 {len(after.get('requirements', [])) - len(before.get('requirements', []))}개, 새 예시 {len(new)}개"
                   + (f", 불일치 {', '.join(bad)}" if bad else "")))
    # 3) 응답 모델
    datas = [read_json(p) for p in by("response.raw.json")]
    fps = {d.get("system_fingerprint") for d in datas if d}
    models = {d.get("model") for d in datas if d}
    checks.append(("응답이 지정한 서버의 지정 모델에서 왔는가", (not datas) or (models == {alias} and len(fps) == 1),
                   f"응답 {len(datas)}개, model {sorted(models)}"))
    # 4) 대화 연결 + 끼어든 메시지 대조
    reqs = [read_json(p) for p in by("request.json")]
    results = [read_json(p) for p in by("tool-result.json")]
    try_relays = [rp.relay_user_example(e) for e in new if e.get("source") == "user-try"]
    allowed = {rp.NEED_PROPOSAL, rp.RED_NONE, rp.RETRY}
    ok, detail, convs, inserted, res_i = True, "", 0, 0, 0
    for i, b in enumerate(reqs):
        if b is None or i >= len(datas) + 1:
            ok, detail = False, f"요청 {i + 1} 읽기 실패"
            break
        if i == 0 or b["messages"][:2] != reqs[i - 1]["messages"][:2]:
            convs += 1
            if i > 0 and datas[i - 1]:   # 앞 대화의 마지막 응답에 대한 실행 결과는 다음 요청에 나타나지 않으므로 건너뛴다
                res_i += len(datas[i - 1]["choices"][0]["message"].get("tool_calls") or [])
            continue
        a, r = reqs[i - 1], datas[i - 1]
        msg, k = r["choices"][0]["message"], len(a["messages"])
        extra = b["messages"][k + 1:]
        tools_part = [m for m in extra if m.get("role") == "tool"]
        human = extra[len(tools_part):]
        good = (b["messages"][:k] == a["messages"] and b["messages"][k] == msg
                and {x: y for x, y in a.items() if x != "messages"} == {x: y for x, y in b.items() if x != "messages"}
                and extra[:len(tools_part)] == tools_part
                and [m.get("tool_call_id") for m in tools_part] == [x["id"] for x in msg.get("tool_calls") or []])
        for m in tools_part:   # 모델에게 간 실행 결과 = 기록된 실행 결과
            good = good and res_i < len(results) and json.loads(m["content"]) == results[res_i]
            res_i += 1
        for m in human:
            inserted += 1
            c = m.get("content")
            if c in allowed:
                continue
            if try_relays and c == try_relays[0]:
                try_relays.pop(0)
                continue
            good = False
        if not good:
            ok, detail = False, f"요청 {i}→{i + 1} 연결 또는 끼어든 메시지 불일치"
            break
    checks.append(("모델 응답·실행 결과가 그대로 이어졌고, 끼어든 메시지는 사람 입력에서 만든 것·정해진 안내문뿐인가", ok,
                   detail or f"대화 {convs}개, 요청 {len(reqs)}개, 끼어든 메시지 {inserted}개"))
    # 5) 모델에게 전달된 사람의 답 = 사람이 입력한 기록
    mism = 0
    rel = [r for r in results if r and r.get("answer_file")]
    for r in rel:
        a = answers.get(r["answer_file"], {})
        if "answer" in r:
            mism += r["answer"] != a.get("text")
        elif r.get("decision") == "승인":
            mism += not (r.get("requirement") == a.get("requirement") and r.get("examples") == a.get("examples"))
        elif r.get("decision") == "반려":
            mism += r.get("reason") != a.get("reason")
    checks.append(("모델에게 전달된 사람의 답·승인·반려가 사람이 입력한 기록과 같은가", mism == 0, f"대조 {len(rel)}건, 불일치 {mism}건"))
    # 6) 저장한 기능마다: 저장 직전 최종 확인에서 모든 예시 통과, 확인한 프로그램 = 저장한 프로그램
    last_final, commits, bad_commits = None, [], 0
    for p in files:
        if p.name.endswith("-check.json"):
            d = read_json(p) or {}
            if d.get("kind") == "final":
                last_final = d
        elif p.name.endswith("-commit.json"):
            c = read_json(p) or {}
            commits.append(c)
            if not (last_final and last_final.get("all_passed") and last_final.get("program_sha256") == c.get("program_sha256")):
                bad_commits += 1
            last_final = None
    checks.append(("저장한 기능마다, 저장 직전 실행기 최종 확인에서 모든 예시(이전 기능 포함)를 통과했고 그 프로그램을 저장했는가",
                   None if not commits else bad_commits == 0, f"저장 {len(commits)}회, 문제 {bad_commits}회" if commits else "이번 실행에서 저장한 기능 없음"))
    after_hash = hashlib.sha256((out / "after.py").read_bytes()).hexdigest() if (out / "after.py").is_file() else None
    if commits:
        checks.append(("프로젝트에 저장된 program.py = 마지막 저장 기록 = 최종 확인한 프로그램인가",
                       commits[-1].get("program_sha256") == summary.get("final_target_sha256") == after_hash,
                       f"저장 {len(commits)}회, 마지막 {str(commits[-1].get('program_sha256'))[:8]}"))
    else:
        checks.append(("프로젝트에 저장된 program.py = 마지막 저장 기록 = 최종 확인한 프로그램인가", None, "이번 실행에서 저장한 기능 없음"))
    q = summary.get("questions", 0)
    checks.append(("모델이 사람에게 질문했는가 (참고 항목, 통과·실패로 세지 않음)", None,
                   f"질문 {q}개" + (" — 0개면 모호한 점을 묻지 않고 추측했을 수 있음" if not q else "")))
    return checks


def show_checks(checks):
    counted = [c for c in checks if c[1] is not None]
    okc = sum(1 for _, o, _ in counted if o)
    say(f"증거 연결 자동 점검: {okc}/{len(counted)} 통과  (같은 시스템의 자동 점검이며 독립 감사는 아님)")
    for n, o, d in checks:
        say(f"  [{'참고' if o is None and '참고 항목' in n else '해당 없음' if o is None else '통과' if o else '확인 필요'}] {n} — {d}")
    return okc == len(counted)


def run(project, server, out):
    viewer = load_module("watch", VIEWER)
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(RUNNER), "--project", str(project), "--model", server.model["alias"],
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
                    while w.step():
                        pass
                    if w.show_summary():
                        break
                progressed = w.step()
                if w.pending_ask is not None and not (out / w.pending_ask[1]["answer_file"]).is_file():
                    handle_ask(out, *w.pending_ask)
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
        say("\n  Ctrl+C: 그만둡니다. (그 전까지 저장한 기능은 프로젝트에 남아 있습니다)")
        if w.pending_ask is not None and not (out / w.pending_ask[1]["answer_file"]).is_file():
            write_answer(out, w.pending_ask[1], dict(cancel=True))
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
이 프로그램은 사람과 AI가 '빈 파일에서' 작은 명령줄 프로그램을 함께 만드는 과정을 보여 줍니다. (대화형 모드)

  ■ 기능 하나씩, 이 순서로 진행합니다
    ① 사람이 만들 기능을 말합니다 → AI는 모호한 점을 묻고(최대 3개), 요구사항과 예시 입출력을 제안합니다
    ② 사람이 제안을 확인합니다 → 예시를 고치거나 빼거나 더하고 승인합니다. 반려하면 사유가 AI에게 갑니다
       승인한 요구사항과 예시는 '기준'으로 잠겨, AI가 바꿀 수 없습니다
    ③ 빨강 확인: 새 예시를 지금 프로그램에 돌려, 아직 안 되는 기능인지 확인합니다
    ④ AI가 새 대화에서 구현합니다 (지난 대화 대신 기준 파일과 프로그램만 읽음)
    ⑤ 실행기가 모든 예시를 직접 돌립니다 — 이전 기능의 예시도 함께 (회귀 확인)
    ⑥ 사람이 직접 입력을 넣어 실행해 봅니다. 결과가 틀리면 기대 출력을 적고, 그것이 새 예시가 되어 ④로 갑니다
    ⑦ 프로젝트에 저장합니다. 다음에 start.bat에서 같은 프로젝트를 골라 이어 할 수 있습니다

  ■ 입력하는 법
    한 줄 입력은 그냥 치고 Enter. 여러 줄 입력(예시 입력·출력)은 붙여넣고, '.' 한 글자만 있는 줄로 끝냅니다.

  ■ 알아 둘 점
    - 인터넷을 쓰지 않습니다. 이 모드는 AI 호출이 많아 그래픽카드(RTX 4070 등)에서 시연하는 것을 권합니다.
    - 예시를 통과했다는 것은 '사람이 확인한 범위'를 통과했다는 뜻일 뿐입니다.
    - 중간에 멈추려면 Ctrl+C. 그 전까지 저장한 기능은 남습니다.
"""


def run_mode(machine):
    """대화형 모드 한 번: 프로젝트 → 모델 → 서버 → 기능 사이클 → 점검."""
    say(LINE)
    say(INTRO.strip("\n"))
    say(LINE)
    if machine["mode"] == "cpu":
        say("  ※ 대화형 모드는 AI 호출이 많습니다. CPU에서는 기능 하나에 수십 분 걸릴 수 있습니다.")
    try:
        project = pick_project()
        server, model = prepare_server({}, machine)
    except Rejected as exc:
        say("이 선택으로는 실행할 수 없어 끝냅니다:")
        for p in exc.args[0]:
            say(f"  ✗ {p}")
        return 1
    except KeyboardInterrupt:
        say("\n  그만둡니다.")
        return 1
    RESULTS.mkdir(exist_ok=True)
    tag = f"pair-{project.name}-{model['alias']}-{stamp()}"
    session = RESULTS / f"{tag}-server"
    session.mkdir()
    out = RESULTS / tag
    record = dict(mode="pair", project=project.name, model=model, started=datetime.datetime.now().isoformat(timespec="seconds"),
                  runner_sha256=sha256_file(RUNNER), viewer_sha256=sha256_file(VIEWER), common_sha256=sha256_file(COMMON),
                  llama_server_sha256=sha256_file(SERVER_EXE), machine=machine["info"], cuda_devices=machine["cuda"])
    code, checks = 1, []
    try:
        server.start(session)
        record.update(server_command=server.command, server_version=server.info.get("version"), mode_device=server.mode,
                      threads=server.threads, threads_source=server.threads_why, port=server.port, server_ready_s=server.ready_s)
        say(LINE)
        rc, interrupted = run(project, server, out)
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
    say(f"기록: results\\{tag}\\   프로젝트: projects\\{project.name}\\ (program.py, spec.json)")
    return code


def replay_folder(folder):
    viewer = load_module("watch_pair", VIEWER)
    w = viewer.Watcher(folder, types.SimpleNamespace(pause=True, full=False, interval=0.3))
    while w.step():
        pass
    w.show_summary()
    show_checks(verify_run(folder, (read_json(folder / "summary.json") or {}).get("model")))
    return 0
