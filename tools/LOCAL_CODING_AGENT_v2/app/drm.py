"""DRM 대응 — 기관 PC의 문서 보안(DRM)이 .txt 등을 암호화하면 프로그램은 글자 대신 암호문을 읽게 된다.

규칙
  - 프로그램이 다시 읽는 파일은 DRM이 걸리지 않는 확장자(.dat, .json, .py)만 쓴다.
  - 그래도 암호화된 파일(다른 곳에서 가져온 파일 등)을 만나면, 알 수 없는 오류로 죽지 않고
    "어느 파일이 DRM에 걸린 것 같다, 이렇게 고쳐라"를 알려 준다.

판단 기준(글자 파일이어야 하는데)
  - NUL 바이트(0x00)가 있다 — 사람이 쓴 글자 파일에는 나오지 않는다(UTF-16 파일 제외: 메모장 '유니코드' 저장도 알려 줌)
  - UTF-8로도, CP949(한글 Windows 'ANSI')로도 풀리지 않는다
표준 라이브러리만 사용한다.
"""
import pathlib

HOWTO = ["메모장에서 이 파일이 정상으로 보이면: 내용을 모두 복사 → 메모장 '새로 만들기'에 붙여넣기 →",
         "'다른 이름으로 저장'에서 파일 형식 '모든 파일(*.*)', 인코딩 'UTF-8', 이름은 같은 이름의 .dat로 저장한 뒤 다시 실행하세요.",
         "(프로그램이 읽는 파일은 .dat·.json·.py만 씁니다. .txt로 저장하면 DRM이 다시 걸릴 수 있습니다)"]


def looks_encrypted(raw):
    """글자 파일로 보기 어려우면 이유 문자열, 괜찮으면 None."""
    head = raw[:65536]
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "UTF-16(메모장 '유니코드')로 저장된 파일 — UTF-8로 다시 저장 필요"
    if b"\x00" in head:
        return "글자 파일에 없는 0x00 바이트가 있음 — DRM 암호화 의심"
    for enc in ("utf-8-sig", "cp949"):
        try:
            head.decode(enc)
            return None
        except UnicodeDecodeError as exc:
            if exc.start >= len(head) - 4 and len(raw) > len(head):     # 64KB 경계에서 글자가 잘린 경우
                return None
    return "UTF-8로도 CP949로도 읽히지 않음 — DRM 암호화 의심"


def short(path):
    """도구 폴더(현재 폴더) 기준의 짧은 경로. 밖에 있으면 전체 경로."""
    p = pathlib.Path(path)
    try:
        return str(p.resolve().relative_to(pathlib.Path.cwd().resolve()))
    except (ValueError, OSError):
        return str(p)


def problem(path, why):
    return [f"파일을 글자로 읽을 수 없음: {short(path)}", f"이유: {why}"] + HOWTO


class DrmError(RuntimeError):
    """바이트로 직접 읽어 푸는 곳(설정 파일 읽기 등)에서 쓰는 오류. str()은 설명 줄을 이어 붙인 글."""
    drm = True

    def __init__(self, lines):
        super().__init__(lines)
        self.lines = lines

    def __str__(self):
        return "\n  ".join(self.lines)


def check_bytes(path, raw):
    why = looks_encrypted(raw)
    if why:
        raise DrmError(problem(path, why))


def show(exc, say=print):
    """진입점에서: DRM 관련 오류면 설명을 보여 주고 True."""
    if not getattr(exc, "drm", False):
        return False
    lines = getattr(exc, "lines", None) or (exc.args[0] if exc.args and isinstance(exc.args[0], list) else [str(exc)])
    say("")
    say("파일 문제로 진행할 수 없어 끝냅니다:")
    for ln in lines:
        say(f"  ✗ {ln}")
    return True


def install(exc_cls):
    """이 프로세스의 Path.read_text가 암호화된 파일을 만나면 exc_cls([설명 줄...])를 내게 한다."""
    if getattr(pathlib.Path.read_text, "_lca_drm", False):
        return
    orig = pathlib.Path.read_text

    def read_text(self, *args, **kwargs):
        errors = kwargs.get("errors") if "errors" in kwargs else (args[1] if len(args) > 1 else None)
        if errors in ("replace", "ignore", "surrogateescape", "backslashreplace"):
            return orig(self, *args, **kwargs)        # 깨진 글자를 감수하겠다고 한 읽기(로그 등)는 그대로 둔다
        raw = self.read_bytes()
        why = looks_encrypted(raw)
        if why:
            err = exc_cls(problem(self, why))
            err.drm = True
            raise err
        try:
            return orig(self, *args, **kwargs)
        except UnicodeDecodeError:
            err = exc_cls(problem(self, "지정한 인코딩으로 읽히지 않음 — DRM 암호화 또는 다른 인코딩 의심"))
            err.drm = True
            raise err
    read_text._lca_drm = True
    pathlib.Path.read_text = read_text
