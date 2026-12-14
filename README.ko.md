[English](README.md) · 한국어

# AI, 로컬 AI

**인터넷 없는 PC에서 로컬 LLM을 직접 실행하며 배우는 정보보호 실무자용 AI 교과서**

컴퓨터와 AI를 처음 접하는 정보보호 실무자를 위해 쓴 독립 학습용 교과서와, 교과서의 실습에 쓰는 도구를 모은 저장소입니다. 컴퓨터가 명령을 실행하는 원리에서 출발해 LLM이 응답을 만드는 과정, Prompt·Context 설계, 반복 처리와 사람의 검토, Tool Calling·Agent·Harness를 거쳐 실제 보안 업무에 어떤 조건으로 AI를 쓸지까지 이어집니다.

이 책의 목표는 특정 앱의 사용법을 익히는 것이 아니라 **어떤 기술을 어떤 조건에서 쓸지 스스로 설명할 수 있게 되는 것**입니다. 그래서 모든 실습은 내 PC 안에서만 돌아가는 작은 모델(Gemma 4 E2B)로 하고, AI의 답을 원본 자료와 기준에 대조해 검토하는 연습을 반복합니다.

## 바로 읽기

- **PDF(권장)**: [textbook/AI-로컬AI-교과서.pdf](textbook/AI-로컬AI-교과서.pdf) — 161쪽. 표지, 목차, 그림, ‘더 읽어보기’ 상자가 모두 들어 있는 완성본입니다.
- **GitHub에서 장별로 읽기**: 아래 표의 링크를 누르면 됩니다. 본문은 PDF와 같습니다.

| 부 | 장 | 다루는 질문 |
| --- | --- | --- |
| | [일러두기·교육 목표](textbook/00-front-matter.md) | 이 책을 어떻게 읽는가? |
| I. 컴퓨터와 AI의 원리 | [1. 컴퓨터와 프로그램](textbook/01-computers-and-programs.md) | 명령은 어떻게 실행되는가? |
| | [2. 프로그램에서 LLM까지](textbook/02-programs-to-llm-pilot.md) | 학습된 값으로 어떻게 답을 만드는가? |
| | [3. 로컬 LLM 실행](textbook/03-running-local-llm.md) | 내 PC에서 모델을 어떻게 띄우고 질문하는가? |
| II. AI에게 업무 판단을 맡기는 방법 | [4. AI 업무 판단](textbook/04-ai-work-judgment.md) | AI의 답을 원본과 어떻게 대조하는가? |
| | [5. Prompt Engineering](textbook/05-prompt-engineering.md) | 무엇을 어떻게 지시하는가? |
| | [6. Context Engineering](textbook/06-context-engineering.md) | 어떤 정보를 함께 넘기는가? |
| | [7. 유효한 기준과 작업 상태](textbook/07-valid-spec-and-work-state.md) | 어떤 기준이 유효하고, 작업을 어떻게 이어받는가? |
| III. 반복 처리·인간 검토 | [8. Python 반복 처리](textbook/08-python-batch-automation.md) | 열 건을 차례로 맡기고 결과를 어떻게 저장하는가? |
| | [9. 사람의 검토](textbook/09-human-review-pilot.md) | 받은 답을 수용·수정·보류 중 무엇으로 판단하는가? |
| IV. Tool Calling·Agent·Harness | [10. Tool Calling과 Agent Loop](textbook/10-tool-calling-agent-loop.md) | 텍스트가 어떻게 실제 행동이 되는가? |
| | [11. 코딩 에이전트](textbook/11-coding-agents.md) | AI가 고친 코드를 무엇으로 확인하는가? |
| | [12. Harness Engineering](textbook/12-harness-engineering.md) | AI 주변의 통제·검증·기록을 어떻게 설계하는가? |
| V. 정보보호 업무 적용 | [13. 보안 업무와 AI](textbook/13-ai-in-security-work.md) | 업무마다 어떤 기술을 어떤 조건으로 고르는가? |
| | [부록 A~E](textbook/appendices.md) | 용어·명령어 찾아보기, 출처, 학습 범위, 판단 기준 원문 |

GitHub 화면에서는 ‘더 읽어보기’ 상자가 따로 구분되지 않고 본문에 이어서 보입니다. 원리를 더 깊이 다루는 선택 내용이라, 처음 읽을 때는 PDF로 상자 밖의 본문부터 읽기를 권합니다.

## 이 책을 읽기 전에

