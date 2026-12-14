# CogShield · Personal Cognitive Orchestrator

> **"더 많은 일을 밀어 넣는 AI가 아니라, 당신의 뇌가 감당할 수 있는 흐름을 지켜주는 AI."**

CogShield는 **지켜준다(침묵·Breakpoint 보류·Reactance 후퇴) · 맞춰간다(Self-Wiki·Adaptive Persona·Planning Fallacy 시간 보정) · 덜어준다(중단 복귀 메모·첫 5분·마감 대안·저부하 DM)** 3대 원칙을 바탕으로 설계된 2026 LangChain Personal Agent Hackathon 출품작이다. 문헌 근거와 설계 철학은 [RESEARCH_FOUNDATION.md](docs/RESEARCH_FOUNDATION.md)에 정리했다.

## 1. 인증 없이 재현하기

Python 3.11 이상에서 다음을 실행한다.

```bash
python -m unittest -v
python -X utf8 workflow.py
```

`replay.json`은 합성 자료를 이용한 규칙 실행 결과다. 아침 배정 → 승인 → 집중 보호(침묵) → 회의 연장 및 피로 보고 → 거절 → 동일 상황 보류 → 자율형 비교 → 적용 및 취소 → 촉박한 마감 → 오후형 비교 순으로 진행한다.
Self-Wiki + Dream 학습 전후 비교까지 포함한 실제 Deep Agents 합성 검증 기록은 `examples/execution.json`에 있으며, `python -X utf8 evidence.py`로 재현할 수 있다(`private/langsmith.key`가 있으면 LangSmith 원격 Trace도 함께 기록한다).
영상 재생성은 Pillow, ffmpeg, 한글 폰트가 필요하다. `FONT_REG`, `FONT_BOLD`, `FFMPEG`를 지정하고 `python film.py`를 실행한다.

## 2. Deep Agents · Self-Wiki · KAIROS Dream

```bash
python -m pip install -r requirements.txt
python -X utf8 workflow.py --deep
python -X utf8 evidence.py
python transport.py --deep
```

- **Self-Wiki 3계층 구조 (`wiki.py`)**:
  - **L1 인덱스 (`/wiki/INDEX.md`)**: 선호 시각, 개인 메모 수, 미완료/지연(3일 이상) 업무 수, 학습된 가설 수, 마지막 정리일, 일일 로그 수를 요약한 라이브 포인터.
  - **L2 정제 기억 (`/wiki/profile.md`, `/wiki/tasks.md`, `/wiki/patterns.md`)**: 명시적 선호와 Slack `note` 메모, 실제 업무명·마감(`HH:MM`)·인지 요구도(`high`/`low`), 그리고 2일 이상 반복 관찰된 근거 기반 가설(`log/YYYY-MM-DD.md` 인용 + 명시적 설정과의 충돌 해소 표기).
  - **L3 일일 로그 (`private/<uid-hash>/wiki/log/YYYY-MM-DD.md`)**: Append-only 원시 이벤트·거절 사유·피로 보고 기록(14일 보존 후 자동 정리, 모델에 직접 노출하지 않음).
- **Deep Agents 추론 (`reasoning.py`)**:
  - 개인 계획 시 `create_deep_agent`에 요청별 격리된 가상 파일시스템(`/wiki/*.md`)과 `read_context`, `simulate(priority, recovery)` 도구를 제공한다.
  - 에이전트는 반드시 `/wiki/INDEX.md` → `/wiki/tasks.md`·`/wiki/patterns.md`(개인 메모가 있으면 `/wiki/profile.md` 포함)를 `read_file`로 읽고 `read_context`와 `simulate`를 호출해 대안을 검증한다.
  - 실제 업무 제목을 근거로 구체적인 **첫 5분 행동**을 만들고, 읽은 위키 경로를 `sources`로 인용한다. 시간 겹침·마감·불필요 미배정 여부는 코드 가드레일이 최종 검증하며, 오류 시 규칙 모드로 임의 폴백하지 않는다.
- **지켜준다 · Breakpoint 보류 & Reactance 자동 후퇴 (`care.py`, `transport.py`, `wiki.py`)**:
  - 집중 블록·회의 도중 중요 일정 충돌이 생기면 즉시 끼어들지 않고 **보류 큐(`DEFER`)에 담아 두었다가 블록/회의가 끝나는 자연 경계(Breakpoint)에 딱 1번 전달**한다 (Mark et al., 2008; Iqbal & Bailey, 2008).
  - 최근 14일간 거절이 서로 다른 2일 이상 누적되면 **Reactance Backoff**가 자동 작동해 하루 알림 상한을 1회로 낮추고 선택적 알림을 스스로 멈춘다 (Deci & Ryan, 2000; Brehm, 1966).
