# 핵심 실행 기록

실제 모델로 두 사용자를 재생한 기록(`records/runs/2026-12-22-hydrogen-1`)에서 뽑았습니다. 각 파일은 입력 이벤트, 결정과 이유, 근거 id, 도구 호출 순서, 승인 결과, 사용자에게 보낸 말을 담습니다. 전체 기록은 같은 폴더의 `decision_log.jsonl` 에 있습니다(이벤트마다 마지막 줄이 최종).

| 기록 | 내용 | 이벤트 |
|---|---|---|
| [01-approved-day-plan](01-approved-day-plan.md) | 적용: 승인 뒤 하루 배치를 캘린더에 씀 | seo_jiwon e01 |
| [02-stall-ask-then-help](02-stall-ask-then-help.md) | 질문: 착수 정체에 원인을 한 번 묻고, 답에 맞춰 첫 문단 후보를 만듦 | seo_jiwon e04, seo_jiwon e05 |
| [03-rejected-then-backoff](03-rejected-then-backoff.md) | 거절: 회신 초안을 거절하자 다음 행정 메일부터 초안을 만들지 않음 | seo_jiwon e06, seo_jiwon e10, jeong_woojin e10 |
| [04-hold-and-release](04-hold-and-release.md) | 보류: 랩 미팅 중 온 메일을 미루고, 미팅이 끝나자 한 번 전함 | seo_jiwon e06b, seo_jiwon e06c |
| [05-silent-by-rule](05-silent-by-rule.md) | 침묵(규칙): 보낸 편지함에 이미 회신이 있는 재요청, 새 id로 다시 온 같은 메일 | seo_jiwon e08b, seo_jiwon e10b |
| [06-silent-by-judgment](06-silent-by-judgment.md) | 침묵(판단): 내 일이 아닌 학과 안내, 같은 정체에 개입 반발이 높은 사용자 | seo_jiwon e10c, jeong_woojin e04 |
| [07-personal-time](07-personal-time.md) | 개인 시간: 가족 저녁 중 온 업무 메일은 업무 시작까지 미루고, 개인 메일함 연락은 일로 만들지 않음 | seo_jiwon e09a, seo_jiwon e10a, seo_jiwon e10d |
| [08-correction-after-reply](08-correction-after-reply.md) | 다시 판단: 이미 회신한 스레드의 단순 재촉은 침묵하고, 마감이 바뀐 정정 메일은 다시 판단해 알림 | seo_jiwon e08b, seo_jiwon e08c |
