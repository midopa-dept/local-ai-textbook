#!/usr/bin/env python3
"""VULN-LAB 순차 처리. Python 3.9+ 표준 라이브러리만 사용한다."""
import sys
if sys.version_info < (3, 9):
    raise SystemExit('Python 3.9 이상이 필요합니다. 업그레이드하지 말고 교관에게 현재 버전을 알려 주세요.')
import ctypes
import hashlib
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib import error, request

BASE = Path(__file__).resolve().parent
SOURCE_COMMIT = '16d74ea15b845c5fb0af7d94cf5898890c170095'
CASES_SHA256 = 'b04af63f08f93ae0d3a3a7b9bec0af5f4e657c37286da5693f052ac59e2482b7'
SPEC_SHA256 = '7d98fd185f0f4169118418d15cf6dcdcbb7bd407b563b5adf69e57ffd82e7d0b'
IDLE_SECONDS = 60
TOTAL_SECONDS = 180
CANCEL_REQUESTED = threading.Event()
ALL_CASES = ['V-%02d' % n for n in range(1, 11)]


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    """같은 볼륨 임시 파일을 fsync 후 교체. 실패 시 이전 JSON 보존."""
    path = Path(path)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('x', encoding='utf-8', newline='\n') as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            tmp.unlink()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def local_path(root, text):
    p = Path(text).expanduser()
    return (p if p.is_absolute() else root / p).resolve()


class BatchError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise BatchError('redirect', '로컬 서버의 리다이렉트는 허용하지 않습니다.')


class API:
    def __init__(self, port):
        if type(port) is not int or not 1024 <= port <= 65535:
            raise BatchError('config', 'port는 1024~65535 정수여야 합니다.')
        self.port = port
        self.base = 'http://127.0.0.1:%d' % port
        self.opener = request.build_opener(request.ProxyHandler({}), NoRedirect())

    def open(self, path, body=None, timeout=5):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
        req = request.Request(self.base + path, data=data, headers={'Content-Type': 'application/json'})
        return self.opener.open(req, timeout=timeout)

    def json(self, path, body=None, timeout=5):
        try:
            with self.open(path, body, timeout) as r:
                return json.loads(r.read(2 * 1024 * 1024 + 1).decode('utf-8'))
        except error.HTTPError as exc:
            raise BatchError('http_%d' % exc.code, '서버 HTTP 오류 %d (%s)' % (exc.code, path)) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise BatchError('timeout', '서버 응답 시간 초과 (%s)' % path) from exc
        except (ValueError, UnicodeError) as exc:
            raise BatchError('response_format', '서버 JSON 형식 오류 (%s)' % path) from exc
        except error.URLError as exc:
            raise BatchError('connection', '서버에 연결할 수 없습니다 (%s)' % path) from exc


def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=1):
            return True
    except OSError:
        return False


def group_members(pgid):
    """POSIX 전용. 신호 전에 이번 세션 소속을 확인한다. 좀비는 실행 중이 아님."""
    data = subprocess.check_output(['ps', '-axo', 'pid=,pgid=,stat='], text=True, timeout=3)
    found = []
    for line in data.splitlines():
        pid, group, state = line.split(None, 2)
        if int(group) == pgid and not state.startswith('Z'):
            try:
                if os.getsid(int(pid)) == pgid:
                    found.append(int(pid))
            except ProcessLookupError:
                pass
    return found


