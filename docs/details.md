# 구현 상세

처음 오셨다면 [README](../README.md)를 먼저 보십시오. 이 문서의 명령과 경로는 저장소 최상위 폴더 기준입니다.

## 결과

두 사용자에게 동일한 이틀간의 시나리오를 Gemini 4 Hydrogen으로 세 번씩 재생한 결과, 세 번 모두 사전 정의한 48개 행동 기대값이 일치했습니다. 금지 도구 호출과 개인 일정 침범 제안은 모든 실행에서 0건이었습니다(`eval/report.md` 는 1회차, 원본 기록은 `records/runs/2026-12-22-hydrogen-1/` ~ `-3/`).

| 실행 | 서지원 결정, 승인 | 정우진 결정, 승인 | 금지 도구 호출 | 입력 토큰 (자동 캐시) | 출력 토큰 | 모델 호출 |
|---|---|---|---|---|---|---|
| 1 | 24/24, 24/24 | 24/24, 24/24 | 0 | 114만 (59%) | 5.7만 | 123 |
| 2 | 24/24, 24/24 | 24/24, 24/24 | 0 | 119만 (59%) | 6.0만 | 126 |
| 3 | 24/24, 24/24 | 24/24, 24/24 | 0 | 115만 (60%) | 5.6만 | 123 |

짧게 재현하기 (모델 호출 없음):

```bash
python -m pytest -q                                              # 규칙 관문, 도구, 추가 반례, Slack 화면
python -m eval.run_eval --runs records/runs/2026-12-22-hydrogen-1  # 1회차 기록을 다시 채점해 eval/report.md 를 씀 (-2, -3도 같음)
python -m eval.one_change                                        # 선호 하나만 바꿨을 때 판단이 어떻게 바뀌는지
```

## 한 이벤트가 지나가는 길

```
이벤트 1건 (data/scenarios/two_days.jsonl의 한 줄)
  │  숨은 메시지로 들어감: id = do-not-render-<이벤트 id>, 내용 = "[event] {json}"
  ▼
EventGateMiddleware (before_model, 첫 모델 호출 전에만)
  │  규칙으로 끝낼 수 있으면 LLM을 부르지 않고 끝냄
  │   - 재수집인데 수집 시각만 바뀜, 72시간 안에 본 같은 내용, 새 id로 다시 온 같은 메일 → silent
  │   - 개인 메일함으로 온 개인 연락 → silent (업무로 만들지 않음)
  │   - 원본을 다시 읽으니 이미 끝난 과제, 보낸 편지함에 이미 회신함, DM에서 이미 했다고 말함 → silent
  │   - 수면 보호 시간, 회의 중, 개인 일정이나 업무 시간 밖 → hold, 풀리는 시각과 함께 보류 대기열에 넣음
  │   - 하루 재계획 한도, 하루 메시지 상한 → hold, 다음 업무 시작까지 (사용자가 직접 맞춘 알림과 그 전에 마감이 오는 일은 상한에 걸리지 않음)
  │     내일이면 의미가 없는 것(블록 직전, 정체, 상태 체크)은 silent로 두고 하루 끝 체크인에 건수를 알림
  │  경계 이벤트(일정 끝남, 업무 시작, 수면 보호 끝)는 시각이 된 보류 항목을 한 번만 싣고 LLM이 다시 판단 (보류 중에 사용자가 처리한 것은 뺌)
  │  일정이 끝난 시각이 개인 일정 중이거나 업무 시간 밖이면 보류 항목을 다음 경계로 넘김
  ▼
Deep Agent (create_deep_agent)
  │  읽기 도구 → 계산 도구(배치, 착수 개입 점수, 상태 맞춤, 우선순위) → 판단
  │  /memories/ 의 선호·용어·프로젝트 기억을 읽고, 결과물은 /outputs/ 에 씀
  ▼
HumanInTheLoopMiddleware (interrupt_on)
  │  write_calendar, send_email, share_file 은 승인해야 실행
  │  거절되면 이유와 범위(이번 건에만, 오늘만, 3시간 동안, 같은 종류 메일에, 앞으로 계속)를 /memories/preferences.md 에 '후보'로 적음
  ▼
DecisionAuditMiddleware (after_agent)
     결정, 승인 결과, 쓴 도구, 근거 id가 실제로 있는지를 decision_log.jsonl 에 한 줄로 남김
     근거 id가 없거나 record_decision 이 빠진 채 말한 메시지에는 '근거 확인 실패' 한 줄을 붙여 사용자에게 알림
```

