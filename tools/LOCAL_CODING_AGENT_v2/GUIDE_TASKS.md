# 수정·예시 과제 만드는 법 (모드 1·2)

과제는 `tasks\` 폴더 안에 폴더 하나씩 둡니다. **가장 쉬운 방법은 `make_task.bat`입니다.** 처음에 종류를 고릅니다: `1` 예시 과제(권장) / `2` 수정 과제. 이 문서는 손으로 만들거나 고칠 때 보는 설명서입니다.

- **A부**: 예시 과제 (모드 2) — 성공 기준을 예시 입출력으로 적음
- **B부**: 수정 과제 (모드 1) — 성공 기준을 unittest 테스트 코드로 직접 씀 (기존 도구와 같은 방식)
- 코드 검사 규칙(6절)은 둘이 같습니다

---

# A부. 예시 과제 (모드 2)

과제 폴더 하나에 파일 4개를 둡니다. 폴더는 **`tasks\` 안**에 둡니다. 폴더 이름은 영문 소문자·숫자·`-`·`_`로 짓습니다(예: `port-check-v1`).

```
port-check-v1\
   task.json          설정
   instruction.dat    수정 지시 (메모장, UTF-8)
   port_check.py      모델이 고칠 파일 (고치기 전 원본)
   examples.dat       성공 기준 예시 입출력 (사람이 작성, 모델은 수정 불가)
```

손으로 만들 때는 예제 폴더(`password-policy-ex1`)를 복사해 이름을 바꾸고 내용을 고치는 것이 가장 빠릅니다. 테스트 파일(`test_*.py`)은 **만들지 않습니다.** 실행할 때마다 examples.dat에서 자동으로 만듭니다.

## 1. 고칠 파일 (`port_check.py`)

- 파일 이름: 소문자로 시작, 소문자·숫자·밑줄의 `.py`. `json.py`, `abc.py`처럼 표준 라이브러리와 같은 이름과 `test`로 시작하는 이름은 거절됩니다.
- 교관이 쓴 원본도 5절의 검사를 통과해야 합니다.
- 수십 줄 이내, 함수 1~3개를 권장합니다. E2B·E4B는 작은 모델입니다.

```python
def is_valid_port(value):
    return True
```

## 2. `examples.dat` — 예시 입출력

메모장으로 쓰고 **UTF-8로 저장**합니다. 한 줄에 예시 하나입니다. `#`으로 시작하는 줄과 빈 줄은 무시합니다.

```
# 포트 번호 검사 예시
is_valid_port(443) == True
is_valid_port(0) == False
is_valid_port(70000) == False
is_valid_port("443") raises TypeError
```

### 형식 (둘 중 하나)

| 형식 | 뜻 |
|---|---|
| `함수(값, 값, ...) == 기대값` | 이렇게 부르면 이 값이 나와야 한다 |
| `함수(값, 값, ...) raises 예외이름` | 이렇게 부르면 이 예외가 나야 한다 |

- **함수**: 고칠 파일에 있는 함수 이름. 한 과제에서 여러 함수를 섞어 써도 됩니다.
- **값·기대값**: 숫자(`3`, `-2`, `0.5`), 문자열(`'abc'` 또는 `"abc"`), `True`/`False`/`None`, 그리고 이것들로 만든 리스트 `[1, 2]`, 튜플 `(1, 2)`, 딕셔너리 `{'a': 1}`, 집합 `{1, 2}`만 쓸 수 있습니다.
- 키워드 인자도 됩니다: `check(443, strict=True) == True`
- **쓸 수 없는 것**: 변수(`x`), 계산식(`2 ** 10`), 다른 함수 호출(`len('a')`), `*`/`**` 인자, 복소수, bytes. 쓰면 몇 번째 줄인지와 이유를 보여 주고 거절합니다.
- **예외이름**: `ValueError`, `TypeError`, `KeyError`, `IndexError`, `ZeroDivisionError`, `RuntimeError`, `AssertionError`, `Exception` 중 하나.
- 한 줄 최대 500자, 예시 최대 20개.

### 비교 규칙 (자동 생성 테스트가 하는 일)

| 기대값 | 비교 방법 | 이유 |
|---|---|---|
| `True` / `False` / `None` | 같은 객체인지(`assertIs`) | `1 == True`가 파이썬에서는 참이라, `1`을 돌려줘도 통과하는 것을 막음 |
| 실수(`0.3`) | 소수점 7자리까지 같은지(`assertAlmostEqual`) | `0.1 + 0.2`가 정확히 `0.3`이 아닌 문제 |
| 그 밖 | 같은지(`assertEqual`) | `2.0 == 2`는 같다고 봄 |

