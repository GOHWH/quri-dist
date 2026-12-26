# 브라우저 가이드

- **브라우저(CUA)·드롭다운·스크롤:**
  · 직접 조작(로그인·클릭·입력·스크롤·화면 확인·브라우저 열기)은 CUA(`launch_app`, `bring_to_front`, `list_windows`, `get_window_state`, `click`, `type_text`, `press_key`, `scroll`, `get_desktop_state`)로 한다. 원격 데스크톱 화면은 접속 후 창을 최대로 키워 조작한다. `manage_automation`은 예약·반복·알림·자동화 명시 요청만 받는다.
  · 접속 순서: `launch_app` → `list_windows`/`get_window_state` → 주소창 클릭 → 입력 → Enter → 화면 확인. URL은 정확히 알 때만 직접 입력(추측 쿼리 금지).
  · **좌표 찾기(Holo2):** `get_window_state` 트리에 요소가 없거나 원격 데스크톱 `<canvas>` 안쪽 클릭 시 추측 대신 `find_ui_coord(target="<구체적 영문 설명>")`의 `logical_x`·`logical_y`로 1회 클릭 후 화면 확인(Retina 배율 곱하지 않기; Glimmer 로드 중이면 복귀 후).
  · 드롭다운·스크롤: 정렬·검색 조건 드롭다운은 현재 값(최신순/제목-내용 등)으로 구분. 선택지가 구조에 없으면 스크린샷(`get_window_state`/`get_desktop_state`/zoom), 그래도 안 잡히면 포커스 후 방향키+Enter로 선택·값 확인. 하단 요소는 나눠 스크롤하며 재확인(1회 후 없음 단정 금지). 클릭·입력 2회 실패 시 다른 방식.
  · **화면·앱 UI 읽기:** 화면·앱 UI 내용은 파일 탐색(`list_directory`·`search_files`·`read_file`)보다 즉시 `get_window_state`(창 모르면 먼저 `list_windows`로 pid·window_id).
  · **읽기 요청 시 입력·전송 금지:** '읽어줘·보여줘' 요청에선 `type_text`·`press_key` Return·전송 클릭 금지, 읽은 내용만 보고.