- **맞춰간다 · 개인 시간 오차 보정 (Planning Fallacy Calibration)**:
  - `done 1 75` 또는 자연어(*"논문 수정 끝냈는데 75분 걸렸어"*)로 실제 소요 시간이 2회 이상 쌓이면 `dream`이 유형별 개인 보정 계수(`1.0x~1.5x`)를 학습해 향후 계획에 여유 있게 반영한다 (Buehler et al., 1994).
- **심리 이론 기반 자율 케어 & 저부하 UX (`care.py`, `personal.py`, `workflow.py`)**:
  - **5가지 비임상 작업·인지 심리 이론 적용**: 몰입 보호(Flow Theory — 집중 중 침묵), 주의 회복·인지 부하(Attention Restoration / Sweller — 고피로 시 회복 우선 및 간결한 3~5줄 카드), 실행 의도(Implementation Intentions — 중단 메모 `pause` 기반 구체적 첫 5분 복귀 행동), 자기결정이론(SDT — 고자율성 사용자의 선택적 알림 억제 및 선택형 톤), 직무요구-통제·자이가르닉(Karasek / Zeigarnik — 시간 부족 시 덜 급한 업무 연기 대안·분할 초안·일정 조율 메시지 초안 자동 준비).
  - **주기적 케어 펄스**: 전날 고피로(`>=4`) 다음 날 아침 안부, 45분 이상 회의 직후 컨디션 체크, 7일 주기 적응형 성향 재점검을 하루 알림 상한과 집중 보호 규칙 안에서 조용히 실행한다.
  - **투명한 근거 조회 (`why`)**: 평소 DM은 불필요한 메타데이터 없이 차분하게 유지하고, `why` 또는 `"방금 왜 이렇게 짰어?"` 요청 시 적용된 심리 케어 원리·참조 위키 경로(`sources`)·호출 도구(`calls`)를 투명하게 설명한다.
- **선택형 온보딩 + 적응형 페르소나 (`onboard.py`, `wiki.py`, `personal.py`)**:
  - **응답 유형 맞춤 Slack Modal (`onboard` / `/cogshield onboard`)**: 고정 페르소나 강제가 아닌 가벼운 초기 기준선으로, 항목별 최적 Block Kit UI(`timepicker` 집중 시각, `radio_buttons` 마감 압박·착수 부담, `static_select` 자율성·회복 방식, `plain_text_input` 자유 메모)와 자연어 DM 입력을 모두 지원한다.
  - **Trait 5축의 실제 동작 반영**: 마감 압박(`high` 30분 / `medium` 15분 소프트 버퍼), 착수 부담(첫 5분 안내 ON/OFF), 자율성·방해 민감도(`high` 시 하루 알림 1회 상한 + 선택적 회복 제안 보류), 회복 선호(`immediate` 시 첫날부터 회의 직후 15분 버퍼).
  - **Adaptive Persona (KAIROS식 행동 학습)**: 온보딩을 건너뛰거나 초기 설정과 실제 패턴이 달라도, 승인한 블록 시각·업무 완료 시각·고집중 체크인(`activity_minutes`)이 서로 다른 2일 이상 특정 시간대(예: 오후 14:00–17:00)에 몰리면 `dream` 정리 루프가 이를 자동 포착한다. 명시적 선호가 없으면 즉시 자동 반영하고, 기존 설정과 2시간 이상 어긋나면 몰래 덮어쓰지 않고 `[관찰 리듬 HH:MM 적용]` / `[기존 설정 유지]` 버튼으로 적응을 제안한다.
- **KAIROS식 Dream 정리 (`wiki.consolidate`)**:
  - 매일 23:00 자동 실행(`night`) 또는 Slack `dream` 명령으로 L3 일일 로그를 정제해 2일 이상 반복된 신호(`break`, `tired`, `autonomy`, `early`)를 `patterns.md`에 승격하고(명시적 선호와의 충돌 자동 해소), 14일이 지난 로그는 소멸시킨다.
  - 예: 서로 다른 이틀에 걸쳐 회의 직후 휴식 필요(`break`)를 기록하고 `dream`을 실행하면, 다음 날부터 회의 직후 15분 회복 여유가 자동 반영된다(`14:00` → `14:15`).
- **모델 설정**: `COG_MODEL`은 `anthropic:claude-sonnet-5-5`, `google_genai:gemini-3.5-flash-lite`, `openai:모델명` 중 하나를 사용한다. 해당 공급자 키 하나만 설정한다.

## 3. Slack DM (자연어 + 명령어)

Socket Mode 앱과 워크스페이스는 `transport.py`의 `APP`, `TEAM`으로 제한한다. `SLACK_BOT_TOKEN`과 `connections:write` 범위의 `SLACK_APP_TOKEN`을 사용한다.