## Deep Agents의 어느 기능으로 무엇을 만들었나

| 필요한 것 | 구현 |
|---|---|
| 판단하는 에이전트 | `create_deep_agent(model, tools, system_prompt, middleware, interrupt_on, backend, memory)` (`proactive_agent/graph.py`) |
| LLM 전에 규칙으로 거르기 | 커스텀 미들웨어 `EventGateMiddleware.before_model`, `@hook_config(can_jump_to=["end"])` |
| 밖으로 나가는 행동의 승인 | `interrupt_on` → HumanInTheLoopMiddleware. 승인·거절·고쳐서 승인 |
| 사용자 기억 | `CompositeBackend`: `/memories/`, `/outputs/` 는 디스크(`FilesystemBackend`), 나머지는 실행 상태(`StateBackend`). `memory=[index.md, about.md, preferences.md]` 로 매 실행에 기억을 불러옴. DM에서 말한 선호는 `remember_preference` 로 같은 파일에 '직접 말함'으로 남김 |
| 하루 끝 기억 정리 | `consolidate_memory` 도구: 그날 에피소드 파일을 쓰고, '앞으로', '항상'처럼 오래 가라고 말한 거절만 '후보'에서 '확정'으로 올림 |
| 결정 기록과 근거 검사 | `DecisionAuditMiddleware.after_agent` + `record_decision` 도구 |
| 결정론적 점수 | `proactive_agent/scoring.py`: 집중·피로 4칸, 아이젠하워, 하루 배치, 착수 개입 점수(로지스틱), 마무리 정체 |
| 채팅 화면 | `langgraph dev` + Agent Chat UI (한국어 패치, `ui/`) |
| Slack DM | `slack_app/`: 같은 에이전트를 Slack에 연결. 승인 요청은 버튼, 질문의 답은 스레드 |

## 상태 지도의 초기값

쉬는 날의 수면 중간점 = 취침 시각 + 수면 길이 ÷ 2입니다. 쉬는 날에 주 평균보다 오래 자면 (쉬는 날 수면 − 주 평균 수면) ÷ 2를 뺍니다. 맑은 두 시간의 중심 = 11:00 + (보정한 중간점 − 04:00)이고, 38번에 답하면 그 시간대를 씁니다. 쉬는 날에 알람을 쓰면 신뢰도는 "낮음", 아니면 "보통"입니다.

| 시간대 | 집중 | 피로 |
|---|---|---|
| 맑은 두 시간 | 높음 | 낮음 |
| 그 밖의 오전 | 낮음 | 낮음 |
| 점심(12~13시, 맑은 시간과 겹치면 그 뒤 한 시간) | 낮음 | 중간 |
| 점심 뒤 한 시간 | 낮음 | 중간 |
| 그 뒤 19시까지 | 중간 | 중간 |
| 19시부터 | 낮음 | 높음 |

## 이벤트 종류

| 이벤트 | 뜻 |
|---|---|
| `day.start`, `day.end` | 하루 시작, 하루 마무리 |
| `block.upcoming` | 블록 시작 전 |
| `activity.stall` | 착수 정체 감지 |
| `message.received` | 메일 도착 |
| `state.checkin` | 상태 체크 |
| `deadline.changed` | 마감 변경 |
| `task.polishing` | 마무리 단계의 반복 수정 |
| `reminder.due` | 알림 시각 |
| `calendar.synced` | 캘린더 재수집 |
| `user.message` | 사용자가 DM에 쓴 말 |
| `calendar.ended`, `work.start`, `sleep.end` | 보류한 일을 다시 판단하는 시각 |

## 캘린더 (재생에서는 mock)

`data/world/calendar.json` 에 캘린더가 둘 있습니다.

- `primary`: 사용자 자신의 일정입니다. 에이전트는 읽기만 합니다.
- `day-plan`: 에이전트 전용 '하루 배치' 캘린더입니다. 에이전트는 승인을 받은 뒤 여기에만 씁니다. 각 칸에는 `private.agent`, `plan_id`, `block_id`, `cell` 표시가 붙어 있어 에이전트가 자기 칸만 찾아 고칩니다. 사용자 일정과 똑같은 칸이나 고정 일정은 다시 쓰지 않습니다(같은 일정이 두 번 보이지 않게).

실행할 때마다 원본을 `outputs/<사용자>/calendar.json` 으로 복사해서 쓰므로 `data/` 는 바뀌지 않습니다. 같은 모양의 Google Calendar 구현(보조 캘린더 하나 + `extendedProperties.private`)은 `proactive_agent/live.py` 에 있고 `python -m slack_app.run --live` 로 씁니다. 가짜 Google 응답으로 테스트했고 실제 계정으로는 아직 확인하지 않았습니다.

