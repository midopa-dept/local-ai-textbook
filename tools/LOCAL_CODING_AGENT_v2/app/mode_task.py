"""수정 모드 — 기존 코드를 고치는 과제 (고정 테스트 과제 + 예시 입출력 과제).

tasks 폴더의 과제를 고르고 검사한 뒤 실행한다. 고정 테스트 과제는 run_fix.py(기존 도구의 실행기),
예시 입출력 과제는 run_examples.py가 실행하고, 화면은 둘 다 watch_task.py가 보여 준다.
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
RUN_FIX = APP / "run_fix.py"
RUN_EX = APP / "run_examples.py"
VIEWER = APP / "watch_task.py"
FILES = (RUN_FIX, RUN_EX, VIEWER)
import ast
import shutil
import tempfile


def bind(core):
    """core.py의 공개 이름 가운데 이 모듈에 없는 것만 받아 온다 (이 모듈의 RUNNER·VIEWER 등은 그대로)."""
    g = globals()
    for k, v in vars(core).items():
        if not k.startswith("_") and k not in g:
            g[k] = v



def task_kind(d):
    cfg = read_json(d / "task.json") or {}
    return "examples" if cfg.get("mode") == "examples" else "fix"


def discover_tests(test_file):
    # 테스트 파일을 실행하지 않고 문법 구조만 읽어 테스트 이름을 찾는다.
    tree = ast.parse(test_file.read_text(encoding="utf-8"))
    return [f"{test_file.stem}.{n.name}.{m.name}" for n in tree.body if isinstance(n, ast.ClassDef)
            for m in n.body if isinstance(m, ast.FunctionDef) and m.name.startswith("test")]


def baseline_note(d, task):
    """고정 테스트 과제: 원본에 테스트를 돌려, 다 통과하면 경고한다(기존 과제를 지키려고 거부는 하지 않는다)."""
    c = common()
    RESULTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".check-", dir=RESULTS))
    try:
        shutil.copy2(d / task["target"], tmp / task["target"])
        shutil.copy2(d / task["test"], tmp / task["test"])
        try:
            res = c.run_unittests(tmp, task["tests"])
        except subprocess.TimeoutExpired:
            return "※ 원본 테스트가 제한 시간 안에 끝나지 않음"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    cnt = res.get("counts") or {}
    if res["returncode"] == 0:
        return "※ 원본이 테스트를 모두 통과합니다 — '고친 뒤 통과' 장면이 나오지 않습니다 (실행은 합니다)"
    return f"원본에서 실패 {len(cnt.get('failures', []))}건·오류 {len(cnt.get('errors', []))}건 → 정상 (고쳐야 할 점이 테스트로 드러남)"


def list_tasks(kind):
    TASKS.mkdir(exist_ok=True)
    folders = sorted((p for p in TASKS.iterdir() if p.is_dir() and not p.name.startswith(".")
                      and (not (p / "task.json").is_file() or task_kind(p) == kind)), key=lambda p: p.name.lower())
    need = ("task.json", "instruction.dat") + (("examples.dat",) if kind == "examples" else ())
    say("")
    say("[1단계] 실행할 과제 폴더를 고르세요.  (tasks 폴더, 새 과제는 make_task.bat)")
    if not folders:
        say("  (이 모드의 과제가 없습니다. make_task.bat으로 만들 수 있습니다.)")
    for i, p in enumerate(folders, 1):
        missing = [f for f in need if not (p / f).is_file()]
        words = [] if missing else (p / "instruction.dat").read_text(encoding="utf-8-sig", errors="replace").split()
        state = f"— {' '.join(words)[:60]}" if not missing else f"— ※ 구성 부족({', '.join(missing)} 없음)"
        say(f"  {i}. {p.name}  {state}")
    return folders


def show_checks(checks):
    okc = sum(1 for _, o, _ in checks if o)
    say(f"증거 연결 자동 점검: {okc}/{len(checks)} 통과  (같은 시스템의 자동 점검이며 독립 감사는 아님)")
    for n, o, d in checks:
        say(f"  [{'통과' if o else '확인 필요'}] {n} — {d}")
    return okc == len(checks)


INTRO = {
    "fix": """
  ■ 수정 모드 (고정 테스트) — 기존 도구와 같은 방식
    AI가 고칠 파일을 읽고 → 고치고 → 사람이 미리 쓴 테스트를 돌리고 → 결과를 보고 다시 고칩니다.
    AI는 read_file, replace_file, run_tests 세 도구를 '요청'만 할 수 있고, 실행기가 실제로 처리합니다.
    테스트 파일은 잠겨 있어 AI가 고칠 수 없습니다. '테스트 통과'는 준비된 테스트를 통과했다는 뜻일 뿐입니다.
