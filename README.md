# CogShield · Personal Cognitive Orchestrator

대학원생의 14일 집중 패턴과 피로 보고, 일정 충돌을 기반으로 업무와 휴식 배치를 제안하는 해커톤 프로토타입이다. 기존 연결용 봇에 실제 후보 계산, Deep Agents 경로, 승인 상태와 재생 테스트를 추가했다.

## 1. 인증 없이 재현하기

Python 3.11 이상에서 다음을 실행한다.

```bash
python -m unittest -v
python -X utf8 workflow.py
```

replay.json은 합성 자료를 이용한 규칙 실행 결과다. 아침 배정 → 승인 → 집중 보호 → 회의 연장 및 피로 보고 → 거절 → 동일 상황 보류 → 자율형 비교 → 적용 및 취소 → 촉박한 마감 → 오후형 비교 순으로 진행한다. 영상 재생성은 Pillow, ffmpeg, 한글 폰트가 필요하다. FONT_REG, FONT_BOLD, FFMPEG를 지정하고 python film.py를 실행한다. 영상의 자막은 기본 합성 시나리오 전용이다.

## 2. Deep Agents

```bash
python -m pip install -r requirements.txt
python -X utf8 workflow.py --deep
python transport.py --deep
```

COG_MODEL은 anthropic:claude-sonnet-5-5, google_genai:gemini-3.5-flash-lite 또는 openai:모델명 중 하나다. 해당 공급자 키 하나만 ANTHROPIC_API_KEY, GOOGLE_API_KEY 또는 OPENAI_API_KEY에 설정한다. 실제 모델은 유료 API 요청을 보낼 수 있다. --deep 실행 시 read_routine, read_calendar, read_profile, read_tasks, compare_plans를 모두 호출해야 한다. 모델은 후보 ID와 근거, 첫 행동을 선택한다. 도구 누락, 잘못된 JSON 또는 허용되지 않은 후보는 오류 처리한다. 모델 오류 시 규칙 모드로 전환하지 않는다. 저장된 calls는 도구 이름 목록이며 전체 LangSmith trace와 다르다.

## 3. Slack

Socket Mode 앱과 워크스페이스는 transport.py의 APP, TEAM으로 제한한다. SLACK_BOT_TOKEN과 connections:write 범위의 SLACK_APP_TOKEN을 사용한다. python transport.py는 오프라인 정책으로 실제 Slack에 연결한다. 두 프로세스를 동시에 실행하지 않는다.

봇 DM에 plan, focus, demo, delay, tight, solo, late, check 2 4, status, reset 중 하나를 보내거나 /cogshield plan을 쓴다. check는 합성 회의 종료 시점의 집중도와 피로도를 각각 1~5로 입력한다. 모델 모드에서는 이 숫자가 외부 모델로 전달되므로 시연용 값만 쓴다. focus와 거절한 상황의 반복은 DM을 보내지 않는다. 적용·거절·오늘 끄기·취소는 DM에서 조작한다. 상태는 사용자별 session.sqlite3에 저장한다. reset은 해당 사용자의 시연 계획을 초기화한다.

## 4. heart3 설치 준비

heart3에서는 사용자 서비스의 `EnvironmentFile`이 프로젝트의 `.env`를 가리키므로 `activate.py`도 같은 파일을 사용한다. 권한은 600으로 유지하고 Git에 추가하지 않는다. 아래 경로는 신규 설치의 기본값이다.

첫 실행은 프로젝트 폴더의 대화형 터미널에서 `bash deploy.sh && .venv/bin/python activate.py`로 진행한다. 기존 설정이 없으면 모델명과 키를 입력한다. 키는 화면에 표시되지 않는다. Slack 워크스페이스와 소켓 앱 ID 검증 후 합성 회의 사례 하나를 실제 모델로 실행한다. 도구 호출에 따라 복수의 유료 API 요청이 발생할 수 있다. 최초 입력한 키는 검증 전에 ~/.config/cogshield/bot.env에 권한 600으로 저장한다. 검증 실패 후에는 .venv/bin/python activate.py로 재시도한다. 잘못 입력한 키는 해당 파일에서 값을 비운 뒤 다시 실행한다. 검증 성공 후에만 사용자 서비스를 시작한다. 이미 실행 중인 서비스는 교체하지 않는다. 로그인 세션을 넘어 상시 실행하는 설정은 자동 변경하지 않는다.

