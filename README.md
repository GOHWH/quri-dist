# Quri (Open WebUI + oMLX) 배포 설치팩

Apple Silicon Mac(32GB)에서 로컬 AI 비서 **Quri(큐리)** 스택을 새로 설치하는 배포팩입니다.
모델 파일(.safetensors 등)은 들어 있지 않고(Hugging Face 등에서 받아 폴더 경로만 알려주면 마법사가 확인·심링크·등록까지 처리), 개인정보·계정·실제 비밀값은 **0건**이며 Open WebUI도 개인 DB를 복제하지 않고 **깨끗한 시드**에서 새로 등록합니다.

| 한눈에 보기 | |
|---|---|
| 대상 | macOS (Apple Silicon · arm64 · 32GB 이상) |
| 표시 모델 | `{{AI_NAME}}` — 고정 설명 줄 `Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B` |
| 도구 구성 | 1단계 기본 코어 10개(설치 시 ON) + 2단계 선택 확장 6개(체크리스트, 기본 OFF) = 16개 |
| 최신 버전 | `v2026.12.25` (7판 개편 · oMLX 0.8.9 안내 · 스마트 라우터 v3.2.10 · video_gen 최신판 · 하네스 v1.6.3) · [CHANGELOG.md](CHANGELOG.md) |
| 모델 다운로드 | 미포함 — [MODELS_GUIDE.md](MODELS_GUIDE.md) · `설치시작.command` 5번 메뉴 보조 |
| 보안 | 개인정보·계정·키 0건 (`secret_and_privacy_scan.sh`) |

## 📥 다운로드

**[⬇️ quri-dist-20261225.tar.gz 내려받기](../../releases/download/v2026.12.25/quri-dist-20261225.tar.gz)** · [릴리즈 노트 (v2026.12.25)](../../releases/tag/v2026.12.25)

1. 위 링크를 눌러 **`quri-dist-20261225.tar.gz`** 를 받습니다 (또는 오른쪽 **Releases → Assets**).
2. 받은 파일의 압축을 풉니다.
3. 폴더 안의 **`설치시작.command`** 를 실행합니다 (더블클릭 · 터미널/권한 경고가 뜨면 **우클릭 → 열기**).

## 실기 데모 스크린샷 (Apple Silicon Mac 32GB)

제작자 환경(**Apple Silicon Mac 32GB**)에서 실제로 돌아가는 **Quri (Open WebUI + oMLX)** 화면 5장입니다. 대화는 모두 데모용으로 새로 만든 것이고, 사적 채팅 목록(사이드바 접기)·계정·이름·호스트명과 상태창의 최근 이미지·동영상 목록은 화면에 나오지 않도록 정리했습니다. 동영상 데모는 저장소에 넣지 않았고, 화면의 시간·메모리 수치는 캡처 시점의 실측 참고치입니다.

**1. 상태창 + Qwen4 한국어 일반 대화 (`8초`)** — 왼쪽 Open WebUI에서 기본 모델 `Qwen4`가 데모 질문에 한국어로 답했고(화면 표시 `8초 동안 작업함`), 오른쪽은 맥미니 로컬 AI 상태창(디스크·메모리·oMLX 로드 모델)입니다.

![상태창 + Qwen4 한국어 일반 대화](docs/demo/quri-demo-1-status-chat.png)

**2. 코딩 질문 → Glimmer 자동 스왑 (`25.4초`, sticky 180초)** — 스마트 라우터가 코딩 질문을 감지해 `Muse Glimmer 1.5 30B`로 자동 전환(화면 표시 `Glimmer 응답 완료 (sticky 180초)`)해 파이썬 코드와 시간·공간 복잡도를 작성했습니다. 라우터 로그 실측 `25.4초`(모델 로드 포함)이고, 오른쪽 상태창에 oMLX 로드 모델(`17.05GB`)이 보입니다.

![코딩 질문 → Glimmer 자동 스왑](docs/demo/quri-demo-2-coding-swap.png)

**3. `get_mac_status` 실제 도구 호출 (`5초`)** — "맥미니 메모리 사용량·디스크 여유 공간·oMLX 로드 모델 확인" 질문에 내장 도구 `mac_status`(`get_mac_status`)가 실제로 호출되어 디스크·메모리·스왑·oMLX 상태·패닉 기록·활성 도구 14개를 읽고 3줄로 요약했습니다(화면 표시 `5초 동안 작업함`).

![get_mac_status 실제 도구 호출](docs/demo/quri-demo-3-tool-call.png)

**4. `Z-Image-Turbo` 이미지 생성 (`52초`, `1200×720`)** — 해질녘 책상 위 실버 미니 PC와 스탠드 조명을 데모 프롬프트로 로컬 이미지 모델이 새로 생성한 SFW 이미지입니다(화면 표시 `52초 동안 작업함`).

![Z-Image-Turbo 이미지 생성](docs/demo/quri-demo-4-image-gen.png)

**5. GUI 조작 — 실제 macOS 계산기로 `12×3=36`** — `cua-driver` 도구로 실제 macOS 계산기 창을 클릭·입력한 데모입니다. **정직하게 적으면** — 1턴에서는 도구 호출 한도·루프 가드에 걸려 `12`까지 입력한 뒤 미완료로 솔직하게 보고했고, 이어진 2턴에서 `× 3 =`을 클릭해 `36`을 완성했습니다(이 화면은 2턴 부분을 잘라낸 것). 도구 로그는 `tool_list_windows_post, tool_get_window_state_post, tool_click_post`, 화면 표시 `23초 동안 작업함`입니다.

![GUI 조작: 실제 macOS 계산기 12×3=36](docs/demo/quri-demo-5-gui-control.png)

## 빠른 설치 (4단계)

> **가장 쉬운 방법 (macOS 더블클릭):** Finder에서 이 폴더의 **`설치시작.command`** 를 더블클릭하면 한국어 메뉴가 열립니다.
> `1` 미리 점검만(추천) · `2` 실제 설치 진행 · `3` 모델 폴더만 점검 · `4` 도구 16개 구성·2단계 설정 안내 · `5` 모델 다운로드 보조(목록 / 미리보기 / 받기 / qwen-omni-q8 자동 조립) · `0` 종료.
> 처음 열 때 macOS 보안 경고가 뜨면 **`설치시작.command` 우클릭 → 열기** 를 한 번만 해 주세요.

1. **모델 받기** — [`MODELS_GUIDE.md`](MODELS_GUIDE.md) 의 프리셋(`lite` / `standard` / `full`)을 보고 모델을 내려받습니다. `scripts/download_models.sh` 는 선택형 보조입니다(`설치시작.command` 5번 메뉴, 모델이 누락된 채 `install.sh --apply` 대화형을 진행하면 그 자리에서 실행 여부를 묻습니다). 자동 처리 3가지: ① `qwen-2.1-turbo-q8` 은 HF 원본 raw 대신 `mflux-save`(mflux==0.24.0)로 q8 저장본을 직접 생성 ② `qwen-omni-q8` 은 `scripts/assemble_qwen_omni.sh` 가 자동 조립(`설치시작.command` → `5` → `4` 미리보기/실행) ③ 공개 HF LoRA 3종은 파일 1개씩만 revision 고정·SHA-256 검증으로 받아 2종은 이름을 바꿔 저장합니다. Civitai LoRA 2종만 `[수동]`입니다.
2. **마법사 실행** — 팩 폴더에서 먼저 안전한 모의 실행으로 확인한 뒤 실제 반영합니다.
   ```bash
   cd quri-dist-20261225
   bash scripts/install.sh --dry-run      # ① 변경 없이 계획·모델 검증만 확인
   bash scripts/install.sh --apply        # ② 실제 반영 (대화형 질문)
   ```
3. **2단계 도구 선택 · 이름 · 모델 폴더 지정** — 마법사가 먼저 **1단계 기본 코어 10개(전부 ON)** 를 보여주고, 이어서 **2단계 선택 확장 6개 체크리스트**(번호·설명·저장 공간 힌트)를 보여줍니다. 기본은 모두 OFF 입니다. 설치할 번호를 콤마로 입력하거나(`1,4`) `all` · Enter(건너뛰기)로 답하면 템플릿이 치환되어 `~/owui_shared`, `~/qwen-workspace`, `~/upscalers`, `~/.quri`, `~/.quri/servers` 에 배포되고, 모델은 `~/models/<모델명>` 심링크로 연결됩니다.
4. **끝 · 검증** — Open WebUI / oMLX / Holo2 워커 / mcpo(기본 코어의 로컬 MCP 서버 2개)를 실행한 뒤 `bash scripts/verify.sh` 를 돌립니다. `PASS` 만 나오면 완료입니다. 마지막 결과에 **`내장 14 / 로컬 서버 2 / 함수 3`** 카운트 검증과 `기본 코어 10 + 선택 확장 N/6` 요약이 표시됩니다.

