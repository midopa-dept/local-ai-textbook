# 반복 처리 프로그램 (run_batch.py)

교과서 8장에서 읽는 실제 프로그램입니다. 판단 기준(SPEC) 전체와 모의 기록 한 건을 묶어 로컬 모델에 차례로 보내고, 받은 응답을 원문 그대로 저장합니다. 기록 10건(V-01~V-10)을 하나씩 처리하며, 앞 사례의 답은 다음 요청에 넘기지 않습니다.

8장은 이 프로그램을 실행하지 않아도 실제 실행 기록으로 읽을 수 있게 썼습니다. 실행은 선택입니다. 표준 라이브러리만 쓰므로 pip 설치가 필요 없습니다.

## 준비물

- Python 3.9 이상(책에서는 3.13)
- llama.cpp **b11721**의 `llama-server`와 같은 폴더의 DLL 전부. 이 판의 입력 토큰 계산 API(`/v1/chat/completions/input_tokens`)를 씁니다
- GGUF 모델(책에서는 `gemma-4-E2B-it-Q4_K_M.gguf`)

## 폴더 구성

```text
batch-runner/
  run_batch.py
  batch_config.example.json   ← batch_config.json으로 복사해 채운다
  inputs/SPEC.md              판단 기준(../ten-case-v1/learner/SPEC.md와 같은 내용)
  inputs/cases.json           모의 기록 10건(정답·해설 없음)
  tests/test_batch.py         모의 서버로 하는 개발 테스트
  runtime/                    ← 직접 만든다: llama-server.exe와 DLL
  models/                     ← 직접 만든다: GGUF 파일
  outputs/                    실행하면 생긴다
```

`inputs/`의 두 파일은 바꾸지 않습니다. 프로그램이 SHA-256으로 확인하고, 다르면 시작하지 않습니다.

## 실행

1. `batch_config.example.json`을 `batch_config.json`으로 복사하고 다음 칸을 채웁니다. 상대 경로는 이 폴더 기준입니다. Windows 경로는 `runtime/llama-server.exe`처럼 `/`를 쓰거나 `\\`로 적습니다.
   - `server_path`, `model_path`: 실행 파일과 모델 위치
   - `server_sha256`, `model_sha256`: 두 파일의 SHA-256(`certutil -hashfile 파일경로 SHA256`으로 계산)
   - `model_id`: 서버가 알려 줄 모델 이름으로 쓸 값(예: `training-small-model`)
2. 이 폴더에서 CMD를 열고 실행합니다.

   ```bat
   set PY="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
   %PY% run_batch.py
   ```

3. 프로그램이 서버를 직접 띄워(주소 `127.0.0.1`, 포트 9941) 열 건을 처리하고, 끝나면 서버를 끕니다. 이미 같은 포트에 서버가 떠 있으면 모델·설정이 맞는지 확인한 뒤에만 그 서버를 씁니다.
4. 중단하려면 `Ctrl+C`를 누르고 정리 메시지가 끝날 때까지 기다립니다. 이미 받은 원문은 보존됩니다.

고정 설정: CPU 전용, context 4096, 슬롯 1개, 스레드 4, 출력 예약 384토큰(`max_tokens`, 1~512), temperature 0.1, seed 42. 응답이 60초 동안 한 글자도 오지 않거나 전체 180초를 넘기면 그 사례를 실패로 남기고 멈춥니다. 오류 뒤에 다음 사례로 자동 진행하지 않습니다.

## 결과 읽기

실행할 때마다 `outputs/` 아래에 새 폴더가 생깁니다. 기존 결과를 덮어쓰지 않습니다.

| 파일 | 내용 |
| --- | --- |
| `run.json` | 실행 명령·해시·환경·시간·토큰 사용량, 사례별 상태(완료·실패·미완료·출력 상한 도달) |
| `results.json` | 받은 원문 모음. `structured: null`은 의미를 자동 채점하지 않았다는 뜻 |
| `V-xx/request.json` | 실제로 보낸 요청 |
| `V-xx/input-tokens.json`, `applied-template.json` | 입력 토큰 실측값, 실제 적용된 대화 템플릿 |
| `V-xx/response.sse`, `raw.txt` | 받은 스트림과 응답 원문 |
| `server.*` | 서버 정보와 직접 띄운 서버의 로그 |

**원문을 저장했다는 것은 정답이라는 뜻이 아닙니다.** 상태와 이유를 [SPEC](inputs/SPEC.md)과 [모의 기록](../ten-case-v1/learner/CASES.md)에 대조해 사람이 검토합니다(9장). `raw.txt`는 메모장보다 CMD의 `type`으로 보는 편이 안전합니다(문서 보안이 걸린 PC 기준).

화면에 나오는 `VULN-LAB 반복 처리`, `VULN-LAB 가져오기 파일` 문구는 이 프로그램이 원래 함께 쓰던 웹 앱의 이름이 남은 것입니다. 이 저장소에는 그 웹 앱이 없으며, 결과를 읽는 데 필요하지 않습니다.

## 알려진 한계

- Mac에서는 메모리 압력을 1초마다 보고 위험하면 멈춥니다. Windows에서는 자원 측정을 하지 않습니다.
- Windows에서 서버를 끄는 동작(CTRL_BREAK 뒤 Job Object 종료)은 실제 Windows에서 검증하지 않았습니다.
- `run_batch.lock`이 남아 있으면 다른 실행이나 서버가 없는지 확인한 뒤 직접 지웁니다.

## 개발 테스트

```bat
%PY% -m unittest discover -s tests -v
```

모의 서버(`[모의 서버]`)로 오류 처리를 확인하는 테스트입니다. 실제 모델의 추론 결과를 검증하지 않습니다.