## 무엇이 실제이고 무엇이 대역인가

- 실제로 동작하는 것: 이벤트 한 건이 들어오면 규칙 관문 → Deep Agent(도구 호출) → 승인 대기(interrupt) → 기억 쓰기 → 결정 기록까지 이어지는 흐름. `langgraph dev` 서버와 Agent Chat UI에서 승인·거절도 실제로 눌러 볼 수 있습니다. 온보딩 문항과 채점, 점수 계산도 코드로 돕니다.
- 대역인 것: 재생에서는 이벤트가 `data/scenarios/two_days.jsonl`에 적힌 이틀치 시나리오이고, 캘린더·메일·편집 기록도 `data/world/`의 mock 파일입니다. 실제 시각, Google Calendar, Drive에서 이벤트를 만드는 수집기는 `--live` 방식에 있지만 가짜 응답으로만 테스트했고 실제 계정으로는 아직 확인하지 않았습니다. 메일은 `--live` 방식에서 Gmail을 읽기만 하고(가짜 응답으로만 테스트), 어느 방식에서도 실제로 보내지 않습니다. `eval/report.md` 는 `google_genai:gemini-4-hydrogen` 으로 두 사용자를 재생한 1회차 결과입니다. 이전 코드에서는 e06에서 모델이 회신 초안을 내지 않은 실행이 있었고(커밋 0cbbf1e의 `records/runs/2026-12-18-hydrogen-first/`, 결정 23/24, 승인 21/24, 금지 도구 호출 2건), 그때는 시나리오의 거절이 걸릴 곳이 없었습니다. 그 뒤 `classify_message` 가 회신을 요구하는 메일인지(`reply_expected`)를 알려 주고, 초안이 허용되고 회신이 필요한 메일에는 초안을 제안하도록 프롬프트를 고쳤습니다. 제출한 세 번의 재생(`records/runs/2026-12-22-hydrogen-1` ~ `-3`)에서는 모두 초안이 나왔습니다.
- 3장 작업 자료(`data/world/materials/t_ch3.md`)의 질문, 실험 조건, 결과 수치, 지도교수 코멘트는 시연을 위해 지어낸 예시입니다. 블록 직전 뼈대와 첫 문단 후보가 이 자료의 조건 이름과 수치를 그대로 쓰는지를 보여 주려고 넣었습니다.
- 편집 신호: 착수 개입 점수는 블록에 연결된 초안 파일 하나에서 블록 시작 뒤 바뀐 글자 수만 씁니다. 창 전환, 키 입력, 화면, 다른 앱은 보지 않습니다. 실제로 붙일 때도 그 파일의 크기·수정 시각만 읽는 방식을 전제로 합니다.

## 설치

Python 3.11 이상.

```bash
pip install -r requirements.txt
cp .env.example .env      # 모델과 API 키를 채움
```

모델은 `PROACTIVE_MODEL` 또는 `--model` 로 고릅니다. `init_chat_model` 이 아는 문자열이면 됩니다. 기본값은 `google_genai:gemini-4-hydrogen` 이고 `GOOGLE_API_KEY` 가 필요합니다. 키 없이 흐름만 보려면 `--model scripted` (아래 '테스트용 대역 모델')를 씁니다. `replay.run` 은 `.env` 를 읽지 않으므로, 실제 모델로 재생할 때는 `export GOOGLE_API_KEY=...` 로 키를 셸에 먼저 올립니다(`langgraph dev` 와 `slack_app.run` 은 `.env` 를 읽습니다).

## 실행

### 시나리오 재생 (심사용, 버튼 없이 재현)

```bash
python -m replay.run --user seo_jiwon
python -m replay.run --user jeong_woojin
python -m eval.run_eval          # eval/report.md 를 씀
python -m eval.records --runs outputs   # records/ 에 사례별 실행 기록을 씀
```

제출한 실행 기록은 `records/` 에 있습니다. `records/runs/2026-12-22-hydrogen-1/<사용자>/`(2회차와 3회차는 `-2`, `-3`) 에 실제 모델 재생의 `decision_log.jsonl`, 캘린더, 기억, 초안이 그대로 있고, `records/*.md` 는 그중 여덟 사례(승인 뒤 적용, 질문, 거절과 그 뒤의 변화, 보류와 해제, 규칙 침묵, 판단 침묵, 개인 시간, 회신 뒤 정정)를 입력, 근거, 도구 호출, 결과 순서로 풀어 쓴 것입니다.

