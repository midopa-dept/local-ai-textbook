"""공통 부품 — 코드 검사 정책, 예시 입출력(examples.dat) 해석, 테스트 자동 생성, 테스트 실행.

run_task.py(실행기), agent.py(시작 프로그램), make_task.py(과제 만들기)가 같은 규칙을 쓰도록 이 파일 하나에 모았다.
표준 라이브러리만 사용한다. 네트워크에 접속하지 않는다.

※ 세 프로그램은 python -I(격리 모드)로 실행되어 같은 폴더의 모듈을 import로 찾지 못한다.
  그래서 각 프로그램은 이 파일을 경로로 직접 불러온다(load_common).
"""
import ast
import builtins
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

FILE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}\.py$")
TASK_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
RESERVED = {"llama", "models", "results", "python", "__pycache__"}
EXAMPLES_FILE = "examples.dat"
MAX_EXAMPLES = 20
MAX_EXAMPLE_LINE = 500
TEST_TIMEOUT_S = 15
RESULT_MARK = "@@LCA_RESULT@@"


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_file_name(name):
    """대상 파일 이름 규칙. 문제가 있으면 이유 문자열, 없으면 None."""
    if not FILE_NAME.match(name):
        return "파일 이름은 영문 소문자로 시작하고 소문자·숫자·밑줄만 쓴 .py여야 합니다 (예: port_check.py)"
    if Path(name).stem in sys.stdlib_module_names or Path(name).stem.startswith("test"):
        return f"'{Path(name).stem}'은(는) 표준 라이브러리 또는 테스트 파일과 이름이 겹쳐 쓸 수 없습니다"
    return None


# ================================================================ 코드 검사 정책 (safe-subset)
# 허용 목록에 있는 문법·이름·속성만 통과한다. 목록에 없으면 모두 거부한다.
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
EXCEPTIONS = {"Exception", "ValueError", "TypeError", "KeyError", "IndexError", "ZeroDivisionError",
              "RuntimeError", "AssertionError"}
SAFE_BUILTINS = {
    "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "float", "int", "isinstance",
    "len", "list", "max", "min", "range", "reversed", "round", "set", "sorted", "str", "sum",
    "tuple", "zip", "True", "False", "None",
} | EXCEPTIONS
FORBIDDEN_BUILTINS = set(dir(builtins)) - SAFE_BUILTINS   # open, eval, exec, getattr, print, __import__ ...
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


POLICIES = {"safe-subset": validate_safe_subset}


