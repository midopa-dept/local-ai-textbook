"""공통 시작 부품 — 장비 확인, 실행 환경 검사, 모델 고르기, llama-server 관리.

agent.py(모드 선택)와 모드 모듈(mode_task.py, mode_quiz.py, mode_pair.py)이 함께 쓴다.
모드 모듈은 bind(core)로 이 파일의 이름들을 받아 쓴다. 표준 라이브러리만 사용한다.
"""
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import types
import urllib.request

APP = Path(__file__).resolve().parent          # 프로그램 파일 폴더 (app)
BASE = APP.parent                                # start.bat이 있는 폴더
LLAMA = BASE / "llama"
MODELS = BASE / "models"
RESULTS = BASE / "results"
TASKS = BASE / "tasks"
QUIZZES = BASE / "quizzes"
PROJECTS = BASE / "projects"
COMMON = APP / "common.py"
IS_WIN = os.name == "nt"
SERVER_EXE = LLAMA / ("llama-server.exe" if IS_WIN else "llama-server")
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
LINE = "=" * 72
PORT = 18077
THREADS_FILE = BASE / "threads.dat"
REMOTE_TXT = BASE / "server.dat"      # 공유 서버 접속 설정 (주소가 비면 이 컴퓨터에서 직접 실행)
REMOTE = None                          # agent.py가 시작할 때 채운다 (None = 직접 실행)
VERIFIED_MODELS = {  # Mac·Windows 사전 시험에 실제로 사용한 GGUF
    "740185b21d22ceb83a11c3aa62ad5842ef32c70f6096d756bbee85a1e4ec34b8": "gemma4-e2b",
    "85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87": "gemma4-e4b",
}
DEFAULT_MODEL_FILE = "gemma-4-E2B-it-Q4_K_M.gguf"
# 프롬프트 캐시: 기존 도구는 --no-cache-prompt로 껐다. 이 도구는 켠다(옵션을 빼면 llama-server 기본값이 '켜짐').
# 매 턴 대화 전체를 다시 보내더라도, 앞부분이 같으면 서버가 이미 읽은 부분을 다시 계산하지 않아 CPU에서 크게 빨라진다.
SERVER_ARGS = ["--ctx-size", "8192", "--parallel", "1",
               "--batch-size", "512", "--ubatch-size", "128", "--fit", "off", "--jinja", "--no-context-shift",
               "--no-warmup", "--offline", "--no-webui", "--no-agent", "--cors-origins", "localhost",
               "--no-ui-mcp-proxy", "--no-models-autoload", "--no-mmproj", "--reasoning", "off",
               "--timeout", "600", "--verbosity", "4", "--log-colors", "off"]
MODE_ARGS = {"cpu": ["--gpu-layers", "0"], "cuda": ["--device", "CUDA0", "--gpu-layers", "99"]}


def say(text=""):
    print(text, flush=True)


def stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_file(path, label=None):
    if not path.is_file():
        return None              # 공유 서버 모드에서는 llama-server 실행 파일이 없을 수 있다
    h, size, done, last = hashlib.sha256(), path.stat().st_size, 0, time.time()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
            done += len(chunk)
            if label and time.time() - last > 1:
                print(f"\r  {label} 해시 계산 중... {done * 100 // max(size, 1)}%", end="", flush=True)
                last = time.time()
    if label:
        print(f"\r  {label} 해시 계산 완료            ", flush=True)
    return h.hexdigest()


class Rejected(Exception):
    pass


# DRM 대응: 이 프로세스의 Path.read_text가 암호화된 파일을 만나면 Rejected(설명 줄)를 낸다 → 각 모드의 '✗' 안내로 보임
load_module("lca_drm", APP / "drm.py").install(Rejected)


def common():
    return load_module("lca_common", COMMON)


def remote_mod():
    return load_module("lca_remote", APP / "remote.py")


def load_remote():
    """server.dat를 읽어 REMOTE를 정한다. 주소가 비었으면 None(직접 실행)."""
    global REMOTE
    r = remote_mod()
    try:
        REMOTE = r.load(REMOTE_TXT)
    except r.RemoteError as exc:
        raise Rejected(exc.args[0])
    return REMOTE


