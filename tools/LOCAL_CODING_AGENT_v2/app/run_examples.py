"""예시 입출력 과제 실행기. 표준 라이브러리만 사용하며 모델에는 세 도구만 제공한다.

기존 '고정 테스트' 실행기와 같은 흐름이다. 다른 점은 성공 기준을 사람이 쓴 테스트 코드 대신
사람이 쓴 예시 입출력(examples.dat)에서 실행기가 테스트를 자동으로 만든다는 것이다.
  과제 폴더: task.json(설정) / instruction.dat(수정 지시) / 대상 파일 / examples.dat(예시 입출력)
  실행 순서: 예시 검사 → 테스트 자동 생성·잠금 → 원본에 실행(빨강 확인, 실패가 없으면 시작 거부) → 모델과 반복
  모델 도구: read_file(대상·생성된 테스트), replace_file(대상만), run_tests(생성된 테스트, 인수 없음)
  모델이 쓴 코드는 저장 전과 테스트 직전에 허용 목록 방식 AST 검사를 통과해야 한다.
"""
import argparse
import datetime
import difflib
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
    # python -I는 스크립트 폴더를 import 경로에 넣지 않으므로 경로로 직접 불러온다.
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
SYSTEM = "지정된 작은 Python 과제를 수행하는 로컬 코딩 도우미입니다. 허용된 도구만 사용하고 실제 반환 결과에 근거해 판단하세요. 도구 거부·실패는 숨기지 말고 진행 불가 시 사람 검토를 요청하세요."
PROCEDURE = ("관계없는 파일과 테스트는 수정하지 마세요. "
             "먼저 파일과 테스트를 도구로 읽고, 변경을 도구로 적용하고, run_tests로 검사하세요. "
             "실제 테스트 결과를 받아 추가 수정 또는 종료/사람 검토를 결정하세요. "
             "도구 이름·인수는 제공된 정의를 사용하세요. 답변에 코드만 적으면 파일은 바뀌지 않습니다.")
EXAMPLES_NOTE = "성공 기준 테스트는 사람이 정한 예시 입출력에서 자동으로 만든 것이며 수정할 수 없습니다."
DEFAULT_RULE = "import·파일·네트워크 접근 없이 단순한 Python 함수만 허용한다."


class TaskError(Exception):
    """과제 폴더 구성 오류. args[0]은 이유 목록."""


