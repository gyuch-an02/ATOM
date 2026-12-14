# CogShield · Personal Cognitive Orchestrator

> **"더 많은 일을 밀어 넣는 AI가 아니라, 당신의 뇌가 감당할 수 있는 흐름을 지켜주는 AI."**

CogShield는 **지켜준다(침묵·Breakpoint 보류·Reactance 후퇴) · 맞춰간다(Self-Wiki·Adaptive Persona·Planning Fallacy 시간 보정) · 덜어준다(중단 복귀 메모·첫 5분·마감 대안·저부하 DM)** 3대 원칙을 바탕으로 설계된 2026 LangChain Personal Agent Hackathon 출품작이다. 문헌 근거와 설계 철학은 [`docs/RESEARCH_FOUNDATION.md`](docs/RESEARCH_FOUNDATION.md)에 정리했다.

## 저장소 구조

```text
CogShield/
├── README.md                    # 프로젝트 안내 및 실행 가이드
├── CONTEXT.md                   # 해커톤 취지·심사 기준·구현 매핑
├── requirements.txt             # Python 의존성
├── deploy.sh                    # heart3 환경 준비 및 systemd 유닛 생성
├── cogshield/                   # 핵심 런타임 패키지
│   ├── engine.py                # 일정 제약 솔버 (전수 탐색 / 빔 서치)
│   ├── workflow.py              # 상태 머신, 승인·취소, SQLite 감사 로그
│   ├── transport.py             # Slack Socket Mode & Modal 핸들러
│   ├── gcal.py                  # Google Calendar 조회·유형 분류·안전 쓰기
│   ├── personal.py              # 개인 상태·명령·시간 오차 보정·저부하 렌더링
│   ├── wiki.py                  # 3계층 Markdown Self-Wiki & KAIROS Dream
│   ├── onboard.py               # 응답 유형 맞춤 Modal UI & 성향 5축
│   ├── care.py                  # 심리 케어, Breakpoint 보류 큐, 마감 대안
│   ├── natural.py               # 한국어 자연어 DM 의도 분류기
│   └── reasoning.py             # Deep Agents 격리 가상 파일시스템 추론기
├── scripts/                     # 실행·검증·배포 스크립트
│   ├── activate.py              # heart3 최초 대화형 설정 및 검증
│   ├── evidence.py              # 실제 Deep Agents 12단계 실행 기록 (+ LangSmith)
│   ├── eval_bench.py            # 24개 개입 평가·7축 개인화 A/B·4대 Ablation
│   └── film.py                  # 오프라인 자막 시연 영상 렌더러
├── tests/                       # 단위 테스트 (8개 스위트, 57건)
├── docs/                        # 설계 문서 (PRD_v2.md, RESEARCH_FOUNDATION.md)
└── examples/                    # 재현 가능한 산출물 (execution.json, eval_report.json, replay.json)
```

## 1. 인증 없이 재현하기

Python 3.11 이상에서 다음을 실행한다.

```bash
python -m unittest -v
python -X utf8 -m cogshield.workflow
python -X utf8 scripts/eval_bench.py
```

`examples/replay.json`은 합성 자료를 이용한 오프라인 규칙 실행 결과다. Self-Wiki + Adaptive Persona + Breakpoint 보류 + 시간 오차 보정 + 마감 대안까지 포함한 실제 Deep Agents 12단계 검증 기록은 `examples/execution.json`에 있으며, `python -X utf8 scripts/evidence.py`로 재현할 수 있다(`private/langsmith.key`가 있으면 LangSmith 원격 Trace도 함께 기록한다).
영상 재생성은 Pillow, ffmpeg, 한글 폰트가 필요하다. `FONT_REG`, `FONT_BOLD`, `FFMPEG`를 지정하고 `python scripts/film.py`를 실행한다.

## 2. Deep Agents · Self-Wiki · KAIROS Dream

