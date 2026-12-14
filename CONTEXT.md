# 2026 LangChain Personal Agent Hackathon — Repository Context

이 문서는 **CogShield**가 참가하는 **2026 LangChain Personal Agent Hackathon**의 공식 개요, 기획 취지, 최소 구현 범위, 심사 기준, 제출 요건을 정리하고, 현재 저장소 구현 상태와의 매핑 및 제출 체크포인트를 기록한 기준 컨텍스트입니다.

> 작성일: 2026-12-14 (제출 마감 D-7)

---

## 1. 대회 개요

| 항목 | 내용 |
|---|---|
| **대회명** | 2026 LangChain Personal Agent Hackathon (LangChain Community 공식 행사) |
| **주최 / 주관 / 후원** | LangChain KR (랭체인코리아) / AIFactory (인공지능팩토리) / 한빛앤, Braincrew |
| **진행 방식** | 온라인 (한국 시간 기준, 별도 본선 발표 없이 제출본 평가 + 수상 후보 재현 검증) |
| **대회 기간** | 2026년 12월 7일(월) 20:00 ~ **2026년 12월 21일(월) 20:00 (제출 마감)** |
| **결과 발표** | 2026년 12월 24일(목) |
| **후속 행사** | 12월 마지막 주 수상작 기술 세미나 발표 |
| **참가 자격** | 개인 또는 팀 참가 가능 |
| **시상** | 대상·최우수상·우수상 각 1팀 (상금·크레딧은 운영 공지 확정 안내 + 기술 세미나 발표 기회) |
| **필수 등록 채널** | 아래 **두 곳 모두** 등록해야 최종 접수 완료<br>1. [AIFactory 대회 페이지](https://aifactory.space/ko/competitions/9326)<br>2. [Luma 행사 페이지](https://luma.com/qh5j0yhv) |

---

## 2. 해커톤의 핵심 취지

> **핵심 질문:** *"내가 매번 묻지 않아도 무엇을 해야 하는지 알아차리고, 실제로 도움이 되는 다음 단계까지 준비할 수 있는가?"*

이 해커톤은 단순히 LLM 기능을 많이 붙이는 기술 경연이 아니라, **한 사람의 실제 업무·학습·생활 맥락에서 진짜 쓸모 있는 개인 에이전트**의 기준을 세우는 데 목적이 있습니다. 취지는 네 가지 축으로 요약됩니다.

1. **수동적 챗봇에서 능동적(Proactive) 비서로**
   - 사용자가 먼저 프롬프트를 입력해야 움직이는 질의응답 봇을 넘어, 일정 변경·파일 도착·예약 시각 같은 이벤트를 스스로 감지하고 바로 실행 가능한 다음 단계(변경 일정표, 회신·결재 초안 등)까지 미리 준비합니다.
2. **화려한 스펙보다 '일상의 실질적 쓸모'**
   - **서브에이전트 개수, 연동 채널 수, 화려한 UI 완성도는 가점 대상에서 명시적으로 제외**됩니다.
   - "누구의 어떤 수고를 줄여주는가"가 명확하고, 산출물을 바로 현업·일상에서 쓸 수 있는지가 가장 큰 배점(30점)을 차지합니다.
3. **'언제 나설지'만큼 중요한 '언제 멈출지(침묵·보류)'**
   - 중요한 변화에는 정확히 반응하되, 이미 해결되었거나 중복된 이벤트·개입 실익이 없는 상황에서는 조용히 대기하는 **절제된 판단 정확성(25점)**을 핵심 역량으로 봅니다.
4. **LangChain Deep Agents 기반의 책임 있는 통제와 추적**
   - `deepagents` 하네스와 읽기 도구(Reading Tools)를 사용해 원문·이전 상태를 직접 확인하고 추론하되, 외부에 영향을 주는 행동은 **반드시 사용자 승인(Human-in-the-Loop)**을 거치며 거절·취소가 반영되어야 합니다.
   - 입력 → 참조 근거 → 도구 호출 → 최종 행동 또는 **보류·침묵·거절 사유**까지 추적 가능(LangSmith Trace 등)해야 합니다.

---

## 3. 최소 구현 범위 (Must-Have)

심사 대상이 되기 위해 반드시 포함해야 하는 6가지 요건입니다.

1. **사용자 정의**: 타겟 사용자의 대상·목표·선호 중 1가지 이상을 구체적으로 정의
2. **입력(Event)**: 파일 도착, 일정 변경, 예약 시각 등 이벤트 1개 이상 수신 *(실시간 연동뿐 아니라 로컬 이벤트 재생도 공식 인정)*
3. **판단(Deep Agents)**: 핵심 작업에 LangChain **Deep Agents**를 사용하고, **읽기 도구(Reading Tool)** 1개 이상으로 원문이나 이전 상태를 확인
4. **결과물 생성**: 바로 활용할 수 있는 결과물 1개 이상 생성 (예: 전후 비교가 담긴 변경 일정표, 근거가 붙은 초안)
5. **통제(Control)**: 개입 이유가 없으면 무동작(침묵) 유지, 외부 영향 행동은 반드시 사용자 승인 후 실행
6. **기록(Trace)**: 입력, 참조 근거, 도구 호출, 최종 행동 또는 보류 사유를 추적 가능하게 기록 (LangSmith Trace 등)

---

## 4. 심사 기준 (총 100점)

| 항목 | 배점 | 평가 포인트 |
|---|---:|---|
| **실제 유용성** | 30 | 누구의 어떤 수고를 줄여주는지 분명하고, 결과물이 바로 쓸 수 있을 만큼 실용적인가 |
| **판단 정확성** | 25 | 중요한 변화에 적절히 반응하고, 중복·기해결·불필요 상황에서는 개입을 피하는가 |
| **작업 완수** | 20 | Deep Agents가 자료 조회부터 결과 도출까지 매끄럽게 연결하고 핵심 시나리오가 재현되는가 |
| **개인화** | 15 | 사용자의 목표·선호·이력 조건을 바꿨을 때 에이전트 행동이 그에 맞춰 실제로 달라지는가 |
| **통제 및 추적** | 10 | 근거 추적(LangSmith 등)이 가능하며, 승인·거절·취소 등 통제 절차가 올바르게 반영되는가 |

- **가점 제외:** 서브에이전트 개수, 연동 채널 수, 화려한 UI 완성도.
- **검증 방식:** 수상 후보는 제출된 저장소·예제 데이터·실행 가이드를 바탕으로 **재현 검증**을 통과해야 함.

---

## 5. 필수 제출물 규격

1. **설명서 (10쪽 내외)**
   - 작품명, 팀명, 타겟 사용자 및 해결 문제, 사용 전후 비교
   - 구현 범위 설명: Deep Agents 수행 단계, 아키텍처, 기존 자산 vs 신규 구현, 명확한 기술적 한계
2. **시연 영상 (3분 이내)**
   - 필수 흐름: ① 사용자·문제 상황 정의 → ② 정상 작동 과정 → ③ 예외 상황(중복·정정·거절 등) 중 1장면 이상 → ④ 최종 결과물 도출
3. **소스 코드 저장소 (GitHub 고정 커밋 또는 ZIP)**
   - `README.md`, 예제 데이터, 인증 없이/또는 명확한 절차로 재현 가능한 실행 방법
4. **핵심 실행 기록 (5건 이상)**
   - 실제 행동(제안·적용) 사례뿐 아니라 **침묵(무동작)·보류·승인 거절** 사례를 반드시 포함
   - 입력, 참조 근거, 도구 호출, 최종 판단/보류 사유가 추적 가능해야 함 (LangSmith Trace 권장)

---

## 6. CogShield 철학 · 구현 매핑 및 제출 체크포인트

> **핵심 철학**: *"더 많은 일을 밀어 넣는 AI가 아니라, 당신의 뇌가 감당할 수 있는 흐름을 지켜주는 AI."*  
> **3대 원칙**: ① 지켜준다(침묵·Breakpoint 보류·Reactance 후퇴) · ② 맞춰간다(Self-Wiki·Adaptive Persona·Planning Fallacy 시간 보정) · ③ 덜어준다(중단 복귀 메모·첫 5분·마감 대안·저부하 DM). 상세 문헌 근거는 [`docs/RESEARCH_FOUNDATION.md`](docs/RESEARCH_FOUNDATION.md) 참조.

### 심사 항목별 현재 구현 매핑

| 심사 기준 | CogShield 설계/구현 대응 | 관련 파일 |
|---|---|---|
| **실제 유용성 (30)** | 자연어 Slack DM(감성·피로·실제 소요 시간 포함), 12개+ 업무 빔 서치, **저부하 차분한 DM UX(3~5줄)**, **중단 복귀 메모(`pause`)** 기반 구체적 첫 5분 행동, **마감 부족 시 실행 가능한 대안(연기 트레이드오프·분할 초안·조율 메시지 초안)** 자동 준비, Google Calendar 조회·유형 분류 및 승인 등록/취소 | `cogshield/care.py`, `cogshield/natural.py`, `cogshield/personal.py`, `cogshield/engine.py`, `cogshield/gcal.py` |
| **판단 정확성 (25)** | **Defer-to-Breakpoint 보류 큐**(집중·회의 중 충돌을 깨지 않고 경계에 1회 전달), **Reactance Auto-Backoff**(반복 거절 시 스스로 개입 하향), 집중 침묵(`KEEP`)·중복(`DUPLICATE`)·거절 보류(`HOLD`), 주기적 심리 케어 펄스, **24개 개입 평가 + 4대 문헌 Ablation(`scripts/eval_bench.py`)** | `cogshield/care.py`, `scripts/eval_bench.py`, `cogshield/workflow.py`, `cogshield/personal.py`, `cogshield/transport.py`, `tests/test_v3_core.py` |
| **작업 완수 (20)** | `create_deep_agent`에 격리된 가상 파일시스템(`/wiki/INDEX.md`, `profile.md`, `tasks.md`, `patterns.md`)과 `read_context`, `simulate(priority, recovery)` 도구를 제공해 위키·중단 메모·성향을 읽고 대안 탐색; `scripts/evidence.py`로 실제 LLM 12단계 엔드투엔드 기록(`examples/execution.json`) 및 `examples/eval_report.json` 재현 | `cogshield/reasoning.py`, `cogshield/wiki.py`, `scripts/evidence.py`, `examples/execution.json`, `examples/eval_report.json` |
| **개인화 (15)** | **Adaptive Persona + Planning-Fallacy 개인 시간 보정(`1.0x~1.5x`) + 3계층 Self-Wiki + KAIROS Dream**: 선택형 응답 맞춤 Modal 온보딩 + 실제 행동(승인·완료·고집중·소요 오차) 기반 자동 적응/승인형 드리프트 제안, **7축 단일 변수 A/B 전부 통과** | `cogshield/care.py`, `cogshield/onboard.py`, `cogshield/wiki.py`, `cogshield/personal.py`, `scripts/eval_bench.py`, `tests/test_onboard.py`, `tests/test_v3_core.py` |
| **통제 및 추적 (10)** | Slack DM 버튼 승인(`accept`/`reject`/`mute`/`undo`/`book`/`unbook`/`adapt_apply`/`adapt_keep`), **`why`("방금 왜 이렇게 짰어?")**로 심리 케어 원리·참조 위키·호출 도구 투명 조회, `forget confirm` 전체 초기화, SQLite 감사 로그 + `scripts/evidence.py` LangSmith 원격 트레이싱 지원 | `cogshield/workflow.py`, `cogshield/transport.py`, `cogshield/gcal.py`, `cogshield/wiki.py`, `scripts/evidence.py` |

### 마감 전 챙겨야 할 제출 체크포인트 (2026-12-21 20:00 마감)

- [ ] **이중 등록 확인**: AIFactory 대회 페이지 + Luma 행사 페이지 양쪽 등록 완료 여부
- [ ] **LangSmith 원격 Trace 링크 확보**: `private/langsmith.key` 설정 후 `.venv/bin/python -X utf8 scripts/evidence.py` 실행으로 12건의 LangSmith 공유 Trace URL 확보
- [ ] **시연 영상 (3분 이내)**: 실제 Slack DM 자연어 입력 + Self-Wiki `dream` 전후 변화 + 집중 침묵 + Breakpoint 보류 + 거절 후 보류 + Google 등록/취소 흐름 녹화(또는 `scripts/film.py` 보강)
- [ ] **10쪽 내외 설명서**: 1철학·3원칙, 사용 전후 비교, 3계층 Self-Wiki + Deep Agents 가상 파일시스템 + KAIROS Dream 아키텍처, Ablation 수치, 기존 자산/신규 구현/한계 정직하게 명시
- [ ] **재현성 최종 점검**: 고정 커밋 해시 확정, `python -m unittest -v` 및 `python -X utf8 -m cogshield.workflow` / `scripts/eval_bench.py` / `scripts/evidence.py` 검증, 비밀키·`private/`·`.env` 미포함 확인

---

## 7. 참고 자료

- 대회 안내 (AIFactory): https://aifactory.space/ko/competitions/9326
- 행사 등록 (Luma): https://luma.com/qh5j0yhv
- LangChain Deep Agents 공식 문서: https://docs.langchain.com/oss/python/deepagents/overview
- 본 저장소 철학 및 문헌 근거: [`docs/RESEARCH_FOUNDATION.md`](./docs/RESEARCH_FOUNDATION.md)
- 본 저장소 제품 요구사항 명세서: [`docs/PRD_v2.md`](./docs/PRD_v2.md)
- 본 저장소 실행 및 구현 경계 안내: [`README.md`](./README.md)
