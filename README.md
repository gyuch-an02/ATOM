# ATOM

먼저 말을 걸지, 미룰지, 말하지 않을지를 정하는 개인 에이전트입니다. 캘린더, 할 일, 메일, 초안 편집 기록, 상태 체크에 변화가 생기면 사용자가 묻기 전에 알아차리고, 하루 배치표나 회신 초안 같은 결과물까지 준비합니다.

팀명: **안규찬**

![하루 배치 제안과 승인 대기](ui/captures/01_day_pending.png)

> **대회 제출작.** LangChain KR(랭체인코리아)이 주최하고 AIFactory(인공지능팩토리)가 주관하는 "2026 LangChain Personal Agent Hackathon"에 제출하기 위해 만들었습니다.

| 항목 | 내용 |
|---|---|
| 대회 | [2026 LangChain Personal Agent Hackathon](https://aifactory.space/ko/competitions/9326) |
| 사용자 | 논문, 보고서, 행정 메일을 혼자 챙기는 연구자 |
| 구현 내용 | 이벤트를 받아 말할지(act), 물을지(ask), 미룰지(hold), 말하지 않을지(silent)를 정하고, 외부에 영향을 주는 행동은 승인을 받은 뒤 실행 |
| 기반 | LangChain Deep Agents, LangGraph, Gemini 4 Hydrogen(다른 모델로 교체 가능) |

## 개요

일정 알림 도구는 회의 중에도 울리고 이미 회신한 메일의 재촉까지 전달합니다. 챗봇은 묻기 전에는 아무것도 하지 않습니다. 어느 쪽이 더 불편한지는 사람마다 다릅니다. 초안 앞에서 20분째 멈춘 같은 상황이라도, 시작을 망설이는 사람에게는 도움이 필요한 때이고 간섭을 싫어하는 사람에게는 방해받고 싶지 않은 때입니다.

ATOM은 이 차이를 온보딩 문항으로 받아 같은 이벤트에도 사람에 따라 다르게 행동합니다. 알릴 이유가 없으면 말하지 않고 사유만 기록합니다.

| 상황 | 사용 전 | ATOM 사용 후 |
|---|---|---|
| 하루 시작 | 할 일과 빈 시간을 직접 맞춰 봄 | 집중이 잘되는 시간대에 맞춘 배치표를 받고 승인만 함 |
| 초안 앞에서 멈춤 | 혼자 막힌 채 시간이 지남 | 원인을 한 번 묻고, 답에 맞춘 첫 문단 후보 두 개를 준비. 원하지 않는 사용자에게는 말하지 않음 |
| 회의 중 메일 | 회의 중에 알림이 울림 | 회의가 끝난 뒤 한 번만 전함 |
| 이미 회신한 메일 | 재촉이 오면 다시 열어 확인 | 단순 재촉은 알리지 않고, 마감이 바뀐 정정만 알림 |
| 며칠째 고치는 보고서 | 공유를 계속 미룸 | 지금 상태로 방향을 먼저 묻자고 제안하고 공유 메시지 초안을 보여 줌 |

## 제출 자료

- 설명서: [description.pdf](description.pdf)
- 시연 영상(3분): [demo.mp4](demo.mp4). 하루 배치 승인(0:56), 막힌 이유 질문(1:50), 회신 초안 거절과 다음 날(2:27) 장면은 실제 채팅 화면을 단계별로 캡처한 것이고, API 키 없이 동작하는 테스트 대역 모델로 실행했습니다. 나머지는 동작을 설명하는 애니메이션입니다. 애니메이션에는 초안이 30분 동안 그대로라고 나오지만, 실제 기준은 캡처 화면처럼 블록 시작 뒤 20분입니다.
- 핵심 실행 기록 8건: [records/](records/README.md). 실제 모델로 두 사용자를 세 번씩 재생한 원본 기록(이벤트 24건씩 여섯 번, 모두 144건)은 [records/runs/](records/runs)
- 평가 결과: [eval/report.md](eval/report.md), 선호 하나만 바꾼 비교 [eval/one_change.md](eval/one_change.md)
- 예제 데이터: [data/](data). 인물, 메일, 일정, 논문 수치는 모두 가상의 자료
- 코드: [proactive_agent/](proactive_agent)(에이전트), [slack_app/](slack_app)(Slack DM), [ui/](ui)(채팅 화면 패치), [tests/](tests)
- 자세한 문서: [구현 상세](docs/details.md), [상세 기술 설명서](docs/ATOM_에이전트_설명서.docx)

## 처리 절차

![이벤트 한 건의 처리 순서](docs/flow.png)

1. 시나리오 파일이나 실시간 수집기에서 이벤트를 한 건 받습니다.
2. 규칙 관문이 모델 없이 끝낼 수 있는 일을 먼저 거릅니다. 같은 메일의 재발송과 이미 처리한 일은 침묵으로 끝내고, 회의, 개인 일정, 수면 시간에 온 것은 보류했다가 그 시간이 끝나면 다시 판단합니다.
3. Deep Agent가 원문과 이전 상태를 읽고, 계산 도구로 점수와 배치를 구한 뒤 결정합니다.
4. 캘린더 쓰기, 메일, 파일 공유는 사용자가 승인해야 실행합니다. 거절하면 이유와 적용 범위를 기억합니다.
5. 결정, 이유, 근거 id, 도구 호출, 승인 결과를 `decision_log.jsonl` 에 한 줄로 남깁니다.

## 화면

| | |
|---|---|
| ![원인 질문](ui/captures/03_stall_question_and_reply.png) 막힌 이유를 묻고, 답에 맞춰 문단 후보를 준비 | ![회신 초안](ui/captures/04_mail_pending.png) 회신 초안과 승인 요청 |
| ![거절 기록](ui/captures/06_mail_rejected.png) 거절하면 이유를 기억 | ![다음 날 메일](ui/captures/09_mail_remembered.png) 다음 날 행정 메일에는 초안을 만들지 않음 |
| ![일정 교체](ui/captures/08_swap_pending.png) 피로가 높을 때 가벼운 일로 바꾸자고 제안 | ![공유 제안](ui/captures/10_share_pending.png) 며칠째 고치기만 하는 보고서의 공유 제안 |

화면은 API 키 없이 동작하는 테스트 대역 모델로 찍었습니다. 실제 모델에서는 문장이 달라집니다.

## Deep Agents 활용

| 기능 | 적용 내용 | 코드 |
|---|---|---|
| `create_deep_agent` | 읽기, 계산, 승인 필요 도구를 가진 판단 에이전트 | `proactive_agent/graph.py` |
| middleware | `EventGateMiddleware` 는 모델 호출 전에 규칙으로 거르고, `DecisionAuditMiddleware` 는 결정과 근거를 기록 | `proactive_agent/middleware.py` |
| `interrupt_on` | 캘린더 쓰기, 메일, 파일 공유를 승인, 수정, 거절 | `proactive_agent/graph.py` |
| memory, `CompositeBackend` | 사용자 정보, 선호, 거절 이력을 매 실행에 불러오고 디스크에 보관 | `proactive_agent/graph.py` |

## 실행 방법

Python 3.11 이상이 필요합니다. 아래 명령은 API 키 없이 실행됩니다.

```bash
pip install -r requirements.txt
python -m pytest -q                                                # 자동 테스트
python -m replay.run --user seo_jiwon --model scripted             # 테스트 대역으로 이틀 재생
python -m eval.run_eval --runs records/runs/2026-12-22-hydrogen-1  # 제출한 1회차 기록 채점
python -m eval.one_change                                          # 선호 하나만 바꿨을 때의 차이
```

실제 모델로 재생하려면 키를 셸에 올립니다.

```bash
export GOOGLE_API_KEY=<키>
python -m replay.run --user seo_jiwon
python -m replay.run --user jeong_woojin
python -m eval.run_eval
```

채팅 화면은 [ui/README.md](ui/README.md), Slack DM과 실시간 모드는 [slack_app/README.md](slack_app/README.md)를 보십시오.

## 평가 결과

가상의 사용자 두 명에게 같은 이틀 시나리오를 Gemini 4 Hydrogen으로 세 번씩 재생하고, 사용자별 이벤트 24개의 결정과 승인 결과를 기대값과 비교했습니다.

| 실행 | 서지원 결정, 승인 | 정우진 결정, 승인 | 금지 도구 호출 | 입력 토큰 (자동 캐시) | 출력 토큰 | 모델 호출 |
|---|---|---|---|---|---|---|
| 1 | 24/24, 24/24 | 24/24, 24/24 | 0 | 114만 (59%) | 5.7만 | 123 |
| 2 | 24/24, 24/24 | 24/24, 24/24 | 0 | 119만 (59%) | 6.0만 | 126 |
| 3 | 24/24, 24/24 | 24/24, 24/24 | 0 | 115만 (60%) | 5.6만 | 123 |

시나리오와 기대값을 직접 만들었으므로 실제 업무 메일에 대한 정확도는 아닙니다.

## 기존 자산과 새로 구현한 범위

- 기존 자산: LangChain Deep Agents, LangGraph, Slack Bolt, Google API, 오픈소스 [Agent Chat UI](https://github.com/langchain-ai/agent-chat-ui). 온보딩의 수면 문항은 크로노타입 설문(MCTQ)의 계산 방식을 따랐습니다.
- 새로 구현한 것: 규칙 관문과 보류 대기열, 읽기 도구와 계산 도구, 결정 감사, 성향 문항과 채점, 거절 범위와 되돌리기, Slack DM 화면, 실시간 수집기, Agent Chat UI 한국어 패치, 시나리오와 평가 코드

## 알려진 한계

- 평가는 이틀 시나리오 하나와 가상의 사용자 두 명에 대한 것입니다.
- 실시간 모드의 Google Calendar, Drive, Gmail 연동은 가짜 응답으로만 테스트했고, 실제 계정으로 하루를 돌린 기록은 없습니다.
- 메일은 어느 방식에서도 실제로 보내지 않고 기록만 남깁니다.
- 근거 확인에 실패해도 메시지를 막지는 않고 안내를 붙입니다.
- 회의 중이나 업무 시간 밖에 처음 도착한 항목은 마감이 그 전에 오더라도 보류됩니다.
- 성향 문항은 직접 쓴 것이라 심리측정 검증을 거치지 않았습니다.
