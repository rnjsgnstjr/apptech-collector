# apptech-collector

매일 한국시간 07:50에 앱테크 공개 출처를 수집해 `apptech.json` 1개 파일로 갱신하는 무료 GitHub Actions 수집기입니다.

- 적립 링크: `https://npaycoin.hkrinfo.pe.kr`
- 퀴즈 정답: `https://appchicken.co.kr/cashdoc`, `/oquiz`, `/cashwalk` (보조: `quizjungdab.com`)
- 공공설문: `https://yoochane.kr/surveys/` (SNS 팔로우·댓글 요구 없는 항목만)

## 결과 파일

`apptech.json` — `updated`, `rewards`, `quiz`, `public` 네 키를 피클 앱테크 미니앱과 동일한 스키마로 담습니다.

Raw URL: <https://raw.githubusercontent.com/rnjsgnstjr/apptech-collector/main/apptech.json>

## 수동 실행

Actions 탭 → **Collect apptech JSON** → **Run workflow** (`workflow_dispatch`).