# ---------------------------------------------------------------- 과제 읽기
def load_task(task_dir, instruction_path=None):
    """과제 폴더를 읽고 검사한다. 파일은 만들지 않는다. 문제가 있으면 TaskError([이유, ...])."""
    instruction_path = instruction_path or task_dir / "instruction.dat"
    try:
        cfg = json.loads((task_dir / "task.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise TaskError([f"task.json을 읽을 수 없음: {exc}"])
    if not isinstance(cfg, dict):
        raise TaskError(["task.json은 { ... } 형태여야 함"])
    if cfg.get("mode") != "examples":
        raise TaskError([f"이 프로그램은 예시 입출력 과제(\"mode\": \"examples\") 전용입니다 (지금: {cfg.get('mode')!r})"])
    target = cfg.get("target")
    if not isinstance(target, str):
        raise TaskError(["task.json에 'target'(고칠 파일 이름) 없음"])
    problem = C.check_file_name(target)
    if problem:
        raise TaskError([problem])
    for f in (target, C.EXAMPLES_FILE):
        if not (task_dir / f).is_file():
            raise TaskError([f"과제 폴더에 파일이 없음: {f}"])
    if not instruction_path.is_file():
        raise TaskError([f"과제 폴더에 파일이 없음: {instruction_path.name}"])
    policy = cfg.get("policy", "safe-subset")
    if policy not in C.POLICIES:
        raise TaskError([f"policy는 {sorted(C.POLICIES)} 중 하나"])
    source = (task_dir / target).read_text(encoding="utf-8-sig")
    try:
        C.POLICIES[policy](source)
    except (ValueError, SyntaxError) as exc:
        raise TaskError([f"원본 {target}이 검사 정책({policy})을 통과하지 못함: {exc}"])
    functions = C.function_names(source)
    examples_raw = (task_dir / C.EXAMPLES_FILE).read_text(encoding="utf-8-sig")
    examples, errors = C.parse_examples_text(examples_raw, functions)
    if errors:
        raise TaskError([f"{C.EXAMPLES_FILE} {no}번째 줄: {msg}" if no else f"{C.EXAMPLES_FILE}: {msg}"
                         for no, msg in errors])
    raw = instruction_path.read_text(encoding="utf-8-sig")
    instruction = " ".join(line.strip() for line in raw.strip().splitlines() if line.strip())
    if not instruction or len(instruction) > 2000:
        raise TaskError(["수정 지시(instruction.dat)가 비었거나 2000자를 넘음"])
    try:
        max_turns = int(cfg.get("max_turns", 10))
    except (TypeError, ValueError):
        raise TaskError(["max_turns는 숫자여야 함"])
    if not 1 <= max_turns <= 12:
        raise TaskError(["max_turns는 1~12"])
    test = C.test_file_for(target)
    return dict(mode="examples", task_id=str(cfg.get("task_id", task_dir.name)), target=target, test=test,
                tests=C.test_names_for(target, examples), policy=policy,
                code_rule=cfg.get("code_rule", DEFAULT_RULE), max_turns=max_turns,
                instruction=instruction, instruction_raw=raw, source=source,
                examples=[{k: e[k] for k in ("line_no", "text")} for e in examples],
                examples_raw=examples_raw, test_source=C.generate_test_source(target, examples))


def tool_spec(task):
    n = len(task["tests"])
    return [
        {"type": "function", "function": {"name": "read_file", "description": "허용된 파일의 현재 내용을 읽는다.", "parameters": {"type": "object", "properties": {"path": {"type": "string", "enum": [task["target"], task["test"]]}}, "required": ["path"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "replace_file", "description": f"{task['target']} 전체를 제안한 content로 교체한다. 테스트 수정은 금지된다. {task['code_rule']}", "parameters": {"type": "object", "properties": {"path": {"type": "string", "enum": [task["target"]]}, "content": {"type": "string"}}, "required": ["path", "content"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "run_tests", "description": f"현재 {task['target']}에 예시 입출력에서 만든 테스트 {n}건을 실행하고 실제 stdout, stderr, 종료 코드를 반환한다. 명령 인수는 받지 않는다.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    ]


def tests(work, task):
    r = C.run_unittests(work, task["tests"])
    stem = Path(task["target"]).stem
    r[f"{stem}_sha256"] = C.sha(work / task["target"])
    r["test_sha256"] = C.sha(work / task["test"])
    return r


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--task", required=True, help="과제 폴더 (task.json, instruction.dat, 대상 파일, examples.dat)")
    p.add_argument("--instruction", help="다른 지시 파일을 쓸 때 (기본: 과제 폴더의 instruction.dat)")
    p.add_argument("--model", required=True, help="서버의 model alias")
    p.add_argument("--port", type=int, default=18077)
    p.add_argument("--base-url", help="공유 서버 주소 (키는 환경 변수 LCA_API_KEY, CA는 LCA_CA_FILE)")
    p.add_argument("--out", required=True)
    opt = p.parse_args()
    global CHAT_URL, HTTP, HDRS
    CHAT_URL, HTTP, HDRS = _load_remote().runner_target(opt.port, opt.base_url)
    if not 1024 <= opt.port <= 65535:
        p.error("port 범위 오류")
    task_dir = Path(opt.task).resolve()
    instruction_path = Path(opt.instruction).resolve() if opt.instruction else task_dir / "instruction.dat"
    out = Path(opt.out).resolve()
    for label, path in (("과제 폴더", task_dir), ("결과 폴더", out)):
        if not str(path).isascii():
            p.error(f"{label} 경로에는 영문·숫자만 쓰세요(한글·특수문자 금지): {path}")
    try:
        task = load_task(task_dir, instruction_path)
    except TaskError as exc:
        p.error("; ".join(exc.args[0]))
    validate = C.POLICIES[task["policy"]]
    target, testfile = task["target"], task["test"]
    tools = tool_spec(task)

    out.mkdir(parents=True, exist_ok=False)  # 이력 덮어쓰기 금지
    work = out / "work"
    work.mkdir()
    (work / target).write_bytes(task["source"].encode("utf-8"))
    # 예시에서 만든 테스트 (잠금 대상). Windows에서도 줄바꿈이 바뀌지 않도록 바이트로 쓴다(해시 재현용).
    (work / testfile).write_bytes(task["test_source"].encode("utf-8"))
    original = (work / target).read_bytes()
    test_hash = C.sha(work / testfile)
    shutil.copy2(work / target, out / "before.py")
    (out / "instruction.used.dat").write_text(task["instruction_raw"], encoding="utf-8")
    (out / "examples.used.dat").write_text(task["examples_raw"], encoding="utf-8")
    (out / "generated-test.py").write_bytes(task["test_source"].encode("utf-8"))
    save_keys = ("mode", "task_id", "target", "test", "tests", "policy", "code_rule", "max_turns", "instruction", "examples")
    C.save(out / "task.used.json", {k: task[k] for k in save_keys} | dict(
        runner_sha256=C.sha(Path(__file__).resolve()), common_sha256=C.sha(Path(__file__).resolve().parent / "common.py"),
        task_dir=task_dir.name, instruction_file=instruction_path.name,
        instruction_sha256=C.sha_text(task["instruction_raw"]), examples_sha256=C.sha_text(task["examples_raw"]),
        seed_target_sha256=hashlib.sha256(original).hexdigest(), test_file_sha256=test_hash))

    summary = dict(model=opt.model, mode="examples", task_id=task["task_id"], policy=task["policy"],
                   started_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   status="FAIL", events=[], timings={}, manual_solution_applied=False)
    # 빨강 확인: 모델을 부르기 전에 원본에 테스트를 돌려 '고쳐야 할 점이 예시로 드러나는지' 확인한다.
    try:
        baseline = tests(work, task)
        red_ok, red_msg = C.red_check(baseline, len(task["tests"]))
    except subprocess.TimeoutExpired:
        baseline, red_ok, red_msg = dict(returncode=None, stdout="", stderr="", counts=None), False, "원본 테스트가 제한 시간 안에 끝나지 않음"
    baseline["red_check"] = dict(ok=red_ok, detail=red_msg)
    C.save(out / "baseline-test.json", baseline)
    if not red_ok:
        summary.update(status="TASK_REJECTED", stop_reason="red_check_failed", error=f"빨강 확인 실패: {red_msg}",
                       read_seen=False, actual_change=False, tests_executed=False, last_test=None,
                       final_target=target, final_target_sha256=C.sha(work / target), unchanged_tests=True,
                       work_files=sorted(x.name for x in work.iterdir()))
        shutil.copy2(work / target, out / "after.py")
        (out / "change.diff").write_text("", encoding="utf-8")
        C.save(out / "transcript.json", [])
        C.save(out / "summary.json", summary)
        print(json.dumps({k: summary.get(k) for k in ["task_id", "model", "status", "stop_reason", "error"]}, ensure_ascii=False))
        return 1

    read_seen = changed = tested = False
    last_test = None
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"{task['instruction']} {EXAMPLES_NOTE} {PROCEDURE}"}]
    start = time.monotonic()
    try:
        for turn in range(task["max_turns"]):
            body = dict(model=opt.model, messages=messages, tools=tools, tool_choice="auto",
                        temperature=0, seed=7, max_tokens=2048, stream=False,
                        parallel_tool_calls=False, chat_template_kwargs={"enable_thinking": False})
            C.save(out / f"{turn:02d}-request.json", body)
            req = urllib.request.Request(CHAT_URL,
                                         data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                         headers=HDRS)
            t = time.monotonic()
            try:
                with HTTP.open(req, timeout=600) as res:
                    raw = res.read()
            except urllib.error.HTTPError as exc:
                (out / f"{turn:02d}-http-error.dat").write_bytes(exc.read())
                raise
            (out / f"{turn:02d}-response.raw.json").write_bytes(raw)
            data = json.loads(raw)
            elapsed = time.monotonic() - t
            summary["events"].append(dict(kind="model_response", turn=turn, elapsed_s=elapsed,
                                          since_start_s=time.monotonic() - start, finish_reason=data["choices"][0]["finish_reason"],
                                          usage=data.get("usage"), timings=data.get("timings")))
            summary["timings"].setdefault("first_complete_response_s", time.monotonic() - start)
            msg = data["choices"][0]["message"]
            messages.append(msg)
            calls = msg.get("tool_calls") or []
            if not calls:
                summary["final_message"] = msg
                summary["model_received_test_result"] = tested
                ok = read_seen and changed and tested and C.passed(last_test, len(task["tests"]))
                summary["status"] = "PASS" if ok else "PARTIAL" if changed else "FAIL"
                summary["stop_reason"] = "model_final_response"
                break
            for call in calls:
                name = call["function"]["name"]
                t = time.monotonic()
                try:
                    args = json.loads(call["function"]["arguments"])
                    if not isinstance(args, dict):
                        raise ValueError("인수는 객체여야 함")
                    if name == "read_file" and set(args) == {"path"} and args["path"] in {target, testfile}:
                        result = dict(accepted=True, path=args["path"], content=(work / args["path"]).read_text(encoding="utf-8"))
                        read_seen |= args["path"] == target
                    elif name == "replace_file" and set(args) == {"path", "content"} and args["path"] == target:
                        if not read_seen:
                            raise ValueError(f"수정 전 {target} 읽기 필요")
                        validate(args["content"])
                        previous = (work / target).read_bytes()
                        (out / f"{turn:02d}-{len(summary['events']):03d}-pre-edit.py").write_bytes(previous)
                        (work / target).write_bytes(args["content"].encode("utf-8"))
                        changed = (work / target).read_bytes() != original
                        tested = False
                        result = dict(accepted=True, path=args["path"], before_sha256=hashlib.sha256(previous).hexdigest(),
                                      after_sha256=C.sha(work / target), bytes_written=len(args["content"].encode("utf-8")))
                        summary["timings"]["last_edit_completed_s"] = time.monotonic() - start
                    elif name == "run_tests" and not args:
                        validate((work / target).read_text(encoding="utf-8"))
                        last_test = tests(work, task)
                        tested = True
                        result = dict(accepted=True, **last_test)
                        summary["timings"]["last_test_completed_s"] = time.monotonic() - start
                        summary["timings"]["last_test_duration_s"] = last_test["elapsed_s"]
                    else:
                        raise ValueError("허용되지 않은 도구/경로/인수")
                except (ValueError, SyntaxError, TypeError, KeyError, RecursionError, subprocess.TimeoutExpired) as exc:
                    result = dict(accepted=False, error=str(exc))
                assert C.sha(work / testfile) == test_hash, "자동 생성 테스트 변조"
                summary["events"].append(dict(kind="tool_execution", turn=turn, tool=name, call_id=call["id"],
                                              elapsed_s=time.monotonic() - t, since_start_s=time.monotonic() - start, result=result))
                C.save(out / f"{turn:02d}-{len(summary['events']):03d}-tool-result.json", result)
                messages.append(dict(role="tool", tool_call_id=call["id"], content=json.dumps(result, ensure_ascii=False)))
        else:
            summary["stop_reason"] = "max_turns"
            summary["status"] = "PARTIAL" if changed else "FAIL"
    except Exception as exc:
        summary["error"] = repr(exc)
        summary["status"] = "PARTIAL" if changed else "FAIL"
    finally:
        summary["timings"]["total_agent_s"] = time.monotonic() - start
        final_hash = C.sha(work / target)
        summary.update(read_seen=read_seen, actual_change=changed, tests_executed=tested, last_test=last_test,
                       final_target=target, final_target_sha256=final_hash, unchanged_tests=C.sha(work / testfile) == test_hash,
                       work_files=sorted(x.name for x in work.iterdir()))
        shutil.copy2(work / target, out / "after.py")
        diff = "".join(difflib.unified_diff(original.decode("utf-8").splitlines(keepends=True),
                                            (work / target).read_text(encoding="utf-8").splitlines(keepends=True),
                                            fromfile=f"before/{target}", tofile=f"after/{target}"))
        (out / "change.diff").write_text(diff, encoding="utf-8")
        C.save(out / "transcript.json", messages)
        C.save(out / "summary.json", summary)
    print(json.dumps({k: summary.get(k) for k in ["task_id", "model", "status", "stop_reason", "error", "timings"]}, ensure_ascii=False))
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