```bash
python -m pip install -r requirements.txt
python -X utf8 -m cogshield.workflow --deep
python -X utf8 scripts/evidence.py
python -m cogshield.transport --deep
```

- **Self-Wiki 3계층 구조 (`cogshield/wiki.py`)**:
  - **L1 인덱스 (`/wiki/INDEX.md`)**: 선호 시각, 온보딩 여부, 개인 메모 수, 미완료/지연(3일 이상) 업무 수, 학습된 가설 수, 마지막 정리일, 일일 로그 수를 요약한 라이브 포인터.
  - **L2 정제 기억 (`/wiki/profile.md`, `/wiki/tasks.md`, `/wiki/patterns.md`)**: 명시적 선호·성향·개인 메모, 실제 업무명·마감(`HH:MM`)·중단 지점(`paused at:`), 그리고 2일 이상 반복 근거 기반 가설(`log/YYYY-MM-DD.md` 인용 + 명시적 설정과의 충돌 해소 표기).
  - **L3 일일 로그 (`private/<uid-hash>/wiki/log/YYYY-MM-DD.md`)**: Append-only 원시 이벤트·거절 사유·실제 소요 기록(14일 보존 후 자동 정리, 모델에 직접 노출하지 않음).
- **Deep Agents 추론 (`cogshield/reasoning.py`)**:
  - 요청별 격리된 가상 파일시스템(`/wiki/*.md`)과 `read_context`, `simulate(priority, recovery)` 도구를 제공한다.
  - 에이전트는 반드시 `/wiki/INDEX.md` → `/wiki/tasks.md`·`/wiki/patterns.md`(온보딩/개인 메모 존재 시 `/wiki/profile.md` 포함)를 `read_file`로 읽고 `read_context`와 `simulate`를 호출해 대안을 검증하며, 시간 겹침·마감·불필요 미배정 여부는 코드 가드레일이 최종 검증한다.
- **지켜준다 · Breakpoint 보류 & Reactance 자동 후퇴 (`cogshield/care.py`, `cogshield/transport.py`)**:
  - 집중 블록·회의 도중 중요 일정 충돌이 생기면 즉시 깨지 않고 `DEFER` 보류 큐에 담아 두었다가 **블록/회의가 끝나는 자연 경계(Breakpoint)에 딱 1번 전달**한다.
  - 최근 14일간 서로 다른 2일 이상 거절이 누적되면 **Reactance Backoff**가 자동 작동해 하루 알림 상한을 1회로 낮추고 선택적 알림을 멈춘다.
- **맞춰간다 · 선택형 온보딩 + Adaptive Persona + Planning Fallacy 보정 (`cogshield/onboard.py`, `cogshield/personal.py`)**:
  - `/cogshield onboard`에서 항목별 맞춤 Slack Modal(`timepicker`, `radio_buttons`, `static_select`, `plain_text_input`)로 가볍게 출발하거나 건너뛸 수 있다.
  - 실제 승인·완료·고집중 시간대가 2일 이상 특정 구간에 몰리면 자동 적응(또는 기존 설정과 2시간 이상 차이 시 `[관찰 리듬 적용]` 버튼 제안)하며, 완료 시 실제 소요 시간(`done 1 75` 또는 자연어)이 2회 이상 쌓이면 유형별 개인 시간 보정 계수(`1.0x~1.5x`)를 학습한다.
- **덜어준다 · 심리 케어 & 저부하 UX (`cogshield/care.py`, `cogshield/personal.py`)**:
  - 중단 복귀 메모(`pause`), 마감 부족 시 연기 트레이드오프·분할 초안·조율 메시지 초안, 차분한 3~5줄 DM, 그리고 `why` 투명 근거 조회를 제공한다.
- **모델 설정**: `COG_MODEL`은 `anthropic:claude-sonnet-5-5`, `google_genai:gemini-3.5-flash-lite`, `openai:모델명` 중 하나를 사용한다.