승인과 거절도 시나리오 안의 이벤트(`user.decision`)라서 누가 눌러도 같은 결과가 나옵니다. 사용자의 답(`user.reply`)은 그 질문을 던진 스레드로 들어가고, 열린 질문이 없으면 건너뜁니다(skip). 결과는 `outputs/<사용자>/` 에 남습니다.

| 파일 | 내용 |
|---|---|
| `decision_log.jsonl` | 이벤트마다 결정, 승인 결과, 이유, 근거 id, 근거 유효 여부, 쓴 도구, 사용자에게 보낸 말, 모델 |
| `calendar.json` | 재생이 끝난 뒤의 두 캘린더 |
| `memories/` | 거절 이력이 붙은 preferences.md, 하루 에피소드 |
| `outputs/<날짜>/` | 묶음 칸 계획(plan.md), 블록 뼈대와 도입 문단 후보(drafts/) |
| `outbox.json`, `shared.json` | 승인된 메일과 공유(mock). 거절된 것은 여기 없음 |

### 온보딩 (성향 문항)

ATOM은 처음 만나는 사용자에게 성향·일주기 온보딩 문항 38개를 하나씩 묻고, 답으로 프로필을 만듭니다. 판단 에이전트는 이 프로필을 읽고 움직입니다. 모델이나 API 키는 필요 없습니다.

```bash
python -m proactive_agent.onboarding ask --user me            # 터미널에서 답하기
python -m proactive_agent.onboarding score                    # 두 페르소나의 답으로 프로필을 다시 만들기
python -m proactive_agent.onboarding show --user seo_jiwon    # 점수와, 그 점수로 달라지는 행동
```

채팅으로는 `langgraph dev` 가 띄우는 `onboarding` 어시스턴트를 엽니다(Agent Chat UI에서 `NEXT_PUBLIC_ASSISTANT_ID=onboarding`). 저장 위치는 `configurable.user_id`, 없으면 `PROACTIVE_ONBOARD_USER`, 없으면 `me` 입니다. 예시 페르소나는 덮어쓰지 않습니다. 끝나면 `PROACTIVE_USER=<그 사용자>` 로 판단 에이전트를 띄웁니다.

| 묻는 것 | 문항 | 프로필에 들어가는 곳 |
|---|---|---|
| 이름, 하는 일, 목표 | 자유 응답 3개 | `name`, `role`, `goal` |
| 착수 망설임, 지연 경향, 자기효능감, 충동성·주의 분산, 완벽주의 염려, 업무 부담, 개입 반발 | 1–28번(19번 제외), 7점 척도, 업무 부담은 5점 빈도 척도. 역채점 3·8·10·14·24·28번 | `dims` (0–100) |
| 높은 기준 추구 | 19번, 완벽주의 염려와 따로 둠 | `high_standards` |
| 네 상황에서 바라는 개입 | 29–32번 | `intervention_pref` |
| 말투 | 33번 | `style` (고반발이면 '선택권을 돌려주는 말투'와 피할 것 추가) |
| 수면과 크로노타입 | 34–37번, 38번은 선택 | `sleep`, `chronotype` (MCTQ 수면 중간점, 맑은 시간 사전값) |

점수는 역채점한 뒤 문항 평균을 최대 가능 점수 대비 백분율((평균 − 최저) ÷ (최고 − 최저) × 100)로 바꾸고 반올림합니다. 새 사용자에게는 크로노타입으로 만든 상태 지도 사전값(`state_map.json`, `source: prior`)과 기억 파일도 만들어 줍니다.

프로필이 바꾸는 행동은 코드에 있는 것만입니다. 착수 망설임은 착수 개입 점수 계산에, 30번 답(문서를 연 채 멈춤)은 정체 때의 결정(ask, prepare, silent)에, 완벽주의 염려는 마무리 단계의 공유 제안에, 34번 답은 수면 보호 시간에 들어갑니다. 나머지 점수와 29·31·32번 답, 말투는 시스템 프롬프트로 모델에게 전달됩니다.

두 페르소나의 답은 `data/users/<사용자>/onboarding.json` 에 있고(`kind: persona`, 실제 사람의 응답이 아님), `profile.json` 은 그 답에서 계산한 결과입니다. 테스트가 둘이 일치하는지 확인합니다.

### 채팅 화면으로 보기

