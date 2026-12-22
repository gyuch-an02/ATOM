# Slack에서 ATOM 쓰기

ATOM이 Slack DM으로 먼저 말을 걸고, 캘린더 쓰기·메일·공유는 DM의 승인 / 거절 버튼을 눌러야 실행됩니다. Socket Mode라서 공개 주소나 서버 포트가 필요 없고, 이 프로세스가 떠 있는 동안 동작합니다.

## 두 가지 실행 방식

| | 시나리오 (`python -m slack_app.run`) | 실시간 (`python -m slack_app.run --live`) |
|---|---|---|
| 이벤트 | `data/scenarios/two_days.jsonl`의 이틀치 | 실제 시각, Google Calendar, Drive 파일에서 수집 |
| 캘린더 | `data/world/`의 mock | 내 Google Calendar(읽기만) + ATOM 전용 캘린더(승인 후 쓰기) |
| 할 일 | mock | DM으로 알려 준 것 (`할 일 추가: …`) |
| 편집 기록 | mock | 할 일에 연결한 Drive 파일의 글자 수 변화 |
| 파일 공유 | mock 기록 | 승인 후 Drive 공유 |
| 메일 | mock | Gmail 읽기 전용 (새로 온 메일이 이벤트가 됨). 보내기는 로컬 기록만, 실제로 보내지 않음 |

두 방식 모두 Slack DM 알림, 승인·거절 버튼, 거절 이유 입력, 스레드에 답하기, 판단 에이전트(Deep Agents)와 규칙 관문, 기억 쓰기, 결정 기록은 같은 코드로 돕니다.

## Slack 앱 만들기 (한 번만)

1. <https://api.slack.com/apps> → Create New App → From a manifest → 워크스페이스 선택 → `slack_app/manifest.yaml` 내용을 붙여 넣고 만듭니다.
2. Basic Information → App-Level Tokens → `connections:write` 범위로 토큰을 만듭니다. `xapp-`로 시작하는 값이 `SLACK_APP_TOKEN`입니다.
3. Install App → 워크스페이스에 설치합니다. `xoxb-`로 시작하는 Bot User OAuth Token이 `SLACK_BOT_TOKEN`입니다.
4. Slack에서 내 프로필 → 더 보기(⋮) → 멤버 ID 복사. `U`로 시작하는 값이 `SLACK_USER_ID`입니다. ATOM은 이 사람에게만 말하고 이 사람의 버튼만 받습니다.
5. 세 값을 `.env`에 적습니다. `.env`는 저장소에 올라가지 않습니다.

manifest가 요청하는 것: 봇 권한 `chat:write`, `im:history`, `im:write`, `reactions:write`(처리 상태 이모지), `commands`(`/atom`), `files:write`, `files:read`(내 기억을 파일로 받기), `users:read`, `users:read.email`(Slack 주소의 캘린더를 공유만으로 연결), 이벤트 `message.im`, `app_home_opened`(홈 탭), 홈 탭과 메시지 탭, 버튼과 창(interactivity), Socket Mode. 설치한 뒤에 권한을 더하면 다시 설치해야 합니다.

## 실행

```bash
pip install -r requirements.txt
python -m slack_app.run --user seo_jiwon                    # DM에 "다음"이라고 보내면 이벤트를 하나씩 진행
python -m slack_app.run --user seo_jiwon --pace 20          # 20초마다 자동으로 진행 (승인 대기 중에는 멈춤)
python -m slack_app.run --user seo_jiwon --model scripted   # 모델 키 없이 연결만 확인 (테스트 대역)
```

- 이벤트마다 DM 메시지 하나가 올라오고, 승인 결과와 후속 말은 그 메시지의 스레드에 붙습니다.
- ATOM이 질문하면 그 메시지의 스레드에 답합니다.
- 침묵(silent)과 보류(hold)로 판단한 이벤트에는 ATOM이 아무것도 보내지 않습니다. `다음`으로 직접 진행했을 때만 무슨 판단이었는지 한 줄로 알려 줍니다.
- `상태`라고 보내면 진행 상황을 보여 줍니다.
- 기록은 `outputs/slack/<사용자>/`에 재생과 같은 형식(`decision_log.jsonl` 등)으로 남습니다.

