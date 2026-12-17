# 채팅 화면 (Agent Chat UI 한국어 패치)

[langchain-ai/agent-chat-ui](https://github.com/langchain-ai/agent-chat-ui) 커밋 `0d21f7f` 에 맞춘 패치입니다.

```bash
git clone https://github.com/langchain-ai/agent-chat-ui.git
cd agent-chat-ui
git checkout 0d21f7ff4c45287797e876dc6d8b150b6f277b1e
git apply ../proactive-agent/ui/agent-chat-ui-korean.patch
pnpm install
printf "NEXT_PUBLIC_API_URL=http://127.0.0.1:2024\nNEXT_PUBLIC_ASSISTANT_ID=agent\n" > .env.local
pnpm dev
```

`NEXT_PUBLIC_API_URL` 은 `langgraph dev` 가 출력한 API 주소로 맞춥니다(포트가 이미 쓰이면 다른 포트로 뜹니다).

온보딩 대화를 열려면 `NEXT_PUBLIC_ASSISTANT_ID=onboarding` 으로 바꿉니다. ATOM이 이름, 하는 일, 목표를 묻고 문항 38개를 하나씩 보여 주며, 숫자나 시각으로 답하면 다음 문항으로 넘어갑니다. 끝나면 점수와 그에 따라 달라지는 행동을 보여 주고 프로필을 저장합니다.

## 패치가 바꾸는 것

- 이벤트 스레드 목록을 이벤트 시각 순으로, '월 10:20 착수 정체 감지 activity.stall' 처럼 보여 줌. 승인을 기다리는 스레드에는 '승인 대기' 표시
- 숨은 이벤트 메시지(`do-not-render-…`)와 `record_decision` 호출은 보이지 않음
- 읽기·계산 도구는 '읽고 계산한 근거' 칩으로 모아 보여 줌
- `write_calendar` 는 세로 일간 보기 카드: 시간이 위에서 아래로 흐르고 칸 종류 색으로 칠한 네모 칸이 놓임. 바뀐 칸은 진한 테두리와 '바뀜' 표시, 겹치는 일정은 캘린더 앱처럼 나란히, 다른 날로 옮기는 칸은 옆에 그 날 열을 붙여 보여 줌. 사용자 캘린더에 그대로 남는 일정은 회색 '내 캘린더 일정, 그대로 둠'으로 함께 보임
- `send_email` 은 회신 초안 카드, `share_file` 은 공유 초안 카드
- 승인 패널을 한국어로: 승인 / 거절 / 고쳐서 승인, 거절 이유 입력
- 승인 결과는 '승인 후 실행' 또는 '거절함 "이유"' 한 줄로
- Pretendard 글꼴, 본문 15–16px

## 캡처 다시 만들기

`capture_all.sh` 가 서버를 새로 띄우고 시나리오를 두 번에 나눠 넣은 뒤, 화면에서 실제로 거절·승인 버튼을 눌러 가며 `captures/` 에 저장합니다. 채팅 화면이 `http://localhost:3000` 에 떠 있어야 합니다.

| 파일 | 장면 |
|---|---|
| 01_day_pending | 08:30 하루 배치안과 승인 요청 |
| 02_block_skeleton | 09:30 블록 직전 뼈대 저장 |
| 03_stall_question_and_reply | 10:20 착수 정체에서 원인 질문, 답 뒤 실행 의도와 도입 문단 후보 |
| 04–06 mail | 11:30 행정 메일 회신 초안 → 거절 이유 입력 → 거절 후 선호 파일에 기록 |
| 07_day_approved | 하루 배치 승인 뒤 |
| 08_swap_pending | 14:00 상태 체크가 휴식 칸, 3장을 내일 오전으로 옮기는 교체안 |
| 09_mail_remembered | 화요일 새 메일: 거절 이력 때문에 회신 초안 없이 묶음 칸만 |
| 10–11 share | 화요일 17:00 보고서 마무리 정체 → 공유 제안 승인 |

현재 캡처는 테스트 대역 모델(`PROACTIVE_MODEL=scripted`)로 만든 것입니다. 실제 모델로 다시 찍으면 문장은 모델이 쓴 것으로 바뀝니다.