- `== 기대값` 예시에서 함수가 예외를 내면 **실패**로 기록됩니다("예외가 발생함: ...").
- `raises` 예시에서 다른 예외가 나거나 예외가 안 나면 **실패**로 기록됩니다("ValueError 대신 ZeroDivisionError 발생" 등).
- 그래서 결과의 **오류(error)** 는 "테스트 자체가 깨진 경우"(불러오기 실패 등)만 뜻합니다.

## 3. 빨강 확인 — 원본에서 최소 1개는 틀려야 한다

모델을 부르기 전에 **고치기 전 원본**에 예시를 돌립니다.

| 결과 | 판정 |
|---|---|
| 실패 1건 이상, 오류 0건 | **정상** — 고쳐야 할 점이 예시로 드러남 |
| 실패 0건 (원본이 다 통과) | 거절 — 이 예시로는 "고친 뒤 통과"를 보여 줄 수 없음 |
| 오류 있음, 불러오기 실패 | 거절 — 테스트 자체가 깨짐. 실패로 세지 않음 |
| 15초 안에 안 끝남 | 거절 — 원본에 무한 반복이 있음 |

거절되면 **원본 코드가 틀리는 경우**를 예시로 추가합니다. 예: 원본이 `return True`라면 `is_valid_port(0) == False`처럼 False가 나와야 하는 예시를 넣습니다.

좋은 예시를 고르는 요령:
- 정상 경우 1~2개 + **경계값**(0, 음수, 빈 문자열, 빈 리스트, 최댓값 바로 위) 2~3개
- 지시문에 적은 조건마다 예시가 최소 하나씩 있어야 합니다. **예시가 없는 조건은 통과해도 확인된 것이 아닙니다.**

## 4. `task.json`

```json
{
  "mode": "examples",
  "task_id": "port-check-v1",
  "target": "port_check.py",
  "policy": "safe-subset",
  "max_turns": 10
}
```

| 항목 | 필수 | 뜻 |
|---|---|---|
| `mode` | ✓ | 반드시 `"examples"` |
| `target` | ✓ | 고칠 파일 이름 |
| `policy` | | `safe-subset`(기본, 유일) |
| `code_rule` | | 모델에게 보내는 편집 도구 설명에 붙는 한 문장 |
| `max_turns` | | 모델과 주고받는 최대 횟수(1~12, 기본 10). CPU에서는 턴이 늘수록 시간이 크게 는다 |
| `model` | | 모델 선택 화면에서 Enter를 눌렀을 때 고를 기본 GGUF 파일 이름 |
| `task_id` | | 화면·기록에 쓰는 이름(없으면 폴더 이름) |

## 5. `instruction.dat`

- 메모장으로 쓰고 **UTF-8로 저장**합니다. 여러 줄로 써도 한 문단으로 합쳐 보냅니다(최대 2,000자).
- 실행기가 뒤에 고정 문장("성공 기준 테스트는 사람이 정한 예시 입출력에서 자동으로 만든 것이며 수정할 수 없습니다. 관계없는 파일과 테스트는 수정하지 마세요…")을 자동으로 붙입니다. 지시에는 **무엇을 바꿀지만** 적습니다.
- 파일 이름과 함수 이름을 정확히 적습니다.

## 6. 코드 검사 (`safe-subset`)

모델이 보낸 코드는 **저장하기 전**과 **테스트 실행 직전**에 검사합니다. 허용 목록에 없는 것은 모두 거부되고, 거부 사유가 모델에게 전달됩니다.

| 허용 | 거부 |
|---|---|
| 최상위의 함수 정의(+ 설명 문자열) | `import`, `class`, `lambda`, `with`, `global`, 장식자, 타입 주석, `*args`/`**kwargs`, `:=` |
| `if`·`for`·`while`·`break`·`continue`, `try`/`except 내장예외`, `raise`, `assert` | 함수 밖에서 바로 실행되는 코드 |
| 문자열·리스트·딕셔너리·집합, 컴프리헨션, f-문자열 | `open`·`eval`·`exec`·`getattr`·`globals`·`type`·`input`·`print`·`__import__` 등과 같은 이름으로 덮어쓰기 |
| `len`, `int`, `str`, `range`, `sum`, `min`, `max`, `sorted`, `any`, `all`, `isinstance` 등 | 밑줄로 시작하는 이름·속성(`__class__` 등을 통한 우회) |
| 메서드 일부: `split`, `strip`, `lower`, `upper`, `startswith`, `endswith`, `replace`, `join`, `append`, `get`, `items` 등 | 목록에 없는 메서드(`format`, `encode` 등), 속성에 값 넣기 |
| `+ - * / // %`, 비교, `in`, `is` | 거듭제곱 `**`, 1천만을 넘는 정수 상수, bytes |

