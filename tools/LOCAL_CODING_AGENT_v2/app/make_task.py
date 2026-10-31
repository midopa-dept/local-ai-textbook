"""과제 만들기 (v2) — 질문에 차례로 답하면 tasks 폴더에 수정 모드·예시 모드 과제를 만들어 준다.

make_task.bat을 더블클릭하면:
  0) 과제 종류: 예시 과제(테스트 코드 필요 없음) / 수정 과제(테스트 코드를 직접 씀)
  1) 과제 이름   2) 고칠 파일 이름   3) 원본 코드(메모장)   4) 수정 지시
  5) 예시 과제: 예시 입출력(한 줄씩, 즉시 검사)  /  수정 과제: 테스트 파일(메모장, 테스트 이름은 자동으로 모음)
  6) 원본 확인(원본이 기준을 하나 이상 틀리는지)   7) 최대 턴 수
  모든 검사를 통과한 마지막에만 과제 폴더를 만든다. 중간에 창을 닫으면 아무것도 남지 않는다.

검사 규칙은 실행기(run_examples.py, run_fix.py)와 같은 규칙을 쓴다. 표준 라이브러리만 사용한다.
"""
import ast
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

APP = Path(__file__).resolve().parent
BASE = APP.parent
TASKS = BASE / "tasks"
LINE = "=" * 72
IS_WIN = os.name == "nt"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


C = load_module("lca_common", APP / "common.py")


class Quit(Exception):
    pass


def say(text=""):
    print(text, flush=True)


def ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        raise Quit()


def console_editor(path, what):
    """메모장을 쓸 수 없을 때: 콘솔에서 여러 줄을 받는다. '.' 한 글자만 있는 줄로 끝낸다."""
    current = path.read_text(encoding="utf-8")
    say(f"   ({what}: 여러 줄로 입력하세요. 끝나면 . 한 글자만 있는 줄을 입력합니다. 지금 내용은 아래와 같습니다)")
    for line in current.splitlines():
        say("   | " + line)
    lines = []
    while True:
        line = ask("   > ")
        if line.strip() == ".":
            break
        lines.append(line)
    if lines:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def edit_file(path, what):
    """메모장으로 파일을 열고, 사람이 저장한 뒤 Enter를 누를 때까지 기다린다.

    메모장이 닫힐 때를 기다리지 않는 이유: Windows 11의 새 메모장은 이미 열린 창에 탭으로 열고
    바로 끝나 버리는 경우가 있어, '닫힐 때까지 대기'가 Windows 버전에 따라 동작하지 않는다.
    """
    if IS_WIN and os.environ.get("LCA_EDITOR") != "console":
        try:
            subprocess.Popen(["notepad.exe", str(path)])
        except OSError:
            say("   ※ 메모장을 열 수 없어 이 창에서 입력받습니다.")
            console_editor(path, what)
            return
        say(f"   메모장이 열렸습니다. {what} 내용을 쓰고 저장(Ctrl+S)하세요. (메모장은 닫아도 되고 열어 둬도 됩니다)")
        ask("   저장했으면 이 창으로 돌아와 Enter를 누르세요: ")
        return
    console_editor(path, what)


TEMPLATE = """# 고치기 '전' 원본 코드를 적으세요. 모델이 이 파일을 고칩니다.
# 규칙: import 없이 함수 정의만 씁니다. 이 '#' 줄들은 지워도 되고 남겨도 됩니다.
# (자세한 규칙: TASK_GUIDE.md 6절)

def my_function(value):
    return value
"""

EXAMPLES_HEADER = """# 예시 입출력 — 한 줄에 하나. 이 파일을 메모장으로 고쳐도 됩니다.
# 형식: 함수(값, ...) == 기대값      또는      함수(값, ...) raises 예외이름
# '#'으로 시작하는 줄과 빈 줄은 무시합니다.
"""


def step_name():
    say("")
    say("[1] 과제 이름을 정하세요. 영문 소문자·숫자·-·_만 씁니다. (예: port-check-v1)")
    while True:
        name = ask("과제 이름 (그만하려면 Enter): ").strip()
        if not name:
            raise Quit()
        if not C.TASK_NAME.match(name):
            say("   ✗ 영문 소문자나 숫자로 시작하고, 소문자·숫자·-·_만 써서 2~41자로 지어 주세요.")
        elif name in C.RESERVED:
            say(f"   ✗ '{name}'은(는) 프로그램이 쓰는 폴더 이름이라 쓸 수 없습니다.")
        elif (TASKS / name).exists():
            say(f"   ✗ '{name}' 폴더가 이미 있습니다. 다른 이름을 쓰세요.")
        else:
            return name


