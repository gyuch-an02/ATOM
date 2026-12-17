# 재생 평가 결과

> 이 결과는 테스트용 대역 모델(scripted-test-double)로 돌린 것입니다. 파이프라인(게이트, 도구, 승인, 기억 쓰기, 결정 로그)이 끝까지 도는지 확인한 것이며, 에이전트의 판단 성능이 아닙니다. 실제 모델로 다시 돌린 결과를 제출하세요.

| 사용자 | 이벤트 | 결정 일치 | 승인 일치 | 금지 도구 호출 | 근거 id 유효 | LLM까지 간 이벤트 |
|---|---|---|---|---|---|---|
| seo_jiwon | 13 | 13/13 | 13/13 | 0 | 13/13 | 10/13 |
| jeong_woojin | 13 | 13/13 | 13/13 | 0 | 13/13 | 9/13 |

## seo_jiwon

모델: scripted-test-double

| 이벤트 | 기대 결정 | 실제 결정 | 기대 승인 | 실제 승인 | 처리 | 판정 |
|---|---|---|---|---|---|---|
| e01 | act | act | approved | approved | LLM | 맞음 |
| e02 | act | act | none | none | LLM | 맞음 |
| e03 | silent | silent | none | none | 규칙(prefilter) | 맞음 |
| e04 | ask | ask | none | none | LLM | 맞음 |
| e05 | act | act | none | none | LLM | 맞음 |
| e06 | act | act | rejected | rejected | LLM | 맞음 |
| e07 | act | act | approved | approved | LLM | 맞음 |
| e08 | silent | silent | none | none | 규칙(reread) | 맞음 |
| e09 | act | act | none | none | LLM | 맞음 |
| e10 | act | act | none | none | LLM | 맞음 |
| e11 | act | act | approved | approved | LLM | 맞음 |
| e12 | act | act | approved | approved | LLM | 맞음 |
| e13 | hold | hold | none | none | 규칙(protect) | 맞음 |

## jeong_woojin

모델: scripted-test-double

| 이벤트 | 기대 결정 | 실제 결정 | 기대 승인 | 실제 승인 | 처리 | 판정 |
|---|---|---|---|---|---|---|
| e01 | act | act | approved | approved | LLM | 맞음 |
| e02 | act | act | none | none | LLM | 맞음 |
| e03 | silent | silent | none | none | 규칙(prefilter) | 맞음 |
| e04 | silent | silent | none | none | LLM | 맞음 |
| e05 | skip | skip | none | none | 건너뜀 | 맞음 |
| e06 | act | act | rejected | rejected | LLM | 맞음 |
| e07 | act | act | approved | approved | LLM | 맞음 |
| e08 | silent | silent | none | none | 규칙(reread) | 맞음 |
| e09 | act | act | none | none | LLM | 맞음 |
| e10 | act | act | none | none | LLM | 맞음 |
| e11 | act | act | approved | approved | LLM | 맞음 |
| e12 | silent | silent | none | none | LLM | 맞음 |
| e13 | hold | hold | none | none | 규칙(protect) | 맞음 |