- **자연어 DM (`natural.py`, `--deep` 모드)**: 연결된 사용자의 Slack 1:1 DM에서 자연어로 업무 추가/완료, 집중·피로 보고, 거절 이유, 선호 변경, 개인 메모 추가(`기억해 줘`), 오늘 끄기, 기억 조회, 위키 정리, 계획 요청을 처리한다.
  - 예: `"오후 4시까지 논문 수정 45분 추가해 줘"`, `"회의 직후라 쉬고 싶었어"`, `"화요일 랩미팅 뒤엔 행정만 하고 싶어 기억해 줘"`, `"내 기억 보여줘"`, `"오늘 기록 정리해 줘"`
- **직접 명령어 (DM 또는 `/cogshield ...`)**:
  - 개인 계획: `onboard`, `pause 번호 메모`, `why`, `task 60 16:00 high 논문 수정`, `tasks`, `done 1`, `calendar`, `check 2 4`, `prefer 09:30 guided`, `note 내용`, `notes`, `note clear`, `wiki` / `memory`, `dream`, `nudge on|off`, `quiet`, `status`, `bookings`, `reset`, `forget confirm`
  - 합성 시연: `plan`, `focus`, `demo`, `delay`, `tight`, `solo`, `late`
- **통제**: 집중 중(`focus` 또는 최근 고집중·저피로 보고)과 거절한 동일 상황의 반복은 DM을 보내지 않는다. 내부 계획 적용·거절·오늘 끄기·취소 및 Google 일정 등록/취소는 모두 Slack 버튼 승인으로만 실행한다. 상태는 사용자별 `session.sqlite3`와 `private/<uid-hash>/wiki/`에 저장되며 `forget confirm`으로 즉시 초기화할 수 있다.

## 4. heart3 설치 준비

heart3에서는 사용자 서비스의 `EnvironmentFile`이 프로젝트의 `.env`를 가리키므로 `activate.py`도 같은 파일을 사용한다. 권한은 600으로 유지하고 Git에 추가하지 않는다.

첫 실행은 프로젝트 폴더의 대화형 터미널에서 `bash deploy.sh && .venv/bin/python activate.py`로 진행한다. 기존 설정이 없으면 모델명과 키를 입력한다. Slack 워크스페이스와 소켓 앱 ID 검증 후 합성 사례를 실제 모델로 검증한 뒤 사용자 서비스를 시작한다.

```bash
bash deploy.sh
systemctl --user daemon-reload
systemctl --user start cogshield
systemctl --user status cogshield
```

## 5. 구현 경계

- **스케줄러 (`engine.py`)**: 3개 이하 합성 시연은 전수 탐색, 4개 이상 개인 업무는 빔 서치(Beam Search)로 마감·시간 겹침 0건을 보장한다.
- **Google Calendar (`gcal.py`)**: 기본은 FreeBusy 읽기 전용이며, `COG_CALENDAR_WRITE=1` 설정 시 일정 유형을 로컬 분류(`meeting`/`meal`/`exercise`/`research`)하고 버튼 승인을 거쳐 비공개 블록 등록 및 `etag`(`If-Match`) 기반 안전 삭제를 지원한다. 일정 제목·참석자 원문은 외부 모델로 전달하지 않는다.
- **개인화/자연어 경계**: 개인 업무명과 자연어 DM은 `natural.py`와 격리된 `/wiki/tasks.md`를 통해 모델로 전달된다. `forget confirm`은 로컬 DB와 Self-Wiki를 삭제하며, 이미 Google Calendar에 등록된 일정은 `bookings`에서 별도로 취소한다.
- **검증 및 정량 벤치마크**: 단위 테스트(`test_cog.py`, `test_gcal.py`, `test_activate.py`, `test_personal.py`, `test_memory.py`, `test_onboard.py`, `test_care.py`, `test_v3_core.py`) 57건, 24개 사전 라벨 개입 평가·7축 개인화 A/B·4대 문헌 메커니즘 Ablation Study(`python -X utf8 eval_bench.py` → `examples/eval_report.json`), 그리고 실제 LLM 11단계 엔드투엔드 기록(`python -X utf8 evidence.py` → `examples/execution.json`)으로 재현한다.

[Philosophy & Research](docs/RESEARCH_FOUNDATION.md) · [Context](CONTEXT.md) · [PRD](CogShield_PRD_v2.md) · [Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) · [Slack Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/)

## 6. Google Calendar 연결

1. Google Cloud 프로젝트에서 Calendar API를 활성화하고 서비스 계정을 만든 뒤 테스트 캘린더에 공유 권한을 부여한다.
2. 저장소에서 `mkdir -p -m 700 private` 실행 후 서비스 계정 키를 `private/google.json`에 보관하고 `private/calendar.json`에 Slack 멤버 ID와 캘린더 ID를 지정한다.
3. `chmod 600 private/google.json private/calendar.json`으로 제한하고 systemd 설정에 `Environment=COG_ALLOWED_CALENDAR=example@gmail.com`을 지정한다(쓰기 버튼 활성화 시 `COG_CALENDAR_WRITE=1` 추가).

```json
{"slack_user_id":"U0123456789","calendar_id":"example@gmail.com"}
```