def step_target():
    say("")
    say("[2] 모델이 고칠 파이썬 파일 이름을 정하세요. (예: port_check.py)")
    while True:
        name = ask("파일 이름: ").strip()
        if name and not name.endswith(".py"):
            name += ".py"
        problem = C.check_file_name(name)
        if problem:
            say(f"   ✗ {problem}")
        else:
            return name


def step_code(tmp, target):
    say("")
    say(f"[3] {target}의 원본 코드(고치기 전 코드)를 씁니다.")
    path = tmp / target
    if not path.exists():
        path.write_text(TEMPLATE, encoding="utf-8")
    while True:
        edit_file(path, "원본 코드")
        try:
            source = path.read_text(encoding="utf-8-sig")
            C.validate_safe_subset(source)
            funcs = C.function_names(source)
            if "my_function" in funcs and source.strip().endswith("return value"):
                raise ValueError("예시 틀(my_function)이 그대로입니다. 실제 원본 코드로 바꾸세요")
            say(f"   ✓ 안전 검사 통과. 함수: {', '.join(funcs)}")
            return source, funcs
        except (UnicodeDecodeError, RuntimeError) as exc:      # RuntimeError: DRM 검사(drm.DrmError)
            for ln in (getattr(exc, "lines", None) or ["파일이 UTF-8이 아닙니다. 메모장 '다른 이름으로 저장'에서 인코딩을 UTF-8로 골라 저장하세요."]):
                say(f"   ✗ {ln}")
        except SyntaxError as exc:
            say(f"   ✗ 파이썬 문법 오류: {exc.msg} ({exc.lineno}번째 줄)")
        except ValueError as exc:
            say(f"   ✗ {exc}")
        if ask("   Enter = 다시 고치기 / q = 그만하기: ").strip().lower() == "q":
            raise Quit()


def step_instruction(target, funcs):
    say("")
    say("[4] 모델에게 줄 수정 지시를 한 줄로 쓰세요. 파일 이름과 함수 이름을 정확히 적습니다.")
    say(f"   예: {target}의 {funcs[0]}(...)를 수정해 주세요. ~이면 ~를 반환하고, 그 밖에는 ~를 반환하세요.")
    while True:
        text = ask("지시: ").strip()
        if not text:
            say("   ✗ 비어 있습니다.")
        elif len(text) > 2000:
            say(f"   ✗ 너무 깁니다 ({len(text)}자, 최대 2000자).")
        else:
            if not any(f in text for f in funcs):
                say(f"   ※ 지시에 함수 이름({', '.join(funcs)})이 없습니다. 작은 모델은 이름이 정확해야 잘 따라옵니다.")
                if ask("   Enter = 이대로 쓰기 / r = 다시 쓰기: ").strip().lower() == "r":
                    continue
            return text


def step_examples(funcs, examples):
    say("")
    say("[5] 예시 입출력을 한 줄에 하나씩 입력하세요. 다 넣었으면 빈 줄(그냥 Enter)을 입력합니다.")
    say("   " + C.FORMAT_HELP.replace("\n", "\n   "))
    say(f"   쓸 수 있는 함수: {', '.join(funcs)}")
    say("   예:  divide(6, 3) == 2        divide(1, 0) raises ValueError        is_ok('abc') == False")
    say("   '-' 만 입력하면 마지막 예시를 지웁니다.")
    if examples:
        say("   지금까지 넣은 예시:")
        for i, e in enumerate(examples, 1):
            say(f"     {i}. {e}")
    while True:
        line = ask(f"예시 {len(examples) + 1}> ").strip()
        if not line:
            if examples:
                return examples
            say("   ✗ 예시를 하나 이상 넣어야 합니다.")
            continue
        if line == "-":
            if examples:
                say(f"   지웠습니다: {examples.pop()}")
            continue
        if len(examples) >= C.MAX_EXAMPLES:
            say(f"   ✗ 예시는 최대 {C.MAX_EXAMPLES}개입니다. 빈 줄을 입력해 다음으로 넘어가세요.")
            continue
        try:
            ex = C.parse_example_line(line, funcs)
        except C.ExampleError as exc:
            say(f"   ✗ {exc}")
            continue
        if ex["text"] in examples:
            say("   ✗ 같은 예시가 이미 있습니다.")
            continue
        examples.append(ex["text"])
        say(f"   ✓ {ex['text']}")


