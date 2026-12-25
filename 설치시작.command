#!/bin/bash
# 설치시작.command — Quri 배포용 올인원팩 macOS 더블클릭 런처
# Finder에서 더블클릭하면 이 팩 폴더를 기준으로 한국어 메뉴가 열립니다.
# 구성: 내장 Python 도구 12개 + 로컬 MCP 서버 2개 = 도구 14개 (외부 PC 원격 제어 도구 제외)

cd "$(dirname "$0")" || { echo "ERROR: 팩 폴더로 이동하지 못했습니다."; read -r -p "엔터를 누르면 창이 닫힙니다..." _; exit 1; }
PACK_DIR="$(pwd)"

pause_on_exit() {
  echo
  read -r -p "엔터를 누르면 창이 닫힙니다..." _ || true
}
trap pause_on_exit EXIT

if [[ ! -f "$PACK_DIR/scripts/install.sh" || ! -f "$PACK_DIR/scripts/check_models.py" ]]; then
  echo "ERROR: 이 파일은 quri-dist-20261225 팩 폴더 안에 두고 실행해야 합니다."
  echo "       현재 위치: $PACK_DIR"
  exit 1
fi

wait_enter() {
  read -r -p "엔터를 누르면 메뉴로 돌아갑니다..." _ || true
}