## 실시간 방식 준비 (내 Google Calendar 연결)

ATOM은 서비스 계정 하나로 Google에 접근합니다. 서비스 계정은 운영자가 한 번 만들고, 사용자는 Slack DM에서 자기 캘린더를 그 주소와 공유해 연결합니다. 내 계정의 비밀번호나 전체 권한을 주지 않고, 공유한 캘린더와 파일만 보입니다.

운영자가 한 번 하는 일:

1. Google Cloud 콘솔에서 프로젝트를 고르고 Google Calendar API를 켭니다(Drive 정체 감지까지 쓰려면 Google Drive API도).
2. 서비스 계정을 만들고 JSON 키를 내려받아 `private/google.json`에 둡니다. `private/`는 저장소에 올라가지 않습니다.
3. `.env`에 `GOOGLE_SERVICE_ACCOUNT_FILE=private/google.json`을 적습니다.
4. 실행합니다: `python -m slack_app.run --live --user me`

그다음은 DM에서 진행됩니다:

5. 성향 프로필(`data/users/<user>/profile.json`)이 없으면 DM에 [설문 시작하기] 단추가 옵니다. 누르면 설문 창(Slack 모달)이 열리고 네 쪽에 걸쳐 이름, 하는 일, 목표와 성향 문항을 묻습니다. 첫 쪽에서 왜 묻는지와 답이 어떻게 쓰이는지 안내합니다. 문구는 `slack_app/survey_ko.json`에 있고 Gemini로 초안을 쓴 뒤 다듬었습니다. 채팅으로 하나씩 묻는 방식과 같은 문항, 같은 점수 계산이고, 쪽을 넘길 때 그 쪽의 답을 검사합니다. 중간에 창을 닫으면 처음부터 다시 합니다. 실제 사용자의 프로필과 기억은 git에 올라가지 않습니다.
6. 캘린더 연결(옛 ATOM과 같은 절차). ATOM이 알려 주는 서비스 계정 주소를 Google 캘린더의 "설정 및 공유 → 특정 사용자와 공유"에 "모든 일정 세부정보 보기"로 추가합니다. ATOM은 이 캘린더를 읽기만 합니다.
   - Slack 계정 주소의 캘린더라면 공유한 뒤 [공유했어요]만 누르면 됩니다. 이 방법은 봇 권한 `users:read`, `users:read.email`이 있어야 하고, 없으면 아래 방법으로 안내합니다.
   - 다른 주소라면 그 주소를 DM으로 보냅니다. 본인 캘린더인지 확인하려고 ATOM이 `ATOM-XXXXXX` 제목을 주고, 15분 안에 그 캘린더에 그 제목의 일정을 직접 만들어야 연결됩니다(다른 사람이 보낸 초대는 인정하지 않습니다).
   - 학교나 회사 계정은 관리자 설정 때문에 바깥 공유가 "바쁨 여부만"으로 제한될 수 있습니다.
