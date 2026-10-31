"""로컬 코딩 에이전트 시연 v2 — 처음에 모드를 고르는 통합 시작 프로그램.

start.bat       → 설명 → 장비 확인 → 모드 선택(수정·예시·퀴즈·대화형) → 그 모드의 흐름
replay.bat      → 지난 기록 다시 보기 (기록의 모드를 알아서 골라 재생)
check_tasks.bat → 모델 없이 tasks·quizzes·projects 검사

각 모드의 흐름은 mode_task.py(수정·예시), mode_quiz.py(퀴즈), mode_pair.py(대화형)에 있고,
장비 확인·모델 고르기·서버 관리는 core.py에 있다. 표준 라이브러리만 사용한다. 인터넷에 접속하지 않는다.
"""
import importlib.util
from pathlib import Path
import shutil
import sys
import tempfile
import types

APP = Path(__file__).resolve().parent
KNOWN = {  # 배포본 SHA-256. 다르면 화면에 표시한다.
    "core.py": "f6453081e130f6a159396ac53102da9ce9e0bd8538f640a18a6ee6f7887d80f2",
    "drm.py": "1c1f66ae5e8ed3651cebefbfdedbd3c8a5125c28594744f62decf12374e95ec5",
    "remote.py": "db6fca25b686bba9715b3cc09c6e671afbac79a28f0e380b68b77de87cd399ee",
    "common.py": "ce7ffc0413ea31d406b3969e5eaea19dc205948008e5e66bea53ca942aa2b6b6",
    "mode_task.py": "3cf04e09d090a112f5f7ad40bdfc30b9bf2e81448a525733d3d2afc429ca3461",
    "mode_quiz.py": "3fc5deba8f4b5e7ea2fe5a769616335a9a5136f0d67de357fcb051c72eb3b948",
    "mode_pair.py": "3ce5d710cee403e5f33d11a55002afd8fdf518724016ac1d51a62c611881c422",
    "run_fix.py": "b175dac9f0aea1646c054f896f71fbfaec4eb0c0a3b267ff3b6ebcacb97a14bf",
    "run_examples.py": "4cdd60d935b9864fb999df9116aeb01f4d39c700a0204ddb66ea4909236486ea",
    "run_quiz.py": "121e855516ca26904dce784a996cba434913eff731e039134e33a48db50e7135",
    "run_pair.py": "14c0683248ac72c1668ac4c08e142e5ba01f1a8e73163c6fd66da8e3dfd465a2",
    "watch_task.py": "4f34880326e7a3b2f26bd899e1a8a00c34b71a43d01dd9dc81483c87619bdde2",
    "watch_quiz.py": "433e77ea50f32c3fa580fd3566052f4e7a8640c90c42cf3144d9df53f573b501",
    "watch_pair.py": "4d0fca8dd9e08d5ca110bf52243c740e2417503ce86c21fcfbbfda7ba57e0658",
    "make_task.py": "c6dc661f01f8dd7be105391f55b5423b2b95eeea1ecfc90fdf4656569864c11f",
}


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_all():
    """core와 세 모드 모듈을 불러와 연결한다. 파일이 없으면 (None, 이유)."""
    missing = [n for n in KNOWN if not (APP / n).is_file()]
    if missing:
        return None, missing
    core = load_module("core", APP / "core.py")
    modes = {}
    for key, fname in (("task", "mode_task.py"), ("quiz", "mode_quiz.py"), ("pair", "mode_pair.py")):
        m = load_module(fname[:-3], APP / fname)
        m.bind(core)
        modes[key] = m
    return core, modes