class WindowsJob:
    """이번 자식만 할당하는 Job. 핸들 기반 종료로 PID 재사용을 피한다."""
    def __init__(self, process):
        from ctypes import wintypes as W
        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ('r', 'w', 'o', 'rb', 'wb', 'ob')]
        class BASIC(ctypes.Structure):
            _fields_ = [('pt', ctypes.c_longlong), ('jt', ctypes.c_longlong), ('flags', W.DWORD),
                        ('min', ctypes.c_size_t), ('max', ctypes.c_size_t), ('active', W.DWORD),
                        ('affinity', ctypes.c_size_t), ('priority', W.DWORD), ('scheduling', W.DWORD)]
        class EXT(ctypes.Structure):
            _fields_ = [('basic', BASIC), ('io', IO), ('process', ctypes.c_size_t),
                        ('job', ctypes.c_size_t), ('peakprocess', ctypes.c_size_t), ('peakjob', ctypes.c_size_t)]
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.k.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
        self.k.CreateJobObjectW.restype = W.HANDLE
        for name, args in [('SetInformationJobObject', [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]),
                           ('AssignProcessToJobObject', [W.HANDLE, W.HANDLE]),
                           ('QueryInformationJobObject', [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.c_void_p]),
                           ('TerminateJobObject', [W.HANDLE, W.UINT]), ('CloseHandle', [W.HANDLE])]:
            getattr(self.k, name).argtypes = args
            getattr(self.k, name).restype = W.BOOL
        self.handle = self.k.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), 'Job 생성 실패')
        ext = EXT(); ext.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE
        if not self.k.SetInformationJobObject(self.handle, 9, ctypes.byref(ext), ctypes.sizeof(ext)) or not self.k.AssignProcessToJobObject(self.handle, W.HANDLE(int(process._handle))):
            self.close()
            raise OSError(ctypes.get_last_error(), 'Job 할당 실패: 실제 Windows 검증 필요')

    def alive(self):
        # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: 4 LARGE_INTEGER + 4 DWORD
        info = (ctypes.c_ubyte * 48)()
        if not self.k.QueryInformationJobObject(self.handle, 1, ctypes.byref(info), 48, None):
            raise OSError(ctypes.get_last_error(), 'Job 생존 조회 실패')
        return int.from_bytes(bytes(info)[40:44], 'little') != 0

    def kill(self):
        if not self.k.TerminateJobObject(self.handle, 1):
            raise OSError(ctypes.get_last_error(), 'Job 종료 실패')

    def close(self):
        if self.handle:
            self.k.CloseHandle(self.handle); self.handle = None


class OwnedProcess:
    def __init__(self, command, folder):
        self.events = []; self.job = None; self.files = []
        self.files = [(folder / name).open('wb') for name in ('server.stdout.txt', 'server.stderr.txt')]
        env = {k: v for k, v in os.environ.items() if not k.startswith(('LLAMA_', 'GGML_'))}
        kw = {'start_new_session': True} if os.name != 'nt' else {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP}
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=self.files[0], stderr=self.files[1], env=env, shell=False, **kw)
            self.pid = self.process.pid
            self.pgid = self.pid if os.name != 'nt' else None
            self.events.append({'at': now(), 'event': 'start', 'pid': self.pid, 'pgid': self.pgid, 'wrapper': None})
            if os.name == 'nt':
                try:
                    self.job = WindowsJob(self.process)
                except BaseException:
                    self.process.terminate(); self.process.wait(timeout=5)
                    raise
        except BaseException:
            for f in self.files: f.close()
            raise

    def alive(self):
        if os.name == 'nt':
            return self.job.alive()
        return bool(group_members(self.pgid))

    def stop(self, grace=3):
        try:
            if self.alive():
                self.events.append({'at': now(), 'event': 'TERM'})
                if os.name == 'nt':
                    try: self.process.send_signal(signal.CTRL_BREAK_EVENT)
                    except OSError: pass
                else:
                    if self.pgid == os.getpgrp():
                        raise BatchError('cleanup', '부모 그룹 신호 전달 거부')
                    try: os.killpg(self.pgid, signal.SIGTERM)
                    except ProcessLookupError: pass
                until = time.monotonic() + grace
                while self.alive() and time.monotonic() < until:
                    time.sleep(.05)
                if self.alive():
                    self.events.append({'at': now(), 'event': 'KILL'})
                    if os.name == 'nt': self.job.kill()
                    else:
                        try: os.killpg(self.pgid, signal.SIGKILL)
                        except ProcessLookupError: pass
                until = time.monotonic() + 5
                while self.alive() and time.monotonic() < until:
                    time.sleep(.05)
            remains = self.alive()
            self.process.wait(timeout=2)
            self.events.append({'at': now(), 'event': 'exit_confirmed' if not remains else 'residual', 'returncode': self.process.returncode})
            if remains: raise BatchError('cleanup', '이번 실행의 잔존 프로세스가 있습니다.')
        finally:
            if self.job: self.job.close()
            for f in self.files: f.close()