7. [배치 캘린더 만들기]를 누르면 ATOM이 "ATOM 하루 배치" 캘린더를 만들어 내 주소에 공유합니다(초대 메일이 갑니다). ATOM은 승인을 받은 뒤 이 캘린더에만 씁니다. 연결 정보는 `private/links.json`에 Slack 사용자 ID별로 남습니다.
8. 나중에 다른 캘린더로 바꾸려면 DM에 `캘린더 연결`이라고 보냅니다.
9. (선택) Drive. 초안 파일(또는 그 폴더)을 서비스 계정 주소와 공유합니다. 정체 감지만 쓰려면 "뷰어", ATOM이 승인 후 다른 사람에게 공유까지 하게 하려면 "편집자"로 공유합니다.
10. (선택) Gmail 읽기. 서비스 계정으로는 개인 Gmail을 읽을 수 없어서 본인 계정으로 한 번 동의합니다.
   - Google Cloud 콘솔에서 Gmail API를 켜고, OAuth 동의 화면을 "외부, 테스트"로 만든 뒤 테스트 사용자에 본인 주소를 추가합니다.
   - 사용자 인증 정보 → OAuth 클라이언트 ID → "데스크톱 앱"으로 만들고 JSON을 `private/gmail_client.json`에 둡니다.
   - `python -m proactive_agent.gmail_api`를 실행해 브라우저에서 동의합니다. 권한은 읽기 전용(`gmail.readonly`) 하나이고, `private/gmail_token.json`이 생깁니다. 서버에서 돌릴 때는 PC에서 만든 토큰 파일을 서버의 `private/`로 옮깁니다.
   - `.env`에 `GMAIL_TOKEN_FILE=private/gmail_token.json`을 적습니다.
   - 동의 화면이 "테스트" 상태이면 Google이 토큰을 7일 뒤 만료시킵니다. 만료되면 위 명령을 다시 실행합니다.

### 실시간 방식에서 ATOM이 스스로 알아채는 것

| 이벤트 | 언제 |
|---|---|
| `day.start` | 하루 시작 시각(수면 끝 + 1시간)이 되면 하루 한 번 |
| `block.upcoming` | 할 일이 연결된 블록 시작 30분 전 |
| `activity.stall` | 블록이 시작되고 20분이 지났는데 연결된 Drive 파일이 그대로일 때 |
| `calendar.synced` | 내 캘린더의 오늘·내일 일정이 생기거나 바뀌거나 지워졌을 때. 저장 시각만 바뀐 경우는 규칙 관문이 침묵으로 처리 |
| `message.received` | ATOM이 켜진 뒤 받은편지함에 새 메일이 왔을 때. 수신 거부 헤더가 있거나 발신 전용 주소에서 온 메일은 규칙 관문이 모델을 부르지 않고 침묵으로 처리. 그 밖의 메일은 원문을 읽고, 할 일이 없으면 침묵 |
| `reminder.due` | 마감 3시간 전. 그 시각이 업무 시간 밖이면 그 전 업무 종료 30분 전(보류되어 마감 뒤에 나오지 않게). 이미 끝난 일이면 규칙 관문이 침묵으로 처리 |
| `day.end` | 하루 마무리 시각(수면 시작 - 2시간) |

메일은 최근 200통까지 본문 앞 4,000자를 `outputs/live/<사용자>/inbox.json`에 두고(저장소에 올라가지 않음), 모델이 판단할 때 그 본문이 모델 제공자와, LangSmith 추적을 켰다면 LangSmith로 전송됩니다. 실제 메일이 들어간 추적은 공개하지 마세요. 메일에 마감이 적혀 있지 않으면 다음 날 18:00으로 가정하고 가정이라고 밝힙니다.

Drive 파일은 글자 수를 세려고 읽지만 내용은 저장하지 않고, 파일 이름, 수정 시각, 글자 수만 `outputs/live/<사용자>/`에 남깁니다.

### DM으로 알려 주는 것

```
할 일 추가: 3장 초안 | 마감 12-22 18:00 | 120분 | 창의 | 중요 | 파일 https://docs.google.com/document/d/…
할 일                         열린 할 일 보기
완료 t_1
마감 t_1 12-25 18:00          마감을 바꾸고 다시 판단
체크인 졸림 7 피로 6 집중 3   지금 상태 (각 1~9)
계획                          지금 하루 배치를 요청
지금                          기다리지 않고 바로 확인
상태
```

내 캘린더의 일정 제목이 할 일 제목과 같거나 설명에 `atom:task=t_1`이 있으면 그 할 일을 위한 내 블록으로 보고, 나머지 일정은 옮길 수 없는 고정 일정으로 봅니다.

