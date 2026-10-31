"""과제 폴더 실행기. 표준 라이브러리만 사용하며 모델에는 세 도구만 제공한다.

사전 검증된 단일 과제 실행기(SHA-256 db503054...)의 흐름을 그대로 따르되, 과제를 폴더로 바꿀 수 있게 했다.
  과제 폴더: task.json(설정) / instruction.dat(수정 지시) / 대상 파일 / 테스트 파일
  모델 도구: read_file(대상·테스트), replace_file(대상만), run_tests(고정 테스트, 인수 없음)
  모델이 쓴 코드는 실행 전에 허용 목록 방식 AST 검사를 통과해야 저장된다.
"""
import argparse
import ast
import builtins
import datetime
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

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
KOREAN_COUNT = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟", 9: "아홉", 10: "열"}
DEFAULT_RULE = "import·파일·네트워크 접근 없이 단순한 Python 함수만 허용한다."
TEST_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){1,3}$")
FILE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}\.py$")


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- 코드 검사 정책
def validate_divide_v1(content):
    # 사전 검증된 실행기의 validate_code와 같은 규칙(검증된 divide 과제 재현용).
    if not isinstance(content, str) or len(content.encode("utf-8")) > 8192:
        raise ValueError("content 크기 또는 자료형 거부")
    tree = ast.parse(content)
    allowed = (ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.If, ast.Raise,
               ast.Return, ast.Compare, ast.BinOp, ast.UnaryOp, ast.Name, ast.Load,
               ast.Constant, ast.Call, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt,
               ast.GtE, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)
    nodes = list(ast.walk(tree))
    if len(nodes) > 100 or any(not isinstance(n, allowed) for n in nodes):
        raise ValueError("허용된 단순 산술 AST 범위 밖")
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError("함수 하나만 허용")
    fn = tree.body[0]
    args = fn.args
    if (fn.name != "divide" or [a.arg for a in args.args] != ["a", "b"]
            or args.posonlyargs or args.kwonlyargs or args.defaults or args.kw_defaults
            or args.vararg or args.kwarg or fn.decorator_list or fn.returns
            or fn.type_params or any(a.annotation for a in args.args)):
        raise ValueError("divide(a,b) 서명만 허용")
    for n in nodes:
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            if not any(isinstance(call, ast.Call) and n in call.args for call in nodes):
                raise ValueError("문자열은 ValueError의 직접 인수만 허용")
        if isinstance(n, ast.Name) and n.id not in {"a", "b", "ValueError"}:
            raise ValueError("허용되지 않은 이름")
        if isinstance(n, ast.Call) and (not isinstance(n.func, ast.Name)
                or n.func.id != "ValueError" or n.keywords or len(n.args) > 1
                or any(not isinstance(a, ast.Constant) for a in n.args)):
            raise ValueError("ValueError의 상수 인수 호출만 허용")
        if isinstance(n, ast.Constant) and (type(n.value) not in (str, int, float, bool, type(None))
                or len(str(n.value)) > 512):
            raise ValueError("상수 범위 거부")


# 안전한 부분집합: 허용 목록에 있는 문법·이름·속성만 통과한다. 목록에 없으면 모두 거부한다.
SAFE_NODES = (
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.If, ast.For, ast.While,
    ast.Break, ast.Continue, ast.Pass, ast.Assign, ast.AugAssign, ast.Expr, ast.Raise, ast.Assert,
    ast.Try, ast.ExceptHandler,
    ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.Call, ast.keyword, ast.Name,
    ast.Constant, ast.Attribute, ast.Subscript, ast.Slice, ast.List, ast.Tuple, ast.Dict, ast.Set,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.comprehension,
    ast.JoinedStr, ast.FormattedValue,
    ast.Load, ast.Store,
    ast.And, ast.Or, ast.Not, ast.Invert, ast.UAdd, ast.USub,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
)
SAFE_BUILTINS = {
    "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "float", "int", "isinstance",
    "len", "list", "max", "min", "range", "reversed", "round", "set", "sorted", "str", "sum",
    "tuple", "zip", "True", "False", "None",
    "Exception", "ValueError", "TypeError", "KeyError", "IndexError", "ZeroDivisionError",
    "RuntimeError", "AssertionError",
}
FORBIDDEN_BUILTINS = set(dir(builtins)) - SAFE_BUILTINS   # open, eval, exec, getattr, __import__ ...
SAFE_METHODS = {
    # str
    "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines", "lower", "upper", "startswith",
    "endswith", "replace", "join", "find", "rfind", "count", "isdigit", "isalpha", "isalnum",
    "isspace", "isupper", "islower", "partition", "rpartition", "zfill",
    # list / dict / set
    "append", "extend", "insert", "pop", "remove", "index", "sort", "copy", "clear",
    "get", "items", "keys", "values", "setdefault", "add", "discard", "update",
    "union", "intersection", "difference", "issubset", "issuperset",
}