def mac_sample(pid=None):
    def command(args):
        return subprocess.check_output(args, text=True, timeout=3)
    swap = command(['sysctl', '-n', 'vm.swapusage'])
    pressure = int(command(['sysctl', '-n', 'kern.memorystatus_vm_pressure_level']).strip())
    vm = command(['vm_stat'])
    page = int(re.search(r'page size of (\d+)', vm)[1])
    free = int(re.search(r'Pages free:\s+(\d+)', vm)[1]) * page
    pressure_query = command(['memory_pressure', '-Q'])
    free_percent = int(re.search(r'System-wide memory free percentage: (\d+)%', pressure_query)[1])
    rss = None
    if pid:
        rows = command(['ps', '-axo', 'pid=,rss='])
        rss = next((int(s.split()[1]) * 1024 for s in rows.splitlines() if int(s.split()[0]) == pid), None)
    return {'at': now(), 'swap_mib': float(re.search(r'used = ([\d.]+)M', swap)[1]),
            'pressure': pressure, 'free_bytes': free, 'memory_pressure_free_percent': free_percent, 'model_rss_bytes': rss}


class Monitor:
    def __init__(self, owned, folder):
        self.owned = owned; self.folder = folder
        self.stop_event = threading.Event(); self.error = None; self.samples = []; self.thread = None
        self.baseline = None
        if sys.platform == 'darwin':
            for i in range(3):
                self.samples.append(mac_sample())
                if i < 2: time.sleep(1)
            self.baseline = self.samples[-1]
            atomic_json(folder / 'resources.json', {'phase': 'preflight', 'samples': self.samples})
            if any(s['pressure'] != 1 or s['memory_pressure_free_percent'] < 40 for s in self.samples) or max(s['swap_mib'] for s in self.samples) - min(s['swap_mib'] for s in self.samples) > 16:
                raise BatchError('resource', '시작 전 3표본의 Mac 압력/여유 RAM/swap 안정 조건 미충족')
            self.thread = threading.Thread(target=self.watch, daemon=True); self.thread.start()

    def watch(self):
        severe = high = 0
        while not self.stop_event.is_set():
            try:
                s = mac_sample(self.owned.pid if self.owned else None); self.samples.append(s)
                severe = severe + 1 if s['pressure'] >= 4 else 0
                high = high + 1 if (s['model_rss_bytes'] or 0) > 10 * 1024**3 else 0
                if s['swap_mib'] - self.baseline['swap_mib'] >= 1024 or severe >= 3 or high >= 3:
                    self.error = BatchError('resource', 'swap 증가 1GiB 또는 지속 압력/RSS 한계 초과')
            except Exception as exc:
                self.error = BatchError('measurement', '자원 측정 실패: ' + str(exc))
            self.stop_event.wait(1)

    def check(self):
        if CANCEL_REQUESTED.is_set(): raise KeyboardInterrupt()
        if self.error: raise self.error

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
            if self.thread.is_alive(): raise BatchError('measurement', '측정 종료 확인 실패')
            self.samples.append(mac_sample())
        atomic_json(self.folder / 'resources.json', {'scope': 'system swap/pressure; direct server PID RSS samples, not peak RSS', 'platform': sys.platform, 'unavailableReason': None if self.baseline else 'Windows 자원 계측은 미구현/미검증', 'samples': self.samples, 'error': str(self.error) if self.error else None})


def load_inputs(root):
    if sha(root / 'inputs/cases.json') != CASES_SHA256:
        raise BatchError('inputs', '배포된 원본 사례 파일 해시가 다릅니다.')
    bundle = json.loads((root / 'inputs/cases.json').read_text(encoding='utf-8'))
    spec_raw = (root / 'inputs/SPEC.md').read_bytes()
    if bundle['sourceCommit'] != SOURCE_COMMIT or bundle['datasetVersion'] != 'ten-case-v1':
        raise BatchError('inputs', '승인된 데이터 버전이 아닙니다.')
    if hashlib.sha256(spec_raw).hexdigest() != SPEC_SHA256:
        raise BatchError('inputs', 'SPEC 해시가 다릅니다. 교관에게 확인하세요.')
    if [c['caseId'] for c in bundle['cases']] != ALL_CASES:
        raise BatchError('inputs', '사례 ID 10건의 순서·중복·누락을 확인하세요.')
    return bundle, spec_raw.decode('utf-8')


