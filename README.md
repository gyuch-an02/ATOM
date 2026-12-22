<h1 align="center"><img src="docs/banner.png" alt="ATOM은 당신을 먼저 생각합니다"></h1>

사용자의 성향을 먼저 파악하고, 쓸수록 사용자에게 맞추어 가는 개인 맞춤형 할 일 관리 에이전트입니다. 캘린더, 할 일, 메일, 초안 편집 기록, 상태 체크에 변화가 생기면 사용자가 묻기 전에 알아차리고, 하루 배치표나 회신 초안 같은 결과물까지 준비합니다.

팀명: **안규찬**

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

## 성향 파악과 문헌 근거

미루는 행동은 의지의 문제만이 아닙니다. Steel(2007)의 메타분석은 과제에 대한 거부감, 지연, 자기효능감, 충동성을 미루기의 강하고 일관된 예측 요인으로 보고했습니다. 그래서 ATOM은 할 일보다 사람을 먼저 묻습니다.

![설문으로 두 사용자의 성향을 파악한 결과](docs/survey.png)

같은 설문에 답한 두 사용자입니다. ATOM은 정우진에게는 부를 때까지 기다리고, 서지원에게는 먼저 말을 겁니다. (시연 영상의 장면)

| 파악하는 것 | 문항 | 참고한 척도 | 쓰이는 곳 |
|---|---|---|---|
| 착수 망설임, 지연 경향 | 1~8번 | Pure Procrastination Scale (Steel 2010) | 착수 망설임은 멈춘 블록의 개입 점수, 지연 경향은 모델의 판단 참고 |
| 자기효능감 | 9~11번 | New General Self-Efficacy Scale (Chen 외 2001) | 모델의 판단 참고 |
| 충동성, 주의 분산 | 12~15번 | Brief Self-Control Scale (Tangney 외 2004) | 모델의 판단 참고 |
| 완벽주의 염려와 높은 기준 | 16~19번 | Short Almost Perfect Scale (Rice 외 2014). 높은 기준과 염려를 나누어 봄 | 며칠째 고치는 결과물의 공유 제안 |
| 업무 부담 | 20~24번 | Quantitative Workload Inventory (Spector와 Jex 1998), Perceived Stress Scale (Cohen 외 1983) | 모델의 판단 참고 |
| 개입 반발 | 25~28번 | Hong Psychological Reactance Scale (Hong과 Faedda 1996) | 거절 뒤 물러나는 정도, 말투 |
| 수면과 크로노타입 | 34~38번 | Munich Chronotype Questionnaire (Roenneberg 외 2003) | 집중 시간대의 초기값, 수면 보호 시간 |

나머지 29~33번은 네 가지 상황에서 바라는 도움과 말투를 직접 고르는 문항입니다.

설문은 출발점입니다. 거절한 이유와 범위는 기억에 남아 다음 판단에 쓰이고, 상태 체크의 답은 시간대별 집중도와 피로도를 고칩니다.

개입 방식도 연구를 참고했습니다. 회의가 끝날 때까지 알림을 미루는 것은 작업의 경계에서 알리면 좌절감이 줄었다는 Iqbal과 Bailey(2008)의 결과를, 막힌 사람에게 "10시 40분이 되면 세 줄만 쓴다"처럼 때와 행동을 정해 주는 것은 실행 의도에 관한 Gollwitzer와 Sheeran(2006)의 메타분석을 따랐습니다.

문항은 위 척도가 다루는 개념을 참고해 직접 쓴 것이며, 원 척도의 문항이나 규준을 옮기지 않았습니다. 신뢰도와 타당도도 검증하지 않았으므로 개입 방식을 고르는 데만 쓰고 진단에는 쓰지 않습니다. 참고 문헌은 [구현 상세](docs/details.md#참고-문헌)에 있습니다.

## 제출 자료

- 설명서: [description.pdf](description.pdf)
- 시연 영상(3분): [demo.mp4](demo.mp4). 시연용 애니메이션입니다. 영상에서 30분으로 표현한 정체 기준은 실제로는 20분입니다.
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

![하루 배치 제안과 승인 대기](ui/captures/01_day_pending.png)

| | |
|---|---|
| ![원인 질문](ui/captures/03_stall_question_and_reply.png) 막힌 이유를 묻고, 답에 맞춰 문단 후보를 준비 | ![회신 초안](ui/captures/04_mail_pending.png) 회신 초안과 승인 요청 |
| ![거절 기록](ui/captures/06_mail_rejected.png) 거절하면 이유를 기억 | ![다음 날 메일](ui/captures/09_mail_remembered.png) 다음 날 행정 메일에는 초안을 만들지 않음 |
| ![일정 교체](ui/captures/08_swap_pending.png) 피로가 높을 때 가벼운 일로 바꾸자고 제안 | ![공유 제안](ui/captures/10_share_pending.png) 며칠째 고치기만 하는 보고서의 공유 제안 |

(위 화면은 시연용 데모입니다. 실제 모델의 결과가 아닙니다.)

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
- 성향 문항은 기존 척도의 개념을 참고해 직접 쓴 것이라 심리측정 검증을 거치지 않았습니다.