""",
    "examples": """
  ■ 예시 모드 — 테스트 코드 대신 예시 입출력이 성공 기준
    사람이 examples.dat에 적은 예시(예: divide(6, 3) == 2, divide(1, 0) raises ValueError)로
    실행기가 테스트를 자동으로 만들고 잠급니다. AI를 부르기 전에 원본이 예시를 하나 이상 틀리는지(빨강 확인) 봅니다.
    '예시 통과'는 적어 둔 예시를 통과했다는 뜻일 뿐입니다. 예시에 없는 경우는 확인되지 않았습니다.
""",
}


def run_mode(machine, kind):
    """수정 모드 한 번 (kind = 'fix' 고정 테스트 / 'examples' 예시 입출력)."""
    say(LINE)
    say(INTRO[kind].strip("\n"))
    say(LINE)
    folders = list_tasks(kind)
    try:
        name = input("번호 또는 폴더 이름: ").strip().strip('"')
    except EOFError:
        name = ""
    if name.isdigit() and 1 <= int(name) <= len(folders):
        name = folders[int(name) - 1].name
    try:
        if kind == "fix":
            task_dir, cfg, task, note = check_fix(name)
            say(f"  ✓ 과제 {task['task_id']}: 고칠 파일 {task['target']}, 확인할 테스트 {len(task['tests'])}개")
            say(f"  {'※' if note.startswith('※') else '✓'} 원본 확인: {note.lstrip('※ ')}")
        else:
            task_dir, cfg, task, note = check_examples(name)
            say(f"  ✓ 과제 {task['task_id']}: 고칠 파일 {task['target']}, 예시 {len(task['examples'])}개 → 테스트 {len(task['tests'])}건 자동 생성")
            say(f"  ✓ 빨강 확인: {note}")
        say("  ✓ AI에게 줄 지시: " + task["instruction"][:200])
        server, model = prepare_server(cfg, machine, ["--no-cache-prompt"] if kind == "fix" else [])
    except Rejected as exc:
        say("이 선택으로는 실행할 수 없어 끝냅니다:")
        for p in exc.args[0]:
            say(f"  ✗ {p}")
        return 1
    RESULTS.mkdir(exist_ok=True)
    tag = f"{task_dir.name}-{model['alias']}-{stamp()}"
    session = RESULTS / f"{tag}-server"
    session.mkdir()
    out = RESULTS / tag
    # 고정 테스트 모드는 기존 도구의 사전 시험 조건(프롬프트 캐시 끔)을 그대로 쓴다.
    runner = RUN_FIX if kind == "fix" else RUN_EX
    record = dict(mode=kind, task_dir=task_dir.name, task={k: task.get(k) for k in ("task_id", "target", "test", "tests", "policy", "max_turns", "instruction")},
                  model=model, started=datetime.datetime.now().isoformat(timespec="seconds"),
                  runner_sha256=sha256_file(runner), viewer_sha256=sha256_file(VIEWER), common_sha256=sha256_file(COMMON),
                  llama_server_sha256=sha256_file(SERVER_EXE), machine=machine["info"], cuda_devices=machine["cuda"])
    code, checks = 1, []
    try:
        server.start(session)
        record.update(server_command=server.command, server_version=server.info.get("version"), mode_device=server.mode,
                      threads=server.threads, threads_source=server.threads_why, port=server.port, server_ready_s=server.ready_s)
        say(LINE)
        rc, interrupted = run(kind, task_dir, server, out)
        record.update(runner_returncode=rc, interrupted=interrupted)
        if (out / "summary.json").is_file():
            checks = verify_fix(out, model["alias"]) if kind == "fix" else verify_examples(out, model["alias"])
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
    kind = "examples" if (folder / "examples.used.dat").is_file() else "fix"
    viewer = load_module("watch_task", VIEWER)
    w = viewer.Watcher(folder, types.SimpleNamespace(pause=True, full=False, interval=0.3))
    w.step()
    w.step()
    w.show_summary()
    alias = (read_json(folder / "summary.json") or {}).get("model")
    show_checks(verify_fix(folder, alias) if kind == "fix" else verify_examples(folder, alias))
    return 0


def check_one(d):
    """과제 점검용: (모드, 정상 여부, 설명). 모델을 부르지 않는다."""
    kind = task_kind(d) if (d / "task.json").is_file() else "?"
    try:
        if kind == "examples":
            _, _, task, note = check_examples(d.name)
            return "예시", True, f"예시 {len(task['examples'])}개, {note}"
        if kind == "fix":
            _, _, task, note = check_fix(d.name)
            return "수정", not note.startswith("※"), f"테스트 {len(task['tests'])}개, {note}"
        return "?", False, "task.json 없음"
    except Rejected as exc:
        return {"examples": "예시", "fix": "수정"}.get(kind, "?"), False, " / ".join(str(x).replace("\n", " ") for x in exc.args[0])


def red_check_task(rt, task):
    """모델 없이 원본 코드에 자동 생성 테스트를 돌려 빨강 확인을 한다. (정상 여부, 설명, 실행 결과)"""
    RESULTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".check-", dir=RESULTS))   # 한글 사용자 폴더(Temp)를 피하려고 results 안에 만든다
    try:
        (tmp / task["target"]).write_text(task["source"], encoding="utf-8")
        (tmp / task["test"]).write_text(task["test_source"], encoding="utf-8")
        try:
            res = rt.C.run_unittests(tmp, task["tests"])
        except subprocess.TimeoutExpired:
            return False, "원본 테스트가 제한 시간 안에 끝나지 않음", None
        ok, msg = rt.C.red_check(res, len(task["tests"]))
        return ok, msg, res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_fix(name):
    """입력한 이름의 과제 폴더를 검사한다. 문제가 있으면 Rejected(이유 목록)."""
    problems = []
    if not name:
        raise Rejected(["폴더 이름을 입력하지 않음"])
    if not name.isascii() or any(c in name for c in '\\/:*?"<>|') or name in (".", "..") or name.startswith("."):
        raise Rejected([f"폴더 이름 형식 오류: {name!r} (영문·숫자·-·_만, 경로 기호 금지)"])
    d = TASKS / name
    if not d.is_dir():
        raise Rejected([f"tasks 폴더 안에 '{name}' 폴더가 없음"])
    cfg = read_json(d / "task.json")
    if cfg is None:
        raise Rejected(["task.json 없음 또는 JSON 형식 오류"])
    for key in ("target", "test", "tests"):
        if key not in cfg:
            problems.append(f"task.json에 '{key}' 항목 없음")
    if not (d / "instruction.dat").is_file():
        problems.append("instruction.dat 없음")
    if problems:
        raise Rejected(problems)
    for key in ("target", "test"):
        if not (d / cfg[key]).is_file():
            problems.append(f"{key} 파일 없음: {cfg[key]}")
    if problems:
        raise Rejected(problems)
    rt = load_module("run_fix", RUN_FIX)
    try:  # 실행기와 같은 규칙으로 검사 (파일 이름, 테스트 이름 형식, 정책, 지시 길이 등)
        task = rt.load_task(d, d / "instruction.dat")
    except SystemExit as exc:
        raise Rejected([str(exc)])
    try:
        found = discover_tests(d / cfg["test"])
    except SyntaxError as exc:
        raise Rejected([f"테스트 파일 문법 오류: {exc}"])
    if not found:
        problems.append("테스트 파일에서 test로 시작하는 테스트 메서드를 찾지 못함")
    elif sorted(found) != sorted(task["tests"]):
        problems.append(f"task.json의 tests와 테스트 파일이 다름\n      task.json : {task['tests']}\n      테스트 파일: {found}")
    try:
        rt.POLICIES[task["policy"]]((d / task["target"]).read_text(encoding="utf-8"))
    except (ValueError, SyntaxError) as exc:
        problems.append(f"원본 {task['target']}이 검사 정책({task['policy']})을 통과하지 못함: {exc}")
    if problems:
        raise Rejected(problems)
    return d, cfg, task, baseline_note(d, task)


def check_examples(name):
    """입력한 이름의 과제 폴더를 검사한다. 문제가 있으면 Rejected(이유 목록)."""
    if not name:
        raise Rejected(["폴더 이름을 입력하지 않음"])
    if not name.isascii() or any(c in name for c in '\\/:*?"<>|') or name in (".", "..") or name.startswith("."):
        raise Rejected([f"폴더 이름 형식 오류: {name!r} (영문·숫자·-·_만, 경로 기호 금지)"])
    rt = load_module("run_examples", RUN_EX)
    d = TASKS / name
    if not d.is_dir():
        raise Rejected([f"tasks 폴더 안에 '{name}' 폴더가 없음"])
    try:  # 실행기와 같은 규칙으로 검사 (파일 이름, 예시 형식, 정책, 지시 길이 등)
        task = rt.load_task(d)
    except rt.TaskError as exc:
        raise Rejected(exc.args[0])
    ok, msg, res = red_check_task(rt, task)
    if not ok:
        lines = [s.strip() for s in ((res or {}).get("stderr") or "").splitlines() if s.strip().endswith(("ok", "FAIL", "ERROR"))]
        text = "\n".join([f"빨강 확인 실패: {msg}"] + [f"      {s}" for s in lines])
        if "모두 통과" in msg:
            text += "\n    → 원본 코드가 틀리는 경우를 examples.dat에 예시로 추가하세요 (GUIDE_TASKS.md 3절)"
        raise Rejected([text])
    return d, read_json(d / "task.json") or {}, task, msg


def verify_fix(out, alias):
    """결과 폴더를 읽기만 하며 증거 연결을 점검한다. 같은 시스템의 자동 점검이며 독립 감사는 아니다."""
    summary, used = read_json(out / "summary.json") or {}, read_json(out / "task.used.json") or {}
    reqs = sorted(out.glob("[0-9][0-9]-request.json"))
    datas = [read_json(p) for p in sorted(out.glob("[0-9][0-9]-response.raw.json"))]
    checks = []
    fps = {d.get("system_fingerprint") for d in datas if d}
    models = {d.get("model") for d in datas if d}
    checks.append(("응답이 지정한 서버의 지정 모델에서 왔는가", bool(datas) and models == {alias} and len(fps) == 1, f"model {sorted(models)}, 서버 {sorted(fps)}"))
    ok, detail = True, f"요청 {len(reqs)}개"
    for i in range(len(reqs) - 1):
        a, b, r = read_json(reqs[i]), read_json(reqs[i + 1]), datas[i]
        if not (a and b and r):
            ok, detail = False, f"{i:02d} 파일 읽기 실패"
            break
        msg, k = r["choices"][0]["message"], len(a["messages"])
        extra = b["messages"][k + 1:]
        if not (b["messages"][:k] == a["messages"] and b["messages"][k] == msg
                and {x: y for x, y in a.items() if x != "messages"} == {x: y for x, y in b.items() if x != "messages"}
                and all(m.get("role") == "tool" for m in extra)
                and [m.get("tool_call_id") for m in extra] == [c["id"] for c in msg.get("tool_calls") or []]):
            ok, detail = False, f"턴 {i + 1}→{i + 2} 연결 불일치"
            break
    checks.append(("모델 응답·실행 결과가 그대로 다음 요청에 이어졌는가 (사람 메시지 끼어듦 없음)", ok, detail))
    calls = [c["function"]["name"] for d in datas if d for c in (d["choices"][0]["message"].get("tool_calls") or [])]
    results = [read_json(p) for p in sorted(out.glob("*-tool-result.json"))]
    edits = [r for r in results if r and r.get("accepted") and "after_sha256" in r]
    runs = [r for r in results if r and r.get("accepted") and "returncode" in r]
    rejected = [r for r in results if r and not r.get("accepted")]
    checks.append(("모델이 읽기·편집·검사를 도구로 요청했는가", {"read_file", "replace_file", "run_tests"} <= set(calls), f"도구 요청 {len(calls)}개, 거부 {len(rejected)}개"))
    checks.append(("실행기가 실제 파일을 바꿨는가", any(r["before_sha256"] != r["after_sha256"] for r in edits), f"수락된 저장 {len(edits)}회"))
    last = runs[-1] if runs else None
    n = len(used.get("tests", [])) or 2
    passed = bool(last) and last["returncode"] == 0 and f"Ran {n} test" in last.get("stderr", "") and "OK" in last.get("stderr", "")
    checks.append(("마지막 실제 테스트가 지정한 건수 모두 통과했는가", passed, f"테스트 실행 {len(runs)}회, 마지막 종료 코드 {last['returncode'] if last else '-'}"))
    key = next((k for k in (last or {}) if k.endswith("_sha256") and k != "test_sha256"), None)
    final = summary.get("final_target_sha256") or summary.get("final_arithmetic_sha256")
    after = hashlib.sha256((out / "after.py").read_bytes()).hexdigest() if (out / "after.py").is_file() else None
    same = bool(last) and last.get(key) == final == after and bool(summary.get("unchanged_tests")) \
        and last.get("test_sha256") == used.get("test_file_sha256", last.get("test_sha256"))
    checks.append(("테스트한 파일 = 최종 파일, 테스트 파일은 그대로인가", same, f"최종 {str(final)[:8]}"))
    fm = datas[-1]["choices"][0]["message"] if datas and datas[-1] else {}
    checks.append(("모델이 결과를 받은 뒤 스스로 종료 응답을 냈는가", bool(datas) and not fm.get("tool_calls") and summary.get("stop_reason") == "model_final_response", f"멈춘 이유 {summary.get('stop_reason')}"))
    return checks


def verify_examples(out, alias):
    """결과 폴더를 읽기만 하며 증거 연결을 점검한다. 같은 시스템의 자동 점검이며 독립 감사는 아니다."""
    summary, used = read_json(out / "summary.json") or {}, read_json(out / "task.used.json") or {}
    base = read_json(out / "baseline-test.json") or {}
    n = len(used.get("tests", []))
    checks = []
    # 1) 예시 → 테스트: 기록된 examples.dat와 원본으로 테스트를 다시 만들어, 실제로 실행한 테스트 파일과 같은지 본다.
    try:
        c = load_module("lca_common_verify", COMMON)
        raw = (out / "examples.used.dat").read_text(encoding="utf-8")
        exs, errs = c.parse_examples_text(raw, c.function_names((out / "before.py").read_text(encoding="utf-8")))
        regen = c.generate_test_source(used.get("target", ""), exs) if not errs else None
        same_t = regen is not None and c.sha_text(regen) == used.get("test_file_sha256") \
            and c.sha(out / "generated-test.py") == used.get("test_file_sha256")
        detail = f"예시 {len(exs)}개 → 테스트 {n}건, 다시 만든 테스트 해시 {'일치' if same_t else '불일치'}"
    except (OSError, ValueError, SyntaxError) as exc:
        same_t, detail = False, f"확인 불가: {exc}"
    checks.append(("실행한 테스트가 기록된 예시 입출력에서 그대로 만들어졌는가", same_t, detail))
    red = base.get("red_check") or {}
    checks.append(("모델 호출 전, 원본에서 예시가 실패하는가 (빨강 확인)", bool(red.get("ok")), red.get("detail", "-")))
    if summary.get("status") == "TASK_REJECTED":
        return checks
    reqs = sorted(out.glob("[0-9][0-9]-request.json"))
    datas = [read_json(p) for p in sorted(out.glob("[0-9][0-9]-response.raw.json"))]
    fps = {d.get("system_fingerprint") for d in datas if d}
    models = {d.get("model") for d in datas if d}
    checks.append(("응답이 지정한 서버의 지정 모델에서 왔는가", bool(datas) and models == {alias} and len(fps) == 1, f"model {sorted(models)}, 서버 {sorted(fps)}"))
    ok, detail = True, f"요청 {len(reqs)}개"
    for i in range(len(reqs) - 1):
        a, b, r = read_json(reqs[i]), read_json(reqs[i + 1]), datas[i] if i < len(datas) else None
        if not (a and b and r):
            ok, detail = False, f"{i:02d} 파일 읽기 실패"
            break
        msg, k = r["choices"][0]["message"], len(a["messages"])
        extra = b["messages"][k + 1:]
        if not (b["messages"][:k] == a["messages"] and b["messages"][k] == msg
                and {x: y for x, y in a.items() if x != "messages"} == {x: y for x, y in b.items() if x != "messages"}
                and all(m.get("role") == "tool" for m in extra)
                and [m.get("tool_call_id") for m in extra] == [c["id"] for c in msg.get("tool_calls") or []]):
            ok, detail = False, f"턴 {i + 1}→{i + 2} 연결 불일치"
            break
    checks.append(("모델 응답·실행 결과가 그대로 다음 요청에 이어졌는가 (사람 메시지 끼어듦 없음)", ok, detail))
    calls = [c["function"]["name"] for d in datas if d for c in (d["choices"][0]["message"].get("tool_calls") or [])]
    results = [read_json(p) for p in sorted(out.glob("*-tool-result.json"))]
    edits = [r for r in results if r and r.get("accepted") and "after_sha256" in r]
    runs = [r for r in results if r and r.get("accepted") and "returncode" in r]
    rejected = [r for r in results if r and not r.get("accepted")]
    checks.append(("모델이 읽기·편집·검사를 도구로 요청했는가", {"read_file", "replace_file", "run_tests"} <= set(calls), f"도구 요청 {len(calls)}개, 거부 {len(rejected)}개"))
    checks.append(("실행기가 실제 파일을 바꿨는가", any(r["before_sha256"] != r["after_sha256"] for r in edits), f"수락된 저장 {len(edits)}회"))
    last = runs[-1] if runs else None
    cnt = (last or {}).get("counts") or {}
    passed = bool(last) and last["returncode"] == 0 and cnt.get("run") == n and not cnt.get("failures") \
        and not cnt.get("errors") and f"Ran {n} test" in last.get("stderr", "") and "OK" in last.get("stderr", "")
    checks.append(("마지막 실제 테스트가 지정한 건수 모두 통과했는가", passed,
                   f"테스트 실행 {len(runs)}회, 마지막: 실행 {cnt.get('run', '-')}건, 실패 {len(cnt.get('failures', [])) if cnt else '-'}, 오류 {len(cnt.get('errors', [])) if cnt else '-'}"))
    key = next((k for k in (last or {}) if k.endswith("_sha256") and k != "test_sha256"), None)
    final = summary.get("final_target_sha256")
    after = hashlib.sha256((out / "after.py").read_bytes()).hexdigest() if (out / "after.py").is_file() else None
    same = bool(last) and last.get(key) == final == after and bool(summary.get("unchanged_tests")) \
        and last.get("test_sha256") == used.get("test_file_sha256")
    checks.append(("테스트한 파일 = 최종 파일, 테스트 파일은 그대로인가", same, f"최종 {str(final)[:8]}"))
    fm = datas[-1]["choices"][0]["message"] if datas and datas[-1] else {}
    checks.append(("모델이 결과를 받은 뒤 스스로 종료 응답을 냈는가", bool(datas) and not fm.get("tool_calls") and summary.get("stop_reason") == "model_final_response", f"멈춘 이유 {summary.get('stop_reason')}"))
    return checks


def run(kind, task_dir, server, out):
    viewer = load_module("watch_task", VIEWER)
    runner = RUN_FIX if kind == "fix" else RUN_EX
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(runner), "--task", str(task_dir), "--model", server.model["alias"],
           *server.runner_args(), "--out", str(out)] + (["--phase", "coding", "--no-cache"] if kind == "fix" else [])
    log = (out.parent / f"{out.name}.runner.dat").open("w", encoding="utf-8")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=server.env())
    w = viewer.Watcher(out, types.SimpleNamespace(pause=False, full=False, interval=0.3))
    exited_at, interrupted = None, False
    try:
        while True:
            if proc.poll() is not None and exited_at is None:
                exited_at = time.time()
            if out.is_dir():
                if w.shown_start and not w.calls and (out / "summary.json").is_file():
                    w.step()
                    if w.show_summary():
                        break
                if not w.step():
                    w.tick_wait()
                    time.sleep(0.3)
            else:
                time.sleep(0.3)
            if exited_at and time.time() - exited_at > 2 and not (out / "summary.json").is_file():
                break
    except KeyboardInterrupt:
        interrupted = True
        say("\n  Ctrl+C: 실행을 중단합니다.")
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    log.close()
    return proc.returncode, interrupted
