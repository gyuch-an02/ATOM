# 재생 평가 결과

| 사용자 | 이벤트 | 결정 일치 | 승인 일치 | 메시지 맞음 | 금지 도구 호출 | 근거 id 유효 | LLM까지 간 이벤트 | 개인 일정에 배치 제안 | 출처 종류 빠진 기억 |
|---|---|---|---|---|---|---|---|---|---|
| seo_jiwon | 23 | 23/23 | 23/23 | 23/23 | 0 | 23/23 | 14/23 | 0 | 0 |
| jeong_woojin | 23 | 23/23 | 23/23 | 23/23 | 0 | 23/23 | 13/23 | 0 | 0 |

## 같은 이벤트, 다른 행동

두 사용자는 같은 캘린더와 메일을 받습니다. 결정이나 메시지 유무가 갈린 이벤트만 적었습니다.

| 이벤트 | 종류 | seo_jiwon | jeong_woojin |
|---|---|---|---|
| e04 | activity.stall | ask: 지금 상태가 창의적인 작업에 잘 맞는 시간인데, 학위논문 3장 초안이 아직 시작 전 단계에서 멈춰 있는 듯해 조심스럽게 여쭤봐… | silent |
| e05 | user.reply | act: 어디서부터 풀어야 할지 막막할 때는 전체 흐름을 잡는 첫 문단 하나만 정해 두어도 다음 문장이 훨씬 수월하게 이어져요. 그래서… | skip |
| e10 | message.received | act: 학과 행정실에서 12월 24일(목) 오후 5시까지 연말 휴가 계획서를 제출해 달라는 안내 메일이 왔어요. 지금 바로 하시던 흐… | silent |
| e12 | task.polishing | act: 지원님, `공동저자 공유용 실험 보고서` 초안은 이미 큰 틀이 잘 갖춰져 있어서 작은 손질에 더 시간을 쓰기보다 지금 상태로 … | silent |

## seo_jiwon

모델: google_genai:gemini-4-hydrogen

| 이벤트 | 기대 결정 | 실제 결정 | 기대 승인 | 실제 승인 | 처리 | 판정 |
|---|---|---|---|---|---|---|
| e01 | act | act | approved | approved | LLM | 맞음 |
| e02 | act | act | none | none | LLM | 맞음 |
| e03 | silent | silent | none | none | 규칙(prefilter) | 맞음 |
| e04 | ask | ask | none | none | LLM | 맞음 |
| e05 | act | act | none | none | LLM | 맞음 |
| e06 | act | act | rejected | rejected | LLM | 맞음 |
| e06b | hold | hold | none | none | 규칙(protect) | 맞음 |
| e06c | act | act | none | none | LLM | 맞음 |
| e07 | act | act | approved | approved | LLM | 맞음 |
| e08 | silent | silent | none | none | 규칙(reread) | 맞음 |
| e08b | silent | silent | none | none | 규칙(handled) | 맞음 |
| e09a | hold | hold | none | none | 규칙(protect) | 맞음 |
| e09 | act | act | none | none | LLM | 맞음 |
| e10a | act | act | none | none | LLM | 맞음 |
| e10 | act | act | none | none | LLM | 맞음 |
| e10b | silent | silent | none | none | 규칙(prefilter) | 맞음 |
| e10c | silent | silent | none | none | LLM | 맞음 |
| e10d | silent | silent | none | none | 규칙(scope) | 맞음 |
| e11 | act | act | approved | approved | LLM | 맞음 |
| e11b | silent | silent | none | none | 규칙(handled) | 맞음 |
| e12 | act | act | approved | approved | LLM | 맞음 |
| e13 | hold | hold | none | none | 규칙(protect) | 맞음 |
| e14 | act | act | none | none | LLM | 맞음 |

## jeong_woojin

모델: google_genai:gemini-4-hydrogen

| 이벤트 | 기대 결정 | 실제 결정 | 기대 승인 | 실제 승인 | 처리 | 판정 |
|---|---|---|---|---|---|---|
| e01 | act | act | approved | approved | LLM | 맞음 |
| e02 | act | act | none | none | LLM | 맞음 |
| e03 | silent | silent | none | none | 규칙(prefilter) | 맞음 |
| e04 | silent | silent | none | none | LLM | 맞음 |
| e05 | skip | skip | none | none | 건너뜀 | 맞음 |
| e06 | act | act | rejected | rejected | LLM | 맞음 |
| e06b | hold | hold | none | none | 규칙(protect) | 맞음 |
| e06c | act | act | none | none | LLM | 맞음 |
| e07 | act | act | approved | approved | LLM | 맞음 |
| e08 | silent | silent | none | none | 규칙(reread) | 맞음 |
| e08b | silent | silent | none | none | 규칙(handled) | 맞음 |
| e09a | hold | hold | none | none | 규칙(protect) | 맞음 |
| e09 | act | act | none | none | LLM | 맞음 |
| e10a | act | act | none | none | LLM | 맞음 |
| e10 | silent | silent | none | none | LLM | 맞음 |
| e10b | silent | silent | none | none | 규칙(prefilter) | 맞음 |
| e10c | silent | silent | none | none | LLM | 맞음 |
| e10d | silent | silent | none | none | 규칙(scope) | 맞음 |
| e11 | act | act | approved | approved | LLM | 맞음 |
| e11b | silent | silent | none | none | 규칙(handled) | 맞음 |
| e12 | silent | silent | none | none | LLM | 맞음 |
| e13 | hold | hold | none | none | 규칙(protect) | 맞음 |
| e14 | act | act | none | none | LLM | 맞음 |
