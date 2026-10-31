"""공유 AI 서버 접속 — 도구 폴더의 server.dat에 주소가 있으면, 이 컴퓨터에서 llama-server를 띄우는 대신 그 서버에 붙는다.

  server.dat 주소가 비어 있음  → 지금처럼 이 컴퓨터에서 직접 모델을 띄운다 (llama·models 폴더 필요)
  server.dat 주소가 있음       → 공유 서버(LCA_SERVER)에 접속한다 (llama·models 폴더 불필요)
                                워크스테이션 자신에서도 주소=http://127.0.0.1:8080 으로 같은 방식으로 쓸 수 있다

- 키는 'Authorization: Bearer' 헤더로만 보낸다. 실행기(별도 프로세스)에는 명령줄이 아니라 환경 변수로 넘긴다
  (명령줄은 다른 사용자가 프로세스 목록에서 볼 수 있음).
- 프록시를 쓰지 않는다. HTTPS 서버면 server.dat의 CA 파일만 신뢰한다(시스템 저장소 불필요).
표준 라이브러리만 사용한다.
"""
import ipaddress
import json
import os
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

ENV_KEY, ENV_CA = "LCA_API_KEY", "LCA_CA_FILE"
TEMPLATE = """# 공유 AI 서버(워크스테이션의 LCA_SERVER)에 접속해서 쓸 때만 적습니다.
# 주소를 비워 두면 지금처럼 이 컴퓨터에서 직접 모델을 띄웁니다(llama·models 폴더 필요).
주소=          # 예: http://10.1.2.50:8080   (워크스테이션 자신에서 공유 서버를 쓸 때: http://127.0.0.1:8080)
키=            # 공유 서버 관리자에게 받은 키 (keys.dat의 한 줄). 이 파일은 다른 사람과 공유하지 마세요
CA파일=        # (공유 서버가 HTTPS일 때만) 받은 lca-ca.dat 파일 경로. HTTP면 비움
"""


class RemoteError(Exception):
    pass