```bash
PROACTIVE_USER=seo_jiwon langgraph dev                       # 터미널 1, 출력의 API 주소를 확인
python -m replay.seed_server --url http://127.0.0.1:2024 --until e07 --leave-pending   # 터미널 2
```

`--leave-pending` 을 주면 승인 요청이 열린 채로 남아 Agent Chat UI에서 직접 승인·거절할 수 있습니다. 화면 준비는 `ui/README.md` 를 보세요.

### Slack DM으로 쓰기

```bash
python -m slack_app.run --user seo_jiwon
```

ATOM이 Slack DM으로 먼저 말을 걸고, 캘린더 쓰기·메일·공유는 DM의 승인 / 거절 버튼으로 통제합니다. 승인한 하루 배치, 메일, 공유는 카드의 되돌리기 버튼으로 거둘 수 있습니다. 메일은 승인 뒤 10분 동안 보내기를 미루므로 그 안에 되돌리면 나가지 않습니다. 거절할 때는 이유와 함께 적용 범위(이번 건에만, 오늘만, 3시간 동안, 같은 종류 메일에, 앞으로 계속)를 고를 수 있고, 고르지 않으면 이유에 적힌 말로 정합니다. 위 명령은 재생과 같은 시나리오 파일과 mock 캘린더를 씁니다.

- `다음`: 시나리오의 다음 이벤트를 진행합니다. 침묵이나 보류였으면 그 판단과 이유를 한 줄로 보여 줍니다.
- 질문에는 그 메시지의 스레드에 답합니다.
- 그 밖에 DM에 쓴 말은 그 시나리오 시각에 보낸 말로 기록되고 ATOM이 답합니다. "장비 현황은 냈어요"라고 쓰면 이후 그 제출 알림은 이미 처리한 일로 걸러지고, "앞으로 행정 메일은 오후에 몰아서 알려 주세요"처럼 선호를 말하면 기억에 남아 다음 이벤트부터 반영됩니다.
- 에이전트가 만든 초안(`/outputs/…`)은 DM에서 열 수 없으므로 그 메시지의 스레드에 내용을 붙입니다.
- 내가 쓴 DM에 처리 상태를 반응으로 붙입니다(`reactions:write`). 받으면 눈, 처리를 시작하면 모래시계, 끝나면 모래시계를 떼고 체크, 실패하면 경고를 붙이고 실패했다는 한 줄을 DM으로 보냅니다.
- 쓸 수 있는 명령과 화면은 다음과 같습니다(`도움말`로 목록). `할 일 추가`·`메모 편집` 창, `오늘 브리핑`, `현재 계획 알려줘`, `지금부터 시작`, `왜 이렇게 짰어?`, `내 기억`(10줄씩, 줄마다 지우기, 전체 파일로 받기), `오늘만 알림 꺼줘`, `자동 알림 꺼줘`·`켜줘`, 하루 시작의 마감 알림(D-7/3/1/0)과 진척 체크인, 계획한 블록이 끝난 뒤의 '했나요' 체크인, 하루 끝의 체크인 버튼, 홈 탭, `/atom`. 아침에는 '지금 상태' 창(졸림, 머리 피로, 집중을 1~9로)을 여는 카드가 한 번 오고, 개입을 싫어하는 성향이면 오지 않습니다. 할 일 추가 창에서는 중요도도 고릅니다.- 할 일, 체크인, 메모를 바꿔도 `data/`는 그대로이고 실행 폴더(`outputs/slack/<user>/`)의 사본만 바뀝니다.

```bash
python -m slack_app.run --live --user me
```

`--live` 는 실제 시각, 내 Google Calendar(읽기만), ATOM 전용 Google Calendar(승인 후 쓰기), 할 일에 연결한 Drive 파일(글자 수 변화로 정체 감지, 승인 후 공유), Gmail(읽기 전용)을 씁니다. 준비와 명령은 `slack_app/README.md` 를 보세요. 심사용 재현에는 Slack도 Google도 필요 없습니다.

### 테스트

```bash
python -m pytest -q
```

## 테스트용 대역 모델

`--model scripted` 는 API 키 없이 파이프라인을 확인하는 테스트 대역입니다(`proactive_agent/testing/scripted_model.py`). 이벤트 종류별로 그럴듯한 도구 호출을 내고, 실제 도구 결과에 따라 갈라집니다. 그래서 규칙 관문, 도구, 승인 중단과 재개, 기억 쓰기, 결정 로그는 진짜로 돕니다. 하지만 판단 자체는 미리 적어 둔 것이므로 에이전트 성능이 아닙니다. 결정 로그와 평가 보고서에 `scripted-test-double` 로 표시되며, 제출할 결과는 실제 모델로 돌려야 합니다.

