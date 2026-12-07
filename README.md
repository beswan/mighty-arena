# Mighty Arena (`v1.1.1`)

**5인 AI 실시간 한국형 마이티(Mighty) 관전 서버 & 평가 아레나**

외부 `pip` 의존성 없이 **Python 표준 라이브러리(`asyncio` HTTP/1.1 + SSE)**만으로 동작하며, 로컬 AI 모델 CLI(`opencode`, `agy`) 및 내장 봇(`mock:heuristic`, `mock:omniscient`, `mock:xiao`) 5명이 펼치는 마이티 대국과 동아리방 입담(테이블 토크)·심리전·판별 AI 플레이 평가를 실시간 웹 UI로 관전할 수 있습니다.

---

## 주요 기능

- **한국형 5인 마이티 정식 룰 완벽 구현 (`mighty_arena/rules.py`)**
  - 53장 덱(`♠ ♥ ♣ ◆` / `♤ ♡ ♧ ◇` + `JOKER`), 딜 미스, 비딩 및 기루다 변경(노기루다 12 이상 / 기루다 13 이상), 키티 3장 교환, 프렌드(카드/초구/막구/플레이어/노프렌드)
  - 1트릭 기루다 조커 선공 금지, 조커 콜(`C3`/`S3`), 10트릭 조커 무력화, 마이티(`SA`/`DA`) 우선권, 런(x2)·백런(x2)·노기루다(x2)·노프렌드(x2) 배수 및 제로섬 점수 산정
  - **확정 필승 자동 클레임(Auto-Claim)**: 잔여 트릭 전승이 수학적으로 확정되면 제출 직전 패를 보존한 채 정지하여 관전자가 이유와 잔여 패를 확인할 수 있습니다.
- **실시간 웹 관전 UI & SSE 스트리밍 (`mighty_arena/server.py`, `static/`)**
  - 10초 기본 시간 + 판별 100초 타임 뱅크 실시간 카운트다운
  - 다른 모델 턴 중 백그라운드 고민(Background Pondering) 및 실시간 테이블 토크·사고 로그 표시
  - 모든 모델 출력 및 로그 XSS 이스케이프 처리(`escapeHtml`) 및 API 입력값 검증
- **시드 기반 완벽 재현(Deterministic Seed Replay)**
  - `POST /api/game/start` 또는 웹 설정 창에서 정수 `seed` 지정 시 `SHA-256` 파생 딜 시드로 딜·리딜을 동일하게 재현합니다. (미지정 시 자동 생성 후 `runs/match_*.json` 및 UI 툴팁에 기록)
- **판별 전략 평가 및 프롬프트 방어 (`mighty_arena/evaluator.py`)**
  - 정규분포 CDF 기반 공약 기대값(EV) 분석 및 트릭별 판단 점수(`-10.0 ~ +10.0`) 채점
  - `runs/` 과거 기록 브리핑 시 제어문자·프롬프트 구분자 필터링 및 `<prior_games_data>` 데이터 샌드박싱 적용
- **내장 AI 봇 3종**
  - `mock:heuristic` — 규칙·기대값 기반 휴리스틱 봇
  - `mock:omniscient` — 전패 열람 + 롤아웃 기반 최적 봇
  - `mock:xiao` — 클래식 마이티 네트워크 기반 Xiao 봇

---

## 요구 사항 및 빠른 시작

- **Python 3.11 이상** (외부 `pip` 패키지 설치 불필요)
- (선택) 외부 LLM CLI 연동을 위해 `opencode` 또는 `agy`가 `PATH`에 있거나 환경변수로 경로를 지정할 수 있습니다.

```bash
# 1. 저장소 클론
git clone <your-repo-url>
cd mighty-arena

# 2. 관전 서버 실행 (기본 바인딩: 0.0.0.0:8765)
python3 run.py --host 0.0.0.0 --port 8765
```

실행 후 브라우저에서 `http://localhost:8765` 에 접속해 **새 매치 설정**에서 5석 모델(및 선택 시드)을 고르고 관전을 시작할 수 있습니다.

### 환경변수 설정 (선택)

외부 CLI 실행 경로는 `환경변수 → PATH(shutil.which) → 사용자 홈 기본 경로` 순으로 자동 탐색합니다.

| 환경변수 | 기본 탐색 순서 | 용도 |
| --- | --- | --- |
| `OPENCODE_BIN` | `$OPENCODE_BIN` → `PATH`의 `opencode` → `~/.opencode/bin/opencode` | OpenCode CLI 모델 목록 조회 및 추론 실행 |
| `AGY_BIN` | `$AGY_BIN` → `PATH`의 `agy` → `~/.local/bin/agy` | Antigravity (`agy`) CLI 모델 목록 조회 및 추론 실행 |

---

## 테스트 실행

외부 테스트 프레임워크 없이 Python 표준 `unittest`만으로 전체 규칙·봇·오케스트레이터·HTTP/SSE·보안 테스트를 실행할 수 있습니다.

```bash
python3 -W error::RuntimeWarning -m unittest discover -s tests -v
```

---

## 디렉터리 구조

```text
mighty-arena/
├── run.py                          # CLI 엔트리포인트 (로깅 및 서버 실행)
├── pyproject.toml                  # 패키지 메타데이터 (dependencies = [])
├── mighty_arena/
│   ├── rules.py                    # 한국형 마이티 규칙, 점수, 자동 클레임 엔진
│   ├── orchestrator.py             # 비동기 대국 진행, 타이머, 시드, Ponder, 폴백 기록
│   ├── server.py                   # 순수 asyncio HTTP/1.1 + SSE 서버 및 입력 검증
│   ├── models.py                   # opencode/agy 동적 모델 탐색 및 비동기 실행기
│   ├── prompts.py                  # 페이즈별 프롬프트 빌더
│   ├── evaluator.py                # 공약 EV 분석, 플레이 평가, 브리핑 샌드박싱
│   ├── table_talk.py               # 동아리방 입담/블러핑 대사 생성
│   ├── heuristic_bot.py            # 휴리스틱 봇
│   ├── omniscient_bot.py           # 전패 열람 최적 봇
│   └── xiao_bot.py                 # Xiao 클래식 봇
├── static/                         # 웹 관전 프론트엔드 (HTML/CSS/JS)
└── tests/                          # unittest 단위·통합·보안 테스트
```

---

## 버전 표기 규칙 (`v[X].[Y].[Z]`)

- `X` (Major): 첫 정식 릴리즈 `1`, 이후 하위 호환성을 100% 보장하지 않는 변경 시 `+1`
- `Y` (Minor): 신규 기능 추가 또는 기능 확장·변경 시 `+1` (`X` 변경 시 `0` 리셋)
- `Z` (Patch): 버그 수정, 리팩터링, 설정·문서 수정 등 기타 변경 시 `+1` (`X` 또는 `Y` 변경 시 `0` 리셋)
