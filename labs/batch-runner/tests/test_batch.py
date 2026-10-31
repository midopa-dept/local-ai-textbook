"""표준 라이브러리 모의 서버/프로세스 시험. 모의 원문은 실제 모델 결과가 아니다."""
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('batch', ROOT / 'run_batch.py')
B = importlib.util.module_from_spec(spec); spec.loader.exec_module(B)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *args): pass
    def do_GET(self):
        self.send_response(302); self.send_header('Location', 'http://example.invalid/'); self.send_header('Content-Length', '0'); self.end_headers()
    def do_POST(self):
        self.server.body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        mode = self.server.mode
        if mode == 'http':
            self.send_error(500); return
        self.send_response(200); self.send_header('Content-Type', 'text/event-stream'); self.send_header('Connection', 'close'); self.end_headers()
        def send(event):
            self.wfile.write(('data: ' + json.dumps(event, ensure_ascii=False) + '\n\n').encode()); self.wfile.flush()
        try:
            if mode == 'malformed': self.wfile.write(b'data: {bad}\n\n'); return
            if mode == 'tool': send({'choices':[{'delta':{'tool_calls':[{'id':'mock'}]}}]}); return
            if mode != 'empty':
                send({'choices':[{'delta':{'content':'[모의 서버] 한글 원문\n'}}]})
            if mode == 'slow': time.sleep(2); return
            if mode == 'dropped': return
            send({'choices':[{'delta':{'content':'끝\n' if mode != 'empty' else ''},'finish_reason':'stop'}], 'usage':{'prompt_tokens':123,'completion_tokens':4}})
            self.wfile.write(b'data: [DONE]\n\n'); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError): pass


@contextlib.contextmanager
def mock_api(mode='normal'):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler); server.daemon_threads = True; server.mode = mode
    worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
    try: yield B.API(server.server_port), server
    finally: server.shutdown(); server.server_close(); worker.join(2)


class Quiet:
    def check(self): pass


