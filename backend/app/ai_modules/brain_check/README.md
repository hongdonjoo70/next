# 역량 게임 연습장 (`app-12`)

일반적인 인지 과제 게임 두 가지로 작업기억과 규칙 추론을 연습하고, 결과를 AI 해설로 받아 보는 서비스입니다.
특정 상용 검사의 게임을 따라 만들지 않았고, 결과는 연습용 참고 자료입니다.

| 게임 | 내용 |
| :--- | :--- |
| 기억 짝 찾기 (N-back, 1~6단계) | 도형이 하나씩 나오고, N칸 전 도형과 같으면 누릅니다. 85점 이상이면 다음 단계, 60점 미만이면 아래 단계를 추천합니다. |
| 규칙 찾기 (도형 수열) | 개수·색·방향이 바뀌는 규칙을 찾아 다음 그림을 고릅니다. 10문항, 문항당 40초. |

## 구조
- `games.py`: 문제 생성(seed로 결정적)과 채점. **점수는 코드가 매기고 AI는 해설만** 합니다.
- `handler.py`: `mode`(start / submit / result / history / explain / review / set_start / set_status / set_report / growth 등)별 처리.
- `sets.py`: 종합 모의 세트(6개 게임 순서·진행·만료), 역량 리포트 재료, 성장 그래프 데이터. 전용 테이블 `app_brain_check_sets`.
- `review.py`: 틀린 문제 다시 보기(규칙 찾기·도형 회전). 제출한 판만 볼 수 있습니다. 화면의 「틀린 문제 다시 풀기」도 이 응답으로 화면에서 채점하며, 결과를 저장하지 않습니다.
- `progress.py`: 해 본 게임 목록과, 지난번·내 최고 점수 비교.
- `standing.py`: 참여자 중 내 위치와, 비교에서 빼는 조건(`exclusion_reason`, 리더보드도 함께 씀).
- `prompt.py`: AI 해설 프롬프트와 Mock 응답.
- `db.py`: 서비스 전용 DB. 포털이 PostgreSQL이면 같은 서버(표 이름 `app_brain_check_*`), 아니면 파일 `service_dbs/brain_check.db`. `BRAIN_CHECK_DATABASE_URL`로 따로 지정할 수 있음. `purge_user_data(user_id)`.
- `team_entry.py`: 팀 라우터 입구 `run_team(payload, user_id)` → 입력 검사 422, 내부 오류는 내용 없는 502.
- `_compat.py`: 개발 환경과 팀 포털의 차이(ServiceContext, JSON 응답 처리, 설정)를 한 곳에 모은 파일.

## 팀 포털에 연결한 곳
- `ai_modules/registry.py`, `ai_apps/registry.js`: `app-12` 등록
- `db/seed.py`: `app-12` 행(이름·설명·분류 "게임")
- `core/service_model_specs.py`: 해설 문장 모델 항목
- `components/ServiceIconCard.jsx`, `public/service-icons/app-12.svg`: 아이콘

## 테스트
- 백엔드: `tests/apps/test_brain_check.py`
- E2E: `e2e/tests/apps/brain-check.spec.ts` (주소에 `?speed=fast`를 붙이면 도형이 0.3초 간격으로 넘어갑니다. 개발 서버에서만 동작하고, 그런 판은 비교에서 빠집니다)