> **Open WebUI 첫 실행 팁**: `register_owui.py` 는 관리자 계정을 직접 만들지 않습니다. Open WebUI를 한 번 실행해 관리자 계정을 만든 뒤 `install.sh --apply` (또는 `register_owui.py --apply`)를 실행하세요.

비대화형(자동화) 예:

```bash
bash scripts/install.sh --dry-run --non-interactive --config configs/install-config.sample.env
bash scripts/install.sh --apply --non-interactive --config my-config.env
bash scripts/install.sh --apply --non-interactive --extras 1,4   # 2단계 선택: 번호(1,4) · ID(image_gen,video_gen) · all · none(기본)
```

## 도구 16개 구성

### 1단계 · 기본 코어 10개 (항상 ON)

설치하면 전부 켜집니다 (맥 내장 SSD 256GB에서도 가능).

| # | 구분 | 도구 ID | 파일 / 엔드포인트 | 기능 |
|---:|---|---|---|---|
| 1 | 대화·코딩 | `ask_glimmer` | `ask_glimmer.py` | 글리머 전문가 호출 (코딩·알고리즘·자문) |
| 2 | 조회·문서 | `web_tools` | `web_tools.py` | 무료 웹 검색(`web_search`) · 페이지 읽기(`web_fetch`) |
| 3 | 조회·문서 | `info_tools` | `info_tools.py` | 날씨 · 환율 조회 |
| 4 | 조회·문서 | `mac_status` | `mac_status.py` | 맥 상태 조회 (읽기 전용 · 상태 페이지 `STATUS_PORT` 기본 8003) |
| 5 | 조회·문서 | `doc_media_tools` | `doc_media_tools.py` | 유튜브 자막 · PDF 읽기 |
| 6 | 조회·문서 | `image_show` | `image_show.py` | 기존 이미지 표시 |
| 7 | 눈과 손·검색 | `find_ui_coord` | `find_ui_coord_tool.py` | Holo2-4B GUI 좌표 찾기 |
| 8 | 눈과 손·검색 | `personal_search` | `personal_search.py` | 맥 개인 파일·메모 통합 검색 (`search_personal_files`) |
| 9 | 눈과 손·검색 | `server:cua-driver` | `http://127.0.0.1:<MCPO_PORT>/cua-driver` | 맥 화면·창 읽기, 클릭·입력 (`CuaDriver.app` · `cua-driver mcp`) |
| 10 | 눈과 손·검색 | `server:qwen-local-tools` | `http://127.0.0.1:<MCPO_PORT>/qwen-local-tools` | 제한된 파일 도구(작업 폴더) + 허용 명령/셸 (`qwen_local_tools.py` stdio MCP) |

### 2단계 · 선택 확장 6개 (기본 OFF)

체크리스트로 필요한 것만 개별 선택합니다 (`--extras`).

| 번호 | 도구 ID | 파일 | 기능 | 필요 환경 (저장 공간 힌트) |
|---:|---|---|---|---|
| 1 | `image_gen` | `image_gen.py` | Z-Image 이미지 생성 | 추가 모델 필요 (`z-image-turbo-4bit` + `loras` · 약 7.7GB) |
| 2 | `image_edit` | `image_edit.py` | Qwen 이미지 편집 | 추가 모델 필요 (`qwen-omni-q8` · 약 17.8GB) |
| 3 | `image_gen_qwen` | `image_gen_qwen.py` | Qwen 이미지 생성 | 추가 모델 필요 (`qwen-2.1-turbo-q8` · 약 17.8GB) |
| 4 | `video_gen` | `video_gen.py` | LTX 영상 생성 + 2배 업스케일(기본 자동) | 외장 SSD 권장 (`ltx-2.5-q8`·`LTX-2.3-10Eros-MLX-q8`·`text-encoders` 약 150GB) |
| 5 | `koharu_translate` | `koharu_translate.py` | Koharu 0.128.0 만화 번역 | 별도 앱 + 캐시 필요 (`/Applications/Koharu.app` 0.128.0 · 비전 모델 캐시 약 977MB) |
| 6 | `python_exec` | `python_exec.py` | 로컬 파이썬 코드 실행(`run_python`) | 추가 모델 없음 |

- **2배 업스케일(`2xNomosUni_span_multijpg`)** — 영상(`LTX 2.5` · `LTX 2.3 10Eros`)은 생성 직후 **기본 자동 2배 업스케일**(`UPSCALE=1`, `512×768 → 1024×1536`). 이미지 업스케일링(`image_gen` · `image_edit` · `image_gen_qwen` 이미지)은 화질 향상을 요청할 때 쓰는 **추가(수동) 기능** — 도구 `upscale_video` 가 확장자로 영상·이미지를 자동 분기해 2배 업스케일합니다.
- 두 로컬 MCP 서버(`server:cua-driver`, `server:qwen-local-tools`)는 **1단계 기본 코어**라서 설치 시 바로 켜지고(`enable=true`), **mcpo 한 포트(기본 `8001`)** 로 묶여 `~/.quri/secrets.env`(chmod 600)의 **`MCPO_API_KEY`**(`CUA_DRIVER_API_KEY`에도 같은 값) bearer 키로 인증합니다.
- **외부 PC(윈도우) 원격 제어 도구는 이 팩에 0건(제외)** 입니다.

## 상세 안내 (펼쳐 보기)

<details><summary><b>최소 / 권장 사양 및 프리셋 (lite / standard / full)</b></summary>

| 구분 | 최소 | 권장 |
|---|---|---|
| 칩 | Apple Silicon (M1 이상) | Apple M6급 |
| 통합 메모리 | 32GB | 32GB 이상 |
| 저장 공간 | `lite` 약 60.5GB 여유 | 외장 SSD(USB4/40Gbps) 권장 · `full` 약 253.5GB 여유 |
| macOS | 최신 macOS (arm64) | 최신 macOS |
| 소프트웨어 | `uv`, Python 3.11/3.12, `oMLX.app 0.8.9`, Open WebUI 0.14.0(venv), Hugging Face CLI | + `ffmpeg`(영상 · 선택), `mcpo`(로컬 MCP 서버 · 기본 코어), CuaDriver.app(화면 제어 · 기본 코어), `/Applications/Koharu.app` 0.128.0(만화 번역 · 선택) |

- **1단계 기본 코어 10개는 맥 내장 SSD 256GB에서도 가능**합니다(모델은 별도: 핵심 대화 모델 + Holo2 정도).
- 2단계 선택 확장은 필요한 것만 고르세요: `image_gen` 약 7.7GB · `image_edit`·`image_gen_qwen` 각 약 17.8GB · `video_gen` 외장 SSD 권장(약 150GB) · `koharu_translate` 별도 앱 + 캐시 약 977MB · `python_exec` 추가 모델 없음.
- `lite` 프리셋은 대화·코딩·GUI 좌표 찾기까지 핵심만(약 60.5GB)입니다.
- `standard` 는 이미지 생성 모델을 더합니다(약 68.2GB).
- `full` 은 영상 생성·Qwen 이미지 모델까지 포함합니다(약 253.5GB). 외장 SSD를 권장합니다.

</details>

<details><summary><b>팩 폴더 구성</b></summary>

구성: Open WebUI 파이프/필터 3 + **내장 Python 도구 14개** + **로컬 MCP 서버 2개** + 영상/업스케일 스크립트 + 모델 행 15개(표시 1 + 숨김 14) + 설치 마법사 + 검증·스캔 게이트