INTRO = """
이 프로그램은 '코딩 에이전트'가 실제로 어떻게 일하는지 한 단계씩 보여 줍니다.

  ■ 공통 원리
    이 컴퓨터 안에서 돌아가는 AI 모델은 파일을 직접 만지지 못합니다. 정해진 도구를 '요청'만 할 수 있고,
    '실행기' 프로그램이 그 요청을 검사해 실제로 읽고·저장하고·실행한 뒤 결과를 AI에게 돌려줍니다.
    AI는 그 결과를 보고 다음에 할 일을 정합니다. 이것을 반복합니다.

  ■ 네 가지 모드 — 무엇이 '성공 기준'인지가 다릅니다
    1. 수정 모드   : 기존 코드를 고침. 기준 = 사람이 미리 쓴 테스트 코드
    2. 예시 모드   : 기존 코드를 고침. 기준 = 사람이 적은 예시 입출력 (테스트는 자동 생성)
    3. 퀴즈 모드   : 빈 파일에서 알고리즘 풀이. 기준 = 예제 + 사람이 채점 사이트에 내서 받은 판정
    4. 대화형 모드 : 빈 파일에서 프로그램을 기능 하나씩. 기준 = 사람과 정하고 사람이 승인한 예시

  ■ 모든 모드에서 기억할 점
    - AI의 "다 됐습니다"와 실제 결과는 다를 수 있습니다. 실행기가 직접 확인하고, 마지막 판단은 사람이 합니다.
    - 인터넷을 쓰지 않습니다. 그래픽카드가 없는 컴퓨터에서는 한 번에 수 분~수십 분 걸립니다.
    - 중간에 멈추려면 Ctrl+C. 기록은 results 폴더에 남고 replay.bat으로 다시 볼 수 있습니다.
"""


def count_items(core, modes):
    tasks = [p for p in core.TASKS.iterdir() if p.is_dir() and not p.name.startswith(".")] if core.TASKS.is_dir() else []
    fix = sum(1 for p in tasks if (p / "task.json").is_file() and modes["task"].task_kind(p) == "fix")
    ex = sum(1 for p in tasks if (p / "task.json").is_file() and modes["task"].task_kind(p) == "examples")
    quiz = len(list(core.QUIZZES.glob("*.quiz.dat"))) if core.QUIZZES.is_dir() else 0
    proj = sum(1 for p in core.PROJECTS.iterdir() if (p / "spec.json").is_file()) if core.PROJECTS.is_dir() else 0
    return fix, ex, quiz, proj


def main():
    core, modes = load_all()
    say = print
    if core is None:
        say("프로그램 파일이 없어 끝냅니다: " + ", ".join(f"app\\{m}" for m in modes))
        return 2
    say = core.say
    if "--replay" in sys.argv[1:]:
        return replay(core, modes)
    if "--check" in sys.argv[1:]:
        return check_tasks(core, modes)
    say(core.LINE)
    say("  로컬 코딩 에이전트 시연 v2")
    say(core.LINE)
    say(INTRO.rstrip())
    say(core.LINE)
    try:
        input("읽었으면 Enter를 누르세요. (끝내려면 창을 닫으세요) ")
    except EOFError:
        pass
    try:
        remote = core.load_remote()
    except core.Rejected as exc:
        say("server.dat(공유 서버 접속 설정)에 문제가 있어 끝냅니다:")
        for p in exc.args[0]:
            say(f"  ✗ {p}")
        return 2
    if remote:
        say(f"[실행 위치] 공유 서버 {remote['url']} 에 접속해서 씁니다. (이 컴퓨터에서 직접 띄우려면 server.dat의 주소를 비우세요)")
    else:
        say("[실행 위치] 이 컴퓨터에서 직접 모델을 띄웁니다. (공유 서버를 쓰려면 server.dat에 주소와 키를 적으세요)")
    files = [core.COMMON, APP / "remote.py", APP / "drm.py"] + [f for m in modes.values() for f in m.FILES]
    problems = core.check_environment(files)
    if problems:
        say("실행 환경이 갖춰지지 않아 끝냅니다:")
        for p in problems:
            say(f"  ✗ {p}")
        return 2
    changed = [n for n in KNOWN if core.sha256_file(APP / n) != KNOWN[n]]
    say("프로그램 파일 확인: " + ("정상 (배포본과 같음)" if not changed else f"※ 배포본과 다른 파일 있음: {', '.join(changed)}"))
    machine = core.probe_machine()
    core.show_machine(machine)
    fix, ex, quiz, proj = count_items(core, modes)
    say("")
    say("[모드 선택] 무엇을 해 볼까요?")
    say(f"  1. 수정 모드     — 기존 코드를, 사람이 쓴 테스트를 기준으로 고치기      (과제 {fix}개)")
    say(f"  2. 예시 모드     — 기존 코드를, 사람이 적은 예시 입출력을 기준으로 고치기  (과제 {ex}개)")
    say(f"  3. 퀴즈 모드     — 알고리즘 문제를 빈 파일에서 풀기 (채점 사이트와 함께)   (저장된 문제 {quiz}개)")
    say(f"  4. 대화형 모드   — 사람과 함께 빈 파일에서 프로그램을 기능 하나씩 만들기    (프로젝트 {proj}개)")
    say("  (새 과제 만들기: make_task.bat   과제 점검: check_tasks.bat   기록 다시 보기: replay.bat)")
    try:
        v = input("모드 번호: ").strip()
    except EOFError:
        v = ""
    if v == "1":
        return modes["task"].run_mode(machine, "fix")
    if v == "2":
        return modes["task"].run_mode(machine, "examples")
    if v == "3":
        return modes["quiz"].run_mode(machine)
    if v == "4":
        return modes["pair"].run_mode(machine)
    say(f"  ✗ 목록에 없는 번호: {v!r}. 끝냅니다.")
    return 1