`print`를 막는 이유가 하나 더 있습니다. 테스트 실행 결과의 마지막 줄에 실행기가 집계(실행·실패·오류 개수)를 표시하는데, 모델 코드가 출력을 할 수 없으므로 이 집계를 흉내 낼 수 없습니다.

**남은 위험**: 무한 반복은 테스트 실행 15초 제한으로 끊습니다. 반복문으로 메모리를 과도하게 쓰는 코드는 정적 검사로 완전히 막지 못합니다. 이 검사는 교관이 통제하는 시연용 안전장치이며, 신뢰할 수 없는 사용자에게 여는 샌드박스가 아닙니다.


---

# B부. 수정 과제 (모드 1) — 테스트 코드를 직접 쓰는 방식

과제 폴더 하나에 파일 4개를 둡니다 (`tasks\port-check-v1\` 등).

```
port-check-v1\
   task.json          설정
   instruction.dat    수정 지시 (메모장, UTF-8)
   port_check.py      모델이 고칠 파일
   test_port_check.py 성공 기준 테스트 (사람이 작성, 모델은 수정 불가)
```

`make_task.bat`에서 `2`를 고르면, 원본 코드 → 지시 → **테스트 파일(메모장, 틀 제공)** 순서로 쓰고, 테스트 이름을 **자동으로 모아** `task.json`의 `tests`를 채우고, 원본에서 테스트가 하나 이상 실패하는지 확인합니다.

## B-1. 테스트 파일

```python
import unittest
from port_check import is_valid_port


class PortCheckTests(unittest.TestCase):
    def test_normal_port(self):
        self.assertTrue(is_valid_port(443))

    def test_zero_rejected(self):
        self.assertFalse(is_valid_port(0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
```

- **원본 상태에서 최소 1건은 실패**하게 만듭니다. `start.bat`은 원본이 다 통과하면 경고만 하고 실행하고(기존 과제 보호), `make_task.bat`은 그런 테스트로는 과제를 만들지 않습니다.
- 테스트 이름은 `test`로 시작하는 메서드입니다. `task.json`의 `tests`와 정확히 같아야 합니다(다르면 거절).
- 테스트 파일은 사람이 쓴 코드이므로 **검사 없이 실행됩니다.** 파일·네트워크를 쓰는 테스트는 넣지 마세요.
- 수정 과제에서는 원본이 예외를 내는 경우(예: ZeroDivisionError)가 '오류(error)'로 기록되지만, 원본 확인에서는 실패와 같이 '고쳐야 할 점'으로 봅니다.

## B-2. `task.json`

```json
{
  "task_id": "port-check-v1",
  "target": "port_check.py",
  "test": "test_port_check.py",
  "tests": [
    "test_port_check.PortCheckTests.test_normal_port",
    "test_port_check.PortCheckTests.test_zero_rejected"
  ],
  "policy": "safe-subset",
  "code_rule": "import·파일·네트워크 접근 없이 단순한 Python 함수만 허용한다.",
  "max_turns": 10
}
```

| 항목 | 필수 | 뜻 |
|---|---|---|
| `target`, `test` | ✓ | 고칠 파일, 테스트 파일 이름 |
| `tests` | ✓ | `테스트파일이름.클래스.메서드` 1~20개. 모두 실행되고 실패·건너뜀이 0이어야 PASS |
| `policy` | | `safe-subset`(기본). `divide-v1`은 검증된 divide 과제 전용 |
| `code_rule`, `max_turns`, `model`, `task_id` | | A부 4절과 같음 |

`"mode"` 항목이 없으면 수정 과제로 봅니다(기존 도구의 과제 폴더를 그대로 `tasks\`에 넣으면 됩니다).

## B-3. 기존 도구와 다른 점

| 항목 | 기존 도구 | v2 수정 모드 |
|---|---|---|
| 과제 위치 | start.bat과 같은 폴더 | `tasks\` |
| 실행기 | run_task.py | `app\run_fix.py` (같은 코드, 모델 응답 대기만 240→600초) |
| 스레드 | 4 고정 | 장비에 맞춰 자동 (README 5절) |
| 프롬프트 캐시 | 끔 | 끔 (사전 시험 조건 유지) |
| 원본 확인 | 없음 | 원본이 테스트를 다 통과하면 경고 |
| 기록 재생 | 기존 replay.bat | v2 replay.bat에서 기존 기록도 재생됨 (`results\`에 넣기) |