```
quri-dist-20261225/
├── 설치시작.command              ← macOS 더블클릭 런처 (1 점검 · 2 설치 · 3 모델 점검 · 4 도구 안내 · 5 모델 다운로드 보조 · 0 종료)
├── README.md                     ← 이 문서
├── MODELS_GUIDE.md               ← 프리셋 3종 · 모델 목록 · HF 저장소 · 배치 경로
├── SHA256SUMS.txt                ← 팩 내 모든 파일 체크섬
├── VERIFY_REPORT.txt             ← 제작 시 검증 결과
├── configs/
│   └── install-config.sample.env ← 비대화형 설정 예시 (샘플 값)
├── scripts/
│   ├── install.sh                ← 대화형 설치 마법사 (--dry-run 기본 / --apply 반영)
│   ├── check_models.py           ← 프리셋별 모델 존재·최소 크기 검증 (읽기 전용)
│   ├── download_models.sh        ← 프리셋별 HF 다운로드 보조 (--list / --dry-run · mflux-save turbo · 자동 조립 호출 · 공개 LoRA 3종 자동)
│   ├── assemble_qwen_omni.sh     ← qwen-omni-q8 자동 조립 (mflux 0.24.0 mflux-save 8bit · --model-dir/--dry-run/--yes)
│   ├── register_owui.py          ← 클린 시드 → Open WebUI DB 등록 (백업·무결성 검사 · 2단계 설정: 기본 코어 10 + 선택 확장 --extras)
│   ├── apply_omlx_tuning.py      ← oMLX 튜닝 템플릿 안전 병합 (튜닝 키만 · .bak-날짜 백업 · 인증/모델 경로 보존)
│   ├── verify.sh                 ← 설치 후 헬스 체크 (--pack-only 지원 · 내장 14/로컬 서버 2/함수 3 카운트 검증)
│   └── secret_and_privacy_scan.sh← 개인정보·비밀값 0건 게이트
└── templates/
    ├── [함수·브리지]
    │   ├── smart_router_v3_pipe.py   ← Quri ↔ Glimmer 스마트 라우터 Pipe (v3.2.10: 수학 + 5영역 깊은 추론 라우팅 · 영문 수학 신호 · finish_reason SSE · thinking_budget 4,096 · temp 1.0 · max_tokens 6,144 · QURI thinking v3.2.1 규칙 롤백 · Glimmer 작은 구간(max_tokens≤128) 답변 예약 32 복원(v3.2.4~v3.2.8) · 한중일 객관식 라우팅 롤백(v3.2.10) · max_tokens/has_tools 전달 · 선제 /unload · __task__ GPU 락 가드)
    │   ├── model_switcher.py         ← 모델 스위처 (sticky TTL · 워치독)
    │   ├── glimmer_bridge.py         ← Glimmer 호출·시크릿 마스킹·가드 상태 공유 모듈
    │   ├── quri_v3_proxy.py          ← OpenAI 호환 라우터 프록시 (127.0.0.1:8010 · /v1/models quri-v3 1개 · smart_router_v3 라우팅 재사용)
    │   ├── glimmer_router_filter.py  ← v1.0.1 레거시 코딩 Turn-1 라우팅 필터 (기본 비활성 · 단일 라우팅은 smart_router_v3)
    │   ├── cua_image_window_filter.py← v1.6.3: 최신 스크린샷 유지 · 루프 가드 · 의도 판별·인용구 마스킹 · UI 트리 경량화 · 도구 스키마 압축 · SSH 우회 차단 · TURN-BRAKE(연속 오류 하드 3회 / 셸 25 / 전체 32 · 주입 전 원본 메시지 판정 · 정확 일치 반복 · timeout 오탐 방지 · 예외 시 fail-closed 도구 잠금) · 턴 호출 로그 필터
    │   └── holo2_worker.py           ← Holo2-4B GUI 좌표 워커 (FastAPI)
    ├── [내장 도구 14개 · → ~/owui_shared/]
    │   ├── 기본 코어 8: ask_glimmer.py · web_tools.py · info_tools.py · mac_status.py
    │   │                doc_media_tools.py · image_show.py · find_ui_coord_tool.py · personal_search.py
    │   └── 선택 확장 6: image_gen.py · image_edit.py · image_gen_qwen.py · video_gen.py
    │                    koharu_translate.py · python_exec.py
    ├── [영상·업스케일 스크립트]
    │   ├── run_ltx_25.sh · run_ltx_10eros.sh   → ~/qwen-workspace/ (755 · oMLX 언로드 헬퍼 호출 · `LTX_LORA`/`LTX_LORA_STRENGTH` 로 anime LoRA 경로 지원)
    │   ├── koharu_job.py · koharu_mcp.py       → ~/qwen-workspace/koharu/ (755)
    │   ├── koharu_config.toml                  → ~/.koharu/config.toml · ~/qwen-workspace/koharu/config.preset.toml
    │   ├── koharu_no_text_cache.json           → ~/qwen-workspace/koharu/no_text_cache.json (빈 스키마)
    │   ├── pinned_rules.yaml                   → ~/qwen-workspace/memory/pinned_rules.yaml (444 · sha256·golden 자동 생성)
    │   ├── consolidate_memory.py               → ~/qwen-workspace/memory-consolidation/consolidate_memory.py (755)
    │   ├── unload_omlx_all.sh                  → ~/images/ (755 · oMLX 전체 언로드 공통 헬퍼)
    │   ├── upscale_image.sh · upscale_video.sh → ~/qwen-workspace/ (755)
    │   ├── upscale_pipe.py · upscale_image.py  → ~/upscalers/
    │   ├── save_bench_results.py               → ~/qwen-workspace/ (755 · oMLX 벤치 결과 JSON+요약 MD 저장)
    │   ├── 벤치결과저장.command                → ~/qwen-workspace/ (755 · 더블클릭 런처)
    │   ├── droidpod_batch.py                   → ~/qwen-workspace/ (755 · 선택: 휴대폰 DroidPod MCP 호출을 한 셸로 배치 · --record-pending/sent 중복 전송 차단 · 주소·토큰은 환경변수/토큰 파일로만 · 팩에 실값 없음)
    │   └── guides/{remote-gui,browser,droidpod,heavy-apps}.md → ~/qwen-workspace/guides/ (읽기 전용 도메인 가이드 4종 · 시스템 프롬프트가 작업 전에 먼저 읽도록 안내)
    ├── [로컬 MCP 서버 2개 · → ~/.quri/servers/]
    │   ├── qwen_local_tools.py           ← server:qwen-local-tools (stdio MCP 서버)
    │   ├── mcpo-config.template.json     ← mcpo 설정 (cua-driver + qwen-local-tools)
    │   ├── run-mcpo.sh                   ← mcpo 실행 래퍼 (MCPO_API_KEY 를 secrets.env 에서 읽음 · 755)
    │   ├── com.quri.mcpo-qwen.plist.template ← launchd 등록용 예시 plist
    │   └── com.quri.quri-v3-proxy.plist.template ← 라우터 프록시 launchd 예시 plist (127.0.0.1:8010)
    ├── [oMLX 권장 튜닝 템플릿]
    │   ├── settings.template.json       ← 인증 키·모델 경로·MCP 경로·서버 별칭을 제거한 순수 튜닝값 (개인정보 0건)
    │   └── model_settings.template.json ← 모델별 순수 튜닝값 (Qwen4 · Glimmer · text_encoder · gemma-3-12b · Holo2)
    ├── system_prompt.template.md ← 중립 시스템 프롬프트 템플릿 (압축본 6,208자 · 2장 권한·보안 통합 + 4장 560자 도구 선택 요약 + 이전 영상 확인 규칙 · 렌더 시 약 6,700자)
    ├── permission_core.md        ← 권한 기준 문구 + 활성/비활성 도구 목록 (선택 확장 반영해 렌더링)
    └── owui_seed.json            ← 클린 Open WebUI 시드 (함수 3 · 도구 14 · 로컬 서버 2 · 모델 표시 1 + 숨김 14 · 설정 17)
```

**들어가지 않는 것**
- **모델 파일** — 각자 `MODELS_GUIDE.md` 대로 받습니다(`download_models.sh` / `설치시작.command` 5번 메뉴로 `qwen-2.1-turbo-q8` mflux-save 생성 · `qwen-omni-q8` 자동 조립 · 공개 HF LoRA 3종 자동 다운로드 가능).
- **개인 정보 · 계정 · 실제 키** — 관리자 계정, 대화 기록, 기억, 지식 문서, 프로필 사진, 개인 경로·IP·호스트명, 비밀번호/토큰/SSH 키 전부 없음.
- **개인 DB 복제** — `register_owui.py` 는 함수 3종 · 내장 도구 14종 · 로컬 서버 연결 2종 · 모델 행 15개(표시 1 + 숨김 14) · 설정만 깨끗한 시드에서 upsert 합니다.
- **외부 PC 원격 제어 도구** — 이 팩에는 넣지 않았습니다 (팩 전체 0건).