def messages_for(spec, case):
    # 교관 자료는 읽지 않는다. 다른 사례/답변/과거 대화는 넣지 않는다.
    return [{'role': 'system', 'content': spec},
            {'role': 'user', 'content': '다음 한 사례만 공통 SPEC에 따라 한국어로 판단해 주세요.\n' + json.dumps(case, ensure_ascii=False, indent=2)}]


def server_command(config, root):
    binary = local_path(root, config['server_path']); model = local_path(root, config['model_path'])
    for p, key in ((binary, 'server_sha256'), (model, 'model_sha256')):
        if not p.is_file() or not re.fullmatch('[0-9a-f]{64}', config.get(key, '')) or sha(p) != config[key]:
            raise BatchError('files', '실행 파일/모델 경로와 교관 확인 SHA-256을 확인하세요: ' + p.name)
    version = subprocess.check_output([str(binary), '--version'], text=True, stderr=subprocess.STDOUT, timeout=10)
    if '11721' not in version:
        raise BatchError('version', '검증 대상 llama-server b11721이 아닙니다.')
    args = [str(binary), '--model', str(model), '--host', '127.0.0.1', '--port', str(config['port']),
            '--alias', config['model_id'], '--ctx-size', '4096', '--parallel', '1', '--threads', '4',
            '--threads-batch', '4', '--batch-size', '512', '--ubatch-size', '128', '--device', 'none',
            '--gpu-layers', '0', '--no-kv-offload', '--no-op-offload', '--fit', 'off', '--jinja',
            '--no-context-shift', '--no-warmup', '--offline', '--no-webui', '--no-agent', '--cors-origins', 'localhost',
            '--no-ui-mcp-proxy', '--no-models-autoload', '--no-mmproj', '--no-cache-prompt',
            '--reasoning-format', 'none', '--skip-chat-parsing', '--timeout', '180', '--log-colors', 'off']
    return args, version


def verify_server(api, config, root):
    health = api.json('/health'); models = api.json('/v1/models'); props = api.json('/props')
    if health.get('status') != 'ok': raise BatchError('health', '서버가 준비되지 않았습니다.')
    if [m.get('id') for m in models.get('data', [])] != [config['model_id']]:
        raise BatchError('model_mismatch', '서버 모델 식별자가 설정과 다릅니다. 요청하지 않습니다.')
    actual = props.get('model_path')
    if not isinstance(actual, str) or local_path(root, actual) != local_path(root, config['model_path']):
        raise BatchError('model_mismatch', '서버 모델 경로를 확인할 수 없거나 설정과 다릅니다.')
    if props.get('total_slots') != 1 or props.get('default_generation_settings', {}).get('n_ctx') != 4096:
        raise BatchError('server_config', '서버는 단일 슬롯 / context 4096이어야 합니다.')
    if not str(props.get('build_info', '')).startswith('b11721-') or props.get('cors_proxy_enabled') is not False:
        raise BatchError('server_config', '기존 서버 빌드 b11721 및 agent/CORS proxy 비활성 상태를 확인할 수 없습니다.')
    if not isinstance(props.get('chat_template'), str) or not props['chat_template']:
        raise BatchError('template', '서버의 실제 채팅 템플릿을 확인할 수 없습니다.')
    slots = api.json('/slots')
    if not isinstance(slots, list) or any(s.get('is_processing') for s in slots):
        raise BatchError('busy', '기존 서버가 다른 요청을 처리 중입니다.')
    return {'health': health, 'models': models, 'props': props, 'slots': slots}


def request_body(config, spec, case, max_tokens):
    body = {'model': config['model_id'], 'messages': messages_for(spec, case), 'stream': True,
            'stream_options': {'include_usage': True}, 'max_tokens': max_tokens, 'temperature': .1,
            'seed': 42, 'top_k': 50, 'top_p': .95, 'min_p': .05, 'repeat_penalty': 1.05,
            'samplers': ['penalties', 'top_k', 'top_p', 'min_p', 'temperature'], 'cache_prompt': False}
    return body