def step_red(tmp, target, source, funcs, examples):
    """원본에서 예시가 실패하는지 확인한다. 결과: 'ok' / 'more' / 'code'."""
    say("")
    say("[6] 빨강 확인: 원본 코드에 예시를 돌려, 하나 이상 틀리는지 확인합니다.")
    parsed = [C.parse_example_line(e, funcs) for e in examples]
    check = tmp / "_check"
    check.mkdir(exist_ok=True)
    try:
        (check / target).write_text(source, encoding="utf-8")
        (check / C.test_file_for(target)).write_text(C.generate_test_source(target, parsed), encoding="utf-8")
        names = C.test_names_for(target, parsed)
        try:
            res = C.run_unittests(check, names)
            ok, msg = C.red_check(res, len(names))
        except subprocess.TimeoutExpired:
            res, ok, msg = None, False, "원본 코드가 제한 시간 안에 끝나지 않습니다 (무한 반복?)"
    finally:
        shutil.rmtree(check, ignore_errors=True)
    if res:
        c = res.get("counts") or {}
        bad = set(c.get("failures", [])) | set(c.get("errors", []))
        for i, (e, n) in enumerate(zip(examples, names), 1):
            say(f"   예시 {i:>2}: {'틀림 (원본이 고쳐져야 맞음)' if n in bad else '맞음'}   {e}")
    say(f"   {'✓' if ok else '✗'} {msg}")
    if ok:
        return "ok"
    say("   원본 코드가 틀리는 경우를 예시로 넣어야 '고친 뒤 통과'를 보여 줄 수 있습니다.")
    v = ask("   Enter = 예시 더 넣기 / c = 원본 코드 다시 고치기 / q = 그만하기: ").strip().lower()
    if v == "q":
        raise Quit()
    return "code" if v == "c" else "more"


def step_turns():
    say("")
    say("[7] 모델과 주고받는 최대 횟수를 정하세요. 그래픽카드가 없으면 횟수가 늘수록 시간이 크게 늡니다.")
    while True:
        v = ask("최대 턴 수 1~12 [Enter = 10]: ").strip()
        if not v:
            return 10
        if v.isdigit() and 1 <= int(v) <= 12:
            return int(v)
        say("   ✗ 1~12 사이 숫자를 입력하세요.")


def step_kind():
    say("")
    say("[0] 과제 종류를 고르세요.")
    say("   1 = 예시 과제 (권장) — 성공 기준을 예시 입출력 한 줄씩으로 적습니다. 테스트 코드를 몰라도 됩니다")
    say("   2 = 수정 과제 — 성공 기준을 unittest 테스트 코드로 직접 씁니다 (기존 도구와 같은 방식)")
    while True:
        v = ask("종류 [Enter = 1]: ").strip() or "1"
        if v in ("1", "2"):
            return "examples" if v == "1" else "fix"
        say("   ✗ 1 또는 2를 입력하세요.")


TEST_TEMPLATE = """import unittest
from {stem} import {funcs}


class Tests(unittest.TestCase):
    # 테스트 메서드는 test로 시작하는 이름으로 씁니다. 원본에서 최소 1개는 실패해야 합니다.
    def test_normal(self):
        self.assertEqual({first}(...), ...)

    def test_edge(self):
        with self.assertRaises(ValueError):
            {first}(...)


if __name__ == "__main__":
    unittest.main(verbosity=2)
"""


def discover_tests(path):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    return [f"{path.stem}.{n.name}.{m.name}" for n in tree.body if isinstance(n, ast.ClassDef)
            for m in n.body if isinstance(m, ast.FunctionDef) and m.name.startswith("test")]