</details>

<details><summary><b>설치 마법사 6단계 & 포트 · 비밀값</b></summary>

### 마법사가 묻는 것 (6단계)

1. **사용자 이름 · 호칭** — 프롬프트에 `{{USER_NAME}}`, `{{USER_ADDRESS}}` 로 들어갑니다.
2. **AI 이름** — 기본 `큐리`. 모델 표시명과 프롬프트에 반영됩니다.
3. **도구 구성 2단계 (기본 코어 + 선택 확장 체크리스트)** — 1단계 기본 코어 10개는 항상 켜지고, 2단계 선택 확장 6개는 설명·저장 공간 힌트를 보고 고른 것만 켜집니다(기본 모두 OFF).

   | 단계 | 도구 | 활성 | 내용 |
   |---|---|---|---|
   | 1 | 기본 코어 10개 | **10/16 (항상 ON)** | 대화·코딩 `ask_glimmer` · 조회·문서 `web_tools`, `info_tools`, `mac_status`, `doc_media_tools`, `image_show` · 눈과 손·검색 `find_ui_coord`, `server:cua-driver`, `server:qwen-local-tools`, `personal_search`. 맥 내장 SSD 256GB에서도 가능 |
   | 2 | 선택 확장 6개 | **선택한 것만 ON (기본 0/6)** | 체크리스트 번호 1–6: `image_gen`, `image_edit`, `image_gen_qwen`, `video_gen`, `koharu_translate`, `python_exec`. 기본 OFF, 번호를 콤마로 입력(`1,4`) · `all` · Enter(건너뛰기). 선택 결과는 활성 도구 수(10–16/16)·모델 `toolIds`·`always_loaded` 에 바로 반영 |

   - 선택하지 않은 선택 확장은 등록만 되고 `is_active=0` 으로 꺼져 있으며, 모델 `toolIds`·`always_loaded` 에도 들어가지 않습니다. 나중에 `--extras` 로 다시 등록하면 켜거나 끌 수 있습니다.
   - 권한 문구는 선택과 관계없이 동일한 기준(되돌리기 어려운 작업은 먼저 확인 · 자격증명 금지 · 권한 자기 확대 금지)이며, 시스템 프롬프트의 활성/비활성 도구 목록만 선택에 맞게 렌더링됩니다.
   - 비대화형: `--extras image_gen,video_gen` · `--extras 1,4` · `--extras all` · `--extras none`(기본)
4. **모델 프리셋 · 모델 폴더** — 경로를 지정하면 즉시 `check_models.py` 로 탐지해 누락을 알려줍니다. 찾은 영상 모델 경로(`ltx-2.5-q8`, `LTX-2.3-10Eros-MLX-q8`, `text-encoders/gemma-3-12b-it-4bit`)는 영상 스크립트 기본값에 자동 반영됩니다.
5. **포트 충돌 확인** — 기본 포트: Open WebUI `3000`, oMLX `8000`, Holo2 워커 `8766`, mcpo `8001`, 이미지 서버 `8444`, 상태 페이지 `8003`. 사용 중이면 대체 포트를 안내합니다(`--port-*` 로 지정).
6. **비밀값 · 로컬 MCP 서버 연결** — 평문 내장 없이 `openssl rand -hex 32` 로 랜덤 생성해 `~/.quri/secrets.env` 에 `chmod 600` 으로 저장하고, 로컬 서버 2개 연결을 `tool_server.connections` 에 자동 등록합니다.

   | 키 | 용도 |
   |---|---|
   | `OMLX_API_KEY` | oMLX · Open WebUI 연결 키 |
   | `WEBUI_SECRET_KEY` | Open WebUI 세션 비밀키 (실행 시 환경변수로) |
   | `MCPO_API_KEY` | mcpo(`server:cua-driver`, `server:qwen-local-tools`) bearer 키 — `tool_server.connections` 에 들어감 |
   | `CUA_DRIVER_API_KEY` | `find_ui_coord` 등 화면 캡처 도구 호출 키 (`MCPO_API_KEY` 와 같은 값으로 생성) |
   | `MAC_MCP_TOKEN` | 선택 도구용 토큰 |

   로컬 MCP 서버 연결 (자동 등록 · 기본 코어라서 항상 활성):

   | 도구 ID | URL | 인증 | 활성 |
   |---|---|---|---|
   | `server:cua-driver` | `http://127.0.0.1:<MCPO_PORT>/cua-driver` | `Authorization: Bearer <MCPO_API_KEY>` | 기본 코어 · 항상 ON (`enable=true`) |
   | `server:qwen-local-tools` | `http://127.0.0.1:<MCPO_PORT>/qwen-local-tools` | `Authorization: Bearer <MCPO_API_KEY>` | 기본 코어 · 항상 ON (`enable=true`) |

### `--apply` 가 하는 일

1. `~/.quri/secrets.env` 생성/유지 (`chmod 600`), `~/.quri/install.env` 저장
2. `templates/` 치환 → `~/owui_shared/`(내장 도구 14 + 함수/브리지), `~/qwen-workspace/`(필터·영상 스크립트·`droidpod_batch.py`·`guides/` 4종), `~/images/unload_omlx_all.sh`(755 · oMLX 언로드 헬퍼), `~/upscalers/`(업스케일 파이썬), `~/.quri/servers/`(mcpo 설정·실행 스크립트·`qwen_local_tools.py`), `~/.quri/`(프롬프트·시드) (기존 파일은 `.bak-날짜` 백업)
3. oMLX 권장 튜닝 템플릿(`templates/omlx/`) 병합: 기존 `~/.omlx/settings.json`·`model_settings.json` 은 `.bak-날짜` 백업 후 **튜닝 키만** 반영합니다(인증 키 · `model_dir(s)` · `mcp.config_path` · `server_aliases` · `cors_origins` · TLS·로그 경로 · 토큰 등 보존). `model_settings.json` 이 없으면 템플릿으로 생성하고, `settings.json` 이 아직 없으면 oMLX 첫 실행 마법사(모델 폴더·포트·API 키)를 위해 **새로 만들지 않고** `~/.quri/omlx/settings.template.json` 에 보관한 뒤 첫 실행 후 재실행 안내를 출력합니다.
4. 모델 폴더 심링크: `~/models/<모델명>` → 지정한 실제 폴더
5. `scripts/register_owui.py --apply --extras <LIST>`: SQLite 일관 백업 → `integrity_check` → 함수 3 · 내장 도구 14 · 로컬 서버 연결 2 · 모델 표시 1(`{{AI_NAME}}` = `smart_router_v3`, 고정 설명 줄 `Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B`) + 숨김 14행 · 설정 upsert · 관리자 `user.settings` 의 `ui.collapseIntermediateSteps=true` 병합 (기본 코어 10개 활성 + 선택 확장 ON/OFF 반영)
6. `scripts/verify.sh`: 렌더·포트·서비스·DB 카운트·모델 검증

</details>

<details><summary><b>설치 후 서비스 실행 & oMLX 권장 설정</b></summary>

### 서비스 실행 참고

- **oMLX**: `/Applications/oMLX.app` 실행. `model_dir`(또는 `model_dirs`)이 `~/models` 를 포함하도록 설정하면 심링크된 모델을 인식합니다.
- **Open WebUI**: `WEBUI_SECRET_KEY` 를 `~/.quri/secrets.env` 에서 불러와 실행합니다.

  ```bash
  set -a; . ~/.quri/secrets.env; set +a
  # 예: ~/open-webui-venv/bin/open-webui serve --host 0.0.0.0 --port 3000
  ```