class Tests(unittest.TestCase):
    def test_approved_inputs_and_one_case_only(self):
        bundle, text = B.load_inputs(ROOT)
        self.assertEqual(len(bundle['cases']), 10)
        self.assertEqual(sum(len(c['evidence']) for c in bundle['cases']), 27)
        for case in bundle['cases']:
            messages = B.messages_for(text, case)
            self.assertEqual(messages[0]['content'].encode(), (ROOT/'inputs/SPEC.md').read_bytes())
            user = messages[1]['content']
            for other in B.ALL_CASES:
                if other != case['caseId']: self.assertNotIn('EV-'+other, user)
            self.assertNotIn('expectedStatus', user); self.assertNotIn('teachingNote', user)
            self.assertEqual([m['role'] for m in messages], ['system', 'user'])

    def test_tampered_inputs_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); (root/'inputs').mkdir(); (root/'inputs/cases.json').write_text('{}')
            with self.assertRaises(B.BatchError): B.load_inputs(root)

    def test_atomic_failure_preserves_valid_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'결과 file.json'; B.atomic_json(p, {'raw':'원문\n'})
            before=p.read_bytes()
            with patch.object(B.os,'replace', side_effect=OSError('mock disk failure')):
                with self.assertRaises(OSError): B.atomic_json(p, {'raw':'수정'})
            self.assertEqual(p.read_bytes(), before); self.assertEqual(list(Path(d).glob('*.tmp')), [])

    def test_spaces_korean_cwd_independent(self):
        self.assertEqual(B.local_path(Path('/한글 folder'), '모델/a.gguf'), Path('/한글 folder/모델/a.gguf'))
        for cwd in (ROOT, Path('/private/tmp')):
            p=subprocess.run([sys.executable,str(ROOT/'run_batch.py'),str(ROOT/'없는설정-test-only.json')],cwd=cwd,capture_output=True,text=True)
            self.assertIn('없는설정-test-only.json',p.stdout); self.assertNotEqual(p.returncode,0)

    def test_loopback_no_redirect(self):
        with self.assertRaises(B.BatchError): B.API(80)
        with mock_api() as (api,_):
            self.assertEqual(api.base.split('/')[2].split(':')[0],'127.0.0.1')
            with self.assertRaises(B.BatchError) as exc: api.json('/health')
            self.assertEqual(exc.exception.code,'redirect')

    def test_stream_raw_usage_and_no_rewrite(self):
        with mock_api() as (api,server), tempfile.TemporaryDirectory() as d:
            row={'rawText':''}; B.receive(api,{'messages':[{'role':'user','content':'[모의 요청]'}]},Path(d),row,Quiet())
            self.assertEqual(row['rawText'],'[모의 서버] 한글 원문\n끝\n'); self.assertEqual(row['status'],'success')
            self.assertEqual((Path(d)/'raw.txt').read_bytes(),row['rawText'].encode())
            self.assertEqual(row['usage']['prompt_tokens'],123)
            self.assertIn('모의 요청',str(server.body))

    def test_errors_and_partial_preservation(self):
        for mode,code in [('http','http_500'),('empty','empty'),('malformed','response_format'),('dropped','incomplete'),('tool','tool_call')]:
            with self.subTest(mode=mode), mock_api(mode) as (api,_), tempfile.TemporaryDirectory() as d:
                row={'rawText':''}
                with self.assertRaises(B.BatchError) as exc: B.receive(api,{},Path(d),row,Quiet())
                self.assertEqual(exc.exception.code,code)
                if mode=='dropped': self.assertEqual(row['rawText'],'[모의 서버] 한글 원문\n')

    def test_resource_abort_interrupts_socket(self):
        class Abort:
            def __init__(self): self.start=time.monotonic()
            def check(self):
                if time.monotonic()-self.start>.2: raise B.BatchError('resource','[모의] 자원 한계')
        with mock_api('slow') as (api,_), tempfile.TemporaryDirectory() as d:
            row={'rawText':''}; start=time.monotonic()
            with self.assertRaises(B.BatchError) as exc: B.receive(api,{},Path(d),row,Abort())
            self.assertEqual(exc.exception.code,'resource'); self.assertLess(time.monotonic()-start,1.5)
            self.assertEqual(row['rawText'],'[모의 서버] 한글 원문\n')

    def test_cancel_preserves_partial(self):
        class Cancel:
            def __init__(self): self.start=time.monotonic()
            def check(self):
                if time.monotonic()-self.start>.2: raise KeyboardInterrupt()
        with mock_api('slow') as (api,_), tempfile.TemporaryDirectory() as d:
            row={'rawText':''}
            with self.assertRaises(KeyboardInterrupt): B.receive(api,{},Path(d),row,Cancel())
            self.assertEqual((Path(d)/'raw.txt').read_text(),'[모의 서버] 한글 원문\n')

    def test_idle_and_total_deadlines(self):
        for limit,code in [('IDLE_SECONDS','timeout_output'),('TOTAL_SECONDS','timeout_total')]:
            with mock_api('slow') as (api,_), tempfile.TemporaryDirectory() as d, patch.object(B,limit,.2):
                row={'rawText':''}
                with self.assertRaises(B.BatchError) as exc: B.receive(api,{},Path(d),row,Quiet())
                self.assertEqual(exc.exception.code,code)
                self.assertTrue(row['rawText'].startswith('[모의 서버]'))

    def test_mac_preflight_reports_and_preserves_rejection_samples(self):
        sample={'at':'[모의 시각]','pressure':1,'free_bytes':1024,'memory_pressure_free_percent':79,'swap_mib':3000,'model_rss_bytes':None}
        with tempfile.TemporaryDirectory() as d, patch.object(B.sys,'platform','darwin'), patch.object(B,'mac_sample',return_value=sample), patch.object(B.time,'sleep'):
            m=B.Monitor(None,Path(d)); m.close()
            self.assertEqual(json.loads((Path(d)/'resources.json').read_text())['samples'][0]['free_bytes'],1024)
        bad=dict(sample,pressure=4)
        with tempfile.TemporaryDirectory() as d, patch.object(B.sys,'platform','darwin'), patch.object(B,'mac_sample',return_value=bad), patch.object(B.time,'sleep'), patch.object(B.threading,'Thread') as thread:
            with self.assertRaises(B.BatchError): B.Monitor(None,Path(d))
            saved=json.loads((Path(d)/'resources.json').read_text())
            self.assertEqual(len(saved['samples']),3); self.assertEqual(saved['samples'][0]['pressure'],4)
            thread.assert_not_called()

    def test_existing_server_mismatch_and_busy(self):
        cfg={'model_id':'expected','model_path':str(ROOT/'model.gguf')}
        props={'model_path':cfg['model_path'],'total_slots':1,'default_generation_settings':{'n_ctx':4096},'chat_template':'[모의 템플릿]','build_info':'b11721-mock','cors_proxy_enabled':False}
        class Fake:
            def json(self,path): return {'/health':{'status':'ok'},'/v1/models':{'data':[{'id':'wrong'}]},'/props':props,'/slots':[{'is_processing':False}]}[path]
        with self.assertRaises(B.BatchError) as exc: B.verify_server(Fake(),cfg,ROOT)
        self.assertEqual(exc.exception.code,'model_mismatch')
        class Busy:
            def json(self,path): return {'/health':{'status':'ok'},'/v1/models':{'data':[{'id':'expected'}]},'/props':props,'/slots':[{'is_processing':True}]}[path]
        with self.assertRaises(B.BatchError) as exc: B.verify_server(Busy(),cfg,ROOT)
        self.assertEqual(exc.exception.code,'busy')

    def test_mid_failure_lock_and_borrowed_server_survives(self):
        # 표준 unittest 모의 데이터만 사용. 임시 폴더는 실험 결과로 배포하지 않음.
        import shutil
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); shutil.copytree(ROOT/'inputs',root/'inputs')
            cfg={'port':9942,'model_id':'[모의 모델]','model_path':'mock.gguf','case_ids':['V-01','V-02','V-03']}
            config=root/'batch_config.json'; config.write_text(json.dumps(cfg))
            calls=[]
            def received(api,body,folder,row,monitor):
                calls.append(row['caseId'])
                if row['caseId']=='V-02': raise B.BatchError('connection','[모의] 중간 연결 종료')
                row.update(rawText='[모의 서버] 실제 추론 결과 아님\n',status='success')
            class Monitoring(Quiet):
                def __init__(self,*args): pass
                def close(self): pass
            with patch.object(B,'server_command',return_value=([], '[모의] b11721')), patch.object(B,'port_open',return_value=True), patch.object(B,'Monitor',Monitoring), patch.object(B,'verify_server',return_value={}), patch.object(B,'receive',side_effect=received), patch.object(B.API,'json',return_value={'input_tokens':1,'prompt':'[모의 템플릿]'}), patch.object(B,'OwnedProcess') as owned:
                log,folder=B.execute(config)
                owned.assert_not_called(); self.assertFalse(log['serverOwned'])
                saved=json.loads((folder/'results.json').read_text())
                self.assertEqual([r['caseId'] for r in saved['results']],['V-01'])
                self.assertIsNone(saved['results'][0]['structured'])
                self.assertEqual(log['failed'],['V-02']); self.assertEqual(log['unfinished'],['V-03'])
                self.assertEqual(calls,['V-01','V-02']); self.assertFalse((root/'run_batch.lock').exists())
                (root/'run_batch.lock').write_text('other-owner')
                log,folder=B.execute(config)
                self.assertEqual(log['error']['code'],'locked')
                self.assertIsNone(folder); self.assertEqual((root/'run_batch.lock').read_text(),'other-owner')
                (root/'run_batch.lock').unlink()
                with patch.object(B.API,'json',return_value={'input_tokens':4000}):
                    blocked,blocked_folder=B.execute(config)
                self.assertEqual(blocked['error']['code'],'context')
                self.assertEqual(blocked['cases'],[])
                self.assertEqual(calls,['V-01','V-02'])  # 추가 추론 없음
                self.assertEqual(json.loads((blocked_folder/'results.json').read_text())['results'],[])


    @unittest.skipIf(os.name=='nt','POSIX 세션/그룹 검증; Windows Job 실제 검증은 미수행')
    def test_owned_process_normal_and_term(self):
        for script in ('pass','import time; time.sleep(20)'):
            with tempfile.TemporaryDirectory() as d:
                proc=B.OwnedProcess([sys.executable,'-c',script],Path(d)); time.sleep(.15)
                proc.stop(.2); self.assertFalse(proc.alive()); self.assertIsNotNone(proc.process.returncode)

    @unittest.skipIf(os.name=='nt','POSIX 그룹 검증')
    def test_wrapper_exits_child_ignores_term_holds_output(self):
        # 모의 wrapper가 먼저 종료하고 자식은 TERM 무시 + stdout 보유.
        script="import subprocess,sys; subprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); print(123,flush=True); time.sleep(20)'])"
        sentinel=subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)'])
        try:
            with tempfile.TemporaryDirectory() as d:
                proc=B.OwnedProcess([sys.executable,'-c',script],Path(d)); time.sleep(.3)
                self.assertEqual(proc.process.poll(),0); self.assertTrue(proc.alive())
                start=time.monotonic(); proc.stop(.2)
                self.assertFalse(proc.alive()); self.assertLess(time.monotonic()-start,3)
                self.assertIn('KILL',[e['event'] for e in proc.events]); self.assertIsNone(sentinel.poll())
        finally:
            sentinel.terminate(); sentinel.wait(timeout=3)


if __name__=='__main__': unittest.main(verbosity=2)