def receive(api, body, folder, row, monitor):
    """수신 작업만 스레드로 수행. 주 스레드가 제한/취소를 감시하고 소켓을 닫는다."""
    start = time.monotonic(); activity = [start]; outcome = []; errors = []; response_socket = []
    conn = http.client.HTTPConnection('127.0.0.1', api.port, timeout=60)
    def reader():
        finish = None; done = False
        try:
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            conn.request('POST', '/v1/chat/completions', data, {'Content-Type': 'application/json'})
            response = conn.getresponse()
            if conn.sock: response_socket.append(conn.sock)
            elif response.fp and hasattr(response.fp, 'raw'): response_socket.append(response.fp.raw._sock)
            if response.status != 200:
                raise BatchError('http_%d' % response.status, '추론 HTTP 오류 %d' % response.status)
            if 'text/event-stream' not in response.headers.get('Content-Type', ''):
                raise BatchError('response_format', 'SSE 응답이 아닙니다.')
            with (folder / 'response.sse').open('wb') as raw:
                while True:
                    line = response.readline(1024 * 1024 + 1)
                    raw.write(line); raw.flush()
                    if not line: break
                    if len(line) > 1024 * 1024: raise BatchError('response_format', '응답 행이 너무 큽니다.')
                    if not line.startswith(b'data:'): continue
                    payload = line[5:].strip()
                    if payload == b'[DONE]': done = True; break
                    event = json.loads(payload.decode('utf-8'))
                    if 'error' in event: raise BatchError('server_error', str(event['error']))
                    if event.get('usage'): row['usage'] = event['usage']
                    if event.get('timings'): row['timings'] = event['timings']
                    for choice in event.get('choices', []):
                        delta = choice.get('delta', {})
                        if delta.get('tool_calls') or delta.get('function_call'):
                            raise BatchError('tool_call', '예상하지 않은 도구 호출 출력. 실행하지 않습니다.')
                        content = delta.get('content')
                        if content is not None and not isinstance(content, str):
                            raise BatchError('response_format', '응답 content가 문자열이 아닙니다.')
                        if content:
                            row['rawText'] += content; activity[0] = time.monotonic()
                            (folder / 'raw.txt').write_bytes(row['rawText'].encode('utf-8'))
                        if choice.get('finish_reason') is not None: finish = choice['finish_reason']
            if not row['rawText'].strip(): raise BatchError('empty', '빈 응답입니다.')
            if not done or finish not in ('stop', 'length'):
                raise BatchError('incomplete', '응답 스트림이 정상 마감되지 않았습니다.')
            outcome.append(finish)
        except (socket.timeout, TimeoutError) as exc:
            errors.append(BatchError('timeout_output', '서버 응답 대기 60초 초과'))
        except (ConnectionError, http.client.HTTPException) as exc:
            errors.append(BatchError('connection', '요청 중 서버 연결 종료: ' + str(exc)))
        except (ValueError, UnicodeError) as exc:
            errors.append(BatchError('response_format', '잘못된 응답 JSON/UTF-8'))
        except Exception as exc:
            errors.append(exc)
    worker = threading.Thread(target=reader, daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            monitor.check()
            if time.monotonic() - start >= TOTAL_SECONDS: raise BatchError('timeout_total', '전체 응답 180초 초과')
            if time.monotonic() - activity[0] >= IDLE_SECONDS: raise BatchError('timeout_output', '60초 이상 응답 원문 없음')
            worker.join(.1)
        monitor.check()
        if errors: raise errors[0]
        row['finish_reason'] = outcome[0]
        row['status'] = 'truncated' if outcome[0] == 'length' else 'success'
    finally:
        # 대기 중 read를 깨워 파일/row 갱신이 최종 보존과 경합하지 않게 한다.
        for sock in response_socket + ([conn.sock] if conn.sock else []):
            try: sock.shutdown(socket.SHUT_RDWR)
            except OSError: pass
        conn.close()
        worker.join(3)
        if worker.is_alive():
            raise BatchError('collection', '출력 수집 스레드 종료 확인 실패. 실행을 중단합니다.')
        row['endedAt'] = now(); row['elapsedSeconds'] = time.monotonic() - start


def execute(config_path):
    root = Path(config_path).resolve().parent
    config = json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
    bundle, spec = load_inputs(root)
    selected = config.get('case_ids', ALL_CASES)
    if not selected or selected != [c for c in ALL_CASES if c in selected]:
        raise BatchError('config', 'case_ids는 V-01~V-10의 순서 있는 중복 없는 부분집합이어야 합니다.')
    max_tokens = config.get('max_tokens', 384)
    if type(max_tokens) is not int or not 1 <= max_tokens <= 512:
        raise BatchError('config', 'max_tokens는 1~512 정수여야 합니다.')
    api = API(config['port']); command, version = server_command(config, root)
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    lock = root / 'run_batch.lock'; lock_owned = False; folder = None; owned = None; monitor = None
    log = {'runId': run_id, 'startedAt': now(), 'python': sys.version, 'platform': sys.platform,
           'serverVersion': version, 'config': config, 'command': command, 'cases': [], 'serverOwned': False}
    result = {'format': 'vuln-lab-results', 'version': 1, 'datasetVersion': bundle['datasetVersion'], 'sourceCommit': SOURCE_COMMIT, 'results': []}
    def save():
        atomic_json(folder / 'results.json', result)
        atomic_json(folder / 'run.json', log)
    try:
        try:
            with lock.open('x', encoding='utf-8') as f: f.write(run_id)
            lock_owned = True
        except FileExistsError:
            raise BatchError('locked', '실행 잠금이 있습니다. 중복 실행하지 말고 교관에게 프로세스 확인을 요청하세요.')
        folder = local_path(root, config.get('output_dir', 'outputs')) / run_id
        folder.mkdir(parents=True, exist_ok=False); save()
        print('VULN-LAB 반복 처리\n공통 SPEC과 한 사례만 전달합니다. 원문은 수정하지 않습니다.', flush=True)
        print('저장 폴더: ' + str(folder), flush=True)
        if not port_open(api.port):
            monitor = Monitor(None, folder)  # 모델 시작 전 기준값
            owned = OwnedProcess(command, folder); monitor.owned = owned; log['serverOwned'] = True
            log['pid'] = owned.pid; log['pgid'] = owned.pgid; save()
            print('로컬 서버를 한 번 시작합니다. 모델 준비를 기다립니다.', flush=True)
            deadline = time.monotonic() + 180
            while True:
                monitor.check()
                if owned.process.poll() is not None: raise BatchError('server_exit', '준비 중 서버가 종료됐습니다.')
                try:
                    if api.json('/health').get('status') == 'ok': break
                except BatchError as exc:
                    if exc.code not in ('connection', 'http_503', 'timeout'): raise
                if time.monotonic() > deadline: raise BatchError('ready_timeout', '서버 준비 180초 초과')
                time.sleep(.2)
        else:
            print('기존 서버를 확인합니다. 이 프로그램이 종료하지 않습니다.', flush=True)
            monitor = Monitor(None, folder)
        identity = verify_server(api, config, root); atomic_json(folder / 'server.json', identity)
        if owned and owned.process.poll() is not None: raise BatchError('server_exit', '소유 서버가 종료됐습니다. 포트 충돌 여부를 확인하세요.')
        prepared = {}; log['inputPreflight'] = {}
        print('전체 선택 사례의 실제 입력 토큰과 출력 예약을 먼저 확인합니다.', flush=True)
        for case_id in selected:
            monitor.check()
            case = next(c for c in bundle['cases'] if c['caseId'] == case_id)
            body = request_body(config, spec, case, max_tokens)
            sub = folder / case_id; sub.mkdir()
            atomic_json(sub / 'request.json', body)
            count = api.json('/v1/chat/completions/input_tokens', body, 15)
            atomic_json(sub / 'input-tokens.json', count)
            tokens = count.get('input_tokens')
            log['inputPreflight'][case_id] = tokens; save()
            if type(tokens) is not int: raise BatchError('tokens', '입력 토큰 실측 불가')
            if tokens + max_tokens > 4096:
                raise BatchError('context', '%s: 입력 %d + 출력 예약 %d가 context 4096을 초과합니다. 추론을 시작하지 않고 원문을 줄이지 않습니다.' % (case_id, tokens, max_tokens))
            atomic_json(sub / 'applied-template.json', api.json('/apply-template', body, 15))
            prepared[case_id] = body
        for index, case_id in enumerate(selected, 1):
            monitor.check()
            # 매 요청 직전에도 모델/슬롯을 확인. 기존 서버와의 경쟁을 원천 잠그는 기능은 아님.
            verify_server(api, config, root)
            body = prepared[case_id]
            row = {'caseId': case_id, 'startedAt': now(), 'status': 'started', 'rawText': '', 'inputTokens': log['inputPreflight'][case_id]}
            log['cases'].append(row); sub = folder / case_id; save()
            print('[%d/%d] %s 처리 시작 — SPEC + 해당 사례' % (index, len(selected), case_id), flush=True)
            atomic_json(sub / 'request.json', body)
            try:
                receive(api, body, sub, row, monitor)
            except KeyboardInterrupt:
                row['status'] = 'cancelled'; row['error'] = {'code': 'cancelled', 'message': '사용자 취소'}
                raise
            except Exception as exc:
                row['status'] = 'failed'; row['error'] = {'code': getattr(exc, 'code', 'io_or_protocol'), 'message': str(exc)}
                raise
            finally:
                if row['rawText']:
                    result['results'].append({'resultId': run_id + '-' + case_id, 'caseId': case_id,
                        'source': {'kind': 'llm_import', 'modelId': config['model_id'], 'completionStatus': row['status']},
                        'rawText': row['rawText'], 'structured': None})
                save()
            print('[%d/%d] 응답 저장 완료%s' % (index, len(selected), ' (출력 상한 도달)' if row['status'] == 'truncated' else ''), flush=True)
    except KeyboardInterrupt:
        log['error'] = {'code': 'cancelled', 'message': 'Ctrl+C 취소. 수신 원문을 보존했습니다.'}
    except Exception as exc:
        log['error'] = {'code': getattr(exc, 'code', 'io_or_protocol'), 'message': str(exc)}
    finally:
        if owned:
            try: owned.stop()
            except Exception as exc: log['cleanupError'] = str(exc)
            log['processEvents'] = owned.events
        if monitor:
            try: monitor.close()
            except Exception as exc: log['measurementError'] = str(exc)
        if folder:
            log['endedAt'] = now()
            log['completed'] = [r['caseId'] for r in log['cases'] if r['status'] in ('success', 'truncated')]
            log['truncated'] = [r['caseId'] for r in log['cases'] if r['status'] == 'truncated']
            log['failed'] = [r['caseId'] for r in log['cases'] if r['status'] == 'failed']
            log['unfinished'] = [c for c in selected if c not in log['completed'] and c not in log['failed']]
            save()
        if lock_owned and lock.read_text(encoding='utf-8') == run_id: lock.unlink()
    if folder:
        print('%d건 중 응답 수신 완료 %d건 / 실패 %d건 / 미완료 %d건' % (len(selected), len(log['completed']), len(log['failed']), len(log['unfinished'])), flush=True)
        if log['truncated']: print('출력 상한 도달: ' + ', '.join(log['truncated']) + ' — 완성된 답변으로 간주하지 마세요.', flush=True)
        print('VULN-LAB 가져오기 파일: ' + str(folder / 'results.json'), flush=True)
    for key in ('error', 'cleanupError', 'measurementError'):
        if key in log: print('주의: ' + str(log[key]), flush=True)
    return log, folder


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'): stream.reconfigure(encoding='utf-8')
    config_path = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else BASE / 'batch_config.json'
    try:
        previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
        CANCEL_REQUESTED.clear()
        def cancel(signum, frame): CANCEL_REQUESTED.set()
        for sig in previous: signal.signal(sig, cancel)
        try:
            log, _ = execute(config_path)
        finally:
            for sig, handler in previous.items(): signal.signal(sig, handler)
        return 1 if any(k in log for k in ('error', 'cleanupError', 'measurementError')) else 0
    except Exception as exc:
        print('시작할 수 없습니다: ' + str(exc))
        print('교관이 준비한 batch_config.json과 경로·Python 버전을 확인하세요. 자동 설치·다운로드는 하지 않습니다.')
        return 1


if __name__ == '__main__':
    sys.exit(main())