- **Holo2 워커**: `~/holo2-venv/bin/python ~/owui_shared/holo2_worker.py` (환경변수 `HOLO2_PORT`, `HOLO2_MODEL_PATH` 로 조정)
- **로컬 MCP 서버 2개 (기본 코어)**: `mcpo` 와 `CuaDriver.app` 가 필요합니다.

  ```bash
  # 예: uv tool install mcpo   (또는 ~/mcpo-venv 에 설치)
  bash ~/.quri/servers/run-mcpo.sh      # mcpo --host 127.0.0.1 --port 8001 --strict-auth true
  ```

  상시 실행하려면 `~/.quri/servers/com.quri.mcpo-qwen.plist` 를 `~/Library/LaunchAgents/` 에 복사한 뒤 `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.quri.mcpo-qwen.plist` 로 올립니다. `CuaDriver.app` 의 `cua-driver` 실행 파일이 `~/.local/bin/cua-driver` 에 있어야 합니다(없으면 `~/.quri/servers/mcpo-config.json` 의 `cua-driver` command 경로를 고치세요).
- **이미지 언로드 수정**: `image_edit`·`image_gen_qwen` 은 실행 전 `/api/status.loaded_models` 기준으로 로드된 모델을 전부 언로드하고 `models_loading=0` 을 확인한 뒤에만 mflux 를 시작합니다(실패 시 fail-closed). `smart_router_v3` v3.2.10 은 백그라운드 `__task__`(제목·태그) 생성이 `~/images/.image-edit.lock` GPU 락 점유 중이거나 로드된 모델이 없을 때 즉시 스킵합니다. 중간 단계 접기(`ui.collapseIntermediateSteps=true`)는 관리자 계정이 있는 DB 에서 `register_owui.py --apply` 가 `user.settings` 에 병합합니다.
- **만화 번역(Koharu)**: `koharu_translate` 는 `/Applications/Koharu.app` **0.128.0** 과 Koharu 비전 모델 캐시(`koharu_job.py` 의 `AI_SSD_STORE`, 설치 시 기본 `/Volumes/AI_SSD/koharu-cache/store`)가 필요합니다. 첫 실행 때 약 977MB 비전 모델(Layout HighRes·Hayai OCR·LaMa)을 내려받고, 번역은 oMLX의 `Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit`로 합니다. `~/.koharu/config.toml` 과 `~/qwen-workspace/koharu/koharu_job.py`·`koharu_mcp.py` 는 install 이 렌더·배치하며, `koharu_translate` 는 oMLX 전체 언로드 → detect·OCR·inpaint → Glimmer 번역 → PNG → Qwen4 재로드 순서로 동작합니다.
- **개인 파일 검색**: `personal_search`(`search_personal_files`)는 `~/qwen-workspace`·`~/Documents`·`~/Desktop`·`~/Downloads` 를 파일명·내용으로 검색합니다(자격증명·토큰·`.open-webui` 등 차단 경로 제외, TCC 막힌 폴더는 루트별 타임아웃으로 건너뜀). macOS 전체 디스크 접근 권한은 사용자가 직접 허용해야 합니다.
- **영상·업스케일**: `video_gen` 은 `~/qwen-workspace/run_ltx_25.sh`·`run_ltx_10eros.sh` 를 호출하고, 두 스크립트는 공통 헬퍼 `~/images/unload_omlx_all.sh`(755 · 실패 시 LTX 중단)와 `~/ltx-2-mlx-venv/bin/ltx-2-mlx`, `~/upscalers/spandrel-venv/bin/python`(업스케일러)을 사용합니다. 해당 venv와 업스케일 모델(`~/upscalers/models/2xNomosUni_span_multijpg.pth`)은 모델과 함께 별도로 준비하세요(없으면 업스케일만 실패하고 원본 영상은 유지됩니다). **영상(`LTX 2.5`·`LTX 2.3 10Eros`)은 생성 직후 기본 자동 2배 업스케일**(`UPSCALE=1`)이고, **이미지 업스케일링은 화질 향상 요청 시 쓰는 추가(수동) 기능** — 도구 `upscale_video` 가 확장자로 영상·이미지를 자동 분기해 2배 업스케일합니다. **업로드 영상 이어붙이기**: 채팅에 첨부한 영상을 입력으로 주면(또는 `generate_video` 를 바로 호출하면) 마지막 프레임을 추출해 이어지는 영상을 생성한 뒤 원본과 이어 붙여 `*-continued.mp4` 하나로 돌려줍니다(가로 원본은 `768×512` 로 생성 · 연속분 단독 파일도 보존). `10Eros`(portrait_nsfw)·`anime` 은 프롬프트 구체화 규칙을 강화했고, `10Eros` 는 해부학·성별 혼선 방지 네거티브 12개를 추가했습니다(`anime` 규칙은 `general` 에 적용하지 않음). **최신 `video_gen`**: 프롬프트에 anime/2D/ANIMSTY/illustration/cartoon 신호가 있으면 `general` 이어도 `anime` 으로 자동 라우팅(명시 `portrait_nsfw` 는 유지) · `prompt` 를 비워 호출해도 첨부·모델 유형에 맞는 기본 프롬프트로 자동 확장(`generate_video` specs 의 `prompt` required 해제) · `anime` 규칙은 애니메 자세/손발/몸 위치 문장을 빼고 **첨부 캐릭터 특징 명시**(머리색·헤어스타일·눈·리본·액세서리·의상 색/디테일 고정) 규칙으로 교체.
- **OpenAI 호환 라우터 프록시(선택)**: `~/owui_shared/quri_v3_proxy.py` 는 `smart_router_v3` 의 라우팅을 그대로 재사용하는 OpenAI 호환 서버입니다(기본 `127.0.0.1:8010`, `/v1/models` 는 `quri-v3` 1개, `/v1/chat/completions` 는 일상·비전·도구=QURI / 코딩·깊은 추론=Glimmer, sticky 180초 · 직렬화 락 · 시스템 프롬프트 주입 기본 꺼짐 · API 키 불필요). 상시 실행하려면 `~/.quri/servers/com.quri.quri-v3-proxy.plist` 를 `~/Library/LaunchAgents/` 에 복사해 `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.quri.quri-v3-proxy.plist` 로 올립니다.
- **벤치 결과 저장**: `~/qwen-workspace/save_bench_results.py`(+ `벤치결과저장.command`)는 oMLX 벤치(Performance·Intelligence) 결과를 읽기 전용 API 로 가져와 `~/qwen-workspace/bench-results/` 에 날짜·시각 JSON 과 요약 MD 로 저장합니다(덮어쓰기 없음 · 자격증명 마스킹 · 진행 중이면 경고 · 결과가 없으면 안내).
- **oMLX 권장 설정 (원본 라이브 기준 · oMLX 0.8.9)**: 개인 키·경로·호스트 별칭을 제거한 순수 튜닝 템플릿을 포함합니다 — `templates/omlx/settings.template.json` · `templates/omlx/model_settings.template.json`. `install.sh --apply`(또는 `python3 scripts/apply_omlx_tuning.py --apply`)가 기존 `~/.omlx/settings.json`·`model_settings.json` 을 `.bak-날짜` 로 백업한 뒤 **튜닝 키만** 병합하며, 인증 키 · `model_dir(s)` · `mcp.config_path` · `server_aliases` 등은 그대로 보존합니다. `~/.omlx/settings.json` 이 아직 없으면 oMLX.app 첫 실행 마법사(모델 폴더·포트·API 키)를 방해하지 않도록 새로 만들지 않고 템플릿을 `~/.quri/omlx/settings.template.json` 에 보관하며, 첫 실행 뒤 `bash scripts/install.sh --apply` 를 다시 실행하면 병합됩니다(`model_settings.json` 은 없으면 템플릿으로 바로 생성). 권장값: `sampling.max_context_window` **49152** · Qwen4 per-model `max_context_window` **49152** · `turboquant_kv_enabled` **false**(bf16 KV) · `scheduler.max_concurrent_requests` **2** · Qwen4-35B-A3B `dflash_enabled` **true**(드래프터 `Qwen4-35B-A3B-Dflash2`) · `integrations.splash_exact_cached_states` **false**

### 모델 목록(드롭다운) — `{{AI_NAME}}` 1개만 표시

설치 직후 Open WebUI 모델 드롭다운에는 **`{{AI_NAME}}`(`smart_router_v3`) 딱 1개**만 보입니다. 이름 아래 고정 설명 줄은 **`Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B`** 이며, `ui.default_models` 도 `"smart_router_v3"` 로 설정됩니다.