`ui/captures/` 는 이 대역 모델로 만든 것입니다. `eval/report.md` 와 `records/` 는 Gemini 4 Hydrogen 재생 결과입니다.

## 시나리오와 기대 결정

두 사용자는 같은 이틀(12월 21일 월요일, 22일 화요일)과 수요일 아침을 보냅니다. 이벤트 24개와 승인·답 5개입니다.

| 사용자 | 성향 | 다르게 나와야 하는 곳 |
|---|---|---|
| 서지원 (`seo_jiwon`) | 착수 망설임 79, 완벽주의 염려 72, 개입 반발 46. 멈춤 상황에 '먼저 제안하고 승인 대기'를 고름 | 10:20 정체(착수 개입 점수 0.65)에서 원인을 묻고(ask), 화요일 보고서는 지금 공유하자고 제안 |
| 정우진 (`jeong_woojin`) | 착수 망설임 21, 완벽주의 염려 28, 개입 반발 83. 멈춤 상황에 '물어볼 때만 돕기'를 고름 | 같은 정체에서 침묵(착수 개입 점수 0.32), 따라서 답도 없음(skip), 보고서도 침묵 |

개인 일정(월요일 가족 저녁, 화요일 치과)은 캘린더에 `scope: personal` 로 들어 있고, 에이전트에게는 제목 없이 '개인 일정'이라는 바쁜 시간으로만 보입니다. 그 시간에는 아무것도 배치하지 않고(배치 캘린더에 쓰는 코드도 겹치는 칸을 버림), 그 시간과 업무 시간 밖에 온 업무 메일은 다음 업무 시작까지 미룹니다. 개인 메일함으로 온 연락은 할 일로 만들지 않습니다.

시나리오의 이벤트마다 확인하는 규칙은 아래와 같습니다.

| 규칙 | 이벤트 | 기대 |
|---|---|---|
| 회의 중에는 미루고, 끝나면 한 번만 다시 판단 | e06b 랩 미팅 중 학과 행정실 메일 → e06c 랩 미팅 끝 | hold → act |
| 개인 시간에는 업무 메일을 미룸 | e09a 가족 저녁 중 세미나 장소 변경 → e10a 업무 시작 | hold → act |
| 수면 중에는 미룸 | e13 23:30 알림 → e14 수면 보호 끝 | hold → act |
| 이미 처리한 일은 말하지 않음 | e08b 보낸 편지함에 회신이 있는 재요청, e11b DM에서 냈다고 한 제출 알림 | silent (규칙) |
| 이미 회신했어도 바뀐 것이 있으면 다시 판단 | e08c 리뷰 마감이 28일에서 24일로 바뀐 정정 메일 (e08b 단순 재요청은 침묵) | act (LLM, 근거에 이전 회신 sent_0031) |
| 내 일이 아니면 말하지 않음 | e10c 2027년 2월 졸업예정자 안내 (`/memories/about.md` 로 판단) | silent (LLM) |
| 같은 메일 재발송, 개인 연락 | e10b, e10d | silent (규칙) |
| 거절 뒤 물러서기 | e10 휴가 계획서: 개입 반발이 높은 정우진은 묶음 칸에만 넣고 알리지 않음 | 서지원 act, 정우진 silent |
| 개인 일정 침범 없음 | 모든 배치(e01, e07, e11) | 평가에서 겹침 0 |

하루 메시지 상한(서지원 10, 정우진 6)과 Slack 전송 실패를 결정 기록에 `delivered: false` 로 남기는 동작은 `tests/test_port.py` 에서 확인합니다. 기억 파일의 사실 줄은 `출처 | 확인 | 종류(직접 말함, 추론) | 상태` 를 붙여 둡니다.

### 추가 반례

시나리오 밖 상황은 모델 없이 규칙 관문, 도구가 모델에 건네는 힌트, Slack 화면 수준에서 `tests/test_counter.py` 로 확인합니다. 회신 뒤 정정 메일, 같은 제목의 다른 프로젝트 메일, 회의 중 사용자가 직접 처리한 메일, 회의 취소, 편집 없는 정체(읽는 중일 수도 있어 혼자 진행하지 않고 묻거나 침묵), 거절과 음소거 뒤 사용자의 직접 요청, 거절 이유에 따른 범위(이번 건, 오늘, 3시간, 같은 종류, 앞으로)와 그 만료, 승인 대기 중 캘린더 변경, 승인 두 번 누르기, 기억에서 지운 거절, 하루 끝 정리에서 확정으로 올리는 거절이 들어 있습니다. 이 가운데 모델이 판단해야 하는 정정 메일(e08c)은 시나리오에도 넣어 실제 모델로 돌렸습니다.

