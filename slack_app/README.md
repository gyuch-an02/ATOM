# Slack에서 ATOM 쓰기

ATOM이 Slack DM으로 먼저 말을 걸고, 캘린더 쓰기·메일·공유는 DM의 승인 / 거절 버튼을 눌러야 실행됩니다. Socket Mode라서 공개 주소나 서버 포트가 필요 없고, 이 프로세스가 떠 있는 동안 동작합니다.

## 무엇이 실제이고 무엇이 대역인가

- 실제: Slack DM 알림, 승인·거절 버튼, 거절 이유 입력, 스레드에 답하기, 판단 에이전트(Deep Agents)와 규칙 관문, 기억 쓰기, 결정 기록.
- 대역: 이벤트는 아직 시나리오 파일(`data/scenarios/two_days.jsonl`)에서 옵니다. 캘린더·메일·편집 기록도 `data/world/`의 mock이고, 시각은 각 이벤트에 적힌 시나리오 시각입니다. Google Calendar나 Drive에는 연결되어 있지 않습니다.

## Slack 앱 만들기 (한 번만)

1. <https://api.slack.com/apps> → Create New App → From a manifest → 워크스페이스 선택 → `slack_app/manifest.yaml` 내용을 붙여 넣고 만듭니다.
2. Basic Information → App-Level Tokens → `connections:write` 범위로 토큰을 만듭니다. `xapp-`로 시작하는 값이 `SLACK_APP_TOKEN`입니다.
3. Install App → 워크스페이스에 설치합니다. `xoxb-`로 시작하는 Bot User OAuth Token이 `SLACK_BOT_TOKEN`입니다.
4. Slack에서 내 프로필 → 더 보기(⋮) → 멤버 ID 복사. `U`로 시작하는 값이 `SLACK_USER_ID`입니다. ATOM은 이 사람에게만 말하고 이 사람의 버튼만 받습니다.
5. 세 값을 `.env`에 적습니다. `.env`는 저장소에 올라가지 않습니다.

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

## 구조

```
slack_app/
  bridge.py    이벤트 → 에이전트 → 보여 줄 것(승인 요청, 말). Slack을 모름
  render.py    승인 카드와 거절 이유 창 (Block Kit)
  surface.py   DM에 올리고, 버튼과 스레드 답을 bridge로 돌려보냄
  run.py       Socket Mode 연결, 시나리오 진행
  manifest.yaml  Slack 앱 설정
```

`tests/test_slack.py`가 가짜 Slack 클라이언트와 테스트 대역 모델로 승인, 거절, 질문과 답, 침묵을 확인합니다. 실제 Slack 워크스페이스에 연결한 실행은 아직 확인하지 않았습니다.

## 한계

- 프로세스를 다시 띄우면 승인 대기 중이던 요청은 사라집니다(체크포인트가 메모리에 있음).
- 승인 카드에서 '고쳐서 승인'은 아직 없습니다. 승인과 거절만 됩니다.
- 사용자 한 명, DM 하나만 다룹니다.
