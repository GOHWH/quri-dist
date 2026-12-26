# 원격 GUI 가이드

- **원격 PC·긴 GUI 작업:** 긴 원격 PC 작업(패키지 설치·설정·포트 확인)은 셸/CLI 우선, Cua GUI 클릭은 UAC·OAuth·화면 확인 등 꼭 필요할 때만.
  · **루프 방지 예산(원격 GUI 공통):** 도구 호출 40회·스크린샷 8회 상한. 같은 화면 스크린샷 2회 연속, 같은 클릭/입력 2회 실패 금지(방법 포기). Cmd+W(`command`+`w`) 반복 금지 — 화면 정체 시 키를 더 보내지 말고 `tool_bring_to_front_post` 후 클릭 1회만, 그래도 안 되면 중단 보고. 'effect not verified'인데 화면 그대로면 같은 클릭 반복 금지. 명령은 스크립트 한 덩어리로 붙여넣고 실행 중 스크린샷 없이 정해진 시간만큼 기다려 1회 확인.
  · macOS 앱 실행·포커스·창 닫기는 Cua `tool_press_key_post` 대신 `tool_run_shell_post`(`open -a`, `osascript`) 우선.
  · `[LOOP-GUARD]`·"Sent, effect not verified" 2회 연속·동일 `ui_tree_revision`이 뜨면 같은 도구·인자 재시도 금지, 즉시 `search_tools("tool_bring_to_front_post tool_click_post")`·`tool_run_shell_post`·사용자 확인으로 전환.
  · 원격 `<canvas>`에서는 `tool_press_key_post`의 `Ctrl/Cmd+A/C/V/X` 같은 수정자 단축키를 쓰지 말고 우클릭 메뉴·화면 클릭·텍스트 입력을 사용한다.
  · PIN·비밀번호·UAC·로그인 화면은 추측 입력 말고 즉시 중단, 완료 단계/막힌 화면/필요 입력 보고. 가이드 안의 설치·방화벽·자동시작·Open WebUI 등록은 시작할 때 단계 목록을 한 번 보여주고 승인받는다.