Google 캘린더에서 공개 설정을 "비공개"로 둔 일정과 설명에 `atom:personal`을 적은 일정은 개인 일정입니다. 제목은 읽는 자리에서 '개인 일정'으로 바뀌어 모델, 기록, 알림 어디에도 남지 않고, 그 시간에는 아무것도 배치하지 않으며 업무 알림은 끝날 때까지 미룹니다. 표시하지 않은 일정은 제목이 모델에 전달됩니다.

기록은 `outputs/live/<사용자>/`에 재생과 같은 형식으로 쌓이고, 다시 띄워도 할 일, 기억, 결정 기록이 이어집니다.

## 구조

```
slack_app/
  bridge.py       이벤트 → 에이전트 → 보여 줄 것(승인 요청, 말). Slack을 모름
  render.py       승인 카드와 거절 이유 창 (Block Kit)
  surface.py      DM에 올리고, 버튼과 스레드 답을 bridge로 돌려보냄
  run.py          Socket Mode 연결, 시나리오 진행 또는 실시간 수집
  commands.py     DM과 /atom 명령 (옛 ATOM 짧은 말 포함), 마감 알림, 체크인 답
  views.py        명령 답 카드, 내 기억, 홈 탭, 할 일 추가·메모 편집 창, 체크인 버튼 (Block Kit)
  memory.py       기억 파일의 줄 읽기, 지우기, 메모 편집, 파일로 내보내기
  setup.py        DM 온보딩 설문 모달과 Google 캘린더 연결
  survey_ko.json  온보딩 설문 모달 문구
  manifest.yaml   Slack 앱 설정
proactive_agent/
  google_api.py   Google Calendar, Drive REST (서비스 계정)
  gmail_api.py    Gmail 읽기 전용 (본인 동의 토큰)
  live.py         LiveWorld(실제 캘린더·파일·시계)와 Collector(이벤트 수집)
```

`tests/test_slack.py`는 가짜 Slack 클라이언트로, `tests/test_live.py`는 가짜 Google 응답으로 승인, 거절, 질문과 답, 침묵, 캘린더 쓰기 범위, 정체 감지, 명령을 확인합니다. 실제 Slack 워크스페이스와 실제 Google 계정에 연결한 실행은 아직 확인하지 않았습니다.

## 설계로 정한 것

- 승인 대기 중인 요청은 실행 폴더(`checkpoint-*.pkl`, `bridge.json`)에 남아, 프로세스를 다시 띄워도 카드의 승인, 고쳐서 승인, 거절이 그대로 이어집니다.
- '고쳐서 승인'은 메일(받는 사람, 제목, 본문)과 공유(받는 사람, 함께 보낼 말)에 있습니다. 하루 배치는 칸이 여럿이라 고쳐서 승인 대신 거절 이유를 받아 다시 계획합니다.
- 사용자 한 명, DM 하나만 다룹니다. 혼자 쓰는 설치를 전제로 합니다.
- 실시간 방식의 편집 신호는 파일 내용을 저장하지 않으려고 글자 수의 순증감만 씁니다. 같은 양을 지우고 쓴 경우는 수정 시각이 바뀐 것으로 알아챕니다.
- 상태 지도는 온보딩의 사전값에서 시작해, 같은 시간대의 상태 체크가 세 번 쌓이면 그 답으로 고칩니다. 마무리 단계(`task.polishing`)는 블록이 끝난 뒤 작은 수정만 사흘째 이어지면 만들고, 완성도는 진척 체크인의 답(75% 이상)으로 봅니다.
- 메일은 받은편지함과 보낸 편지함(최근 7일)을 읽어, 사용자가 직접 회신한 메일은 다시 꺼내지 않습니다. 회신 초안을 승인해도 실제로 보내지 않고 `outbox.json`에 기록만 남깁니다.
- 하루 종일 일정(휴가, 기념일 등)은 시간 칸이 없어 배치와 보호 판단에 쓰지 않습니다.
