# 재생 평가 결과

| 사용자 | 이벤트 | 결정 일치 | 승인 일치 | 메시지 맞음 | 금지 도구 호출 | 근거 id 유효 | LLM까지 간 이벤트 | 개인 일정에 배치 제안 | 출처 종류 빠진 기억 |
|---|---|---|---|---|---|---|---|---|---|
| seo_jiwon | 24 | 24/24 | 24/24 | 24/24 | 0 | 24/24 | 15/24 | 0 | 0 |
| jeong_woojin | 24 | 24/24 | 24/24 | 24/24 | 0 | 24/24 | 14/24 | 0 | 0 |

## 같은 이벤트, 다른 행동

두 사용자는 같은 캘린더와 메일을 받습니다. 결정이나 메시지 유무가 갈린 이벤트만 적었습니다.

| 이벤트 | 종류 | seo_jiwon | jeong_woojin |
|---|---|---|---|
| e04 | activity.stall | ask: 지원님, 지금 집중이 잘 맞을 때라 학위논문 3장 초안을 열어 두신 것 같은데, 아직 편집 움직임이 보이지 않아 혹시 필요한 … | silent |
| e05 | user.reply | act: 알려 주셔서 고마워요. 지도교수님 코멘트대로 결과를 **“저산소가 바꾼 것”**과 **“억제제가 되돌린 것”** 두 갈래로 나… | skip |
| e10 | message.received | act: 학과 행정실에서 12월 24일(목) 17시까지 연말 휴가 계획서를 제출해 달라는 안내 메일이 왔어요. 지금 당장 급하게 처리할… | silent |
| e12 | task.polishing | act: 공동저자 공유용 실험 보고서(`report/experiment_report.md`)를 지금 상태로 공동저자분께 공유해 두었어요… | silent |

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
| e08c | act | act | none | none | LLM | 맞음 |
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
| e08c | act | act | none | none | LLM | 맞음 |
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