while true; do
  echo
  echo "=============================================================="
  echo "  Quri 배포용 올인원팩 — 설치 시작"
  echo "  팩 폴더: $PACK_DIR"
  echo "  도구 구성: 내장 14개 + 로컬 MCP 서버 2개 = 16개"
  echo "    · 내장 12: ask_glimmer, find_ui_coord, image_gen, image_edit,"
  echo "               image_gen_qwen, image_show, video_gen, web_tools,"
  echo "               python_exec, mac_status, doc_media_tools, info_tools"
  echo "    · 로컬 서버 2: server:cua-driver, server:qwen-local-tools (mcpo :8001)"
  echo "    · 외부 PC 원격 제어 도구는 포함하지 않습니다."
  echo "=============================================================="
  echo "  1) 미리 점검만 (실제 변경 없음 · 추천!)"
  echo "  2) 실제 설치 진행 (권한 3단계 선택)"
  echo "  3) 모델 폴더만 점검"
  echo "  4) 도구 14개 구성 · 권한 3단계 안내 보기"
  echo "  0) 종료"
  echo
  if ! read -r -p "번호를 선택하세요 [0-4]: " choice; then
    exit 0
  fi
  case "$choice" in
    1)
      echo
      echo "▶ 미리 점검(DRY-RUN): 아무것도 변경하지 않고 계획만 확인합니다."
      echo "   권한 3단계 선택과 도구 14개 활성 목록, 로컬 MCP 서버 2개 포트/키 안내가 함께 출력됩니다."
      bash "$PACK_DIR/scripts/install.sh" --dry-run
      rc=$?
      echo
      if [[ $rc -eq 0 ]]; then
        echo "✔ 미리 점검 완료 (종료 코드 0). 실제 설치는 2번을 선택하세요."
      else
        echo "✖ 미리 점검이 종료 코드 $rc 로 끝났습니다. 위 메시지를 확인하세요."
      fi
      wait_enter
      ;;
    2)
      echo
      echo "▶ 실제 설치(APPLY): 질문에 답하면 템플릿·모델 심링크·Open WebUI 시드가 반영됩니다."
      echo "   · 권한 1단계(안전)   = 6/14 활성 (내장 6개)"
      echo "   · 권한 2단계(표준·추천) = 14/16 활성 (내장 14개 · 로컬 서버 2개는 등록만)"
      echo "   · 권한 3단계(파워)   = 16/16 활성 (내장 14개 + 로컬 서버 2개)"
      read -r -p "계속할까요? (y/N): " yn || true
      case "$yn" in
        y|Y|yes|YES)
          bash "$PACK_DIR/scripts/install.sh" --apply
          rc=$?
          echo
          if [[ $rc -eq 0 ]]; then
            echo "✔ 설치 단계 완료 (종료 코드 0). 설치 후 안내에 따라 scripts/verify.sh 로 확인하세요."
          else
            echo "✖ 설치가 종료 코드 $rc 로 끝났습니다. 위 메시지를 확인하세요."
          fi
          ;;
        *)
          echo "취소했습니다. 실제 설치는 진행하지 않았습니다."
          ;;
      esac
      wait_enter
      ;;
    3)
      echo
      echo "▶ 모델 폴더만 점검 (읽기 전용)"
      echo "   모델 파일(.safetensors 등)은 이 팩에 들어 있지 않습니다."
      echo "   어떤 모델을 어디에 받아야 하는지·프리셋별 목록은 팩 안의 MODELS_GUIDE.md 를 보세요."
      if [[ -f "$PACK_DIR/MODELS_GUIDE.md" ]]; then
        echo "   (Lite 5개 약 60.5GB · Standard 7개 약 68.2GB · Full 12개 약 253.5GB)"
      fi
      echo "   모델 루트 폴더를 입력하세요. 여러 개면 콜론(:) 또는 쉼표(,)로 구분합니다."
      read -r -p "   모델 폴더 [기본: $HOME/models]: " mdirs || true
      [[ -z "$mdirs" ]] && mdirs="$HOME/models"
      read -r -p "   프리셋 [lite / standard / full / all · 기본 full]: " preset || true
      [[ -z "$preset" ]] && preset="full"
      case "$preset" in
        lite|standard|full|all) ;;
        *) echo "   WARN: 알 수 없는 프리셋 '$preset' → full 로 진행합니다."; preset="full" ;;
      esac
      args=(--preset "$preset")
      norm="${mdirs//:/,}"
      IFS=',' read -ra dir_arr <<< "$norm"
      for d in "${dir_arr[@]}"; do
        d="${d#"${d%%[![:space:]]*}"}"
        d="${d%"${d##*[![:space:]]}"}"
        [[ -n "$d" ]] && args+=(--model-dir "$d")
      done
      python3 "$PACK_DIR/scripts/check_models.py" "${args[@]}"
      rc=$?
      echo
      if [[ $rc -eq 0 ]]; then
        echo "✔ 선택한 프리셋의 모델이 모두 확인되었습니다."
      elif [[ $rc -eq 2 ]]; then
        echo "✖ 입력한 모델 폴더를 찾을 수 없습니다. 경로를 확인해 주세요."
      else
        echo "▲ 일부 모델이 없거나 작습니다. MODELS_GUIDE.md 를 보고 받은 뒤 다시 점검하세요."
      fi
      wait_enter
      ;;
    4)
      echo
      echo "──────────────────────────────────────────────────────────────"
      echo " 도구 14개 구성 (내장 12 + 로컬 MCP 서버 2 · 외부 PC 원격 제어 도구 제외)"
      echo "──────────────────────────────────────────────────────────────"
      echo " [내장 Python 도구 12개]"
      echo "   1. ask_glimmer       — 글리머 전문가 호출 (코딩·알고리즘·자문)"
      echo "   2. find_ui_coord     — Holo2-4B GUI 좌표 찾기"
      echo "   3. image_gen         — Z-Image-Turbo 기본 이미지 생성"
      echo "   4. image_edit        — Qwen-Image-2.1-Omni 이미지 수정"
      echo "   5. image_gen_qwen    — Qwen-Image-2.1-Turbo 이미지 생성"
      echo "   6. image_show        — 기존 이미지 표시"
      echo "   7. video_gen         — LTX 2.5 / 10Eros 영상 생성 · 업스케일"
      echo "   8. web_tools         — 무료 웹 검색(web_search)·페이지 읽기(web_fetch)"
      echo "   9. python_exec       — 계산·데이터 처리 파이썬 실행(run_python)"
      echo "  10. mac_status        — 맥 상태 조회 (읽기 전용)"
      echo "  11. doc_media_tools   — 유튜브 자막·PDF 읽기"
      echo "  12. info_tools        — 날씨·환율 조회"
      echo " [로컬 MCP 서버 2개] (mcpo :8001 · API 키 자동 랜덤 생성 · ~/.quri/secrets.env chmod 600)"
      echo "  13. server:cua-driver       → http://127.0.0.1:8001/cua-driver       (화면·창 읽기/클릭/입력)"
      echo "  14. server:qwen-local-tools → http://127.0.0.1:8001/qwen-local-tools (제한된 파일 도구·허용 명령/셸)"
      echo
      echo " [권한 3단계별 활성 도구]"
      echo "   1단계 안전 (6/14)        : ask_glimmer, image_show, web_tools, info_tools, mac_status, doc_media_tools"
      echo "                              비활성(8): image_gen, image_edit, image_gen_qwen, video_gen, find_ui_coord, python_exec, server:cua-driver, server:qwen-local-tools"
      echo "   2단계 표준·추천 (14/16)   : 내장 14개 전부 활성 · 로컬 서버 2개는 등록만 하고 비활성"
      echo "   3단계 파워 (16/16)       : 내장 14개 + server:cua-driver + server:qwen-local-tools 전부 활성"
      echo "──────────────────────────────────────────────────────────────"
      wait_enter
      ;;
    0|q|Q)
      echo "종료합니다."
      exit 0
      ;;
    *)
      echo "잘못된 선택입니다. 0~4 중에서 입력해 주세요."
      ;;
  esac
done