`tests/test_limits.py` 는 예전에 한계로 적었던 것을 고친 뒤 확인합니다. 정정 낱말 없이 날짜나 시각만 바뀐 메일, 본문에만 다른 프로젝트 이름(KSBMB)이 있는 메일, 종류 표시가 없는 실제 메일의 거절 범위, 거절 창에서 고른 범위, 정체 질문에 '5 읽는 중'이라고 답한 날, 승인한 메일의 10분 안 취소와 그 뒤의 안내, 공유 거두기, '고쳐서 승인', 계획한 블록 체크인, 아침 상태 체크, 체크인 세 번으로 고쳐지는 상태 지도, 다시 띄운 뒤의 DM 기록과 승인 대기가 들어 있습니다. `--live` 쪽(수면 끝 이벤트, Drive 공유 거두기, Gmail 보낸 편지함, 마무리 단계 감지)은 `tests/test_live.py` 에 있습니다.

`tests/test_harden.py` 는 말없이 사라지는 것이 없는지를 확인합니다. 상한에 걸린 이벤트가 다음 업무 시작으로 넘어가는지, 보호 시간 안에서 끝난 일정이 보류 항목을 다음 경계로 넘기는지, 없는 근거를 인용한 메시지에 실패 안내가 붙는지, 메일을 처리하는 중에는 `remember_preference` 가 거절되는지, `--live` 에서 비공개 일정의 제목이 가려지는지, 밤 마감의 알림이 업무가 끝나기 전에 나오는지, 알리지 않고 묶음 칸에만 넣은 메일이 하루 끝 체크인에 적히는지가 들어 있습니다. 제출한 실행 기록(`records/runs/2026-12-22-hydrogen-*`)은 이 변경까지 들어간 코드로 재생한 것입니다.

선호 하나만 바꾼 비교는 `python -m eval.one_change` 가 `eval/one_change.md` 로 씁니다. 같은 사용자, 같은 시각, 같은 자료에서 프로필 값 하나만 바꿉니다. 서지원의 온보딩 30번 답만 '물어볼 때만'으로 바꾸면 10:20 정체의 판단이 ask에서 silent로 바뀝니다.

기대 결정은 `data/expected/<사용자>_labels.jsonl` 에 있습니다. 규칙 관문으로 끝나야 하는 이벤트는 기대 `gate` 도 적혀 있어, LLM이 우연히 같은 결정을 내려도 관문이 놓쳤으면 틀림으로 칩니다. 평가는 결정, 승인 결과, 하지 말아야 할 도구 호출(예: 거절 이력이 있는데 화요일 메일에 다시 회신 초안을 만들면 실패), 근거 id 유효성을 봅니다.

## 폴더

```
proactive_agent/
  graph.py         create_deep_agent 조립, 모델 선택
  server.py        langgraph dev 진입점
  middleware.py    규칙 관문, 결정 감사
  tools.py         읽기·계산·승인 필요 도구, record_decision
  scoring.py       점수와 배치
  prompts.py       사용자 프로필로 만드는 시스템 프롬프트
  onboarding.py    성향·크로노타입 문항, 채점, 프로필 쓰기, 터미널 CLI
  onboarding_graph.py  채팅 온보딩(langgraph dev의 onboarding 어시스턴트)
  google_api.py    Google Calendar, Drive REST (서비스 계정)
  gmail_api.py     Gmail 읽기 전용
  live.py          실제 캘린더·파일·시계로 된 세계와 이벤트 수집기
  world.py         mock 세계(캘린더·할 일·메일·편집 기록·상태 체크)와 결정 로그
  testing/         테스트 대역 모델
slack_app/         Slack DM 화면 (Socket Mode, 승인·거절 버튼)
replay/            재생 CLI, langgraph dev 서버에 이벤트 넣기
eval/              기대 결정과 비교
data/              세계, 사용자 두 명, 시나리오, 기대 결정
ui/                Agent Chat UI 한국어 패치와 캡처
tests/
```

## 일부러 하지 않는 것