def validate_safe_subset(content):
    if not isinstance(content, str) or len(content.encode("utf-8")) > 16384:
        raise ValueError("content 크기 또는 자료형 거부")
    tree = ast.parse(content)
    nodes = list(ast.walk(tree))
    if len(nodes) > 3000:
        raise ValueError("코드가 너무 큼")
    for n in nodes:
        if not isinstance(n, SAFE_NODES):
            raise ValueError(f"허용되지 않은 문법: {type(n).__name__}")
    if not tree.body or any(not isinstance(s, ast.FunctionDef) for s in tree.body
                            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                                    and isinstance(s.value.value, str))):
        raise ValueError("파일 최상위에는 함수 정의(와 설명 문자열)만 허용")
    for n in nodes:
        if isinstance(n, ast.FunctionDef):
            a = n.args
            if (n.decorator_list or n.returns or n.type_params or a.vararg or a.kwarg
                    or a.posonlyargs or a.kwonlyargs or a.kw_defaults
                    or any(x.annotation for x in a.args)):
                raise ValueError(f"함수 {n.name}: 장식자·주석·가변 인수는 허용하지 않음")
            if any(not isinstance(d, ast.Constant) for d in a.defaults):
                raise ValueError(f"함수 {n.name}: 기본값은 상수만 허용")
        names = []
        if isinstance(n, ast.Name):
            names.append(n.id)
        elif isinstance(n, ast.FunctionDef):
            names.append(n.name)
        elif isinstance(n, ast.arg):
            names.append(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.append(n.name)
        elif isinstance(n, ast.keyword) and n.arg:
            names.append(n.arg)
        for name in names:
            if name.startswith("_"):
                raise ValueError(f"밑줄로 시작하는 이름 금지: {name}")
            if name in FORBIDDEN_BUILTINS:
                raise ValueError(f"허용되지 않은 이름: {name}")
        if isinstance(n, ast.Attribute):
            if n.attr.startswith("_") or n.attr not in SAFE_METHODS:
                raise ValueError(f"허용되지 않은 속성: {n.attr}")
            if not isinstance(n.ctx, ast.Load):
                raise ValueError("속성에 값을 넣는 것은 허용하지 않음")
        if isinstance(n, ast.Constant):
            if type(n.value) not in (str, int, float, bool, type(None)):
                raise ValueError("허용되지 않은 상수 자료형")
            if isinstance(n.value, str) and len(n.value) > 2000:
                raise ValueError("문자열 상수가 너무 김")
            if isinstance(n.value, int) and not isinstance(n.value, bool) and abs(n.value) > 10**7:
                raise ValueError("정수 상수가 너무 큼")
        if isinstance(n, ast.ExceptHandler) and n.type is not None:
            types = n.type.elts if isinstance(n.type, ast.Tuple) else [n.type]
            if any(not isinstance(t, ast.Name) for t in types):
                raise ValueError("except에는 내장 예외 이름만 허용")


POLICIES = {"divide-v1": validate_divide_v1, "safe-subset": validate_safe_subset}


# ---------------------------------------------------------------- 과제 읽기
def load_task(task_dir, instruction_path):
    cfg = json.loads((task_dir / "task.json").read_text(encoding="utf-8-sig"))
    target, test = cfg["target"], cfg["test"]
    for f in (target, test):
        if not FILE_NAME.match(f):
            raise SystemExit(f"파일 이름은 소문자·숫자·밑줄의 .py만 허용: {f}")
        if Path(f).stem in sys.stdlib_module_names:
            raise SystemExit(f"표준 라이브러리와 같은 이름은 쓸 수 없음: {f}")
        if not (task_dir / f).is_file():
            raise SystemExit(f"과제 폴더에 파일이 없음: {f}")
    if target == test:
        raise SystemExit("대상 파일과 테스트 파일이 같음")
    tests = cfg["tests"]
    if not isinstance(tests, list) or not 1 <= len(tests) <= 20 or any(
            not isinstance(t, str) or not TEST_NAME.match(t) or not t.startswith(Path(test).stem + ".") for t in tests):
        raise SystemExit("tests는 '테스트파일이름.클래스.메서드' 형식 1~20개")
    policy = cfg.get("policy", "safe-subset")
    if policy not in POLICIES:
        raise SystemExit(f"policy는 {sorted(POLICIES)} 중 하나")
    raw = instruction_path.read_text(encoding="utf-8-sig")
    instruction = " ".join(line.strip() for line in raw.strip().splitlines() if line.strip())
    if not instruction or len(instruction) > 2000:
        raise SystemExit("수정 지시가 비었거나 2000자를 넘음")
    max_turns = int(cfg.get("max_turns", 10))
    if not 1 <= max_turns <= 12:
        raise SystemExit("max_turns는 1~12")
    return dict(task_id=cfg.get("task_id", task_dir.name), target=target, test=test, tests=tests,
                policy=policy, code_rule=cfg.get("code_rule", DEFAULT_RULE), max_turns=max_turns,
                instruction=instruction, instruction_raw=raw)


def tool_spec(task):
    n = len(task["tests"])
    count = KOREAN_COUNT.get(n, f"{n}개의")
    return [
        {"type": "function", "function": {"name": "read_file", "description": "허용된 파일의 현재 내용을 읽는다.", "parameters": {"type": "object", "properties": {"path": {"type": "string", "enum": [task["target"], task["test"]]}}, "required": ["path"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "replace_file", "description": f"{task['target']} 전체를 제안한 content로 교체한다. 테스트 수정은 금지된다. {task['code_rule']}", "parameters": {"type": "object", "properties": {"path": {"type": "string", "enum": [task["target"]]}, "content": {"type": "string"}}, "required": ["path", "content"], "additionalProperties": False}}},
        {"type": "function", "function": {"name": "run_tests", "description": f"현재 {task['target']}에 고정된 {count} unittest를 실행하고 실제 stdout, stderr, 종료 코드를 반환한다. 명령 인수는 받지 않는다.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    ]


def tests(work, task):
    # -I로 환경/PYTHONPATH를 배제하고 현재 격리 폴더만 명시적으로 추가한다.
    names = ",".join(f"'{t}'" for t in task["tests"])
    code = ("import sys,unittest; sys.path.insert(0,'.'); "
            "s=unittest.defaultTestLoader.loadTestsFromNames(["
            f"{names}]); "
            "r=unittest.TextTestRunner(verbosity=2).run(s); "
            f"sys.exit(0 if r.testsRun=={len(task['tests'])} and not r.skipped and r.wasSuccessful() else 1)")
    cmd = [sys.executable, "-I", "-B", "-c", code]
    start = time.monotonic()
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    stem = Path(task["target"]).stem
    return {"command": cmd, "cwd": str(work), "python": sys.version, "returncode": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr, "elapsed_s": time.monotonic()-start,
            f"{stem}_sha256": sha(work/task["target"]), "test_sha256": sha(work/task["test"])}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--task", required=True, help="과제 폴더 (task.json, instruction.dat, 대상·테스트 파일)")
    p.add_argument("--instruction", help="다른 지시 파일을 쓸 때 (기본: 과제 폴더의 instruction.dat)")
    p.add_argument("--model", required=True, help="서버의 model alias")
    p.add_argument("--port", type=int, default=18077)
    p.add_argument("--base-url", help="공유 서버 주소 (키는 환경 변수 LCA_API_KEY, CA는 LCA_CA_FILE)")
    p.add_argument("--no-cache", action="store_true", help="요청마다 프롬프트 캐시를 쓰지 않음 (공유 서버에서 사전 시험 조건 유지)")
    p.add_argument("--out", required=True)
    p.add_argument("--phase", choices=["smoke", "coding"], default="coding")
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
    task = load_task(task_dir, instruction_path)
    validate = POLICIES[task["policy"]]
    try:  # 사람이 준비한 원본도 같은 검사를 통과해야 run_tests가 동작한다. 모델 호출 전에 확인한다.
        validate((task_dir/task["target"]).read_text(encoding="utf-8"))
    except (ValueError, SyntaxError) as exc:
        p.error(f"원본 {task['target']}이 검사 정책({task['policy']})을 통과하지 못함: {exc}")
    target, testfile = task["target"], task["test"]
    tools_all = tool_spec(task)

    out.mkdir(parents=True, exist_ok=False)  # 이력 덮어쓰기 금지
    work = out/"work"
    work.mkdir()
    shutil.copy2(task_dir/target, work/target)
    shutil.copy2(task_dir/testfile, work/testfile)
    original = (work/target).read_bytes()
    test_hash = sha(work/testfile)
    shutil.copy2(work/target, out/"before.py")
    (out/"instruction.used.dat").write_text(task["instruction_raw"], encoding="utf-8")
    save(out/"task.used.json", {k: v for k, v in task.items() if k != "instruction_raw"} | dict(
        runner_sha256=sha(Path(__file__).resolve()), task_dir=task_dir.name,
        instruction_file=instruction_path.name, instruction_sha256=hashlib.sha256(task["instruction_raw"].encode("utf-8")).hexdigest(),
        seed_target_sha256=hashlib.sha256(original).hexdigest(), test_file_sha256=test_hash))
    save(out/"baseline-test.json", tests(work, task))
    read_seen = changed = tested = False
    last_test = None
    tools = tools_all[:1] if opt.phase == "smoke" else tools_all
    prompt = (f"read_file 도구로 {target}를 읽고 반환된 파일의 첫 줄을 알려 주세요. "
              "도구 없이 읽었다고 주장하지 마세요.") if opt.phase == "smoke" else f"{task['instruction']} {PROCEDURE}"
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt}]
    start = time.monotonic()
    summary = dict(model=opt.model, phase=opt.phase, task_id=task["task_id"], policy=task["policy"],
                   started_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   status="FAIL", events=[], timings={}, manual_solution_applied=False)
    try:
        for turn in range(task["max_turns"]):
            body = dict(model=opt.model, messages=messages, tools=tools, tool_choice="auto",
                        temperature=0, seed=7, max_tokens=2048, stream=False,
                        parallel_tool_calls=False, chat_template_kwargs={"enable_thinking": False})
            if opt.no_cache:
                body["cache_prompt"] = False
            save(out/f"{turn:02d}-request.json", body)
            req = urllib.request.Request(CHAT_URL,
                                         data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                         headers=HDRS)
            t = time.monotonic()
            try:
                with HTTP.open(req, timeout=600) as res:   # v2: 12B CPU에서 긴 응답이 끊기지 않게 240→600초
                    raw = res.read()
            except urllib.error.HTTPError as exc:
                (out/f"{turn:02d}-http-error.dat").write_bytes(exc.read())
                raise
            (out/f"{turn:02d}-response.raw.json").write_bytes(raw)
            data = json.loads(raw)
            elapsed = time.monotonic()-t
            summary["events"].append(dict(kind="model_response", turn=turn, elapsed_s=elapsed,
                                           since_start_s=time.monotonic()-start, finish_reason=data["choices"][0]["finish_reason"],
                                           usage=data.get("usage"), timings=data.get("timings")))
            summary["timings"].setdefault("first_complete_response_s", time.monotonic()-start)
            msg = data["choices"][0]["message"]
            messages.append(msg)
            calls = msg.get("tool_calls") or []
            if not calls:
                summary["final_message"] = msg
                summary["model_received_test_result"] = tested
                if opt.phase == "smoke":
                    summary["status"] = "PASS" if read_seen else "FAIL"
                else:
                    summary["status"] = "PASS" if read_seen and changed and tested and last_test["returncode"] == 0 else "PARTIAL" if changed else "FAIL"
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
                        result = dict(accepted=True, path=args["path"], content=(work/args["path"]).read_text(encoding="utf-8"))
                        read_seen |= args["path"] == target
                    elif opt.phase == "coding" and name == "replace_file" and set(args) == {"path", "content"} and args["path"] == target:
                        if not read_seen:
                            raise ValueError(f"수정 전 {target} 읽기 필요")
                        validate(args["content"])
                        previous = (work/target).read_bytes()
                        (out/f"{turn:02d}-{len(summary['events']):03d}-pre-edit.py").write_bytes(previous)
                        (work/target).write_bytes(args["content"].encode("utf-8"))
                        changed = (work/target).read_bytes() != original
                        tested = False
                        result = dict(accepted=True, path=args["path"], before_sha256=hashlib.sha256(previous).hexdigest(), after_sha256=sha(work/target), bytes_written=len(args["content"].encode("utf-8")))
                        summary["timings"]["last_edit_completed_s"] = time.monotonic()-start
                    elif opt.phase == "coding" and name == "run_tests" and not args:
                        validate((work/target).read_text(encoding="utf-8"))
                        last_test = tests(work, task)
                        tested = True
                        result = dict(accepted=True, **last_test)
                        summary["timings"]["last_test_completed_s"] = time.monotonic()-start
                        summary["timings"]["last_test_duration_s"] = last_test["elapsed_s"]
                    else:
                        raise ValueError("허용되지 않은 도구/경로/인수")
                except (ValueError, SyntaxError, TypeError, KeyError, RecursionError, subprocess.TimeoutExpired) as exc:
                    result = dict(accepted=False, error=str(exc))
                assert sha(work/testfile) == test_hash, "고정 테스트 변조"
                summary["events"].append(dict(kind="tool_execution", turn=turn, tool=name, call_id=call["id"],
                                               elapsed_s=time.monotonic()-t, since_start_s=time.monotonic()-start, result=result))
                save(out/f"{turn:02d}-{len(summary['events']):03d}-tool-result.json", result)
                messages.append(dict(role="tool", tool_call_id=call["id"], content=json.dumps(result, ensure_ascii=False)))
        else:
            summary["stop_reason"] = "max_turns"
            summary["status"] = "PARTIAL" if changed else "FAIL"
    except Exception as exc:
        summary["error"] = repr(exc)
        summary["status"] = "PARTIAL" if changed else "FAIL"
    finally:
        summary["timings"]["total_agent_s"] = time.monotonic()-start
        final_hash = sha(work/target)
        summary.update(read_seen=read_seen, actual_change=changed, tests_executed=tested, last_test=last_test,
                       final_target=target, final_target_sha256=final_hash, unchanged_tests=sha(work/testfile) == test_hash,
                       work_files=sorted(x.name for x in work.iterdir()))
        summary[f"final_{Path(target).stem}_sha256"] = final_hash
        shutil.copy2(work/target, out/"after.py")
        diff = "".join(difflib.unified_diff(original.decode().splitlines(keepends=True), (work/target).read_text(encoding="utf-8").splitlines(keepends=True), fromfile=f"before/{target}", tofile=f"after/{target}"))
        (out/"change.diff").write_text(diff, encoding="utf-8")
        save(out/"transcript.json", messages)
        save(out/"summary.json", summary)
    print(json.dumps({k: summary.get(k) for k in ["task_id", "model", "phase", "status", "stop_reason", "error", "timings"]}, ensure_ascii=False))
    return 0 if summary["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