Slack에서 `/cogshield demo` 입력 후 제안 DM과 거절 버튼의 결과를 확인한다. 인증값을 공유하지 않는다. 시작 성공은 실제 DM 전달과 별개다. 기존 인증 설정을 직접 관리한다면 아래 수동 절차를 사용한다.

Linux, Python 3.11+, venv, 사용자 systemd와 외부 API 통신이 필요하다. 공백 없는 프로젝트 경로에서 실행한다.

```bash
bash deploy.sh
```

서버 계정 전용 ~/.config/cogshield/bot.env에 위 네 변수를 설정한다. 스크립트는 기존 인증 파일과 서비스 설정을 덮어쓰지 않는다. 실제 계정에서 Deep Agents 재생이 성공한 뒤 아래 명령으로 실행한다.

```bash
systemctl --user daemon-reload
systemctl --user start cogshield
systemctl --user status cogshield
# 종료
systemctl --user stop cogshield
```

세션 종료 후 상시 운영은 서버 정책을 확인한다. 공유 저장소에 토큰, 개인 로그, 실제 사용자 자료를 올리지 않는다.

## 5. 구현 경계

현재는 합성 이벤트 재생으로 동작한다. 실제 캘린더 연동, 자동 시각 트리거, 일상 패턴 수집, 선호 학습은 미구현이다. 합성 업무 3개에 맞춘 전수 탐색이며 큰 업무 목록에는 적합하지 않다. 아침과 오후 이벤트는 각각 독립적인 일정 스냅샷이다. 승인한 계획은 모의 계획에만 반영된다. 서버와 Slack 인증, 실제 모델 실행 검증은 별도다. 단위 테스트는 오프라인 전용이다.

[PRD](CogShield_PRD_v2.md) · [Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) · [Slack Socket Mode](https://docs.slack.dev/apis/events-api/using-socket-mode/)

## 6. Google Calendar 연결

Slack DM에서 `calendar` 또는 `/cogshield calendar`를 사용한다. 한국 시간 18시 전에는 오늘 남은 시간, 이후에는 내일을 계획한다. Google FreeBusy API에서 바쁜 시간만 가져오며 해당 시간대는 모델에도 전달된다. 일정 제목과 참석자는 조회하지 않는다. 업무와 집중 패턴은 합성 데이터다. 승인은 내부 계획만 변경하며 Google 일정 쓰기와 자동 알림은 지원하지 않는다. `plan`은 기존 합성 시연이다.

1. Google Cloud 프로젝트에서 Calendar API를 활성화하고 프로젝트 역할 없이 서비스 계정을 만든다. 테스트 캘린더의 공유 설정에서 해당 서비스 계정 이메일에 한가함/바쁨 조회 권한만 부여한다.
2. 저장소에서 `mkdir -p -m 700 private` 실행 후 서비스 계정 키를 `private/google.json`에 보관한다. `private/calendar.json`에 아래 형식으로 Slack 멤버 ID와 캘린더 ID를 지정한다. 개인 기본 캘린더는 계정 이메일을 쓴다. 서비스 계정의 기본 캘린더를 뜻하는 primary는 사용하지 않는다.
3. `chmod 600 private/google.json private/calendar.json`으로 제한한다. 두 파일은 Git에서 제외된다. 사용자 서비스의 별도 systemd 설정에 `[Service]` 아래 `Environment=COG_ALLOWED_CALENDAR=example@gmail.com`을 실제 테스트 계정으로 지정하고 daemon-reload 후 서비스를 재시작한다. 허용 ID가 없거나 JSON의 ID와 다르면 Google 인증 전에 중단한다. 권한이나 조회 오류가 있으면 시연 일정으로 대체하지 않고 DM으로 실패를 알린다.

```json
{"slack_user_id":"U0123456789","calendar_id":"example@gmail.com"}
```