- `smart_router_v3` 파이프가 oMLX(`127.0.0.1:8000`)의 Qwen4·Glimmer를 직접 호출하므로, 모델을 숨겨도 일상·코딩(Glimmer 전환)·이미지·영상·도구·`find_ui_coord` 모두 그대로 동작합니다.
- oMLX 가 `/v1/models` 로 raw 노출하는 모델과 프리셋 모델(`Swift-Qwen4-…`, `Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit`, `Holo2-4B-4bit`, `Qwen4-35B-A3B-Dflash2`, `z-image-turbo-4bit`/`text_encoder`/`transformer`/`vae`, `ltx-2.5-q8`, `LTX-2.3-10Eros-MLX-q8`, `qwen-2.1-turbo-q8`, `qwen-omni-q8`, `gemma-3-12b-it-4bit` 등)은 Open WebUI `model` 테이블에 **`is_active=0` + `meta.hidden=true`** 행으로 등록해 드롭다운에서 가립니다. **행을 삭제하지는 않습니다**(되돌리기 쉬움).
- 다시 보이게 하려면 예: `sqlite3 ~/.open-webui/webui.db "UPDATE model SET is_active=1, meta=json_remove(meta,'$.hidden') WHERE id='Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit';"` (Open WebUI 재시작 후 반영).

</details>

<details><summary><b>맥미니 로컬 AI 상태창 (STATUS_PORT=8003) & 폰(Tailscale) 접속</b></summary>

### 맥미니 로컬 AI 상태창 (STATUS_PORT=8003)

`mac_status`(도구 함수 `get_mac_status`)는 상태 페이지 API **`http://127.0.0.1:<STATUS_PORT>/api/status`**(기본 `STATUS_PORT=8003`)의 JSON을 읽어 디스크 여유·메모리·스왑·oMLX 로드 상태·이미지 작업·업타임·패닉 기록·꺼진 도구·비상 모드를 요약합니다. 다른 주소를 쓰려면 환경변수 `QURI_STATUS_URL` 로 지정할 수 있습니다.

> **이 배포팩에 들어 있는 것 / 없는 것**
> - **들어 있음**: `mac_status.py`(Open WebUI 도구) · `STATUS_PORT` 설정(`install.sh --port-status`, 기본 `8003` · `install.env` 에 저장) · 서브스크립트의 `{{STATUS_PORT}}` 치환.
> - **들어 있지 않음**: 상태 페이지를 그려 주는 별도 웹 서버(`status_server.py`) 데몬. 이 팩은 그 서버를 포함·설치하지 않습니다. 그래서 그 서버가 따로 떠 있지 않으면 `mac_status` 는 `상태 페이지 API 응답 없음` 으로 답하고, 업타임·패닉 기록·도구 상태·비상 모드는 맥 로컬에서 직접 읽어 계속 보여줍니다.

**상태 페이지 서버 확인** — `STATUS_PORT`(기본 `8003`)에서 `/api/status` 로 JSON(과 `/` 로 HTML 상태 페이지)을 내주는 로컬 HTTP 서버가 따로 있으면 됩니다. `mac_status` 가 읽는 JSON 구조(참고):

```json
{
  "system": {"disk_free_gb": 0, "disk_total_gb": 0, "mem_used_gb": 0, "swap": "..."},
  "omlx": {"server_up": true, "loaded": true, "rss_gb": 0},
  "jobs": {"edit": [], "generate": []}
}
```

- 맥미니 브라우저: `http://127.0.0.1:8003/` → 상태 페이지 · `http://127.0.0.1:8003/api/status` → JSON.
- 응답이 없으면 서버가 안 떠 있는 것입니다: `curl -s http://127.0.0.1:8003/api/status` 로 먼저 확인하세요.
- 상시 실행: 직접 준비한 상태 서버 스크립트가 있다면 `~/Library/LaunchAgents/` 의 plist로 등록해 `launchctl bootstrap gui/$(id -u) <plist>` 로 올릴 수 있습니다(이 팩에는 서버 스크립트·plist가 없습니다).

### 폰에서도 보기 (Tailscale · 제네릭 자리표시자만 사용)

1. 맥미니와 폰 모두 **Tailscale을 켜고 같은 tailnet** 에 로그인돼 있어야 합니다.
2. 맥미니에서 상태 서버(`127.0.0.1:8003`)가 떠 있는 상태로, tailnet 안에서만 HTTPS로 노출합니다:

   ```bash
   tailscale serve --bg --https=8445 http://127.0.0.1:8003
   ```

   `8443` 이 이미 Open WebUI 등 다른 서비스에 쓰이고 있으면 그 포트를 피해 빈 HTTPS 포트(예: `8445`)를 고르세요. `tailscale serve status` 로 상태를 확인하고, 끌 때는 `tailscale serve reset`(serve 전체 해제)를 씁니다.
3. 폰(Tailscale ON)에서 브라우저로 `https://<맥미니이름>.<tailnet-도메인>:8445/` 열기 → 상태 페이지. 정확한 주소는 Tailscale 관리 콘솔의 **Machines > 이 맥미니의 MagicDNS 이름**을 그대로 쓰면 됩니다. 브라우저의 **'홈 화면에 추가'** 를 해 두면 앱처럼 한 번에 열 수 있습니다.
4. **Funnel(`tailscale funnel`)은 쓰지 마세요** — 테일넷 밖 공개 인터넷에 노출됩니다. 상태 페이지에는 프롬프트·비밀값이 표시되지 않더라도 테일넷 안에서만 여세요.

</details>

<details><summary><b>문제 해결 FAQ</b></summary>

**Q. `check_models.py` 에서 모델이 `[없음]` 이나 `[작음]` 으로 나옵니다.**
A. 폴더 이름이 `MODELS_GUIDE.md` 의 모델명과 정확히 같아야 합니다. 경로를 여러 곳에 나눠 뒀다면 `--model-dir` 를 두 번 이상 지정하세요.

```bash
python3 scripts/check_models.py --preset full --model-dir ~/models --model-dir /Volumes/<VOLUME>/models
```

**Q. 다운로드가 길거나 용량이 큽니다.**
A. `lite` 부터 시작해도 대화·코딩·좌표 찾기는 동작합니다. `download_models.sh --dry-run` 으로 명령만 먼저 확인하세요. 공개 배포가 없거나 수동 확보가 필요한 모델(Civitai LoRA 2종)은 `[수동]` 으로 표시됩니다. `qwen-2.1-turbo-q8` 은 `mflux-save`(mflux==0.24.0)로 자동 생성하고, `qwen-omni-q8` 은 `assemble_qwen_omni.sh` 가 자동 조립하며(공개 HF LoRA 3종도 자동 다운로드), `설치시작.command` 5번 메뉴(모델 다운로드 보조 · 하위 `4` qwen-omni-q8 자동 조립)나 `install.sh --apply` 대화형의 안내에서도 목록·미리보기·받기를 고를 수 있습니다. `hf` / `huggingface-cli`(mflux 도구 bin 포함)가 없으면 설치 안내만 출력하고 건너뜁니다. 비대화형(`--dry-run` · `--non-interactive`)은 멈추지 않고 실행할 한 줄만 안내합니다.

**Q. 포트가 이미 사용 중이라고 나옵니다.**
A. `--port-owui 3001` 처럼 빈 포트를 지정하거나, 충돌 서비스를 멈추고 다시 실행하세요. DRY-RUN 에서는 대체 후보만 안내합니다.

**Q. `register_owui.py` 가 "관리자 계정이 없습니다" 로 멈춥니다.**
A. Open WebUI를 한 번 실행해 관리자 계정을 만든 뒤 다시 실행하세요. DB 백업은 자동으로 `.bak-YYYYMMDD-HHMMSS` 로 남습니다.

**Q. `verify.sh` 에서 `[FAIL]` 이 나옵니다.**
A. ① 서비스가 안 떠 있으면 해당 앱을 실행하고 다시 확인 ② 렌더 파일이 없으면 `install.sh --apply` 재실행 ③ DB 항목이 빠졌으면 `python3 scripts/register_owui.py --apply --extras <LIST>` 재실행 ④ `도구 카운트` 실패는 선택 확장 상태와 DB 활성 상태가 어긋난 것이므로 `~/.quri/install.env` 의 `EXTRAS` 와 같은 `--extras` 로 재등록하세요.