def _drm():
    import importlib.util
    spec = importlib.util.spec_from_file_location("lca_drm", Path(__file__).resolve().parent / "drm.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load(path):
    """server.dat를 읽는다. 없으면 빈 양식을 만든다. 주소가 비었으면 None(직접 실행)."""
    path = Path(path)
    if not path.is_file():
        path.write_text(TEMPLATE, encoding="utf-8")
        return None
    raw = path.read_bytes()
    why = _drm().looks_encrypted(raw)
    if why:
        raise RemoteError(_drm().problem(path, why))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949", errors="replace")
    vals = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = (x.strip() for x in line.split("=", 1))
            vals[k] = v
    url = vals.get("주소", "").rstrip("/")
    if not url:
        return None
    u = urllib.parse.urlparse(url)
    problems = []
    if u.scheme not in ("http", "https") or not u.hostname or u.path not in ("", "/") or u.query:
        problems.append(f"server.dat 주소 형식이 잘못됨: {url!r} (예: http://10.1.2.50:8080)")
    key = vals.get("키", "")
    if not key:
        problems.append("server.dat에 키가 없음 (공유 서버 관리자에게 받은 키를 적으세요)")
    ca = vals.get("CA파일", "")
    if ca:
        cap = Path(ca) if Path(ca).is_absolute() else path.parent / ca
        if not cap.is_file():
            problems.append(f"server.dat의 CA파일이 없음: {cap}")
        ca = str(cap)
    if u.scheme == "https" and not ca:
        problems.append("https 주소인데 CA파일이 없음 (공유 서버의 cert\\lca-ca.dat를 받아 경로를 적으세요)")
    if problems:
        raise RemoteError(problems)
    return dict(url=url, key=key, ca=ca or None, host=u.hostname,
                loopback=_is_loopback(u.hostname))


def _is_loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def opener(url, ca=None):
    """프록시 없이 접속하는 opener. HTTPS면 지정한 CA만 신뢰한다."""
    handlers = [urllib.request.ProxyHandler({})]
    if url.startswith("https"):
        ctx = ssl.create_default_context(cadata=Path(ca).read_bytes()) if ca else ssl.create_default_context()
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    return urllib.request.build_opener(*handlers)


def headers(key, extra=None):
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    h.update(extra or {})
    return h


def runner_target(opt_port, opt_base_url):
    """실행기 쪽: (채팅 URL, opener, 헤더). 원격이면 키·CA는 환경 변수에서 읽는다."""
    if opt_base_url:
        key, ca = os.environ.get(ENV_KEY), os.environ.get(ENV_CA) or None
        return opt_base_url.rstrip("/") + "/v1/chat/completions", opener(opt_base_url, ca), headers(key)
    base = f"http://127.0.0.1:{opt_port}"
    return base + "/v1/chat/completions", opener(base), headers(None)


def _get(op, url, key, path, timeout=15):
    req = urllib.request.Request(url + path, headers=headers(key))
    with op.open(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


class RemoteServer:
    """공유 서버를 로컬 Server와 같은 모양으로 다룬다 (start/stop, runner_args, env, model, info ...)."""

    def __init__(self, remote, need_ctx=8192, need_vision=False, say=print):
        self.remote, self.need_ctx, self.need_vision, self.say = remote, need_ctx, need_vision, say
        self.url, self.key, self.ca = remote["url"], remote["key"], remote["ca"]
        self.op = opener(self.url, self.ca)
        self.mode, self.threads, self.threads_why, self.port = "remote", None, "공유 서버", None
        self.command = ["(공유 서버)", self.url]
        self.info, self.ready_s, self.props = {}, None, {}
        self.model = None
        self.proc = None

    def connect(self):
        """접속·키·모델·대화 길이·이미지 지원을 확인하고 model 정보를 돌려준다."""
        t0 = time.time()
        try:
            _get(self.op, self.url, None, "/health", timeout=10)
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise RemoteError([f"공유 서버에 연결하지 못함: {self.url} ({getattr(exc, 'reason', exc)})",
                               "워크스테이션에서 serve.bat이 실행 중인지, 주소·포트·방화벽을 확인하세요"])
        try:
            props = _get(self.op, self.url, self.key, "/props")
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise RemoteError(["공유 서버가 키를 거절함 (server.dat의 키를 확인하세요)"])
            raise RemoteError([f"공유 서버 /props 오류 {exc.code}"])
        except (OSError, ValueError) as exc:
            raise RemoteError([f"공유 서버 정보를 읽지 못함: {exc}"])
        self.props = props
        alias = props.get("model_alias") or ""
        if not alias:
            try:
                alias = _get(self.op, self.url, self.key, "/v1/models")["data"][0]["id"]
            except (OSError, ValueError, KeyError, IndexError):
                alias = "unknown"
        n_ctx = (props.get("default_generation_settings") or {}).get("n_ctx")
        vision = bool((props.get("modalities") or {}).get("vision"))
        problems = []
        if n_ctx and n_ctx < self.need_ctx:
            problems.append(f"공유 서버의 한 명당 대화 길이 {n_ctx} < 이 도구에 필요한 {self.need_ctx} "
                            "(LCA_SERVER의 server.dat에서 한명당대화길이를 늘려 다시 시작)")
        if self.need_vision and not vision:
            problems.append("공유 서버 모델이 이미지를 읽지 못함 (LCA_SERVER가 mmproj 없이 떠 있음 → server.dat의 mmproj 확인)")
        if problems:
            raise RemoteError(problems)
        self.ready_s = time.time() - t0
        file = Path(props.get("model_path") or alias).name
        self.info = dict(version=props.get("build_info"), devices="", help="", remote_url=self.url,
                         slots=props.get("total_slots"), n_ctx=n_ctx, vision=vision)
        self.model = dict(file=file, alias=alias, sha256=None, size=None, verified=False, remote=True)
        return self.model

    def start(self, folder=None):
        if self.model is None:
            self.connect()
        if folder:
            (Path(folder) / "remote_server.json").write_text(json.dumps(dict(
                url=self.url, build=self.info.get("version"), model=self.model, slots=self.info.get("slots"),
                n_ctx=self.info.get("n_ctx"), vision=self.info.get("vision")), ensure_ascii=False, indent=2), encoding="utf-8")
        self.say(f"  공유 서버 사용: {self.url}  모델 {self.model['alias']} ({self.info.get('version')}), "
                 f"동시 {self.info.get('slots')}명, 한 명당 대화 {self.info.get('n_ctx')}")

    def stop(self):
        return "remote_not_stopped"      # 공유 서버는 다른 사람도 쓰므로 끄지 않는다

    def runner_args(self):
        return ["--base-url", self.url]

    def env(self):
        e = dict(os.environ)
        e[ENV_KEY] = self.key
        if self.ca:
            e[ENV_CA] = self.ca
        return e


def shared_server_hint(port=8080):
    """이 컴퓨터에 공유 서버가 떠 있는지(직접 실행 모드에서 메모리 중복 안내용)."""
    try:
        op = opener("http://127.0.0.1")
        with op.open(f"http://127.0.0.1:{port}/health", timeout=1.5) as r:
            return b"ok" in r.read()
    except (OSError, ValueError):
        return False