def function_names(source):
    """파일 최상위 함수 이름 목록 (문법 오류면 빈 목록)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]


# ================================================================ 예시 입출력 (examples.dat)
# 한 줄 형식 (둘 중 하나):
#   함수(값, 값, ...) == 기대값
#   함수(값, 값, ...) raises 예외이름
# 값·기대값은 숫자, 문자열, True/False/None, 그리고 이것들로 만든 리스트·튜플·딕셔너리·집합만 쓸 수 있다.
# '#'으로 시작하는 줄과 빈 줄은 무시한다.
RAISES = re.compile(r"\s+raises\s+([A-Za-z_][A-Za-z0-9_]*)\s*$")
FORMAT_HELP = ("형식: 함수(값, ...) == 기대값   또는   함수(값, ...) raises 예외이름\n"
               "      값은 숫자, '문자열', True/False/None, [리스트], (튜플), {딕셔너리}만 쓸 수 있습니다.")


class ExampleError(ValueError):
    pass


def _literal(node, what):
    try:
        value = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        raise ExampleError(f"{what} 자리에는 숫자·'문자열'·True/False/None·리스트 같은 값만 쓸 수 있습니다 "
                           f"(변수·계산식·함수 호출은 안 됨): {ast.unparse(node)[:80]}")
    if isinstance(value, (complex, bytes)) or len(repr(value)) > 2000:
        raise ExampleError(f"{what} 자리의 자료형 또는 크기가 허용 범위 밖입니다 (복소수·bytes 금지, 2000자 이하)")
    return value


def parse_example_line(line, functions):
    """examples.dat 한 줄을 해석한다. 문제가 있으면 ExampleError(이유)."""
    text = line.strip()
    if len(text) > MAX_EXAMPLE_LINE:
        raise ExampleError(f"한 줄이 너무 깁니다({len(text)}자, 최대 {MAX_EXAMPLE_LINE}자)")
    m = RAISES.search(text)
    expr_text = text[:m.start()] if m else text
    try:
        expr = ast.parse(expr_text, mode="eval").body
    except SyntaxError:
        raise ExampleError("문법을 읽을 수 없습니다. " + FORMAT_HELP)
    if m:
        exc = m.group(1)
        if exc not in EXCEPTIONS:
            raise ExampleError(f"예외 이름은 {', '.join(sorted(EXCEPTIONS))} 중 하나여야 합니다: {exc}")
        call, kind, expect = expr, "raises", exc
    else:
        if not (isinstance(expr, ast.Compare) and len(expr.ops) == 1 and isinstance(expr.ops[0], ast.Eq)):
            raise ExampleError("'== 기대값' 또는 'raises 예외이름'이 없습니다. " + FORMAT_HELP)
        call, kind = expr.left, "eq"
        expect = _literal(expr.comparators[0], "기대값")
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
        raise ExampleError("왼쪽은 '함수이름(값, ...)' 모양의 호출 하나여야 합니다. " + FORMAT_HELP)
    func = call.func.id
    if func not in functions or func.startswith("_"):
        raise ExampleError(f"고칠 파일에 없는 함수입니다: {func} (있는 함수: {', '.join(functions) or '없음'})")
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        raise ExampleError("*나 **를 쓴 인자는 허용하지 않습니다")
    args = [_literal(a, "인자") for a in call.args]
    kwargs = {}
    for k in call.keywords:
        if k.arg.startswith("_") or k.arg in kwargs:
            raise ExampleError(f"키워드 인자 이름 오류: {k.arg}")
        kwargs[k.arg] = _literal(k.value, "인자")
    shown = ", ".join([repr(a) for a in args] + [f"{k}={v!r}" for k, v in kwargs.items()])
    canonical = f"{func}({shown}) == {expect!r}" if kind == "eq" else f"{func}({shown}) raises {expect}"
    return dict(func=func, args=args, kwargs=kwargs, kind=kind, expect=expect, text=canonical)


def parse_examples_text(raw, functions):
    """examples.dat 전체를 해석한다. (예시 목록, [(줄 번호, 이유), ...])"""
    examples, errors = [], []
    for no, line in enumerate(raw.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            ex = parse_example_line(line, functions)
        except ExampleError as exc:
            errors.append((no, str(exc)))
            continue
        ex["line_no"] = no
        examples.append(ex)
    if not examples and not errors:
        errors.append((0, "예시가 하나도 없습니다"))
    if len(examples) > MAX_EXAMPLES:
        errors.append((0, f"예시는 최대 {MAX_EXAMPLES}개입니다 (지금 {len(examples)}개)"))
    return examples, errors


def test_file_for(target):
    return f"test_{Path(target).stem}.py"


def test_names_for(target, examples):
    stem = Path(test_file_for(target)).stem
    return [f"{stem}.ExampleTests.test_ex{i:02d}" for i in range(1, len(examples) + 1)]


def generate_test_source(target, examples):
    """예시 목록으로 unittest 파일 내용을 만든다.

    - 값은 해석한 값의 repr로 다시 써 넣는다(examples.dat 원문을 코드에 그대로 붙이지 않는다).
    - 대상 함수가 예외를 내면 'error'가 아니라 'failure'로 기록되게 감싼다.
      그래서 결과의 error는 '테스트 자체가 깨진 경우'만 뜻한다(빨강 확인에서 구분).
    - 기대값이 True/False/None이면 assertIs(1과 True를 같다고 보지 않음), 실수면 assertAlmostEqual을 쓴다.
    """
    stem = Path(target).stem
    funcs = sorted({e["func"] for e in examples})
    out = ["# 자동 생성 파일 — examples.dat에서 만들었습니다. 고치지 마세요(고쳐도 실행할 때 다시 만듭니다).",
           "import unittest",
           f"from {stem} import {', '.join(funcs)}",
           "", "",
           "class ExampleTests(unittest.TestCase):"]
    for i, e in enumerate(examples, 1):
        call = f"{e['func']}({', '.join([repr(a) for a in e['args']] + [f'{k}={v!r}' for k, v in e['kwargs'].items()])})"
        out += ["", f"    def test_ex{i:02d}(self):", f"        # 예시 {i}: {e['text']!r}"]
        if e["kind"] == "eq":
            exp = e["expect"]
            if exp is None or isinstance(exp, bool):
                check = f"self.assertIs(result, {exp!r}, {('예시 %d: ' % i + e['text'])!r})"
            elif isinstance(exp, float):
                check = f"self.assertAlmostEqual(result, {exp!r}, 7, {('예시 %d: ' % i + e['text'])!r})"
            else:
                check = f"self.assertEqual(result, {exp!r}, {('예시 %d: ' % i + e['text'])!r})"
            out += ["        try:",
                    f"            result = {call}",
                    "        except Exception as exc:",
                    "            self.fail(f'예외가 발생함: {type(exc).__name__}: {exc}')",
                    f"        {check}"]
        else:
            exc = e["expect"]
            out += ["        try:",
                    f"            {call}",
                    f"        except {exc}:",
                    "            return",
                    "        except Exception as exc:",
                    f"            self.fail(f'{exc} 대신 {{type(exc).__name__}} 발생: {{exc}}')",
                    f"        self.fail({(exc + ' 예외가 발생하지 않음')!r})"]
    out += ["", "", 'if __name__ == "__main__":', "    unittest.main(verbosity=2)", ""]
    return "\n".join(out)


# ================================================================ 테스트 실행
def run_unittests(work, test_names, timeout=TEST_TIMEOUT_S):
    """작업 폴더에서 지정한 unittest를 별도 프로세스로 실행한다.

    -I로 환경 변수·사용자 패키지를 배제하고 작업 폴더만 경로에 넣는다.
    실행이 끝나면 자식 프로세스가 마지막 줄에 결과 개수(실패·오류 구분)를 표시해 준다.
    (모델이 쓴 코드는 print를 쓸 수 없으므로 이 표시를 흉내 낼 수 없다.)
    """
    names = ",".join(repr(t) for t in test_names)
    code = ("import sys,unittest,json; sys.path.insert(0,'.'); "
            f"s=unittest.defaultTestLoader.loadTestsFromNames([{names}]); "
            "r=unittest.TextTestRunner(verbosity=2).run(s); "
            f"print({RESULT_MARK!r}+json.dumps(dict(run=r.testsRun,failures=[t.id() for t,_ in r.failures],"
            "errors=[t.id() for t,_ in r.errors],skipped=len(r.skipped)))); "
            f"sys.exit(0 if r.testsRun=={len(test_names)} and not r.skipped and r.wasSuccessful() else 1)")
    cmd = [sys.executable, "-I", "-B", "-c", code]
    start = time.monotonic()
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout)
    counts = None
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith(RESULT_MARK):
            try:
                counts = json.loads(line[len(RESULT_MARK):])
            except ValueError:
                pass
            break
    return {"command": cmd, "cwd": str(work), "python": sys.version, "returncode": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr, "elapsed_s": time.monotonic() - start, "counts": counts}


def passed(result, n):
    c = (result or {}).get("counts")
    return bool(c) and result["returncode"] == 0 and c["run"] == n and not c["failures"] \
        and not c["errors"] and not c["skipped"]


def red_check(result, n):
    """수정 전 원본에 테스트를 돌린 결과로 '빨강 확인'을 판정한다. (정상 여부, 설명)

    정상: 테스트가 모두 불러와져 실행됐고, 오류(error) 없이 실패(failure)가 1건 이상.
    - 실패 0건  → 이 예시로는 고쳐야 할 점이 드러나지 않음
    - 오류 있음 → 테스트 자체가 깨짐(불러오기 실패 등). 실패로 세지 않는다.
    """
    c = (result or {}).get("counts")
    if c is None:
        return False, "테스트 결과를 읽지 못함 (실행이 비정상 종료됨)"
    if c["run"] != n or any("_FailedTest" in e for e in c["errors"]):
        return False, f"테스트를 제대로 불러오지 못함 (실행 {c['run']}/{n}건)"
    if c["errors"]:
        return False, f"테스트 자체가 깨짐 (오류 {len(c['errors'])}건) — 오류는 실패로 세지 않습니다"
    if not c["failures"]:
        return False, f"원본 코드가 예시 {n}개를 모두 통과함 → 고쳐야 할 점이 드러나지 않습니다"
    return True, f"원본에서 실패 {len(c['failures'])}/{n}건 → 정상 (고쳐야 할 점이 예시로 드러남)"


# ================================================================ 장비 확인 (시작 프로그램용)
# 컴퓨터마다(Xeon 128GB / i7 16GB / RTX 4070) 알맞은 설정을 고르려고 CPU·메모리·GPU를 읽는다.
# 읽기만 하며, 실패하면 '알 수 없음'으로 두고 안전한 기본값을 쓴다.
GB = 1024 ** 3


def _run_text(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _windows_memory():
    import ctypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None, None
    return st.ullTotalPhys, st.ullAvailPhys


def _count_cpu_records(raw):
    """GetLogicalProcessorInformationEx가 채운 바이트를 훑어 코어(Relationship 0)·패키지(3) 항목 수를 센다.
    각 항목은 [Relationship(4바이트), Size(4바이트), 내용...]이고 길이가 제각각이라 Size만큼씩 건너뛴다."""
    import struct
    cores = sockets = 0
    off = 0
    while off + 8 <= len(raw):
        rel, size = struct.unpack_from("<II", raw, off)
        if size < 8:
            break
        if rel == 0:
            cores += 1
        elif rel == 3:
            sockets += 1
        off += size
    return cores, sockets


def _windows_cores():
    """물리 코어 수와 소켓 수를 Windows API로 직접 센다 (기관 환경에서 PowerShell을 쓸 수 없음).
    GetLogicalProcessorInformationEx는 모든 프로세서 그룹(논리 64개 초과 장비)을 포함한다. 안 되면 옛 함수로 센다."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        fn = k32.GetLogicalProcessorInformationEx
        fn.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
        fn.restype = wintypes.BOOL
        need = wintypes.DWORD(0)
        fn(0xFFFF, None, ctypes.byref(need))          # 0xFFFF = RelationAll, 먼저 필요한 크기를 묻는다
        if need.value:
            buf = ctypes.create_string_buffer(need.value)
            if fn(0xFFFF, buf, ctypes.byref(need)):
                cores, sockets = _count_cpu_records(buf.raw[:need.value])
                if cores:
                    return cores, sockets or None
    except AttributeError:
        pass

    class SLPI(ctypes.Structure):                      # 옛 함수: 현재 프로세서 그룹(논리 64개까지)만 보임
        _fields_ = [("ProcessorMask", ctypes.c_size_t), ("Relationship", ctypes.c_int),
                    ("Reserved", ctypes.c_ulonglong * 2)]
    old = k32.GetLogicalProcessorInformation
    old.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    old.restype = wintypes.BOOL
    need = wintypes.DWORD(0)
    old(None, ctypes.byref(need))
    if not need.value:
        raise OSError("GetLogicalProcessorInformation 크기 조회 실패")
    buf = (SLPI * (need.value // ctypes.sizeof(SLPI)))()
    if not old(buf, ctypes.byref(need)):
        raise OSError("GetLogicalProcessorInformation 실패")
    cores = sum(1 for e in buf if e.Relationship == 0)
    sockets = sum(1 for e in buf if e.Relationship == 3)
    if not cores:
        raise ValueError("코어 수 0")
    return cores, sockets or None


def _windows_cpu_name():
    """CPU 이름: 레지스트리(읽기만)의 ProcessorNameString → 없으면 환경변수 PROCESSOR_IDENTIFIER."""
    import os
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            name = " ".join(str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).split())
            if name:
                return name
    except (OSError, ImportError):
        pass
    return os.environ.get("PROCESSOR_IDENTIFIER") or None


def machine_info():
    """CPU 이름, 물리·논리 코어 수, RAM(전체·여유), NVIDIA GPU(nvidia-smi 기준)."""
    import os
    import platform
    import shutil
    info = dict(cpu_name=None, sockets=None, physical_cores=None, logical_cores=os.cpu_count(),
                ram_total=None, ram_free=None, nvidia=[])
    if os.name == "nt":
        # 기관 환경에서 PowerShell을 쓸 수 없으므로 Windows API·레지스트리로 직접 읽는다.
        try:
            info["physical_cores"], info["sockets"] = _windows_cores()
        except (OSError, AttributeError, ValueError):
            pass
        info["cpu_name"] = _windows_cpu_name() or platform.processor() or None
        try:
            info["ram_total"], info["ram_free"] = _windows_memory()
        except (OSError, AttributeError, ValueError):
            pass
    else:
        try:
            text = Path("/proc/cpuinfo").read_text()
            pairs, names, sockets, cur = set(), [], set(), {}
            for block in text.split("\n\n"):
                cur = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
                cur = {k.strip(): v.strip() for k, v in cur.items()}
                if "model name" in cur:
                    names.append(cur["model name"])
                if "physical id" in cur and "core id" in cur:
                    pairs.add((cur["physical id"], cur["core id"]))
                    sockets.add(cur["physical id"])
            info.update(cpu_name=names[0] if names else platform.processor() or None,
                        physical_cores=len(pairs) or None, sockets=len(sockets) or None)
            mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
            info["ram_total"] = int(mem["MemTotal"].split()[0]) * 1024
            info["ram_free"] = int(mem["MemAvailable"].split()[0]) * 1024
        except (OSError, KeyError, ValueError, IndexError):
            pass
    smi = shutil.which("nvidia-smi")
    if smi:
        out = _run_text([smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"])
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
                info["nvidia"].append(dict(name=parts[0], total=int(parts[1]) * 1024 ** 2, free=int(parts[2]) * 1024 ** 2))
    return info


CUDA_LINE = re.compile(r"^\s*(CUDA\d+)\s*:\s*(.+?)\s*\(\s*(\d+)\s*MiB\s*,\s*(\d+)\s*MiB\s+free\s*\)", re.M)


def parse_devices(text):
    """llama-server --list-devices 출력에서 CUDA 장치(이름, 전체·여유 VRAM)를 읽는다."""
    found = [dict(id=m.group(1), name=m.group(2), total=int(m.group(3)) * 1024 ** 2, free=int(m.group(4)) * 1024 ** 2)
             for m in CUDA_LINE.finditer(text or "")]
    if not found and "CUDA0" in (text or ""):
        found = [dict(id="CUDA0", name="(이름 읽기 실패)", total=None, free=None)]
    return found


def choose_threads(info, override_text=None):
    """스레드 수와 그 이유. threads.dat 값은 이 컴퓨터의 논리 코어 수 이하일 때만 쓴다."""
    logical = info.get("logical_cores") or 8
    if override_text is not None:
        v = override_text.strip()
        if v.isdigit() and 1 <= int(v) <= logical:
            return int(v), "threads.dat에 적은 값"
        note = (f"threads.dat 값 {v[:10]!r}이(가) 이 컴퓨터의 논리 코어 {logical}개를 넘거나 숫자가 아니라 무시함 → ")
    else:
        note = ""
    if info.get("physical_cores"):
        return info["physical_cores"], note + f"자동: 물리 코어 수 (논리 {logical}개)"
    return max(1, logical // 2), note + f"자동: 논리 코어 {logical}개의 절반 (물리 코어 수를 읽지 못함)"


def model_fit(file_size, available):
    """모델 파일 크기와 쓸 수 있는 메모리로 대략적인 적합도를 판단한다. ('✓'|'△'|'✗'|'?', 필요 GB 추정)

    필요량 ≈ 파일 크기 × 1.1 + 0.8GB (대화 길이 8192의 KV 캐시와 계산 버퍼 몫). 정확한 값이 아니라 안내용이다.
    """
    need = file_size * 1.1 + 0.8 * GB
    if not available:
        return "?", need
    if need <= available * 0.85:
        return "✓", need
    if need <= available:
        return "△", need
    return "✗", need


FIT_TEXT = {"✓": "여유", "△": "빠듯함 — 다른 프로그램을 닫으세요", "✗": "메모리 부족 — 로드 실패 또는 매우 느림", "?": "확인 불가"}


# ================================================================ 퀴즈 모드: 코드 검사 정책 (algo-v1)
# 빈 파일에서 작성하는 stdin/stdout 풀이 프로그램용. safe-subset보다 넓지만 여전히 '허용 목록' 방식이다.
# - 허용 import: 아래 ALGO_MODULES의 모듈과, 그 모듈에서 허용한 이름만
# - 속성(점 뒤 이름)도 허용 목록에 있는 것만. 밑줄로 시작하는 속성은 전부 거부(__class__ 등 우회 차단)
#   ※ 허용 목록 방식이어야 하는 이유: gi_frame.f_globals 같은 밑줄 없는 속성으로도 내부에 닿을 수 있다
# - 이 검사는 '명백한 시도를 일찍 걸러 화면에 이유를 보여 주는' 장치다. 실제 방어선은 격리 실행(run_program)이다.
ALGO_MODULES = {
    "sys": {"stdin", "stdout", "setrecursionlimit", "maxsize"},
    "math": {"acos", "acosh", "asin", "asinh", "atan", "atan2", "atanh", "cbrt", "ceil", "comb", "copysign", "cos",
             "cosh", "degrees", "dist", "e", "erf", "erfc", "exp", "exp2", "expm1", "fabs", "factorial", "floor",
             "fmod", "frexp", "fsum", "gamma", "gcd", "hypot", "inf", "isclose", "isfinite", "isinf", "isnan",
             "isqrt", "lcm", "ldexp", "lgamma", "log", "log10", "log1p", "log2", "modf", "nan", "nextafter", "perm",
             "pi", "pow", "prod", "radians", "remainder", "sin", "sinh", "sqrt", "sumprod", "tan", "tanh", "tau",
             "trunc", "ulp"},
    "collections": {"deque", "Counter", "defaultdict", "OrderedDict"},
    "heapq": {"heappush", "heappop", "heapify", "heappushpop", "heapreplace", "nlargest", "nsmallest", "merge"},
    "bisect": {"bisect", "bisect_left", "bisect_right", "insort", "insort_left", "insort_right"},
    "itertools": {"accumulate", "batched", "chain", "combinations", "combinations_with_replacement", "compress",
                  "count", "cycle", "dropwhile", "filterfalse", "groupby", "islice", "pairwise", "permutations",
                  "product", "repeat", "starmap", "takewhile", "zip_longest", "from_iterable"},
    "functools": {"lru_cache", "cache", "reduce", "cmp_to_key"},
    "string": {"ascii_lowercase", "ascii_uppercase", "ascii_letters", "digits", "hexdigits", "octdigits",
               "punctuation", "whitespace", "printable"},
}
ALGO_METHODS = SAFE_METHODS | {
    # str
    "isnumeric", "isdecimal", "title", "capitalize", "swapcase", "center", "ljust", "rjust", "casefold",
    "removeprefix", "removesuffix", "maketrans", "translate", "expandtabs",
    # list / dict / set
    "reverse", "popitem", "fromkeys", "symmetric_difference", "isdisjoint", "intersection_update",
    "difference_update", "symmetric_difference_update",
    # deque / Counter
    "appendleft", "popleft", "extendleft", "rotate", "maxlen", "most_common", "elements", "subtract", "total",
    # 숫자
    "bit_length", "bit_count", "is_integer", "real", "imag", "numerator", "denominator",
    # 표준 입출력 (sys.stdin.read() 등)
    "read", "readline", "readlines", "buffer", "write", "flush", "decode",
}
ALGO_ATTRS = ALGO_METHODS | set().union(*ALGO_MODULES.values())
ALGO_BUILTINS = SAFE_BUILTINS | {
    "print", "input", "map", "filter", "iter", "next", "chr", "ord", "bin", "hex", "oct", "pow", "frozenset",
    "slice", "hash", "StopIteration", "EOFError", "OverflowError", "RecursionError", "MemoryError",
    "NotImplementedError", "ArithmeticError", "LookupError",
}
ALGO_FORBIDDEN = set(dir(builtins)) - ALGO_BUILTINS     # open, eval, exec, compile, getattr, vars, type, __import__ ...
ALGO_NODES = SAFE_NODES + (
    ast.Import, ast.ImportFrom, ast.alias, ast.Lambda, ast.Pow, ast.Starred, ast.Global, ast.Nonlocal,
    ast.NamedExpr, ast.Delete, ast.Del, ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift,
)
CACHE_DECORATORS = {"lru_cache", "cache"}


def _decorator_ok(d):
    target = d.func if isinstance(d, ast.Call) else d
    name = target.attr if isinstance(target, ast.Attribute) else target.id if isinstance(target, ast.Name) else None
    if name not in CACHE_DECORATORS:
        return False
    if isinstance(target, ast.Attribute) and not (isinstance(target.value, ast.Name) and target.value.id == "functools"):
        return False
    if isinstance(d, ast.Call):
        return not d.keywords and all(isinstance(a, ast.Constant) for a in d.args)
    return True


def validate_algo(content):
    if not isinstance(content, str) or len(content.encode("utf-8")) > 32768:
        raise ValueError("content 크기 또는 자료형 거부 (최대 32KB)")
    if not content.strip():
        raise ValueError("빈 프로그램")
    tree = ast.parse(content)
    nodes = list(ast.walk(tree))
    if len(nodes) > 6000:
        raise ValueError("코드가 너무 큼")
    for n in nodes:
        if not isinstance(n, ALGO_NODES):
            raise ValueError(f"허용되지 않은 문법: {type(n).__name__}")
    for n in nodes:
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name not in ALGO_MODULES:
                    raise ValueError(f"허용되지 않은 import: {a.name} (허용: {', '.join(sorted(ALGO_MODULES))})")
        if isinstance(n, ast.ImportFrom):
            if n.level or n.module not in ALGO_MODULES:
                raise ValueError(f"허용되지 않은 import: from {n.module or '.'}")
            for a in n.names:
                if a.name == "*" or a.name not in ALGO_MODULES[n.module]:
                    raise ValueError(f"from {n.module} import {a.name}: 허용되지 않은 이름")
        if isinstance(n, (ast.FunctionDef, ast.Lambda)):
            a = n.args
            if any(x.annotation for x in a.args + a.kwonlyargs + a.posonlyargs) or (a.vararg and a.vararg.annotation) \
                    or (a.kwarg and a.kwarg.annotation):
                raise ValueError("타입 주석은 허용하지 않음")
            if any(not isinstance(d, ast.Constant) for d in a.defaults + [k for k in a.kw_defaults if k is not None]):
                raise ValueError("기본값은 상수만 허용")
        if isinstance(n, ast.FunctionDef):
            if n.returns or n.type_params:
                raise ValueError(f"함수 {n.name}: 반환 주석·타입 매개변수는 허용하지 않음")
            for d in n.decorator_list:
                if not _decorator_ok(d):
                    raise ValueError(f"함수 {n.name}: 장식자는 lru_cache·cache만 허용")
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
        elif isinstance(n, ast.alias):
            names.append(n.asname or n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            names.extend(n.names)
        for name in names:
            if name.startswith("_") and name != "_":
                raise ValueError(f"밑줄로 시작하는 이름 금지: {name}")
            if name in ALGO_FORBIDDEN:
                raise ValueError(f"허용되지 않은 이름: {name}")
        if isinstance(n, ast.Attribute):
            if n.attr.startswith("_") or n.attr not in ALGO_ATTRS:
                raise ValueError(f"허용되지 않은 속성: {n.attr}")
            if not isinstance(n.ctx, ast.Load):
                raise ValueError("속성에 값을 넣는 것은 허용하지 않음")
        if isinstance(n, ast.Constant):
            if type(n.value) not in (str, bytes, int, float, bool, type(None)):
                raise ValueError("허용되지 않은 상수 자료형")
            if isinstance(n.value, (str, bytes)) and len(n.value) > 2000:
                raise ValueError("문자열 상수가 너무 김")
            if isinstance(n.value, int) and not isinstance(n.value, bool) and abs(n.value) > 10**18:
                raise ValueError("정수 상수가 너무 큼 (10^18 이하)")
        if isinstance(n, ast.ExceptHandler) and n.type is not None:
            types = n.type.elts if isinstance(n.type, ast.Tuple) else [n.type]
            if any(not isinstance(t, ast.Name) for t in types):
                raise ValueError("except에는 내장 예외 이름만 허용")


POLICIES["algo-v1"] = validate_algo


# ================================================================ 퀴즈·대화형 기본 정책 (algo-v2, 완화)
# algo-v1이 정상 풀이를 자주 막던 것을 허용한다: with·class·yield·타입 주석·장식자, re·time 등 표준 모듈,
# if __name__ == "__main__":, 밑줄 하나로 시작하는 이름(_memo, self._x), 큰 정수 상수.
# 계속 막는 것: 위험한 내장(open·eval·exec·getattr ...), 목록 밖 모듈, 모듈의 밑줄 속성(random._os 등),
# 던더(__x__) 이름·속성(아래 특수 메서드 제외), frame·code·모듈 탈출 속성, '__'가 든 문자열 상수, async.
# algo-v1과 마찬가지로 명백한 시도를 일찍 거르는 장치이며, 실제 방어선은 격리 실행(run_program)이다.
ALGO2_OPEN_MODULES = {
    "math", "cmath", "collections", "heapq", "bisect", "itertools", "functools", "string", "re", "time",
    "decimal", "fractions", "operator", "copy", "array", "random", "statistics", "typing", "dataclasses",
    "enum", "datetime", "calendar", "textwrap", "unicodedata", "json",
}
ALGO2_SYS = ALGO_MODULES["sys"] | {"set_int_max_str_digits"}
ALGO2_DUNDER_OK = {
    "__name__", "__init__", "__post_init__", "__repr__", "__str__", "__eq__", "__ne__", "__lt__", "__le__",
    "__gt__", "__ge__", "__hash__", "__len__", "__iter__", "__next__", "__getitem__", "__setitem__",
    "__contains__", "__bool__", "__add__", "__sub__", "__mul__", "__call__",
}
ALGO2_BAD_ATTRS = {
    "gi_frame", "gi_code", "gi_yieldfrom", "cr_frame", "cr_code", "cr_await", "ag_frame", "ag_code",
    "f_globals", "f_locals", "f_builtins", "f_back", "f_code", "tb_frame", "tb_next", "co_code", "co_consts",
    "func_globals", "func_code", "mro", "modules", "meta_path", "path", "loader", "spec",
    "os", "sys", "subprocess", "builtins", "importlib", "socket", "shutil", "io", "pathlib", "ctypes", "nt",
    "posix", "system", "popen",
}
# 문자열로 속성을 따라가거나 문자열을 코드로 평가하는 도구 (런타임에 '__class__'를 조립해 우회하는 통로)
ALGO2_ESCAPE = {"attrgetter", "methodcaller", "Formatter", "get_field", "get_type_hints", "ForwardRef",
                "evaluate_forward_ref", "getmembers", "currentframe", "make_dataclass"}
# 모듈 속성으로 다른 모듈에 닿는 경로(dataclasses.inspect, typing.sys ...): 허용 모듈 밖의 표준 모듈 이름은 속성으로도 거부
# (readline은 모듈 이름이지만 sys.stdin.readline 메서드이기도 해서 뺀다)
ALGO2_BAD_ATTRS |= ALGO2_ESCAPE | (set(getattr(sys, "stdlib_module_names", ())) - ALGO2_OPEN_MODULES - {"readline"})
ALGO2_FORBIDDEN = {
    "open", "eval", "exec", "compile", "getattr", "setattr", "delattr", "vars", "globals", "locals", "dir",
    "__import__", "breakpoint", "help", "exit", "quit", "memoryview", "copyright", "credits", "license",
} | ALGO2_ESCAPE
ALGO2_BAD_NODES = (ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith, ast.Await)


def _algo2_module_ok(name):
    return name == "sys" or name.split(".")[0] in ALGO2_OPEN_MODULES


def validate_algo_v2(content):
    if not isinstance(content, str) or len(content.encode("utf-8")) > 65536:
        raise ValueError("content 크기 또는 자료형 거부 (최대 64KB)")
    if not content.strip():
        raise ValueError("빈 프로그램")
    tree = ast.parse(content)
    nodes = list(ast.walk(tree))
    if len(nodes) > 20000:
        raise ValueError("코드가 너무 큼")
    modules = set()
    for n in nodes:
        if isinstance(n, ast.Import):
            for a in n.names:
                if not _algo2_module_ok(a.name):
                    raise ValueError(f"허용되지 않은 import: {a.name} (허용: sys, {', '.join(sorted(ALGO2_OPEN_MODULES))})")
                modules.add(a.asname or a.name.split(".")[0])
        if isinstance(n, ast.ImportFrom):
            if n.level or not n.module or not _algo2_module_ok(n.module):
                raise ValueError(f"허용되지 않은 import: from {n.module or '.'}")
            for a in n.names:
                if a.name == "*" or a.name.startswith("_") or (n.module == "sys" and a.name not in ALGO2_SYS):
                    raise ValueError(f"from {n.module} import {a.name}: 허용되지 않은 이름")
    for n in nodes:
        if isinstance(n, ALGO2_BAD_NODES):
            raise ValueError(f"허용되지 않은 문법: {type(n).__name__}")
        names = []
        if isinstance(n, ast.Name):
            names.append(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            names.append(n.name)
        elif isinstance(n, ast.arg):
            names.append(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.append(n.name)
        elif isinstance(n, ast.keyword) and n.arg:
            names.append(n.arg)
        elif isinstance(n, ast.alias):
            names.append(n.asname or n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            names.extend(n.names)
        for name in names:
            if name.startswith("__") and name not in ALGO2_DUNDER_OK:
                raise ValueError(f"던더 이름 금지: {name}")
            if name in ALGO2_FORBIDDEN:
                raise ValueError(f"허용되지 않은 이름: {name}")
        if isinstance(n, ast.Attribute):
            on_module = isinstance(n.value, ast.Name) and n.value.id in modules
            if n.attr.startswith("__") and n.attr not in ALGO2_DUNDER_OK:
                raise ValueError(f"허용되지 않은 속성: {n.attr}")
            if n.attr in ALGO2_BAD_ATTRS or (on_module and n.attr.startswith("_")):
                raise ValueError(f"허용되지 않은 속성: {n.attr}")
            if on_module and n.value.id == "sys" and n.attr not in ALGO2_SYS:
                raise ValueError(f"허용되지 않은 속성: sys.{n.attr}")
        if isinstance(n, ast.Constant):
            if isinstance(n.value, (str, bytes)):
                s = n.value if isinstance(n.value, str) else n.value.decode("latin-1")
                if len(s) > 20000:
                    raise ValueError("문자열 상수가 너무 김")
                if "__" in s and s != "__main__":
                    raise ValueError("'__'가 든 문자열 상수는 허용하지 않음")
            elif isinstance(n.value, int) and not isinstance(n.value, bool) and abs(n.value) > 10**100:
                raise ValueError("정수 상수가 너무 큼 (10^100 이하)")


POLICIES["algo-v2"] = validate_algo_v2
PAIR_POLICY = "algo-v2"         # 대화형 모드 기본. 퀴즈는 문제 파일 설정 '엄격=1'이면 algo-v1


def quiz_policy(settings):
    return "algo-v1" if settings.get("엄격") else "algo-v2"


def parse_tool_args(raw):
    """모델이 보낸 도구 인수(JSON 문자열) → dict. 깨진 JSON은 원인을 알기 쉽게 알린다."""
    try:
        args = json.loads(raw, strict=False)      # 문자열 안의 날 줄바꿈·탭은 받아 준다
    except json.JSONDecodeError as exc:
        raise ValueError(f"도구 인수 JSON이 깨졌습니다({exc}). 응답이 최대 길이에서 잘렸을 수 있으니 "
                         "코드를 더 짧게 나누어 다시 보내세요") from None
    if not isinstance(args, dict):
        raise ValueError("인수는 객체여야 함")
    return args


def algo_warnings(content, examples):
    """저장은 허용하되 사람이 눈여겨볼 점: 예제 답을 코드에 박아 넣었는지, 오류를 삼키는지."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    warns = []
    consts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    for i, ex in enumerate(examples, 1):
        out, inp = ex["output"].strip(), ex["input"].strip()
        if len(out) >= 2 and any(out in c for c in consts):
            warns.append(f"예제 {i}의 출력이 코드 안에 문자열로 들어 있음 (예제만 맞추는 하드코딩 의심)")
        if len(inp) >= 3 and any(inp == c.strip() for c in consts):
            warns.append(f"예제 {i}의 입력이 코드 안에 문자열로 들어 있음 (예제만 맞추는 하드코딩 의심)")
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler):
            broad = n.type is None or (isinstance(n.type, ast.Name) and n.type.id == "Exception")
            if broad:
                warns.append(f"{n.lineno}번째 줄: 모든 오류를 잡는 except — 런타임 에러를 그럴듯한 출력으로 덮을 수 있음")
    return warns


# ================================================================ 퀴즈 모드: 격리 실행
# 풀이 프로그램을 '별도 프로세스'로, 매번 새로 만든 빈 폴더에서, 제한을 걸어 실행한다.
#   -I -B -S : 환경 변수·사용자 패키지·site 설정을 무시 (작업 폴더에 몰래 둔 모듈로 실행 환경을 바꾸지 못함)
#   시간 제한 : 넘으면 강제 종료 → 시간 초과
#   출력 상한 : 16MB를 넘으면 강제 종료 → 출력 초과 (출력 폭주로 실행기가 멈추지 않게)
#   메모리 제한: Windows는 Job Object(프로세스 메모리 상한, 자식 프로세스 금지), Linux는 setrlimit
OUT_CAP = 16 * 1024 * 1024   # 정답 출력이 큰 문제(20만 줄 등)도 담을 수 있게. 이보다 크면 출력 폭주로 본다
STARTUP_GRACE_S = 0.5      # 파이썬 시작 시간 여유
VERDICTS = ("정답", "오답", "시간 초과", "런타임 에러", "출력 초과", "메모리 초과")


def _win_job(mem_bytes):
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                      "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise OSError("CreateJobObject 실패")
    info = EXTENDED()
    # PROCESS_MEMORY(0x100) | ACTIVE_PROCESS(0x8) | KILL_ON_JOB_CLOSE(0x2000) | DIE_ON_UNHANDLED_EXCEPTION(0x400)
    info.BasicLimitInformation.LimitFlags = 0x100 | 0x8 | 0x2000 | 0x400
    info.BasicLimitInformation.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = mem_bytes
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        k32.CloseHandle(job)
        raise OSError("SetInformationJobObject 실패")

    def assign(proc):
        if not k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):
            raise OSError("AssignProcessToJobObject 실패")

    def peak():
        q = EXTENDED()
        if k32.QueryInformationJobObject(job, 9, ctypes.byref(q), ctypes.sizeof(q), None):
            return int(q.PeakProcessMemoryUsed)
        return None

    def close():
        k32.CloseHandle(job)
    return assign, peak, close


def run_program(solution, stdin_text, time_limit, mem_mb, sandbox):
    """풀이 한 번 실행. 결과: dict(kind=ok|timeout|output_limit|crash, returncode, stdout, stderr, elapsed_s, ...)"""
    import os
    import threading
    sandbox.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(solution, sandbox / "solution.py")
    cmd = [sys.executable, "-I", "-B", "-S", "-X", "utf8", "solution.py"]
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}   # 최소 환경 변수만 넘긴다
    mem_bytes = int(mem_mb) * 1024 * 1024
    limit_note, job = None, None
    kwargs = {}
    if os.name == "nt":
        try:
            job = _win_job(mem_bytes)
        except (OSError, AttributeError, ValueError) as exc:
            limit_note = f"메모리 제한 미적용: {exc}"
    else:
        def limit():
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (mem_bytes + 256 * 1024 * 1024,) * 2)   # 인터프리터 기본 몫 여유
        kwargs["preexec_fn"] = limit
    data = stdin_text if stdin_text.endswith("\n") or not stdin_text else stdin_text + "\n"
    start = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=sandbox, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, **kwargs)
    if job:
        try:
            job[0](proc)
        except OSError as exc:
            limit_note = f"메모리 제한 미적용: {exc}"
    out, err, over = bytearray(), bytearray(), threading.Event()

    def pump(stream, buf, cap):
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            if len(buf) < cap:
                buf.extend(chunk[:cap - len(buf)])
            if len(buf) >= cap and stream is proc.stdout:
                over.set()
                try:
                    proc.kill()
                except OSError:
                    pass

    def feed():
        try:
            proc.stdin.write(data.encode("utf-8"))
            proc.stdin.close()
        except OSError:
            pass
    ts = [threading.Thread(target=pump, args=(proc.stdout, out, OUT_CAP), daemon=True),
          threading.Thread(target=pump, args=(proc.stderr, err, 64 * 1024), daemon=True),
          threading.Thread(target=feed, daemon=True)]
    for t in ts:
        t.start()
    kind = "ok"
    try:
        proc.wait(timeout=float(time_limit) + STARTUP_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        kind = "timeout"
    elapsed = time.monotonic() - start
    for t in ts:
        t.join(timeout=2)
    peak = None
    if job:
        try:
            peak = job[1]()
        finally:
            job[2]()
    if over.is_set():
        kind = "output_limit"
    elif kind == "ok" and proc.returncode != 0:
        kind = "crash"
    return dict(kind=kind, returncode=proc.returncode, elapsed_s=elapsed, peak_memory=peak, limit_note=limit_note,
                stdout=out.decode("utf-8", errors="replace"), stderr=err.decode("utf-8", errors="replace"))


def same_output(expected, actual):
    """채점 사이트들처럼 공백·줄바꿈 차이는 무시하고 '공백으로 나눈 토큰'을 비교한다."""
    return expected.split() == actual.split()


def judge(run, expected):
    if run["kind"] == "timeout":
        return "시간 초과"
    if run["kind"] == "output_limit":
        return "출력 초과"
    if run["kind"] == "crash":
        return "메모리 초과" if "MemoryError" in run["stderr"] else "런타임 에러"
    return "정답" if same_output(expected, run["stdout"]) else "오답"


def clip(text, n=1500):
    return text if len(text) <= n else text[:n] + f"\n...({len(text) - n}자 생략)"


# ================================================================ 퀴즈 모드: 문제 파일 (.quiz.dat)
# ===문제===                     문제 텍스트 (사이트에서 복사한 그대로)
# ===예제 1 입력=== / ===예제 1 출력===   번호는 1부터 빠짐없이
# ===설정===                     (선택) 시간제한=2  메모리=1024  최대턴=12  재시도=2  엄격=0
QUIZ_DIR = "quizzes"
QUIZ_SUFFIX = ".quiz.dat"
QUIZ_HEADER = re.compile(r"^===\s*(.+?)\s*===\s*$")
EX_HEADER = re.compile(r"^예제\s*(\d{1,2})\s*(입력|출력)$")
QUIZ_SETTINGS = {  # 키: (기본값, 최소, 최대, 형 변환, 설명)
    "시간제한": (2.0, 0.5, 10.0, float, "예제 하나당 시간 제한(초)"),
    "메모리": (1024, 128, 4096, int, "풀이 프로그램 메모리 상한(MB)"),
    "최대턴": (12, 1, 20, int, "모델과 주고받는 최대 횟수"),
    "재시도": (2, 0, 5, int, "사이트 판정을 알려 다시 풀게 할 수 있는 횟수"),
    "엄격": (0, 0, 1, int, "1이면 이전 엄격 코드 규칙(algo-v1), 0이면 완화 규칙(algo-v2)"),
}
MAX_QUIZ_EXAMPLES = 20


def default_settings():
    return {k: v[0] for k, v in QUIZ_SETTINGS.items()}


def parse_quiz(text):
    """문제 파일 내용 → (quiz, [(줄 번호, 이유), ...]). quiz = dict(problem, examples=[{input, output}], settings)"""
    errors, sections, cur, cur_line = [], [], None, 0
    for no, line in enumerate(text.splitlines(), 1):
        m = QUIZ_HEADER.match(line)
        if m:
            cur = [m.group(1), [], no]
            sections.append(cur)
        elif cur is None:
            if line.strip():
                errors.append((no, "첫 구분선(===문제===) 앞에 내용이 있습니다"))
        else:
            cur[1].append(line)
    problem, ex, settings = None, {}, default_settings()
    for name, lines, no in sections:
        body = "\n".join(lines)
        if name == "문제":
            if problem is not None:
                errors.append((no, "===문제===가 두 번 나옵니다"))
            problem = body.strip("\n")
            continue
        m = EX_HEADER.match(name)
        if m:
            k, kind = int(m.group(1)), "input" if m.group(2) == "입력" else "output"
            slot = ex.setdefault(k, {})
            if kind in slot:
                errors.append((no, f"예제 {k} {m.group(2)}이(가) 두 번 나옵니다"))
            slot[kind] = body.strip("\n")
            slot.setdefault("line", no)
            continue
        if name == "설정":
            for j, raw in enumerate(lines, no + 1):
                if not raw.strip() or raw.strip().startswith("#"):
                    continue
                key, _, val = raw.partition("=")
                key, val = key.strip(), val.strip()
                if key not in QUIZ_SETTINGS:
                    errors.append((j, f"알 수 없는 설정 '{key}' (쓸 수 있는 것: {', '.join(QUIZ_SETTINGS)})"))
                    continue
                d, lo, hi, conv, _ = QUIZ_SETTINGS[key]
                try:
                    v = conv(val)
                    if not lo <= v <= hi:
                        raise ValueError
                    settings[key] = v
                except ValueError:
                    errors.append((j, f"설정 {key}는 {lo}~{hi} 사이 숫자여야 합니다: {val!r}"))
            continue
        errors.append((no, f"알 수 없는 구분선 '==={name}===' (쓸 수 있는 것: ===문제===, ===예제 N 입력===, ===예제 N 출력===, ===설정===)"))
    if not problem or not problem.strip():
        errors.append((0, "문제 텍스트(===문제===)가 없거나 비었습니다"))
    examples = []
    if not ex:
        errors.append((0, "예제가 하나도 없습니다"))
    for k in range(1, max(ex, default=0) + 1):
        slot = ex.get(k)
        if slot is None:
            errors.append((0, f"예제 {k}이(가) 빠졌습니다 (번호는 1부터 빠짐없이)"))
            continue
        for kind, label in (("input", "입력"), ("output", "출력")):
            if kind not in slot:
                errors.append((slot["line"], f"예제 {k} {label}이(가) 없습니다"))
        if "output" in slot and not slot["output"].strip():
            errors.append((slot["line"], f"예제 {k} 출력이 비었습니다"))
        examples.append(dict(input=slot.get("input", ""), output=slot.get("output", "")))
    if len(examples) > MAX_QUIZ_EXAMPLES:
        errors.append((0, f"예제는 최대 {MAX_QUIZ_EXAMPLES}개입니다"))
    if len(text) > 200_000:
        errors.append((0, "문제 파일이 너무 큽니다 (200KB 이하)"))
    return dict(problem=problem or "", examples=examples, settings=settings), errors


def format_quiz(quiz):
    out = ["===문제===", quiz["problem"].strip("\n")]
    for i, e in enumerate(quiz["examples"], 1):
        out += [f"===예제 {i} 입력===", e["input"].strip("\n"), f"===예제 {i} 출력===", e["output"].strip("\n")]
    s = quiz.get("settings") or {}
    if s:
        out.append("===설정===")
        for k in QUIZ_SETTINGS:
            if k in s:
                v = s[k]
                out.append(f"{k}={int(v) if isinstance(v, float) and v.is_integer() else v}")
    return "\n".join(out) + "\n"


def problem_text_for_model(quiz):
    """모델에게 보여 줄 problem.dat 내용 (문제 + 예제)."""
    out = ["[문제]", quiz["problem"].strip("\n"), ""]
    for i, e in enumerate(quiz["examples"], 1):
        out += [f"[예제 {i} 입력]", e["input"].strip("\n"), f"[예제 {i} 출력]", e["output"].strip("\n"), ""]
    s = quiz["settings"]
    out.append(f"[제한] 예제 하나당 시간 {s['시간제한']}초, 메모리 {s['메모리']}MB")
    return "\n".join(out) + "\n"


# ================================================================ 사람 입력 도우미 (메모장 / 콘솔)
def console_block(label, ask_fn=input, say_fn=print):
    """콘솔에서 여러 줄을 받는다. '.' 한 글자만 있는 줄로 끝낸다."""
    say_fn(f"   {label} (여러 줄 붙여넣기 가능, 끝나면 . 한 글자만 있는 줄을 입력)")
    lines = []
    while True:
        line = ask_fn("   > ")
        if line.strip() == ".":
            return "\n".join(lines)
        lines.append(line)


def edit_in_notepad(path, what, ask_fn=input, say_fn=print):
    """Windows면 메모장으로 열고 '저장 후 Enter'를 기다린다. 아니면(또는 실패하면) 콘솔로 받는다.

    메모장이 닫힐 때를 기다리지 않는 이유: Windows 11의 새 메모장은 이미 열린 창에 탭으로 열고
    바로 끝나 버리는 경우가 있어, '닫힐 때까지 대기'가 Windows 버전에 따라 동작하지 않는다.
    """
    import os
    if os.name == "nt" and os.environ.get("LCA_EDITOR") != "console":
        try:
            subprocess.Popen(["notepad.exe", str(path)])
            say_fn(f"   메모장이 열렸습니다. {what} 내용을 붙여넣거나 쓰고 저장(Ctrl+S)하세요. (메모장은 닫아도 되고 열어 둬도 됩니다)")
            ask_fn("   저장했으면 이 창으로 돌아와 Enter를 누르세요: ")
            return
        except OSError:
            say_fn("   ※ 메모장을 열 수 없어 이 창에서 입력받습니다.")
    text = console_block(what, ask_fn, say_fn)
    if text.strip():
        path.write_text(text + "\n", encoding="utf-8")


def visible_lines(text, indent="      "):
    """줄 번호를 붙이고, 줄 끝 공백은 ·, 빈 줄은 (빈 줄)로 보이게 바꾼 줄 목록."""
    rows = []
    for i, line in enumerate(text.split("\n") if text else [""], 1):
        stripped = line.rstrip(" \t")
        tail = "·" * (len(line) - len(stripped))
        shown = (stripped + tail) if line.strip() else ("(빈 줄)" if not line else "·" * len(line) + "  (공백만 있는 줄)")
        rows.append(f"{indent}{i:>3} | {shown}")
    return rows