## 3. Slack DM (자연어 + 명령어)

Socket Mode 앱과 워크스페이스는 `cogshield/transport.py`의 `APP`, `TEAM`으로 제한한다. `SLACK_BOT_TOKEN`과 `connections:write` 범위의 `SLACK_APP_TOKEN`을 사용한다.

- **자연어 DM (`cogshield/natural.py`, `--deep` 모드)**: 연결된 사용자의 Slack 1:1 DM에서 자연어로 업무 추가/완료(실제 소요 포함), 중단 메모, 집중·피로 보고, 거절 이유, 성향 설정, 개인 메모 추가(`기억해 줘`), 이유 조회(`방금 왜 이렇게 짰어?`), 기억 조회, 위키 정리, 계획 요청을 처리한다.
- **직접 명령어 (DM 또는 `/cogshield ...`)**:
  - 개인 계획: `onboard`, `pause 번호 메모`, `why`, `task 60 16:00 high 논문 수정`, `tasks`, `done 1 [실제분]`, `calendar`, `check 2 4`, `prefer 09:30 guided`, `note 내용`, `notes`, `note clear`, `wiki` / `memory`, `dream`, `nudge on|off`, `quiet`, `status`, `bookings`, `reset`, `forget confirm`
  - 합성 시연: `plan`, `focus`, `demo`, `delay`, `tight`, `solo`, `late`

## 4. heart3 설치 및 운영

heart3에서는 사용자 서비스의 `EnvironmentFile`이 프로젝트의 `.env`를 가리키므로 `scripts/activate.py`도 같은 파일을 사용한다. 권한은 600으로 유지하고 Git에 추가하지 않는다.

```bash
bash deploy.sh && .venv/bin/python scripts/activate.py
# 서비스 관리
systemctl --user daemon-reload
systemctl --user restart cogshield
systemctl --user status cogshield
```

## 5. 구현 경계 및 검증

- **스케줄러 (`cogshield/engine.py`)**: 3개 이하 합성 시연은 전수 탐색, 4개 이상 개인 업무는 빔 서치(Beam Search)로 마감·시간 겹침 0건을 보장한다.
- **Google Calendar (`cogshield/gcal.py`)**: 기본은 FreeBusy 읽기 전용이며, `COG_CALENDAR_WRITE=1` 설정 시 일정 유형을 로컬 분류하고 버튼 승인 후 비공개 블록 등록 및 `etag`(`If-Match`) 기반 안전 삭제를 지원한다. 일정 제목·참석자 원문은 외부 모델로 전달하지 않는다.
- **검증**: 단위 테스트(`tests/`, 57건), 24개 사전 라벨 개입 평가·7축 개인화 A/B·4대 Ablation Study(`python -X utf8 scripts/eval_bench.py` → `examples/eval_report.json`), 실제 LLM 12단계 엔드투엔드 기록(`python -X utf8 scripts/evidence.py` → `examples/execution.json`).

[Philosophy & Research](docs/RESEARCH_FOUNDATION.md) · [Context](CONTEXT.md) · [PRD](docs/PRD_v2.md) · [Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) · [Slack Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/)

## 6. Google Calendar 연결

1. Google Cloud 프로젝트에서 Calendar API를 활성화하고 서비스 계정을 만든 뒤 테스트 캘린더에 공유 권한을 부여한다.
2. 저장소에서 `mkdir -p -m 700 private` 실행 후 서비스 계정 키를 `private/google.json`에 보관하고 `private/calendar.json`에 Slack 멤버 ID와 캘린더 ID를 지정한다.
3. `chmod 600 private/google.json private/calendar.json`으로 제한하고 systemd 설정에 `Environment=COG_ALLOWED_CALENDAR=example@gmail.com`을 지정한다(쓰기 버튼 활성화 시 `COG_CALENDAR_WRITE=1` 추가).

```json
{"slack_user_id":"U0123456789","calendar_id":"example@gmail.com"}
```