def make_fix_tests(tmp, target, funcs):
    """수정 과제: 테스트 파일을 메모장으로 쓰고, 테스트 이름을 모으고, 원본에서 실패하는지 확인한다."""
    test = tmp / C.test_file_for(target)
    if not test.exists():
        test.write_text(TEST_TEMPLATE.format(stem=Path(target).stem, funcs=", ".join(funcs), first=funcs[0]), encoding="utf-8")
    while True:
        say("")
        say(f"[5] 테스트 파일 {test.name}을(를) 씁니다. (사람이 쓴 코드라 검사 없이 실행됩니다 — 파일·네트워크를 쓰는 테스트는 넣지 마세요)")
        edit_file(test, "테스트 코드")
        try:
            names = discover_tests(test)
        except (UnicodeDecodeError, RuntimeError) as exc:      # RuntimeError: DRM 검사(drm.DrmError)
            for ln in (getattr(exc, "lines", None) or ["파일이 UTF-8이 아닙니다. 메모장에서 UTF-8로 저장하세요."]):
                say(f"   ✗ {ln}")
            continue
        except SyntaxError as exc:
            say(f"   ✗ 파이썬 문법 오류: {exc.msg} ({exc.lineno}번째 줄)")
            if ask("   Enter = 다시 고치기 / q = 그만하기: ").strip().lower() == "q":
                raise Quit()
            continue
        if "(...)" in test.read_text(encoding="utf-8-sig"):
            say("   ✗ 틀의 (...) 부분이 그대로 있습니다. 실제 값으로 바꾸세요.")
            continue
        if not names or len(names) > 20:
            say(f"   ✗ test로 시작하는 테스트 메서드가 1~20개 있어야 합니다 (지금 {len(names)}개).")
            continue
        say(f"   ✓ 테스트 {len(names)}개를 찾았습니다: " + ", ".join(n.rsplit(".", 1)[-1] for n in names))
        say("")
        say("[6] 원본 확인: 원본 코드에 테스트를 돌려, 하나 이상 실패하는지 봅니다.")
        check = tmp / "_check"
        check.mkdir(exist_ok=True)
        try:
            shutil.copy2(tmp / target, check / target)
            shutil.copy2(test, check / test.name)
            try:
                res = C.run_unittests(check, names)
            except subprocess.TimeoutExpired:
                res = None
        finally:
            shutil.rmtree(check, ignore_errors=True)
        if res is None:
            say("   ✗ 15초 안에 끝나지 않았습니다 (무한 반복?).")
        else:
            for line in res["stderr"].splitlines():
                if line.strip().endswith(("ok", "FAIL", "ERROR")):
                    say("      " + line.strip())
            cnt = res.get("counts") or {}
            if cnt and any("_FailedTest" in e for e in cnt.get("errors", [])):
                say("   ✗ 테스트를 불러오지 못했습니다 (import 이름이 틀렸거나 파일 오류). 위 결과를 보고 고치세요.")
            elif res["returncode"] != 0:
                say(f"   ✓ 원본에서 실패 {len(cnt.get('failures', []))}건·오류 {len(cnt.get('errors', []))}건 → 정상 (고쳐야 할 점이 테스트로 드러남)")
                return names
            else:
                say("   ✗ 원본이 테스트를 모두 통과합니다. 원본이 틀리는 경우를 테스트로 넣어야 '고친 뒤 통과'를 보여 줄 수 있습니다.")
        if ask("   Enter = 테스트 다시 고치기 / q = 그만하기: ").strip().lower() == "q":
            raise Quit()