def probe_machine():
    """이 컴퓨터의 CPU·메모리·GPU와 llama 빌드를 읽어 실행 방식(CPU/GPU)과 스레드 수를 정한다."""
    c = common()
    info = c.machine_info()
    if REMOTE:     # 공유 서버 사용: 이 컴퓨터에서는 모델을 돌리지 않으므로 llama 확인을 하지 않는다
        return dict(info=info, devices_text="", cuda=[], mode="remote", threads=None, threads_why="공유 서버")
    r = subprocess.run([str(SERVER_EXE), "--list-devices"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    devices_text = (r.stdout + r.stderr).strip()
    cuda = c.parse_devices(devices_text)
    override = THREADS_FILE.read_text(encoding="utf-8-sig", errors="replace") if THREADS_FILE.is_file() else None
    threads, why = c.choose_threads(info, override)
    return dict(info=info, devices_text=devices_text, cuda=cuda, mode="cuda" if cuda else "cpu", threads=threads, threads_why=why)


def gb(n):
    return f"{n / (1024 ** 3):.1f} GB" if n else "알 수 없음"


def show_machine(m):
    i = m["info"]
    say("")
    say("[장비 확인] 이 컴퓨터에 맞춰 실행 방식을 정합니다.")
    sock = f" ×{i['sockets']} 소켓" if (i.get("sockets") or 1) > 1 else ""
    cores = f"물리 {i['physical_cores']}코어 / 논리 {i['logical_cores']}" if i.get("physical_cores") else f"논리 {i['logical_cores']}"
    say(f"  CPU     : {i.get('cpu_name') or '이름 읽기 실패'}{sock}, {cores}")
    say(f"  메모리  : 전체 {gb(i.get('ram_total'))}, 지금 여유 {gb(i.get('ram_free'))}")
    if m["mode"] == "remote":
        say(f"  실행 방식: 공유 서버 {REMOTE['url']} (이 컴퓨터에서는 모델을 띄우지 않음 — server.dat)")
        return
    for g in m["cuda"]:
        say(f"  GPU     : {g['id']} {g['name']} (VRAM 전체 {gb(g['total'])}, 여유 {gb(g['free'])})  ← llama가 CUDA 빌드라 GPU를 씁니다")
    if not m["cuda"]:
        for g in i.get("nvidia", []):
            say(f"  GPU     : {g['name']} (VRAM {gb(g['total'])}) — 하지만 llama 폴더가 CPU 빌드라 GPU를 쓰지 않습니다")
            say("            ※ GPU로 돌리려면 llama 폴더를 CUDA 빌드로 바꾸세요 (README 2절)")
        if not i.get("nvidia"):
            say("  GPU     : 없음 (또는 llama가 GPU를 찾지 못함)")
    say(f"  실행 방식: {'GPU (CUDA0, 모든 층을 GPU에)' if m['mode'] == 'cuda' else 'CPU'}, 스레드 {m['threads']} ({m['threads_why']})")


# ------------------------------------------------------------------ 검사
def check_environment(files):
    problems = []
    if not str(BASE).isascii():
        problems.append(f"이 폴더 경로에 한글·특수문자가 있음 → 영문 경로로 옮기세요: {BASE}")
    if sys.version_info < (3, 12):
        problems.append(f"Python 3.12 이상 필요 (현재 {sys.version.split()[0]})")
    for f in files:
        if not f.is_file():
            problems.append(f"{f.name} 없음")
    if REMOTE:
        return problems          # 공유 서버 사용: llama·models 폴더가 없어도 된다
    if not SERVER_EXE.is_file():
        problems.append(f"llama\\{SERVER_EXE.name} 없음 → llama.cpp 실행 파일 폴더 내용을 llama 폴더에 넣으세요")
    if not MODELS.is_dir() or not [p for p in MODELS.glob("*.gguf") if "mmproj" not in p.name.lower()]:
        problems.append("models 폴더에 GGUF 모델 파일 없음")
    return problems


def pick_model(cfg, machine):
    """models 폴더의 GGUF를 번호로 보여 주고 고르게 한다. Enter는 기본값. 메모리 적합도를 함께 표시한다."""
    c = common()
    if machine["mode"] == "cuda":
        avail, where = (machine["cuda"][0].get("free"), "GPU 여유 VRAM")
    else:
        avail, where = (machine["info"].get("ram_free"), "여유 RAM")
    ggufs = sorted(p for p in MODELS.glob("*.gguf") if "mmproj" not in p.name.lower())
    cache = read_json(RESULTS / "model-hash-cache.json") or {}
    default = None
    for want in (cfg.get("model"), DEFAULT_MODEL_FILE):
        if want and isinstance(want, str) and (MODELS / want).is_file():
            default = ggufs.index(MODELS / want)
            break
    if default is None:
        default = 0
    say("")
    say(f"[2단계] 사용할 AI 모델을 고르세요. (models 폴더에 있는 파일, 메모리 적합도는 {where} {gb(avail)} 기준 대략값)")
    fits = []
    for i, p in enumerate(ggufs, 1):
        st = p.stat()
        digest = cache.get(f"{p.name}|{st.st_size}|{int(st.st_mtime)}")
        mark = "  ← 사전 시험 완료" if digest in VERIFIED_MODELS else ""
        fit, need = c.model_fit(st.st_size, avail)
        fits.append(fit)
        say(f"  {i}. {p.name}  ({st.st_size / 1e9:.1f} GB)  [{fit} {c.FIT_TEXT[fit]}, 필요 약 {gb(need)}]{mark}")
    say("  큰 모델일수록 더 정확할 수 있지만 느립니다. 잘 모르겠으면 그냥 Enter를 누르세요.")
    try:
        v = input(f"모델 번호 [Enter = {default + 1}번]: ").strip()
    except EOFError:
        v = ""
    if v == "":
        k = default
    elif v.isdigit() and 1 <= int(v) <= len(ggufs):
        k = int(v) - 1
    else:
        raise Rejected([f"모델 번호가 목록에 없음: {v!r}"])
    if fits[k] == "✗":
        say(f"  ※ {ggufs[k].name}은(는) 이 컴퓨터의 {where}보다 클 가능성이 높습니다. 로드에 실패하거나 매우 느릴 수 있습니다.")
        try:
            if input("  그래도 실행할까요? (y = 실행 / Enter = 그만): ").strip().lower() != "y":
                raise Rejected(["메모리 부족이 예상되어 실행하지 않음 → 더 작은 모델을 고르세요"])
        except EOFError:
            raise Rejected(["메모리 부족이 예상되어 실행하지 않음"])
    return ggufs[k]


def model_identity(path):
    RESULTS.mkdir(exist_ok=True)
    cache_file = RESULTS / "model-hash-cache.json"
    cache = read_json(cache_file) or {}
    st = path.stat()
    key = f"{path.name}|{st.st_size}|{int(st.st_mtime)}"
    digest = cache.get(key) or sha256_file(path, path.name)
    cache[key] = digest
    write_json(cache_file, cache)
    alias = VERIFIED_MODELS.get(digest) or ("local-" + "".join(c if c.isalnum() else "-" for c in path.stem.lower())[:40].strip("-"))
    return dict(file=path.name, size=st.st_size, sha256=digest, alias=alias, verified=digest in VERIFIED_MODELS)


# ------------------------------------------------------------------ 서버
def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) != 0


class Server:
    def __init__(self, model_path, model, machine, extra_args=()):
        self.model_path, self.model, self.machine, self.extra_args = model_path, model, machine, list(extra_args)
        self.proc, self.info, self.ready_s = None, {}, None

    def start(self, folder):
        self.info["devices"] = self.machine["devices_text"]
        for key, flag in (("version", "--version"), ("help", "--help")):
            r = subprocess.run([str(SERVER_EXE), flag], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            self.info[key] = (r.stdout + r.stderr).strip()
            if key == "version" and r.returncode != 0:
                raise Rejected([f"llama-server --version 실패 (DLL 누락 등):\n{self.info[key][-600:]}"])
        self.mode = self.machine["mode"]
        self.threads, self.threads_why = self.machine["threads"], self.machine["threads_why"]
        if remote_mod().shared_server_hint():
            say("  ※ 이 컴퓨터에 공유 서버(LCA_SERVER)가 떠 있습니다. 여기서 모델을 또 띄우면 메모리를 두 번 씁니다.")
            say("     같이 쓰려면 server.dat에 주소=http://127.0.0.1:8080 과 키를 적으세요.")
        self.port = PORT
        while not port_free(self.port):
            self.port += 1
        self.command = [str(SERVER_EXE), "--model", str(self.model_path), "--alias", self.model["alias"],
                        "--host", "127.0.0.1", "--port", str(self.port),
                        "--threads", str(self.threads), "--threads-batch", str(self.threads)] + SERVER_ARGS + self.extra_args + MODE_ARGS[self.mode]
        missing = [a for a in self.command[1:] if a.startswith("--") and a not in self.info["help"]]
        if missing:
            raise Rejected([f"이 llama-server 빌드에서 확인되지 않은 옵션: {missing}"])
        self.folder = folder
        self.out_f = (folder / "server.stdout.dat").open("w", encoding="utf-8")
        self.err_f = (folder / "server.stderr.dat").open("w", encoding="utf-8")
        self.t0 = time.time()
        self.proc = subprocess.Popen(self.command, stdout=self.out_f, stderr=self.err_f, stdin=subprocess.DEVNULL,
                                     creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if IS_WIN else 0,
                                     start_new_session=not IS_WIN)
        say(f"  서버 시작: {self.mode.upper()}, 스레드 {self.threads} ({self.threads_why}), 127.0.0.1:{self.port}, 모델 {self.model['alias']} (PID {self.proc.pid})")
        while time.time() - self.t0 < 300:
            if self.proc.poll() is not None:
                self.err_f.flush()
                tail = (folder / "server.stderr.dat").read_text(encoding="utf-8", errors="replace")[-1500:]
                hint = ("\n    → 메모리(GPU라면 VRAM)가 부족했을 수 있습니다. 더 작은 모델을 고르세요."
                        if any(w in tail.lower() for w in ("out of memory", "failed to allocate", "unable to allocate", "cudamalloc")) else "")
                raise Rejected([f"서버가 준비 전에 종료됨 (종료 코드 {self.proc.returncode}). 로그 끝부분:\n{tail}{hint}"])
            try:
                with HTTP.open(f"http://127.0.0.1:{self.port}/health", timeout=2) as r:
                    if json.loads(r.read() or b"{}").get("status") == "ok":
                        self.ready_s = time.time() - self.t0
                        print(f"\r  모델 준비 완료 ({self.ready_s:.1f}초)                 ", flush=True)
                        return
            except (OSError, ValueError):
                pass
            print(f"\r  모델 불러오는 중... {int(time.time() - self.t0)}초", end="", flush=True)
            time.sleep(0.5)
        raise Rejected(["서버가 300초 안에 준비되지 않음"])

    def runner_args(self):
        return ["--port", str(self.port)]

    def env(self):
        return None

    def stop(self):
        if self.proc is None:
            return None
        how = "already_exited"
        if self.proc.poll() is None:
            try:
                os.kill(self.proc.pid, signal.CTRL_BREAK_EVENT) if IS_WIN else self.proc.send_signal(signal.SIGINT)
                self.proc.wait(timeout=15)
                how = "graceful_signal"
            except (subprocess.TimeoutExpired, OSError):
                self.proc.kill()
                self.proc.wait()
                how = "kill"
        self.out_f.close()
        self.err_f.close()
        say(f"  서버 종료 ({how}, 종료 코드 {self.proc.returncode})")
        return how


def prepare_server(cfg, machine, extra_args=(), need_ctx=8192):
    """직접 실행이면 모델을 골라 Server를, 공유 서버면 RemoteServer를 만든다. (server, model)"""
    if REMOTE:
        r = remote_mod()
        server = r.RemoteServer(REMOTE, need_ctx=need_ctx, say=say)
        try:
            model = server.connect()
        except r.RemoteError as exc:
            raise Rejected(exc.args[0])
        say(f"  ✓ 공유 서버 모델 {model['alias']} ({model['file']}) — 모델 파일 해시는 서버 쪽에 있어 여기서는 확인하지 않음")
        return server, model
    model_path = pick_model(cfg, machine)
    model = model_identity(model_path)
    say(f"  ✓ 모델 {model['file']} ({'사전 시험 완료' if model['verified'] else '사전 시험 목록에 없는 모델 — 결과가 다를 수 있음'})")
    return Server(model_path, model, machine, extra_args), model