def record_mode(core, folder):
    used = core.read_json(folder / "task.used.json") or {}
    m = used.get("mode")
    if m in ("quiz", "pair"):
        return m
    return "examples" if (folder / "examples.used.dat").is_file() else "fix"


LABEL = {"fix": "수정", "examples": "예시", "quiz": "퀴즈", "pair": "대화형"}


def replay(core, modes):
    say = core.say
    say(core.LINE)
    say("기록 재생 — 지난 실행을 같은 화면으로 다시 보여 줍니다 (AI 서버 없이 동작, 사람 입력도 기록대로)")
    say(core.LINE)
    R = core.RESULTS
    runs = sorted((p.name for p in R.iterdir() if p.is_dir() and (p / "summary.json").is_file()), reverse=True) if R.is_dir() else []
    say("  results 폴더의 기록 (최근 20개):")
    for i, r in enumerate(runs[:20], 1):
        say(f"    {i:>2}. [{LABEL[record_mode(core, R / r)]}] {r}")
    try:
        name = input("기록 번호 또는 폴더 이름: ").strip().strip('"')
    except EOFError:
        name = ""
    if name.isdigit() and 1 <= int(name) <= min(len(runs), 20):
        name = runs[int(name) - 1]
    folder = R / name
    if not name or not name.isascii() or any(ch in name for ch in '\\/:*?"<>|') or not (folder / "summary.json").is_file():
        say(f"  ✗ results 안에 '{name}' 기록 폴더가 없거나 summary.json이 없어 끝냅니다.")
        return 1
    kind = record_mode(core, folder)
    mod = modes["task"] if kind in ("fix", "examples") else modes[kind]
    return mod.replay_folder(folder)