def main():
    say(LINE)
    say("  과제 만들기 — 수정 모드·예시 모드 과제")
    say(LINE)
    say("질문에 차례로 답하면 과제 폴더를 만들어 줍니다. 모든 검사를 통과한 마지막에만 폴더를 만듭니다.")
    say("중간에 그만두려면 창을 닫거나 Ctrl+C를 누르세요. 그때는 아무것도 남지 않습니다.")
    if not str(BASE).isascii():
        say(f"✗ 이 폴더 경로에 한글·특수문자가 있습니다. 영문 경로로 옮기세요: {BASE}")
        return 2
    TASKS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".maketask-", dir=TASKS))   # 이름이 '.'으로 시작해 과제 목록에 나오지 않는다
    try:
        kind = step_kind()
        name = step_name()
        target = step_target()
        source, funcs = step_code(tmp, target)
        instruction = step_instruction(target, funcs)
        examples = []
        if kind == "fix":
            tests = make_fix_tests(tmp, target, funcs)
            source = (tmp / target).read_text(encoding="utf-8-sig")
            max_turns = step_turns()
            (tmp / "instruction.dat").write_text(instruction + "\n", encoding="utf-8")
            cfg = {"task_id": name, "target": target, "test": C.test_file_for(target), "tests": tests,
                   "policy": "safe-subset", "code_rule": "import·파일·네트워크 접근 없이 단순한 Python 함수만 허용한다.",
                   "max_turns": max_turns}
            (tmp / "task.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        while kind == "examples":
            examples = step_examples(funcs, examples)
            try:
                result = step_red(tmp, target, source, funcs, examples)
            except C.ExampleError:      # 원본 코드를 고쳐 함수 이름이 바뀐 경우
                result = "more"
            if result == "ok":
                break
            if result == "code":
                source, funcs = step_code(tmp, target)
                kept = []
                for e in examples:
                    try:
                        kept.append(C.parse_example_line(e, funcs)["text"])
                    except C.ExampleError:
                        say(f"   ※ 함수가 바뀌어 이 예시는 뺍니다: {e}")
                examples = kept
        if kind == "examples":
            max_turns = step_turns()
            (tmp / target).write_text(source, encoding="utf-8")
            (tmp / "instruction.dat").write_text(instruction + "\n", encoding="utf-8")
            (tmp / C.EXAMPLES_FILE).write_text(EXAMPLES_HEADER + "\n".join(examples) + "\n", encoding="utf-8")
            cfg = {"mode": "examples", "task_id": name, "target": target, "policy": "safe-subset", "max_turns": max_turns}
            (tmp / "task.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if kind == "fix":
            rt = load_module("run_fix", APP / "run_fix.py")
            try:
                task = rt.load_task(tmp, tmp / "instruction.dat")     # 기존 실행기와 같은 규칙으로 마지막 확인
            except SystemExit as exc:
                raise ValueError(str(exc))
        else:
            rt = load_module("run_examples", APP / "run_examples.py")
            task = rt.load_task(tmp)          # 실행기와 같은 규칙으로 마지막 확인
        final = TASKS / name
        if final.exists():
            raise rt.TaskError([f"그사이 '{name}' 폴더가 생겼습니다. 다른 이름으로 다시 만드세요."])
        for attempt in range(5):     # 백신 검사 등으로 잠깐 잠겨 있으면 이름 바꾸기가 실패할 수 있어 몇 번 다시 시도한다
            try:
                tmp.rename(final)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(1)
    except Quit:
        say("")
        say("그만둡니다. 아무 폴더도 만들지 않았습니다.")
        return 1
    except KeyboardInterrupt:
        say("")
        say("중단했습니다. 아무 폴더도 만들지 않았습니다.")
        return 1
    except Exception as exc:  # 마지막 확인 실패 등: 원인을 보여 주고 아무것도 남기지 않는다
        detail = "; ".join(exc.args[0]) if exc.args and isinstance(exc.args[0], list) else repr(exc)
        say(f"✗ 과제를 만들지 못했습니다: {detail}")
        return 1
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    say("")
    say(LINE)
    say(f"✓ 과제 폴더를 만들었습니다: tasks\\{name}\\")
    if kind == "fix":
        say(f"   task.json · instruction.dat · {target} · {C.test_file_for(target)}  (테스트 {len(task['tests'])}개) — 수정 모드(1번)에 나옵니다")
    else:
        say(f"   task.json · instruction.dat · {target} · {C.EXAMPLES_FILE}  (예시 {len(task['examples'])}개 → 테스트 {len(task['tests'])}건) — 예시 모드(2번)에 나옵니다")
    say("   내용은 메모장으로 언제든 고칠 수 있습니다. 고친 뒤에는 start.bat이 다시 검사합니다.")
    say("   start.bat을 실행하면 과제 목록에 나옵니다. check_tasks.bat으로 다시 점검할 수 있습니다.")
    say(LINE)
    return 0


if __name__ == "__main__":
    import importlib.util as _u
    _spec = _u.spec_from_file_location("lca_drm", Path(__file__).resolve().parent / "drm.py")
    _drm = _u.module_from_spec(_spec)
    _spec.loader.exec_module(_drm)
    _drm.install(_drm.DrmError)            # 이 프로그램이 읽는 글자 파일이 DRM에 걸렸으면 원인을 알려 준다
    try:
        sys.exit(main())
    except Exception as _exc:
        if _drm.show(_exc):
            sys.exit(2)
        raise
