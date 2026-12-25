#!/bin/bash
# 설치시작.command — Quri 배포용 올인원팩 macOS 더블클릭 런처
# Finder에서 더블클릭하면 이 팩 폴더를 기준으로 한국어 메뉴가 열립니다.
# 구성: 2단계 설정 — 1단계 기본 코어 10개(전부 ON) + 2단계 선택 확장 6개(개별 선택 · 기본 OFF) = 도구 16개 (외부 PC 원격 제어 도구 제외)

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

# hf CLI 사용 가능 여부 (PATH · mflux 도구 bin · ~/.local/bin)
hf_cli_available() {
  command -v hf >/dev/null 2>&1 && return 0
  command -v huggingface-cli >/dev/null 2>&1 && return 0
  local uvdir=""
  if command -v uv >/dev/null 2>&1; then uvdir="$(uv tool dir 2>/dev/null | head -1 || true)"; fi
  if [[ -n "$uvdir" && ( -x "$uvdir/mflux/bin/hf" || -x "$uvdir/mflux/bin/huggingface-cli" ) ]]; then return 0; fi
  [[ -x "$HOME/.local/bin/hf" || -x "$HOME/.local/bin/huggingface-cli" ]] && return 0
  return 1
}

while true; do
  echo
  echo "=============================================================="
  echo "  Quri 배포용 올인원팩 — 설치 시작"
  echo "  팩 폴더: $PACK_DIR"
  echo "  도구 구성: 16개 = 1단계 기본 코어 10개 + 2단계 선택 확장 6개"
  echo "    · 1단계 기본 코어 10 (전부 ON): ask_glimmer, web_tools, info_tools,"
  echo "      mac_status, doc_media_tools, image_show, find_ui_coord, personal_search,"
  echo "      server:cua-driver, server:qwen-local-tools (mcpo :8001)"
  echo "    · 2단계 선택 확장 6 (기본 OFF · 체크리스트로 선택): image_gen, image_edit,"
  echo "      image_gen_qwen, video_gen, koharu_translate, python_exec"
  echo "    · 외부 PC 원격 제어 도구는 포함하지 않습니다."
  echo "=============================================================="
  echo "  1) 미리 점검만 (실제 변경 없음 · 추천!)"
  echo "  2) 실제 설치 진행 (1단계 기본 코어 + 2단계 선택 체크리스트)"
  echo "  3) 모델 폴더만 점검"
  echo "  4) 도구 16개 구성 · 2단계 설정 안내 보기"
  echo "  5) 모델 다운로드 보조 (목록 / 미리보기 / 받기)"
  echo "  0) 종료"
  echo
  if ! read -r -p "번호를 선택하세요 [0-5]: " choice; then
    exit 0
  fi
  case "$choice" in
    1)
      echo
      echo "▶ 미리 점검(DRY-RUN): 아무것도 변경하지 않고 계획만 확인합니다."
      echo "   기본 코어 10개 활성 목록과 2단계 선택 확장 체크리스트, 로컬 MCP 서버 2개 포트/키 안내가 함께 출력됩니다."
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
      echo "   · 1단계 기본 코어 10개 — 항상 ON (맥 내장 SSD 기준 · 256GB에서도 가능)"
      echo "   · 2단계 선택 확장 6개 — 체크리스트로 고른 것만 ON, 기본 모두 OFF"
      echo "     (설치 화면에서 번호를 콤마로 입력: 예 1,4 · all · Enter=건너뛰기)"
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
      echo " 도구 16개 구성 (1단계 기본 코어 10 + 2단계 선택 확장 6 · 외부 PC 원격 제어 도구 제외)"
      echo "──────────────────────────────────────────────────────────────"
      echo " [1단계 · 기본 코어 10개 — 설치 시 전부 ON (맥 내장 SSD 기준)]"
      echo "   대화·코딩"
      echo "     1. ask_glimmer       — 글리머 전문가 호출 (코딩·알고리즘·자문)"
      echo "   조회·문서"
      echo "     2. web_tools         — 무료 웹 검색(web_search)·페이지 읽기(web_fetch)"
      echo "     3. info_tools        — 날씨·환율 조회"
      echo "     4. mac_status        — 맥 상태 조회 (읽기 전용 · 상태 페이지 :8003)"
      echo "     5. doc_media_tools   — 유튜브 자막·PDF 읽기"
      echo "     6. image_show        — 기존 이미지 표시"
      echo "   눈과 손·검색"
      echo "     7. find_ui_coord     — Holo2-4B GUI 좌표 찾기"
      echo "     8. personal_search   — 개인 파일·메모 통합 검색"
      echo "     9. server:cua-driver       → http://127.0.0.1:8001/cua-driver       (화면·창 읽기/클릭/입력)"
      echo "    10. server:qwen-local-tools → http://127.0.0.1:8001/qwen-local-tools (제한된 파일 도구·허용 명령/셸)"
      echo " [2단계 · 선택 확장 6개 — 체크리스트, 기본 모두 OFF]"
      echo "     1) image_gen        — Z-Image 이미지 생성        (추가 모델 필요 · 약 7.7GB)"
      echo "     2) image_edit       — Qwen 이미지 편집          (추가 모델 필요 · 약 17.8GB)"
      echo "     3) image_gen_qwen   — Qwen 이미지 생성          (추가 모델 필요 · 약 17.8GB)"
      echo "     4) video_gen        — LTX 영상 생성 + 업스케일  (외장 SSD 권장 · 약 150GB)"
      echo "     5) koharu_translate — Koharu 0.128.0 만화 번역  (별도 앱 + 캐시 필요 · 약 1GB)"
      echo "     6) python_exec      — 로컬 파이썬 코드 실행     (추가 모델 없음)"
      echo "──────────────────────────────────────────────────────────────"
      echo " CLI 예: bash scripts/install.sh --apply --extras 1,4"
      echo "         bash scripts/install.sh --apply --extras image_gen,video_gen / all / none"
      echo "──────────────────────────────────────────────────────────────"
      wait_enter
      ;;
    5)
      while true; do
        echo
        echo "▶ 모델 다운로드 보조 — scripts/download_models.sh (기본은 아무것도 받지 않습니다)"
        echo "  1) 모델 목록·용량 보기 (--list)"
        echo "  2) 다운로드 명령 미리보기 (--dry-run)"
        echo "  3) 실제 다운로드 받기 (--preset · --dest)"
        echo "  4) qwen-omni-q8 자동 조립 (미리보기 / 실행)"
        echo "  0) 뒤로가기"
        echo
        if ! read -r -p "번호를 선택하세요 [0-4]: " dl_sub; then
          exit 0
        fi
        case "$dl_sub" in
          1)
            bash "$PACK_DIR/scripts/download_models.sh" --list
            rc=$?
            echo
            if [[ $rc -eq 0 ]]; then
              echo "✔ 모델 목록을 표시했습니다. [수동] 표시된 모델은 공개 배포가 없어 직접 확보·변환이 필요합니다."
            else
              echo "✖ 모델 목록 출력이 종료 코드 $rc 로 끝났습니다. 위 메시지를 확인하세요."
            fi
            wait_enter
            ;;
          2)
            read -r -p "   프리셋 [lite / standard / full · 기본 standard]: " dl_preset || true
            [[ -z "$dl_preset" ]] && dl_preset="standard"
            case "$dl_preset" in
              lite|standard|full) ;;
              *) echo "   WARN: 알 수 없는 프리셋 '$dl_preset' → standard 로 진행합니다."; dl_preset="standard" ;;
            esac
            read -r -p "   저장 폴더 [기본: $HOME/models]: " dl_dest || true
            [[ -z "$dl_dest" ]] && dl_dest="$HOME/models"
            echo
            bash "$PACK_DIR/scripts/download_models.sh" --preset "$dl_preset" --dest "$dl_dest" --dry-run
            rc=$?
            echo
            if [[ $rc -eq 0 ]]; then
              echo "✔ 미리보기 완료 (아무것도 받지 않았습니다). 실제로 받으려면 3번을 선택하세요."
            else
              echo "✖ 미리보기가 종료 코드 $rc 로 끝났습니다. 위 메시지를 확인하세요."
            fi
            wait_enter
            ;;
          3)
            if ! hf_cli_available; then
              echo
              echo "✖ Hugging Face CLI(hf 또는 huggingface-cli)가 아직 설치되어 있지 않습니다."
              echo "   설치 안내 (하나만 하면 됩니다):"
              echo "     · mflux 동봉: uv tool install \"mflux==0.24.0\"  (mflux-save · hf 가 함께 설치됨)"
              echo "     · uv 사용:   uv tool install huggingface_hub   (또는 pipx install huggingface_hub)"
              echo "     · pip 사용:  python3 -m pip install -U 'huggingface_hub[cli]'"
              echo "     · Homebrew:  brew install huggingface_hub"
              echo "   설치 확인:     hf --version  (또는 huggingface-cli --version)"
              echo "   자세히:        https://huggingface.co/docs/huggingface_hub/guides/cli"
              echo
              echo "   지금은 건너뛰어도 됩니다. 나중에 5번 메뉴의 3번을 다시 선택하거나 직접:"
              echo "     bash scripts/download_models.sh --preset <lite|standard|full> --dest \"$HOME/models\""
              echo "   [수동] 표시된 모델은 직접 확보·변환이 필요합니다 (MODELS_GUIDE.md)."
              echo
              echo "(건너뜁니다 — 실패가 아닙니다.)"
              wait_enter
              continue
            fi
            read -r -p "   프리셋 [lite / standard / full · 기본 standard]: " dl_preset || true
            [[ -z "$dl_preset" ]] && dl_preset="standard"
            case "$dl_preset" in
              lite|standard|full) ;;
              *) echo "   WARN: 알 수 없는 프리셋 '$dl_preset' → standard 로 진행합니다."; dl_preset="standard" ;;
            esac
            read -r -p "   저장 폴더 [기본: $HOME/models]: " dl_dest || true
            [[ -z "$dl_dest" ]] && dl_dest="$HOME/models"
            echo
            echo "   프리셋=$dl_preset · 저장 폴더=$dl_dest"
            echo "   용량 참고: lite 약 60.5GB · standard 약 68.2GB · full 약 253.5GB"
            read -r -p "   지금 내려받을까요? (y/N): " dl_yn || true
            case "$dl_yn" in
              y|Y|yes|YES)
                bash "$PACK_DIR/scripts/download_models.sh" --preset "$dl_preset" --dest "$dl_dest"
                rc=$?
                echo
                if [[ $rc -eq 0 ]]; then
                  echo "✔ 다운로드 보조가 끝났습니다. 이어서 모델 점검:"
                  echo "   python3 scripts/check_models.py --preset $dl_preset --model-dir \"$dl_dest\""
                else
                  echo "✖ 다운로드가 종료 코드 $rc 로 끝났습니다. 위 메시지를 확인하세요."
                fi
                wait_enter
                ;;
              *)
                echo "취소했습니다. 아무것도 내려받지 않았습니다."
                ;;
            esac
            ;;
          4)
            echo
            echo "▶ qwen-omni-q8 자동 조립 — scripts/assemble_qwen_omni.sh"
            echo "   · 입력: qwen-2.1-turbo-q8 (mflux q8 저장본) + chatrlabs omni BF16 transformer 14.23GB"
            echo "   · 결과: qwen-omni-q8 (약 17.79GB) · mflux==0.24.0 필요 · 32GB 통합 메모리 주의"
            read -r -p "   모델 루트 폴더 [기본: $HOME/models]: " asm_dir || true
            [[ -z "$asm_dir" ]] && asm_dir="$HOME/models"
            echo "   1) 미리보기 (--dry-run · 아무것도 만들거나 받지 않음)"
            echo "   2) 실제 조립 실행"
            read -r -p "   선택 [1/2 · 기본 1]: " asm_sub || true
            case "$asm_sub" in
              2)
                echo "   용량 참고: turbo 가 있으면 약 49.8GB, turbo 까지 처음이면 약 82.3GB 여유 필요"
                read -r -p "   지금 조립할까요? (y/N): " asm_yn || true
                case "$asm_yn" in
                  y|Y|yes|YES)
                    bash "$PACK_DIR/scripts/assemble_qwen_omni.sh" --model-dir "$asm_dir"
                    rc=$?
                    echo
                    if [[ $rc -eq 0 ]]; then
                      echo "✔ assemble_qwen_omni.sh 종료 코드 0 (완료·건너뜀·도구 안내 포함 — 위 메시지를 확인하세요)."
                    else
                      echo "✖ assemble_qwen_omni.sh 가 종료 코드 $rc 로 끝났습니다. 위 메시지를 확인하세요."
                    fi
                    wait_enter
                    ;;
                  *)
                    echo "취소했습니다. 아무것도 조립하지 않았습니다."
                    ;;
                esac
                ;;
              *)
                bash "$PACK_DIR/scripts/assemble_qwen_omni.sh" --model-dir "$asm_dir" --dry-run
                rc=$?
                echo
                if [[ $rc -eq 0 ]]; then
                  echo "✔ 미리보기 완료 (아무것도 만들거나 받지 않았습니다). 실행하려면 4번 → 2번을 선택하세요."
                else
                  echo "✖ 미리보기가 종료 코드 $rc 로 끝났습니다. 위 메시지를 확인하세요."
                fi
                wait_enter
                ;;
            esac
            ;;
          0|"")
            break
            ;;
          *)
            echo "잘못된 선택입니다. 0~4 중에서 입력해 주세요."
            ;;
        esac
      done
      ;;
    0|q|Q)
      echo "종료합니다."
      exit 0
      ;;
    *)
      echo "잘못된 선택입니다. 0~5 중에서 입력해 주세요."
      ;;
  esac
done