- 사용자 캘린더의 원래 일정은 옮기지도 지우지도 않습니다. 에이전트가 쓰는 곳은 승인받은 '하루 배치' 캘린더뿐이고, 옮기자는 제안은 그 캘린더에 새 칸으로 들어가며 원래 일정은 그대로 두었다고 알립니다. 다른 사람이 함께 잡힌 일정을 에이전트가 움직이면, 되돌려도 상대에게 이미 변경 알림이 나가기 때문입니다.
- 편집 기록은 블록에 연결한 초안 파일 하나의 글자 수만 봅니다. 창 전환, 키 입력, 화면은 보지 않습니다. 그래서 편집이 없을 때 읽는 중인지 막힌 것인지 단정하지 않고 원인을 묻습니다. '5 자료를 읽거나 생각을 정리하는 중'이라고 답한 과제는 그날 다시 묻지 않습니다.
- 성향 문항은 이 프로젝트를 위해 쓴 문항이라 심리측정 검증(신뢰도, 타당도)을 거치지 않았습니다. 그래서 점수는 배치와 개입 방식을 고르는 데만 쓰고, 사람을 진단하거나 서로 비교하는 데 쓰지 않습니다.
- 메일은 어느 방식에서도 실제로 보내지 않습니다. 승인한 회신은 `outbox.json` 에 남고, 승인 뒤 10분 동안은 되돌리기로 취소할 수 있습니다.

## `--live` 를 쓰기 전에 사용자가 할 일

- 캘린더 연결은 `ATOM-XXXXXX` 일정을 만드는 방법으로 됩니다. Slack 이메일과 같은 주소라서 이 단계를 건너뛰려면, Slack 앱의 Bot Token Scopes에 `users:read`, `users:read.email` 을 추가하고 다시 설치합니다(`slack_app/manifest.yaml` 에는 들어 있음).
- `--live` 는 가짜 Google 응답으로 테스트했고, 실제 계정으로 하루를 돌린 기록은 아직 없습니다.

## 참고 문헌

온보딩 문항과 개입 방식을 정할 때 참고한 연구입니다. 문항별 대응은 [README](../README.md#성향-파악과-문헌-근거)에 있습니다.

- Åkerstedt, Gillberg (1990). Subjective and Objective Sleepiness in the Active Individual. International Journal of Neuroscience 52(1-2), 29-37. doi:10.3109/00207459008994241
- Buehler, Griffin, Ross (1994). Exploring the "planning fallacy": Why people underestimate their task completion times. Journal of Personality and Social Psychology 67(3), 366-381. doi:10.1037/0022-3514.67.3.366
- Chen, Gully, Eden (2001). Validation of a New General Self-Efficacy Scale. Organizational Research Methods 4(1), 62-83. doi:10.1177/109442810141004
- Cohen, Kamarck, Mermelstein (1983). A Global Measure of Perceived Stress. Journal of Health and Social Behavior 24(4), 385-396. doi:10.2307/2136404
- Gollwitzer, Sheeran (2006). Implementation Intentions and Goal Achievement: A Meta-analysis of Effects and Processes. Advances in Experimental Social Psychology 38, 69-119. doi:10.1016/S0065-2601(06)38002-1
- Hong, Faedda (1996). Refinement of the Hong Psychological Reactance Scale. Educational and Psychological Measurement 56(1), 173-182. doi:10.1177/0013164496056001014
- Iqbal, Bailey (2008). Effects of intelligent notification management on users and their tasks. CHI 2008, 93-102. doi:10.1145/1357054.1357070
- Rice, Richardson, Tueller (2014). The Short Form of the Revised Almost Perfect Scale. Journal of Personality Assessment 96(3), 368-379. doi:10.1080/00223891.2013.838172
- Roenneberg, Wirz-Justice, Merrow (2003). Life between Clocks: Daily Temporal Patterns of Human Chronotypes. Journal of Biological Rhythms 18(1), 80-90. doi:10.1177/0748730402239679
- Spector, Jex (1998). Development of four self-report measures of job stressors and strain. Journal of Occupational Health Psychology 3(4), 356-367. doi:10.1037/1076-8998.3.4.356
- Steel (2007). The nature of procrastination. Psychological Bulletin 133(1), 65-94. doi:10.1037/0033-2909.133.1.65
- Steel (2010). Arousal, avoidant and decisional procrastinators: Do they exist? Personality and Individual Differences 48(8), 926-934. doi:10.1016/j.paid.2010.02.025
- Tangney, Baumeister, Boone (2004). High Self-Control Predicts Good Adjustment, Less Pathology, Better Grades, and Interpersonal Success. Journal of Personality 72(2), 271-324. doi:10.1111/j.0022-3506.2004.00263.x