def check_project(core, d):
    """프로젝트: spec.json 형식, program.py 안전 검사, 지금 프로그램이 저장된 예시를 모두 통과하는지."""
    c = core.common()
    spec = core.read_json(d / "spec.json")
    if not isinstance(spec, dict) or not isinstance(spec.get("examples"), list) or not isinstance(spec.get("requirements"), list):
        return False, "spec.json 형식 오류"
    prog = d / "program.py"
    if not prog.is_file():
        return False, "program.py 없음"
    code = prog.read_text(encoding="utf-8", errors="replace")
    if not code.strip():
        return True, f"기능 {len(spec['requirements'])}개, 예시 {len(spec['examples'])}개, program.py 빈 파일"
    try:
        c.POLICIES[c.PAIR_POLICY](code)
    except (ValueError, SyntaxError) as exc:
        return False, f"program.py 안전 검사 실패: {exc}"
    core.RESULTS.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".check-", dir=core.RESULTS))
    try:
        ok = 0
        for i, e in enumerate(spec["examples"], 1):
            r = c.run_program(prog, e.get("input", ""), 2, 1024, tmp / f"{i:04d}")
            ok += c.judge(r, e.get("output", "")) == "정답"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    n = len(spec["examples"])
    return ok == n, f"기능 {len(spec['requirements'])}개, 지금 program.py가 저장된 예시 {ok}/{n}개 통과"


def check_tasks(core, modes):
    """모델 없이 모든 과제·문제·프로젝트를 검사해 표로 보여 준다."""
    say = core.say
    c = core.common()
    say(core.LINE)
    say("과제 점검 — 모델을 부르지 않고 tasks · quizzes · projects 폴더를 검사합니다")
    say(core.LINE)
    bad = 0
    say("[tasks] 수정·예시 과제")
    tasks = sorted(p for p in core.TASKS.iterdir() if p.is_dir() and not p.name.startswith(".")) if core.TASKS.is_dir() else []
    if not tasks:
        say("  (없음)")
    for d in tasks:
        kind, ok, detail = modes["task"].check_one(d)
        bad += not ok
        say(f"  {'✓' if ok else '✗'} [{kind}] {d.name} — {detail}")
    say("")
    say("[quizzes] 퀴즈 문제")
    quizzes = sorted(core.QUIZZES.glob("*" + c.QUIZ_SUFFIX)) if core.QUIZZES.is_dir() else []
    if not quizzes:
        say("  (없음)")
    for q in quizzes:
        try:
            quiz, errs = c.parse_quiz(q.read_text(encoding="utf-8-sig"))
        except (UnicodeDecodeError, core.Rejected):
            quiz, errs = None, [(0, "글자로 읽을 수 없음 (UTF-8이 아니거나 DRM 암호화 의심)")]
        bad += bool(errs)
        if errs:
            say(f"  ✗ {q.name} — " + " / ".join(f"{n}번째 줄 {m}" if n else m for n, m in errs[:3]))
        else:
            s = quiz["settings"]
            say(f"  ✓ {q.name} — 예제 {len(quiz['examples'])}개, 시간 제한 {s['시간제한']}초, 재시도 {s['재시도']}회")
    say("")
    say("[projects] 대화형 프로젝트")
    projects = sorted(p for p in core.PROJECTS.iterdir() if p.is_dir() and (p / "spec.json").is_file()) if core.PROJECTS.is_dir() else []
    if not projects:
        say("  (없음)")
    for d in projects:
        ok, detail = check_project(core, d)
        bad += not ok
        say(f"  {'✓' if ok else '✗'} {d.name} — {detail}")
    say(core.LINE)
    say("모두 정상입니다." if not bad else f"✗ 표시 {bad}개를 고친 뒤 다시 점검하세요. (수정·예시: GUIDE_TASKS.md, 퀴즈: GUIDE_QUIZ.md)")
    return 0 if not bad else 1


if __name__ == "__main__":
    import importlib.util as _u
    _spec = _u.spec_from_file_location("lca_drm", Path(__file__).resolve().parent / "drm.py")
    _drm = _u.module_from_spec(_spec)
    _spec.loader.exec_module(_drm)
    # 읽기 검사 자체는 core.py가 불러올 때 건다(Rejected로 → 각 모드가 기록을 남기며 안내). 여기서는 그 밖에서 난 것을 받는다
    try:
        sys.exit(main())
    except Exception as _exc:
        if _drm.show(_exc):
            sys.exit(2)
        raise