- **2일 과정용으로 쓴 교재입니다.** 원래 인터넷이 끊긴 Windows PC에서 하루 7교시씩 이틀 동안 진행하는 정규 과정의 교과서입니다. 본문에 나오는 ‘교관’, ‘교육생’, ‘1일차 3교시’, ‘반입’ 같은 말은 그 과정을 가리킵니다. 혼자 공부할 때는 ‘교육생’을 자신으로, ‘교관이 준비한 것’을 아래 [준비물](#준비물)로 바꿔 읽으면 됩니다.
- **업무 자료는 모의 자료입니다.** 4장부터 쓰는 취약점 조치 기록 10건(V-01~V-10)은 교육용으로 만든 가상 기록입니다. 실제 기관·계정·서비스의 자료가 아닙니다.
- **‘실제 응답’은 실제 모델 출력입니다.** 책에 인용한 Gemma의 답은 사전 실험에서 받은 원문 그대로이며, 오류도 고치지 않고 실었습니다. 모델·엔진·설정이 다르면 같은 질문에도 다른 답이 나올 수 있습니다.
- **반드시 직접 해 볼 실습은 3장 하나입니다.** CMD에서 llama-server를 띄우고 브라우저로 질문해 응답을 관찰합니다. 8장(반복 처리)과 11장(코딩 에이전트)의 도구 실행은 선택입니다. 다른 장은 원리와 실제 기록을 읽는 방식으로 공부할 수 있습니다.

## 저장소 구성

```text
textbook/                     교과서
  AI-로컬AI-교과서.pdf          완성본 PDF
  00-front-matter.md           일러두기·교육 목표
  01-…13-….md                  1~13장 원고
  appendices.md                부록 A~E
  figures/                     본문 그림(SVG)
labs/
  ten-case-v1/learner/         4~9장의 모의 기록 10건(CASES)·판단 기준(SPEC)·SPEC 작성 양식
  batch-runner/                8장의 반복 처리 프로그램(run_batch.py)
tools/
  make_webui.py, webui/        3장에서 llama-server에 붙이는 웹 채팅 화면
  LOCAL_CODING_AGENT_v2/       11·12장의 로컬 코딩 에이전트(LCA v2.1)
LICENSE                        MIT License
```

이 저장소에는 **모델, llama.cpp 실행 파일, Python 설치 파일이 들어 있지 않습니다.** 아래 준비물을 각 배포처에서 받아 주세요.

## 준비물

| 항목 | 이 책에서 쓴 판 | 받는 곳 | 쓰는 곳 |
| --- | --- | --- | --- |
| PC | Windows 10 이상, GPU 없어도 됨 | | 전체 |
| 명령 창 | CMD(명령 프롬프트). PowerShell·관리자 권한 없이 진행 | Windows 기본 | 3·8·11장 |
| 브라우저 | Edge 또는 Chrome | Windows 기본 | 3장 |
| Python | **3.13**(교육 과정은 3.13.17). LCA는 3.12 이상, batch-runner는 3.9 이상 | [python.org](https://www.python.org/downloads/windows/) | 3·8·11장 |
| llama.cpp | **b11721** Windows CPU판 `llama-b11721-bin-win-cpu-x64.zip` | [ggml-org/llama.cpp 릴리스](https://github.com/ggml-org/llama.cpp/releases/tag/b11721) | 3·8·11장 |
| VC++ 런타임 | `llama-server.exe`가 DLL 오류를 낼 때만 | [Microsoft Visual C++ 재배포 가능 패키지](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist) | 3장 |
| 모델 | **Gemma 4 E2B** `gemma-4-E2B-it-Q4_K_M.gguf` | [unsloth/gemma-4-E2B-it-GGUF](https://huggingface.co/unsloth/gemma-4-E2B-it-GGUF) | 3·8·11장 |

교육 과정에서 쓴 모델 파일의 SHA-256은 아래와 같습니다. 같은 파일인지 확인하려면 CMD에서 `certutil -hashfile 파일경로 SHA256`으로 계산해 비교합니다. 배포처가 파일을 갱신했다면 값이 다를 수 있으며, 그때는 책의 실제 응답과 결과가 달라질 수 있습니다.

```text
740185b21d22ceb83a11c3aa62ad5842ef32c70f6096d756bbee85a1e4ec34b8  gemma-4-E2B-it-Q4_K_M.gguf
```

책의 4·9장에 인용한 응답은 더 큰 **Gemma 4 E4B**(`gemma-4-E4B-it-Q4_K_M.gguf`, [unsloth/gemma-4-E4B-it-GGUF](https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF))에서 받았습니다. 실습에는 필요하지 않습니다.

## 따라 하기 (Windows CMD)

책과 같은 폴더(`C:\llm\…`, `C:\LCA\…`)를 쓰면 본문의 명령을 그대로 입력할 수 있습니다. 경로에 한글이나 공백이 없게 해 주세요. 아래에서 `C:\src\local-ai-textbook`은 이 저장소를 받은 위치입니다. 다른 곳에 받았다면 그 경로로 바꿉니다.

### 1. Python 위치 정하기

Python을 설치할 때 PATH에 넣지 않았다면 python.exe의 전체 경로를 `PY`로 정해 둡니다. 책의 명령은 모두 `%PY%`를 씁니다. 새 CMD 창을 열 때마다 다시 입력합니다.

```bat
set PY="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
%PY% --version
```

### 2. llama.cpp와 모델 두기

```bat
%PY% -m zipfile -e llama-b11721-bin-win-cpu-x64.zip C:\llm\llama
C:\llm\llama\llama-server.exe --version
mkdir C:\llm\models
copy gemma-4-E2B-it-Q4_K_M.gguf C:\llm\models\
```

`--version`에서 DLL 오류가 나면 VC++ 런타임을 설치합니다(관리자 권한 필요).

### 3. 웹 화면 만들고 서버 띄우기 (3장)

```bat
%PY% C:\src\local-ai-textbook\tools\make_webui.py C:\llm\webui
cd /d C:\llm\llama
.\llama-server.exe --model C:\llm\models\gemma-4-E2B-it-Q4_K_M.gguf --host 127.0.0.1 --port 8080 --ctx-size 8192 --threads 4 --jinja --offline --path C:\llm\webui
```

브라우저로 `http://127.0.0.1:8080`을 엽니다. 옵션의 뜻과 응답을 관찰하는 방법은 [3.3절](textbook/03-running-local-llm.md)에 있습니다. 서버는 그 CMD 창에서 `Ctrl+C`로 끕니다. `--threads`는 PC의 CPU에 맞게 바꿔도 됩니다.

### 4. 코딩 에이전트 실행하기 (11장, 선택)

```bat
xcopy /e /i C:\src\local-ai-textbook\tools\LOCAL_CODING_AGENT_v2 C:\LCA\LOCAL_CODING_AGENT_v2
xcopy /e /i /y C:\llm\llama C:\LCA\LOCAL_CODING_AGENT_v2\llama
copy C:\llm\models\gemma-4-E2B-it-Q4_K_M.gguf C:\LCA\LOCAL_CODING_AGENT_v2\models\
```

`C:\LCA\LOCAL_CODING_AGENT_v2\check_tasks.bat`을 실행해 예제 과제가 모두 `✓`인지 확인한 뒤, `start.bat`으로 시작합니다. 실행 순서와 관찰할 점은 [11.8절 ‘직접 실행할 때 관찰하고 남길 것’](textbook/11-coding-agents.md)에, 도구 자체의 설명은 [LCA README](tools/LOCAL_CODING_AGENT_v2/README.md)에 있습니다. GPU가 없는 PC에서는 한 번 실행에 7~8분쯤 걸립니다. 3단계에서 띄운 서버가 남아 있으면 먼저 끕니다.

### 5. 열 건 반복 처리 (8장, 선택)

[labs/batch-runner/README.md](labs/batch-runner/README.md)를 따릅니다. 8장은 실행하지 않아도 실제 실행 기록으로 읽을 수 있게 썼습니다.

## 장별 실습 자료

| 장 | 자료 |
| --- | --- |
| 3 | `tools/make_webui.py`, `tools/webui/` |
| 4~9 | `labs/ten-case-v1/learner/CASES.md`(모의 기록 10건), `SPEC.md`(판단 기준, 부록 E와 같은 내용) |
| 7 | `labs/ten-case-v1/learner/STUDENT_SPEC_TEMPLATE.md`(개인 SPEC 작성 연습, 선택) |
| 8 | `labs/batch-runner/` |
| 11·12 | `tools/LOCAL_CODING_AGENT_v2/`(과제 `divide-zero-v1`, `failed-login-count-v1` 등) |

## 도구의 파일 형식이 `.dat`인 이유

교육 과정의 PC는 `.txt` 같은 문서 파일을 열면 문서 보안(DRM)이 암호화하는 환경이었습니다. 그래서 프로그램이 읽는 설정·과제 파일은 `.dat`·`.json`·`.py`로 만들었습니다. 일반 PC에서는 `.dat`를 메모장으로 열어 고치고 그대로 저장하면 됩니다. 저장할 때는 인코딩을 UTF-8로 둡니다.

## 출처와 이용 조건

- 본문의 기술 원리에 대한 참고문헌과 실제 응답의 생성 조건은 [부록 C](textbook/appendices.md)에 있습니다.
- Gemma는 Google / Google DeepMind가 개발했고, 책에서 쓴 GGUF는 Unsloth가 변환해 배포한 파일입니다. 모델을 받거나 다시 배포할 때는 배포처의 LICENSE와 이용 조건을 확인해 주세요. 개발사와 배포자가 이 책을 승인하거나 응답의 정확성을 보증한 것은 아닙니다.
- PDF 본문에는 나눔명조·나눔바른고딕(SIL Open Font License 1.1)과 Consolas를 썼고, 쓰인 글자만 PDF에 포함했습니다.

## 라이선스

이 저장소의 교과서 원고·PDF·그림과 실습 도구는 [MIT License](LICENSE)로 공개합니다. 출처와 저작권 표시를 남기면 자유롭게 읽고, 고치고, 다시 배포할 수 있습니다. PDF에 포함된 글꼴과 책에서 쓰는 모델·llama.cpp는 이 라이선스에 포함되지 않으며 각자의 이용 조건을 따릅니다.