**Q. 2단계 선택 확장 도구(이미지·영상·만화 번역·파이썬)를 나중에 켜거나 끄고 싶습니다.**
A. 같은 `--extras` 값으로 다시 설치하면 선택 확장·시스템 프롬프트 도구 목록·모델 `toolIds`·`always_loaded` 가 한 번에 맞춰집니다. 예: `bash scripts/install.sh --apply --extras image_gen,video_gen` (끄기: `--extras none`, 전부: `--extras all`). DB 등록만 다시 하려면 `python3 scripts/register_owui.py --apply --extras image_gen,video_gen` 를 실행하고, `~/.quri/install.env` 의 `EXTRAS` 도 같은 값으로 맞춘 뒤 `verify.sh` 로 확인하세요. `image_gen`·`image_edit`·`image_gen_qwen`·`video_gen`·`koharu_translate` 는 각각 필요한 모델·앱이 먼저 있어야 실제로 동작합니다. 기본 코어 10개(로컬 MCP 서버 2개 포함)는 항상 켜져 있습니다.

**Q. 비밀값을 새로 만들고 싶습니다.**
A. `bash scripts/install.sh --apply --rotate-secrets` (기존 값을 교체합니다). Open WebUI·oMLX 설정의 키와 mcpo 를 함께 재시작하세요.

**Q. Glimmer로 바꾼 뒤 답이 끊기거나 "보류"가 뜹니다.**
A. Quri(35B)와 Glimmer(30B)를 동시에 올리면 메모리가 부족합니다. 모델 스위처가 순차 전환·sticky 180초·워치독 자동 복귀를 처리합니다. Holo2 좌표 찾기는 Glimmer 로드 중 보류되며, Quri 복귀 후 다시 호출하면 됩니다.

**Q. 모델 드롭다운에 `{{AI_NAME}}` 만 보이는데 다른 모델은 어디 갔나요?**
A. 의도된 것입니다. oMLX raw 모델은 `is_active=0` + `meta.hidden=true` 행으로 가려 둔 것이고, `{{AI_NAME}}`(`smart_router_v3`, 고정 설명 줄 `Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B`)가 Qwen4·Glimmer를 알아서 전환하므로 따로 고를 필요가 없습니다. 잠깐 다시 보이게 하려면 위 상세 안내의 **모델 목록(드롭다운)** 절 SQL 예시를 쓰세요.

**Q. 개인정보가 정말 없는지 확인하고 싶습니다.**
A. `bash scripts/secret_and_privacy_scan.sh .` 를 실행하면 0건인지 검사합니다. 실제 키 리터럴 대조가 필요하면 팩 밖의 파일로 `--extra-secrets <파일>` 을 넘기세요.

</details>

<details><summary><b>변경 이력 요약 & 라이선스 · 배포 주의</b></summary>

### 변경 이력 요약

- **7판 (`quri-dist-20261225`, 2026-12-25)** — 도구 16/16 완전체(`내장 14 + 로컬 서버 2`, 외부 PC 원격 제어 도구 제외) · `cua_image_window` **v1.6.2** · `koharu_translate` **v1.0.3** · `personal_search` · 메모리 3계층 가드 · `smart_router_v3` **v3.2.10** · oMLX **0.8.9** 안내 · 모델 숨김(`{{AI_NAME}}` 1개만 표시) 반영
  - **oMLX 순수 튜닝 템플릿 추가 (2026-12-26)** — `templates/omlx/settings.template.json` · `model_settings.template.json`(개인 키·경로·호스트 별칭 제거) · `scripts/apply_omlx_tuning.py` 안전 병합(기존 설정 `.bak-날짜` 백업 · 인증/모델 경로 보존) · `install.sh`/`verify.sh` 연결
  - **업스케일 적용 범위 문서화 (2026-12-26)** — `2xNomosUni_span_multijpg` 2배 업스케일: 영상(`LTX 2.5`·`LTX 2.3 10Eros`)은 생성 직후 기본 자동(`UPSCALE=1`, `512×768 → 1024×1536`) · 이미지 업스케일링은 화질 향상 요청 시 쓰는 추가(수동) 기능(`upscale_video`, 확장자로 영상·이미지 자동 분기)
  - **모델 표시명 `{{AI_NAME}}` (v3 접미사 제거, 2026-12-26)** — 모델 드롭다운·함수 표시명(`name`·`manifest.title`·Pipe `title`)에서 `v3`를 떼어 `{{AI_NAME}}`만 표시. 내부 ID `smart_router_v3` · `smart_router_v3_pipe.py` 파일명 · 고정 설명 줄 `Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B` 는 그대로
  - **성인 고정 표현 도구 코드 자동 적용 · `video_gen` 노출 안전망 (2026-12-26 19:15~19:35)** — 시스템 프롬프트에서 성인 고정 표현 절 제거(라이브 6,512자 · MD5 `96bda404…`) · `image_gen_qwen` **28,222자** · `image_edit` **41,859자**(성인 판정 우선순위·얼굴 홍조 코드 자동 적용·반환/로그 정제) · `image_gen`(Z-Image) 8,600자(`__messages__`만 추가) · `video_gen` **46,090자**·specs 11,682자(실사 강한 노출 신호 → `portrait_nsfw` 자동 분기 · anime 우선)
  - **스마트 라우터 `v3.2.10` · 이미지 도구 긍정 범위 문구 (2026-12-26)** — v3.2.9 한중일 객관식 Glimmer 라우팅(`cjk_mc_heuristic`) 롤백(한중일 객관식도 QURI 유지) · `select_target_safe`·`quri_v3_proxy.py` 가 `max_tokens`(또는 `max_completion_tokens`)·`has_tools` 전달 · `image_gen_qwen`·`image_edit` 성인 고정 표현 문구: `Qwen-only / never apply it to Z-Image` → `Apply this expression when using this tool for adult/exposed prompts`(템플릿·`owui_seed.json` specs)
  - **스마트 라우터 `v3.2.8` · 최신 `video_gen` (2026-12-26)** — `v3.2.4~v3.2.8`: Glimmer 답변 예약 튜닝(작은 구간 `max_tokens≤128` 답변 예약 **32** 복원 = 생각 96 + 답 32, 그 외 `max(32, max_tokens//4)` 유지, 큰 상한 `budget 4096` 캡 유지 · QURI 경로·영문 수학 신호 무변경) · `video_gen` 최신판: anime/2D 신호로 `anime` 자동 라우팅(명시 `portrait_nsfw` 유지) · 빈 `prompt` 는 맥락 기반 기본 프롬프트로 자동 확장 · `anime` 첨부 캐릭터 특징 명시(자세/손발/몸 위치 문장 제거) · `owui_seed.json` `generate_video` specs 동기화(`prompt` required 해제)
  - **스마트 라우터 `v3.2.3` 기본 규칙 (2026-12-26)** — 수학 + 5영역(논리 퍼즐·과학/통계·계약 충돌·시스템 설계·다중 제약 최적화) 깊은 추론 라우팅 + 영문 수학 문장제 신호(probability·percent·ratio 등, 강한 질문/숫자 2개 이상 결합 시) 추가 · Glimmer 응답 `finish_reason`(length 포함) SSE 전달 · `thinking_budget 4,096` · `temp 1.0` · `max_tokens 6,144` · 응답 `content` 가 없으면 300초 중단/폴백 또는 안내 · QURI thinking 은 동적 배분(`reserve=min(max(max_tokens//4,128),1024)`, `budget=min(4096,max_tokens-reserve)`, `budget<384` 면 OFF) v3.2.1 규칙으로 롤백(답 먼저 지시 제거 · max_tokens 무변경) · Open WebUI `<attached_files>` 메타데이터를 점수화 전에 제거 · 영상 첨부/영상 이어붙이기 작업은 QURI 로 라우팅
  - **LCB 50 실측 신기록 (`v3.2.0` 기준, 2026-12-26)** — **`49/50 (98.0%) · 37분 58초`** (기존 v3 `48/50 · 38분 44초` 대비 `+1문제 · −46.2초`, `abc337_e` 신규 통과, 잘림·폴백·오류 0 · 전 64콜 `temp 1.0` · `max_tokens 6,144` · `thinking_budget 4,096`)
  - **라우터 프록시 · 벤치 저장 · 영상 이어붙이기 (2026-12-26)** — OpenAI 호환 라우터 프록시(`127.0.0.1:8010` · `/v1/models` `quri-v3` 1개 · `templates/quri_v3_proxy.py` + `com.quri.quri-v3-proxy.plist.template`) · oMLX 벤치 결과 저장 스크립트(`templates/save_bench_results.py` · `벤치결과저장.command`) · `generate_video` 업로드 영상 이어붙이기(마지막 프레임 추출 → 연속 생성 → `*-continued.mp4` concat · 가로 `768×512`)와 `10Eros`/`anime` 프롬프트 구체화(`general` 미적용) · `run_ltx_10eros.sh` 해부학·성별 혼선 방지 네거티브 12개 · `glimmer_router_filter` v1.0.1 레거시 필터 비활성(`is_active=0` · `valves.enabled=false`, 단일 라우팅) · oMLX 순수 튜닝 템플릿(`templates/omlx/` · `scripts/apply_omlx_tuning.py` 안전 병합)은 위 2026-12-26 항목
  - **하네스 v1.6.3 · 압축 프롬프트 · 가이드 · 비전 반환 (2026-12-26 맥미니 배포팩 추가 병합)** — `cua_image_window` **v1.6.3**: TURN-BRAKE 연속 오류 하드 3회 · 셸 25 · 전체 32, 주입 전 원본 메시지로 판정(반복 감지 복구), 반복은 정확 일치만(유사도 제거), timeout 설정값 오탐 방지(exit_code 우선), 브레이커 예외 시 fail-closed 도구 잠금, 턴 호출 로그 `~/qwen-workspace/turn-call-log.jsonl`(도구 이름·횟수만) · 시스템 프롬프트 **압축본**(2장 권한·보안 통합본 + 4장 560자 도구 선택 요약 + 이전 영상 확인 규칙, 도메인 규칙은 도구 설명·가이드로 이동) · **`guides/` 4종**(remote-gui · browser · droidpod · heavy-apps, 읽기 전용 도메인 가이드) · **`droidpod_batch.py`**(휴대폰 DroidPod MCP 배치 헬퍼 · 전송 기록 `--record-pending`/`--record-sent` 로 중복 전송 차단 · 주소·토큰은 플레이스홀더/환경변수) · **`image_show.py`** 결과에 비전 입력(축소 JPEG data URI) 함께 반환 · `run_ltx_25.sh` `LTX_LORA`/`LTX_LORA_STRENGTH` 지원(anime LoRA) · `owui_seed.json` 도구 설명 11곳 슬림화(가이드·출처·권한 안내 추가) + `cua_image_window` 메타 1.6.3
  - `cua_image_window` **v1.6.2** — 2단계 턴 서킷 브레이커 `[TURN-BRAKE]` Soft→Hard · `~/.open-webui/uploads` 전체 나열 차단 `SCOPE_VIOLATION` · 도구 출력 3,000자 초과 Head/Tail 다이제스트 · provider_batch 언랩·UI 트리 슬림
  - `koharu_translate` **v1.0.3** — Koharu 0.128.0 만화 번역 래퍼: oMLX 전체 언로드 → detect·OCR·inpaint → Glimmer 번역 → PNG → 재로드 · 0블록 해시 캐시 `no_text_cache.json` + `koharu_job.py`·`koharu_mcp.py`·`koharu_config.toml`(→ `~/.koharu/config.toml`)
  - `personal_search` — `search_personal_files` 개인 파일·메모 통합 검색 v1.1.0 · 차단 경로 제외 · 루트별 TCC 타임아웃
  - **메모리 3계층** — `memory/pinned_rules.yaml`(Tier1 불변 규칙 템플릿 444 · sha256 · `.tier1_golden` 자동 생성) + `memory-consolidation/consolidate_memory.py`(Tier2 스냅샷·Tier1 해시 가드)
  - 시스템 프롬프트 규칙 추가(만화 번역·개인 파일 검색·무거운 로컬 앱 래퍼·메신저 대리 발화 `[{{AI_NAME}}]` 접두) · oMLX **0.8.9**
- **7판 개편 (`v2026.12.25`)** — 옛 권한 3단계 프리셋(`1=6개 / 2=14개 / 3=16개`)을 없애고 **2단계 설치**(기본 코어 10 + 선택 확장 6 체크리스트)로 개편 · 모델 고정 설명 줄 · 상태창 안내 · `설치시작.command` 5번 메뉴 모델 다운로드 보조·`install.sh` 연동 · `qwen-omni-q8` 자동 조립 · `qwen-2.1-turbo-q8` mflux-save 수정 · 공개 HF LoRA 3종 자동 다운로드
- **6판** — 도구 14/14 완전체(`내장 12 + 로컬 서버 2`, 외부 PC 원격 제어 도구 제외) · `cua_image_window` v1.5.6 · `smart_router_v3` v3.1.3 · 모델 숨김(드롭다운에 `{{AI_NAME}}` 1개만 표시) · 이미지 언로드 수정 · `ui.collapseIntermediateSteps=true` 반영
- **v1.5.6 · v3.1.3 반영** — `cua_image_window` Filter v1.5.6(메신저 `pbcopy`→⌘V 규칙에 **`modifiers:["cmd"]` 복수형 배열 명시**(단수 `modifier`는 무시되어 한글 'ㅍ'만 찍힘) · 이미지 `osascript … «class PNGf»` 클립보드→⌘V 줄 추가 · 권한 없는 `System Events keystroke` 대안 문구 제거 · 기존 루프/CRD/SSH 가드 유지) · `image_edit`·`image_gen_qwen` **oMLX 언로드 버그 수정**(`/api/status.loaded_models` 기준으로 실제 로드 모델 전체 언로드 · `models_loading` 0 재조회 확인 · 실패 시 fail-closed로 mflux 미시작) · `smart_router_v3` Pipe v3.1.3(`_run_task` 진입부 `~/images/.image-edit.lock` non-blocking flock 가드 · 로드된 모델이 없으면 스킵) · LTX 2종이 공통 헬퍼 `~/images/unload_omlx_all.sh`(755)를 호출(실패 시 LTX 중단) · Open WebUI 사용자 설정 `ui.collapseIntermediateSteps=true`(중간 단계 접기) 시드 추가
- **v1.5.4 · v3.1.2 반영** — `cua_image_window` Filter v1.5.4(대형 cua-driver 도구 스키마 설명 압축 `_compress_heavy_tool_schemas` · 인용구 마스킹 · 4상태 의도 판별 `[READ-ONLY-GUARD]`/`[NO-SEND-GUARD]` · UI 트리 슬라이딩 윈도우/경량화 · `WINDOW_STATE_BOUNDARY_SENTENCE` · `SSH_PREFLIGHT_NO_BYPASS_RULE`) · 압축된 시스템 프롬프트 · `smart_router_v3` Pipe v3.1.2(compaction 요약 QURI 고정 · Holo2 선제 `/unload` timeout 2.0s · `[USER-INTENT-LOCK]` 점수 제외) · `chat.tool_search.always_loaded` 12개(3단계: 읽기 GUI `tool_list_windows_post`·`tool_get_window_state_post` + `tool_read_file_post`·`tool_list_directory_post` + `find_ui_coord` 포함, 쓰기 GUI 11개는 `deferred` 유지 · 1단계 5개 · 2단계 7개) · `chat.tool_search.defer_threshold` 350 · `tools.output_max_chars` 12000 · `chat.context_compaction` 26000 tokens / 20% · `ask_glimmer`·`find_ui_coord` 압축 스키마

전체 변경 이력: **[CHANGELOG.md](CHANGELOG.md)**

### 라이선스 · 배포 주의

- 모델 가중치는 이 팩에 포함되지 않으며, 각 Hugging Face 저장소의 라이선스·이용약관을 따릅니다. 일부 커뮤니티 변환본은 라이선스가 다를 수 있으니 다운로드 전에 원본 저장소를 확인하세요.
- `MODELS_GUIDE.md` 의 저장소 ID는 참고용이며, 파일 구성이 정확히 일치하지 않을 수 있습니다. `check_models.py` 로 최소 크기·핵심 파일을 확인하세요.
- 이 팩 자체를 공유할 때는 `SHA256SUMS.txt` 를 함께 전달하고, 공유 전에 `secret_and_privacy_scan.sh` 를 다시 돌리세요.

</details>
