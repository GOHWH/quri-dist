# CHANGELOG — Quri Local AI Stack

`quri-dist` 배포팩이 다루는 로컬 AI 스택(**Quri: Open WebUI + oMLX + MLX 모델**)이 어떻게 바뀌어 왔는지 **시간순**으로 정리한 공개용 변경 이력입니다.
내부 운영 메모(공유 메모)와 작업 기록에서 사적 내용·계정·경로·비밀값을 모두 걷어내고 기술적 변화만 남겼습니다. 버전 번호는 각 구성 요소(Filter · Pipe · 도구)의 자체 버전입니다.

---

## 2026-12-16 (수) — Apple Silicon 맥미니 도착, 첫 로컬 스택

- Apple Silicon **Mac mini (M6 · 32GB)** 에 로컬 LLM 스택 구축 시작.
- **oMLX** 백엔드 + MLX 4-bit 모델 **Qwen4 35B A3B**(Splash 4-bit) + **DFlash2** 드래프터 세팅.
- **Open WebUI 0.14.0** 을 oMLX(`127.0.0.1:8000`)에 연결하고 `:3000` 서비스 + Tailnet Serve로 모바일 접속 경로 구성.
- 첫 페르소나 · 지식 · 기억(account memory) 세팅.

## 2026-12-17 ~ 12-18 — Open WebUI 정리

- Open WebUI 후속 질문·자동완성·프롬프트 제안 끔.
- 이미지 도구 방향을 **Qwen-Image-2.1** 계열로 확정.
- 프롬프트 · 기억 다이어트: 기억 14개 → 7개, 호칭 · 말투 규칙 정리.

## 2026-12-21 (월) — 이름 'Quri', 도구 개방, 설치팩 구상 시작

- 로컬 AI 이름을 **Quri(큐리)** 로 확정.
- **Supertonic TTS** `F1` 설정: `speed 1.04`, `pitch_ratio 1.09`, `total_steps 10`, `silence_duration 0.28`.
- '중요한 결정은 먼저 묻기' 기준 도입, `run_shell` 개방(감사 로그 `qwen-emergency.log`).
- 이미지 생성 · 편집 도구의 프롬프트 · 경계 규칙 개선.
- **복원/배포 설치팩 컨셉** 정리:
  - 권한 3단계(1 최소 / 2 중간 추천 / 3 파워), 공통 하드 차단선(sudo · 디스크 파괴 · 자격증명 접근).
  - 설치 시 호칭 · 사용자 입력을 받고, 개인 정보 · 토큰 · 채팅 기록은 팩에서 제외.
  - 화면 기록 · 손쉬운 사용 권한 · Tailnet 첫 등록은 보안상 복제하지 않고 마법사에서 승인.

## 2026-12-22 (화) — 외장 SSD와 서브 모델

- **oMLX 설정 정리**
  - `temperature` 0.75 → **0.4** 로 Open WebUI 값과 통일.
  - `hide_helper_models: true` — DFlash2 드래프터를 `/v1/models` 목록에서 숨김(기능은 유지).
  - `idle_timeout_seconds: 900 → null`(유휴 언로드 해제).
  - `~/.omlx/cache` KV 디스크 캐시 34GB 비움.
- **과추론 테스트 결론**: `reasoning_effort` · `presence_penalty` · `repetition_penalty` 조정은 효과 없음 → `thinking_budget 4096` 컷 상시 적용, 강화 프롬프트 제거.
- **1TB 외장 SSD(AI_SSD)** 세팅 · 모델 다운로드(총 ~96GB)
  - `Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit` (19.54GB, 1M 컨텍스트 · 비전 타워 포함)
  - `Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit` 드래프터 (1.71GB)
  - `LTX-2.3-10Eros-MLX-q8` (66.90GB) · `gemma-3-12b-it-4bit` 텍스트 인코더 (8.07GB) · `ltx-2-mlx 0.18.0`
  - ffmpeg / ffprobe 9.1 (macOS arm64 정적 빌드) 설치, `ltx-2-mlx-venv`(Python 3.11.18) 구성.
- **영상 래퍼 `run_ltx_10eros.sh`**: 768×512 · **5+4(9.04초)** · 예산 16GB 기본값.
- **야간 기억 정리** `consolidate_memory.py` — 매일 04:10 실행, DB 백업 → LLM 정리 → JSON 검증 → 트랜잭션 반영 → 벡터 재색인, 되돌리기 `restore_memory.py`.
- **Open WebUI 도구 안전 규칙**: 수정 전 DB 백업 → `compile()`+`import`+`class Tools` 선검사 → 저장 후 `is_active=1` 확인. 원클릭 복구 `recover_tools.sh --check/--apply`.
- 영상 길이 비율 실험: 4+4 → 5+3 → 5+5 → **5+4(9.04초)** 확정.

## 2026-12-23 (수) — 업스케일 · 안정화 · 1TB 이전 · GUI 가드 v1.0~v1.4.1

### 이미지 · 영상 도구
- **2배 업스케일러 비교**: realesrgan-ncnn-vulkan(anime/x4plus) vs Spandrel SPAN(2종) → **`2xNomosUni_span_multijpg.pth` + fp16 + batch 4 + bt709 + unsharp/noise** 채택, 기본 자동 2배 ON.
- 업스케일 파이프 직결(`upscale_pipe.py`): ffmpeg rawvideo 파이프 + MPS 추론 → 241프레임 **26.35초(108ms/f)**, 임시 PNG 0개, `.partial` → 원자적 rename.
- 이미지 · 영상 자동 분기: `upscale_image.sh`(이미지 0.2~0.8초) · `upscale_video.sh`(영상) · `video_gen.upscale_video()`.
- `video_gen` 생성 직후 자동 업스케일 기본 ON, 무질문 흐름.

### 글리머 1.5 + DFlash2
- `model_settings.json`: `dflash_enabled: true`, `dflash_draft_model`, `block_size 8`, 드래프트 재양자화 off.
- `ask_glimmer` 안전 구조: **QURI 언로드 → Glimmer 호출 → Glimmer 언로드 → QURI 재로드 확인**.
- 실전 스모크: **43.25초 · 21.6 tok/s · DFlash2 accept 73.6% · 스왑 Δ0**.
- `ask_glimmer` **`mode="code" | "consult"`** 추가 — `consult`는 `max_tokens 1536`, 4블록(`DIAGNOSIS`/`NEXT_STEPS`/`STOP_IF`/`UNKNOWN`), 좌표 금지, 쿨다운 120초.

### 도구 · 프롬프트 · 권한
- 도구 11개 일괄 안정화: 비동기 subprocess + 프로세스 그룹 kill, 공유 `flock`, 언로드 응답(`200/202/204/404`) 검증, `image_gen` 300초 캡, 웹/PDF/유튜브 본문 10,000자 캡, `to_thread` 적용.
- 프롬프트 정비: 모순 5건 국소 패치 **10,880 → 11,618자** → 압축본 **7,709자(-33.6%)** → 권한 동기화 8,219자 → GUI 규칙 추가로 ~10,754자.
- 자가수리 스크립트 `safe_patch.sh`: 원본 확인 → `.bak-YYYYMMDD-HHMMSS` → `.tmp` 수정 → venv Python `compile()`/스모크 → 원자적 `mv`, 실패 시 자동 롤백(7/7).
- 권한 개방: `~/.open-webui` · `webui.db` 자기 접근, `gui` `launchctl`, `run_shell` 타임아웃 30 → 120초 (비밀키 · sudo · diskutil · 홈 밖 rm 차단 유지, 차단 17/17).
- 매 턴 기억 프리로드 끔(`memories.system_context.enable false`).

### 라우팅 1차 실측 (LiveCodeBench 50문제 · seed 20261223)
- **v1 자발 라우팅**: `33/50 (66.0%)`, Hard 글리머 등판 5/5 vs 직접 3/10, 총 36분 36초.

### 1TB SSD 이전
- `Fanxiang S880` 1TB를 **APFS `AI_SSD`(931GiB)** 로 포맷, 623파일 **170.97GB** 검증 이전. 내장 여유 101GiB.

### 원격 GUI 안정화 — `cua_image_window` Filter v1.0.0 → v1.4.1
> 계기: 원격 GUI 조작 중 반복 툴콜 루프 + 비대한 프롬프트(38,516토큰)로 미닫힘 툴콜이 파서에서 버려져 빈 응답으로 멈춤.

- **v1.0.0** — 최신 스크린샷 2장만 유지, 이전 이미지는 `[이전 스크린샷 생략됨]`으로 치환 (`16/16`).
- **v1.1.0** — `[LOOP-GUARD]`: 동일 호출 2회 + `effect not verified`/동일 `ui_tree_revision` + 이미지 해시 동일 시 경고 주입 (`22/22`).
- **v1.2.0** — `[CRD-SHORTCUT-GUARD]`: 원격 데스크톱 창 `(pid, window_id)` 판별 후 수정자 단축키 1회차 즉시 경고 (`34/34`).
- **v1.3.0** — 셸 루프 차단판.
- **v1.4.0** — `glimmer_bridge.py` 서버 직접 자문 · `[SSH-PREFLIGHT]` · `[GLIMMER-CONSULT]` · `[HARD-STOP]`(tools 제거 + `tool_choice=none`), 91회 SSH 루프 재현에서 2회 경고 → 3회 DRY-RUN → 4회 HARD-STOP, 정상 10단계 오탐 0건 (`105/105`).
- **v1.4.1** — 파일명 숫자 정규화(`…2/3/4.log → …<N>.log`) · `SequenceMatcher >= 0.80` 유사도 판정 (`62/62`).
- `safe_restart_openwebui.sh`: 진행 중 채팅(`done=0`) 있으면 거부 + **5W1H 재시작 알림**(`--who/--where/--what/--how/--why/--reason`).
- LTX 2.5(q8) 자동 분기: `512×768` · **5+4(9.04초)** · 랜덤 시드 · 첫 실측 5초 2분27초 / 9초 5분34초.

## 2026-12-24 (목) — 라우팅 v1→v3 · Holo2 · 가드 v1.5.x · 컨텍스트 최적화 · 3종 팩

### Holo2-4B-4bit UI grounding
- `Holo2-4B-4bit` (3.1GB, 1080p 피크 4.4GB, ScreenSpot-Pro 57.2%) → `holo2_worker.py` + launchd, `127.0.0.1:8766`, **Idle TTL 60초** 자동 언로드.
- 도구 **`find_ui_coord`** 로 연동(`toolIds` 15), 모델 전환 때 Holo2 선제 `/unload` 훅 6곳.
- GT bbox **8/9**, 콜드 6.7~8.5초 / 워밍 3.3~3.9초.

### 스마트 라우팅 v1 → v2 → v3 (LiveCodeBench 50문제)
| 단계 | 방식 | 성적 | 시간 |
|---|---|---|---|
| v1 | 자발 라우팅(모델이 `ask_glimmer` 호출) | 33/50 (66.0%) | 36분 36초 |
| v2 | default-to-Glimmer + `glimmer_router` Filter (결정론적) | 47/50 (94.0%), 보정 48/50 (96.0%) | 1시간 34분 05초 |
| **v3** | **`smart_router_v3` Pipe** (sticky TTL 180초 · 180.9초 워치독 자동 복귀) | **48/50 (96.0%)**, 스왑 1회 | **38분 44초 (-58.8%)** |

- v2: `glimmer_router` Filter(일상 17 · 비전 8 오탐 0, 코딩 14 누락 0), `code` 모드 `temp 0.25` · `max_tokens 12288` · `reasoning_effort low` · `timeout 600초`.
- v3: `select_target_safe`(비전·도구·실행·일상 → Qwen4, 코딩·알고리즘 → Glimmer가 최종 응답까지 직접), `sanitize_messages_for_glimmer`, `__task__`(제목·태그)는 무스왑.
- **v3.1.1** — compaction `30,000 → 26,000`, Holo2 선제 `/unload`, 라우터 점수화 시 `[USER-INTENT-LOCK]` strip, 압축 요약은 항상 Quri 고정 → **swap 3,311MB → 2,780MB**, 오라우팅 0건.
- **v3.1.2** — Holo2 선제 `/unload` 타임아웃 `0.8 → 2.0초`.
- **v3.1.3** — `__task__`가 이미지 생성 락(`.image-edit.lock`) 중 Quri를 재로드하지 않도록 `flock` 스킵.
- UI 표시명 **`{{AI_NAME}} v3`**(= `smart_router_v3`), 설명 `Quri v3 - Qwen4 35B A3B + Muse Glimmer1.5 30B`.

### `cua_image_window` Filter v1.5.0 → v1.5.6
- **v1.5.0** — UI 접근성 트리 슬라이딩 윈도우 · 1요소 1줄 경량화 · `[USER-INTENT-LOCK]` tail 고정 · `tools.output_max_chars 12,000` · compaction 21,500/14% (`58/58`). GUI 읽기 재현 646초 → 132.2초, prefix cache 21.4 → 80.5%.
- **v1.5.1** — 의도 판별(`intent_guard`): 6종 인용구 120자 비탐욕 마스킹 `[QUOTED]`, 부정 분리(`_NEG_*`), 4상태 **`READ_ONLY` / `DRAFT_ONLY` / `WRITE_ALLOWED` / `NEUTRAL`**, 짧은 승인 문맥(`_SHORT_CONFIRM_RE`), tail 주입 **`[READ-ONLY-GUARD]`** / **`[NO-SEND-GUARD]`** (`364/364`, 매트릭스 `17/17`, prefix-cache 불변식 `66/66`).
- **v1.5.2** — `get_window_state` 도구 설명 끝에 `WINDOW_STATE_BOUNDARY_SENTENCE` 멱등 추가. `always_loaded` 8→10 승격 시도 → 비GUI 미션에서 원격 GUI 오호출 3건 → 기준 미달로 8 원복(필터 문구는 유지). GUI E2E 29.7초.
- **v1.5.3** — `[SSH-PREFLIGHT]` TCP 22 실패(timeout/refused/unreachable) 시 tail에만 "원격 GUI/데스크톱 도구로 우회하지 말고 즉시 보고" 규칙 주입. `always_loaded` 8→10 재승격 (`407/407`). 비GUI 미션 GUI/CRD 0건.
- **v1.5.4** — 4대 도구 스키마 설명 압축: `tool_get_window_state_post` 10,443→3,605자, `tool_list_windows_post` 1,911→903, `ask_glimmer` 1,824→1,248, `find_ui_coord` 1,497→1,154 (`428/428`).
- **v1.5.5** — 메신저 긴 한글·여러 줄이 `type_text`에서 씹히는 문제 → **`pbcopy → ⌘V`** 가드 `[MESSENGER-PASTE-GUARD]` (`461/461`).
- **v1.5.6** — `modifiers:["cmd"]` 복수형 배열 명시(단수 `modifier`는 무시됨) · 이미지 클립보드 `osascript … «class PNGf»` → `⌘V` · 권한 오류 `-1719` 대안 문구 제거.

### 컨텍스트 최적화 (4단계)
- 첫 턴 고정 prompt **13,524 → 9,386 tok (-30.6%)**, 실대화 여유 **7,976 → 20,614 (2.58×)**.
- `max_context_window 49,152`(Qwen4 per-model override), KV **bf16**, `max_concurrent_requests 2`, compaction **26,000 / 20%**, `defer_threshold 350`, `always_loaded 12개`, `tools.output_max_chars 12,000`.

### 언로드 · 모델 숨김
- `image_edit` · `image_gen_qwen` 언로드 버그 수정: `/api/status` `loaded_models` 기준으로 실제 로드 모델 전체 언로드(fail-closed), LTX 2종 공통 헬퍼 `unload_omlx_all.sh`(755).
- 모델 목록에서 **`{{AI_NAME}} v3` 1개만 표시**, 나머지 14개는 삭제 없이 `is_active=0` + `meta.hidden=true` 로 숨김. `ui.default_models="smart_router_v3"`.
- `ui.collapseIntermediateSteps=true` 시드 추가.

### 3종 팩 체계 확정
- **개인 경량팩** — 라이브 DB 스냅샷 · 코드 · 설정(~13MB), 모델 미포함, 비공개 보관.
- **개인 복원팩** — 오프라인 원버튼 풀복원(245.76 GiB): `core`(21.8 MiB) + `data part00~04` + `복원시작.command`(755) + `MANIFEST.json` + `SHA256SUMS.txt`. 격리 검증 48/48 PASS.
- **배포팩(`quri-dist`)** — 타인용 초경량 설치팩(~250KB). 모델 미포함 · `MODELS_GUIDE.md` 로 안내 · 개인정보/실키 0건 · 깨끗한 시드 DB · 3단계 권한 · `install.sh` · `설치시작.command` · `verify.sh` · `secret_and_privacy_scan.sh`.
  - 판본 진행: 초판 `81,060 B` → `설치시작.command` 포함 `83,222 B` → 도구 14/14 완전체 `168,833 B` → v1.5.3 `182,432 B` → v3.1.2 `188,694 B` → 모델 숨김 `191,751 B` → **6판 `quri-dist-20261224`(201,925 B · v1.5.6 · v3.1.3 · 모델 숨김 · 언로드 수정)**.
  - 외부 PC 원격 제어 도구는 배포팩에서 **제외(0건)**.

## 2026-12-25 (금) — 하네스 v1.6.x · Koharu 번역 · 메모리 3계층 · personal_search · 배포팩 7판

### 창작 도구 정리
- 이미지 · 영상 도구(~17.3GB) 외장 SSD 이전, 심볼릭 링크 정리. 내장 여유 48→65Gi.
- DFlash2 vs DFLASH3-NB 벤치 → **DFlash2 유지**, Cua Driver 0.85.0 호환성 점검 후 **0.73.7 유지**.

### `koharu_translate` 도구 — Koharu 0.128.0 만화 번역 (v1.0.0 → v1.0.3)
- **v1.0.0** — Koharu 0.128.0 → oMLX Glimmer 1.5 30B OpenAI 호환(`base_url http://127.0.0.1:8000/v1`, `context_window 32768`, `reasoning low`). 래퍼 `koharu_job.py` + `koharu_mcp.py`: 락(`.koharu.lock`) → **oMLX 전체 언로드 → detect · recognize · inpaint → translate → PNG → 종료 → Glimmer 언로드 · Qwen4 재로드**. 설정 `koharu_config.toml`, 빈 스키마 `koharu_no_text_cache.json`.
- 실전 보강: 첨부 이미지 자동 해석(`_candidates` · DB `chat_message.files` 읽기 전용 fallback · image_url/data URL), `BLOCK_ZERO_NOTICE`(0블록 시 uploads 탐색·재시도 금지, 내부 페이지 재업로드 요청), Koharu 재기동 1회 자동.
- 중복 이미지 수정: 반환문에 "자동 첨부됨 — `show_image` 재호출·Markdown 링크 금지" 명시(`AUTO-ATTACHES` · `DISPLAY RULE`), docstring · specs 반영.
- **v1.0.1** — 0블록 반환에 `[TOOL-ENVELOPE] {"status":"empty_result","error_code":"NO_TEXT_BLOCKS","retryable":false,"forbidden_actions":["search_uploads_dir","retry_same_image"],"next_hint":"STOP_AND_ASK_USER"}`.
- **v1.0.2** — 0블록 PNG 첨부 금지 + `no_text_cache.json`(sha256 · 24h · 200건) 로 같은 이미지 재호출 0초 차단.
- **v1.0.3** — `block_count` 누락·비정상(int 아님)은 캐시 미기록, 0블록 해시 캐시는 **단일 이미지 파일만**(폴더 · PDF · CBZ 안전 건너뜀).
- 시스템 프롬프트에 만화 번역 라우팅 규칙 추가(앱 GUI 금지 → `koharu_translate`, deferred 유지).

### `cua_image_window` Filter **v1.6.0 → v1.6.2** (극한 하네스)
- **v1.6.0**
  - **2단계 턴 서킷 브레이커 `[TURN-BRAKE]`** — Soft(유도 1회): terminal flag(`retryable:false` `[TOOL-ENVELOPE]`) · 연속 오류·빈결과 ≥2 · 동일/유사 호출 + 동일 결과 3회 · 턴 내 압축 ≥1 · shell ≥6 · total ≥10. Hard: terminal 후 재호출 · 연속 오류 ≥4 · 압축 ≥2 · `SCOPE_VIOLATION` 결과 · shell ≥10 · total ≥16 → `tool_choice=none` + `tools` 제거 + `metadata['tools']` callable을 `_harness_halted_stub`으로 교체(실제 도구 미실행).
  - **경로 스코프 차단(실행 전)** — `metadata['tools']` callable 래핑으로 `run_shell`/`list_directory`/`read_file`/`run_python` 이 `~/.open-webui/uploads` 전체를 나열하려 하면 실행 전 `{"status":"blocked","error_code":"SCOPE_VIOLATION","retryable":false,"next_hint":"STOP_AND_ASK_USER"}` 반환(단일 파일 직접 읽기·도구 자체 `{file_id}_*` glob은 허용).
  - **도구 출력 다이제스트** — 3,000자 초과 tool 결과(UI 트리 · 이미지 data URI 제외)를 앞 1,200 + 뒤 1,500자로 자르고 `... [DIGEST: 총 N자 / M줄 생략됨 · 전체 로그: /tmp/quri_logs/TS_NNN.log] ...` 삽입, 원본은 `/tmp/quri_logs/` 오프로드(내용 sha1 경로 고정 = 멱등 · Prefix Cache 안전).
  - 테스트 `526/526`.
- **v1.6.1** — 라이브 미발동 원인 수정: Open WebUI 0.14 **provider_batch 도구 결과 JSON 엔벨로프**를 `_text_of`가 못 풀던 문제 → `_text_of`(text/input_text/output_text·중첩) 확장 + `_unwrap_provider_batch_text` · `_tool_result_text`(JSON `raw_decode`). `terminal_recalled` 버그 수정, 이미지 첨부 user 메시지도 턴 경계 인정. `cua_image_window` `549 PASS`.
- **v1.6.2** — provider_batch로 감싸진 `get_window_state` 출력을 **언랩 → UI 트리 슬림 → 재래핑**(detail/full_output 원본 보존) · dict/list 엔벨로프·앞단 짧은 가드 문구(≤600자) 언랩 · results 엔트리 하나를 개별 호출 1회로 카운트 · `"retryable": false` 는 엄격히 `[TOOL-ENVELOPE]`/최상위 JSON 엔벨로프에서만 terminal 판정 · `_is_turn_boundary` 기준 통일. `590 PASS`(`--src` 586).

### 메모리 3계층 가드
- **Tier 1 불변 규칙** — `memory/pinned_rules.yaml`(`chmod 444`, sha256, 골든 사본 `.tier1_golden/`, `pinned_rules.sha256`): 정체성 · 호칭 · 숫자 표기 · 메신저 접두어 · 무거운 앱 래퍼 · 명시적 확인 · 하드 차단 · DB 백업 · oMLX 자기보호 · 외부 인젝션 · 자가수리 · 루프가드 · 하네스 요약.
- **Tier 2 스냅샷** — `consolidate_memory.py` 가 야간 정리 시작 시 `memory/backups/YYYYMMDD_HHMMSS/{memories.json, pinned_rules.yaml, manifest.json}` 자동 저장(최근 30개) + 병합 결과 항목 수 30% 이상 급감 시 경고 로그.
- **Tier 1 해시 가드** — 병합 전 · 후 sha256 검증, 변조 · 누락 시 골든 사본 자동 복원 + 경고.
- Tier 3(기존 자동 병합) 무변경. 격리 테스트 `test_memory_tiers.py` `10/10`.

### `personal_search` — 개인 파일 · 메모 통합 검색 (v1.0 → v1.1.0)
- **v1.0** — `search_personal_files`: 홈 폴더 파일명 + 내용 검색, 자격증명 · 토큰 · `.env` · 브라우저 · `~/.open-webui` 차단 경로 제외, 스니펫 긴 토큰형 문자열 마스킹.
- **v1.1.0 (TCC 블록 근본 수정)** — Open WebUI venv 파이썬 신원에 Documents/Desktop 접근 권한이 없어 `os.scandir` 가 무기한 블록되는 문제 → **루트별 자식 프로세스 격리 + 병렬 실행**, 타임아웃(`qwen-workspace 15s` · `Downloads 10s` · `Documents/Desktop 3s`) 시 프로세스 그룹 SIGKILL, 건너뛴 루트는 결과에 ⚠ 표시. 도구가 임시 파일로 로드되는 점을 감안한 `__file__` 폴백(`~/owui_shared`). 권한 대기 문구일 때 사용자에게 권한 팝업 허용 요청 규칙 추가.

### **배포팩 7판** (`quri-dist-20261225`)
- 구성: 내장 Python 도구 **14개** + 로컬 MCP 서버 **2개**(`server:cua-driver` · `server:qwen-local-tools`) = **도구 16/16 완전체**.
- 반영 버전: `cua_image_window` **v1.6.2** · `koharu_translate` **v1.0.3** · `personal_search` **v1.1.0** · 메모리 3계층 템플릿 · `smart_router_v3` **v3.1.3** · `oMLX 0.8.9` 안내 · 모델 숨김(`{{AI_NAME}} v3` 1개 표시).
- 검증: `verify.sh --pack-only` **103/103** · `SHA256SUMS.txt` **52/52** · bash -n 11/11 · Python compile 28/28 · 렌더 DRY-RUN 40개 치환 OK · 권한 1·2·3단계 모의 159/159 PASS · 빈 DB 모의 PASS · 개인정보·비밀값 스캔 **0건**(54파일).
- 파일 수 54개, 압축(`quri-dist-20261225.tar.gz`) 252,822 B, SHA-256 `a8733e148c4d53066bbef15fd1b2d7e5e503b1c8efb4ef6404905ca36e8da7`.

### **배포팩 7판 개편** — 2단계 설치(기본 코어 10 + 선택 확장 6) · 고정 모델 설명 줄 · 상태창 안내
- 옛 권한 3단계 프리셋(`1=6개 / 2=14개 / 3=16개`)을 없애고 **2단계 설치**로 개편.
  - **1단계 · 기본 코어 10개 (항상 ON · 맥 내장 SSD 256GB에서도 가능)**: `ask_glimmer` / `web_tools` `info_tools` `mac_status` `doc_media_tools` `image_show` / `find_ui_coord` `personal_search` `server:cua-driver` `server:qwen-local-tools`. 로컬 MCP 서버 2개도 기본 코어로 항상 활성(`enable=true`).
  - **2단계 · 선택 확장 6개 (설명·체크리스트 · 기본 OFF)**: 1 `image_gen`(Z-Image · 추가 모델 필요) · 2 `image_edit`(Qwen 이미지 편집 · 추가 모델 필요) · 3 `image_gen_qwen`(Qwen 이미지 생성 · 추가 모델 필요) · 4 `video_gen`(LTX 영상 + 업스케일 · 외장 SSD 권장) · 5 `koharu_translate`(Koharu 0.128.0 만화 번역 · 별도 앱 + 캐시) · 6 `python_exec`(추가 모델 없음).
  - 마법사: 1단계 목록 표시 → 2단계 체크리스트(번호 콤마 입력 `1,4` · `all` · Enter=건너뛰기). CLI/설정 `--extras` / `EXTRAS` (`none` · `all` · ID · 번호 1~6).
  - `register_owui.py --extras`: 미선택 선택 확장은 등록만 하고 `is_active=0`, `always_loaded` 11개(기본 코어) + `python_exec` 선택 시 `run_python` 1개, 모델 `toolIds` = 10 + 선택 수.
  - 권한 문구는 `permission_core.md` 하나로 통일(`permission_tier_1/2/3.md` 제거) — 선택 확장 목록은 렌더링 시 반영.
  - `verify.sh` 는 `install.env` 의 `EXTRAS` 기준으로 기본 코어 10 + 선택 확장 수를 기대값으로 계산.
  - `설치시작.command` · `configs/install-config.sample.env` · `README.md` 를 2단계 설정에 맞게 갱신, 오래된 6판 잔여 문구(내장 12 · 도구 14개 · 꺼짐(8)) 정리.
- **모델 고정 설명 줄**: `{{AI_NAME}} v3`(`smart_router_v3`) 이름 아래 설명을 **`Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B`** 로 고정(`owui_seed.json` 모델·함수 meta).
- **로컬 AI 상태창 안내**: README 에 `mac_status` 가 읽는 `http://127.0.0.1:8003/api/status`(기본 `STATUS_PORT`, `QURI_STATUS_URL`) 설명, 상태 페이지 서버(`status_server.py`)는 이 팩에 따로 포함되지 않는다는 경계, 응답 JSON 구조, `tailscale serve --bg --https=8445 http://127.0.0.1:8003` 로 폰에서 보는 방법(제네릭 자리표시자만 사용 · Funnel 금지) 추가.
- `mac_status.py` 템플릿에 빠져 있던 `import os` 추가(`QURI_STATUS_URL` 환경변수 읽기).
- 검증: `verify.sh --pack-only` **101/101** · `SHA256SUMS.txt` **50/50** · bash -n 11/11 · py_compile 28/28 · 격리 모의 설치(빈 합성 DB) `--extras none` 10/16 · `image_gen,video_gen` 12/16 · `all` 16/16 · `1,4` 12/16 모두 verify **PASS=156 WARN=1 FAIL=0**(WARN=1 은 샌드박스 모델 미존재 경고) · 개인정보·비밀값 스캔 **0건**(54파일).
- 파일 수 52개, 압축(`quri-dist-20261225.tar.gz`) 250,625 B, SHA-256 `a78ea7aa1959f7f57e7595ec623604177073333066e5883902336f7a749b0abe` (tar 소유자 `root/wheel`).

### 배포팩 7판 개편 — `설치시작.command` 모델 다운로드 보조 메뉴 · `install.sh` 연동
- `설치시작.command` 메뉴에 `5` 모델 다운로드 보조 추가: ① 모델 목록·용량 보기(`--list`) ② 다운로드 명령 미리보기(`--dry-run`, 프리셋·저장 폴더 입력 · 기본 `~/models`) ③ 실제 다운로드(`--preset` · `--dest`). `hf` / `huggingface-cli` 가 없으면 설치 안내만 깨끗하게 출력하고 실패 처리하지 않음 · `[수동]` 모델 안내 유지 · `0` 뒤로가기. 기존 1~4 번호는 그대로.
- `scripts/install.sh`: `check_models.py` 에서 선택 프리셋 모델이 누락·불완전할 때
  - 대화형(`--apply` + tty): 그 자리에서 `download_models.sh` 실행 여부를 묻고 목록/미리보기/실제 다운로드를 고를 수 있으며, 실제 다운로드가 끝나면 `check_models.py` 를 다시 돌려 갱신된 결과로 심링크 등 다음 단계를 계속함. 다른 폴더에 받으면 검사·심링크 대상에 추가.
  - 비대화형(`--dry-run` · non-tty · `--non-interactive`/`--yes`): 멈추지 않고 실행 가능한 한 줄(`bash scripts/download_models.sh --preset <preset> --dest "<경로>"`)만 안내.
- 검증: `install.sh` 대화형(pty) — 누락 시 다운로드 프롬프트 표시 · 건너뛰기/목록/미리보기/미설치 안내/가짜 `hf` 로 실제 다운로드 후 재검사 동작 확인, 비대화형 `--dry-run` 안내 줄 출력 확인.
- `MODELS_GUIDE.md` · `download_models.sh`: `qwen-omni-q8` 은 `MANUAL` 유지 + 로컬 조립 절차 요약(원본 HF `chatrlabs/Qwen-Image-2.1-Uncensored-Omni` BF16 transformer + `qwen-2.1-turbo-q8` text encoder/VAE → 로컬 q8), `loras` 는 5개 구성(Civitai 2 · HF 3) 표와 약 2.0GB 안내(기존 1.78GB 는 병기). `check_models.py` 기준값(최소 파일 수·용량)은 그대로.
- 파일 수 52개, 압축(`quri-dist-20261225.tar.gz`) 254,884 B, SHA-256 `b6c219ed1d29962194f2ec2840baa4605aec43e98667a861fa7f945d63299ca2` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부와 동일).

### 배포팩 7판 개편 — qwen-omni-q8 자동 조립 · qwen-2.1-turbo-q8 mflux-save 수정 · 공개 HF LoRA 3종 자동 다운로드
- **`scripts/assemble_qwen_omni.sh` 신규** — `qwen-omni-q8` 로컬 q8 자동 조립(실측 원문 그대로 재현)
  - 입력: `qwen-2.1-turbo-q8`(mflux 0.24.0 q8 저장본)의 `processor`·`scheduler`·`text_encoder`·`vae`·`model_index.json` + HF `chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized` 의 `qwen-image-2.1-step90000-BF16/diffusion_pytorch_model.safetensors`(14,230,284,680 B · sha256 `97b3ad25796fc4b7d5e2572ffb3bd8560e3c343d79623e2711fabe9ebcf3cfe3`) 와 `config.json` — 정확히 파일 2개만(rev `d0d74a2c0c902631e0865fc589d8ee4a6d52231a`, 리포 전체 187GB 금지) 다운로드 후 크기·SHA-256 검증.
  - 임시 소스 basename `qwen-omni-src` 고정(심링크 4개 + `model_index.json` 복사 + transformer config·가중치 심링크) → `mflux-save --model "$SRC" --base-model qwen-image-2.1 --quantize 8 --path "<tmp>"` → `transformer/0..3.safetensors` + `model.safetensors.index.json` + `.safetensors` 10개 + `quantization_level "8"` 검증 → `mv` 로 원자적 교체 → 임시폴더(`qwen-omni-src`·`qwen-omni-dl`·`.qwen-omni-q8.tmp`) 정리(`trap`).
  - 옵션: `--model-dir`(기본 `~/models`) · `--turbo-dir` · `--dry-run`(명령만 출력) · `--skip-turbo` · `--yes`/`--non-interactive`. `mflux-save`·`hf` 는 PATH·`$(uv tool dir)/mflux/bin`·`~/.local/bin` 에서 탐색, 없으면 `uv tool install "mflux==0.24.0"` 안내 후 exit 0.
  - 이미 완성된 `qwen-omni-q8` 가 있으면 건너뜀(덮어쓰기 방지) · 불완전한 기존 폴더는 보존하고 중단 · HF 원본 raw(bf16) `qwen-2.1-turbo-q8` 폴더는 조립 불가로 판별해 재생성 안내 · turbo 가 없으면 먼저 `mflux-save --model qwen-image-2.1-turbo --quantize 8` 로 생성할지 확인(`--yes` 자동, HF 캐시 32.45GB 정리 안내) · 32GB 통합 메모리 주의 안내.
- **`qwen-2.1-turbo-q8` 수정(중요)** — `download_models.sh` 가 `Qwen/Qwen-Image-2.1-Turbo` raw 리포(32.45GB bf16)를 그대로 받아 조립 입력·런타임에 못 쓰던 문제를 고쳐, `mflux-save --model qwen-image-2.1-turbo --quantize 8 --path "<dest>/qwen-2.1-turbo-q8"` 로 q8 저장본을 생성하도록 변경(mflux==0.24.0 안내 · 없거나 `--dry-run` 이면 실행 예정 명령을 정확히 출력하고 넘어감 · 이미 있으면 건너뜀 · raw 폴더는 덮어쓰지 않고 안내).
- **공개 HF LoRA 3종 자동 다운로드(`download_models.sh`)** — 모두 `gated:false`, revision 고정, 리포 전체 금지 · 해당 root 파일 1개씩만 `--local-dir <dest>/loras/.download-tmp` 로 받은 뒤 크기·SHA-256 검증 후 `loras/` 에 저장(이미 있고 SHA-256 일치하면 스킵). Civitai 2종(`Z_Image_NSFW_Unlocked_V1.safetensors`·`Qwen_2.1_Unlocked_V1.safetensors`)은 계속 `[수동]` 안내.
  - `chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1` @ `a0a789472436e4b350472cbcff63d8731324d2b4` · `chatrlabs-omni-turbo-8step-fp32.safetensors` (671,148,320 B · `77e8863b…`) → 동일명
  - `Muapi/retro-90-s-anime-style-lora-ltx-2.3` @ `0bb5535189490cf15411d55febe80065518093fe` · `retro-90-s-anime-style-lora-ltx-2.3.safetensors` (705,198,960 B · `fd3e6a2c…`) → `retro-90s-anime-ltx23.safetensors`
  - `vrgamedevgirl84/LTX_2.3_Fantasy_Anime_Style_LoRa` @ `b4853b426fb37c7f4f0c28bf477c98a25aafeba3` · `Fantasy_Anime.safetensors` (352,679,880 B · `8e0d80a8…`) → `fantasy-anime-ltx23.safetensors`
- **`download_models.sh --preset full`** 가 `qwen-omni-q8` 에서 `assemble_qwen_omni.sh` 를 실제 호출(`--dry-run` 이면 조립 미리보기 그대로 출력) · `--list`/`--dry-run` 에 mflux·assemble·LoRA 3종 상세 표시.
- **`설치시작.command` 메뉴 5** 하위에 `4) qwen-omni-q8 자동 조립 (미리보기 / 실행)` 추가(하위 선택 [0-4] · 기존 1~3 그대로) · `설치시작.command`·`install.sh` 의 hf 탐지에 `$(uv tool dir)/mflux/bin/hf` 포함 · `install.sh` 안내 문구 갱신.
- `verify.sh` 필수 파일 목록에 `scripts/assemble_qwen_omni.sh` 추가 · `MODELS_GUIDE.md`(LoRA 3종 rev·파일명·크기·sha256·rename 표 · turbo raw 주의 · qwen-omni-q8 자동 조립 절차) · `README.md` · `CHANGELOG.md` 갱신.
- 검증: `verify.sh --pack-only` **104/104**(PASS=104 WARN=0 FAIL=0) · `SHA256SUMS.txt` **51/51** · `bash -n` 12/12 · `py_compile` 28/28 · 개인정보·비밀값 스캔 0 hits(파일 55개) · 가짜 `hf`·`mflux-save`·`shasum`·`stat` 스텁 격리 테스트 **25 checks PASS**(dry-run·LoRA 3종 정확 파일/rev/rename/skip/실패 처리·조립 원자적 교체·임시 정리·스킵·디렉터리 심링크 레이아웃·raw 판별·turbo 자동 생성·실패 정리) · `설치시작.command` 메뉴 5→4 pty PASS · 기존 `install.sh` 격리 모의 설치 4종 PASS=159 WARN=1 FAIL=0 · 남은 캐비앳: macOS 실기(mflux 0.24.0·실제 14.23GB) 실실행 미수행.
- 파일 수 53개, 압축(`quri-dist-20261225.tar.gz`) 266,845 B, SHA-256 `1df79fbefff0643258f63585a979b23c391bdd9bbbd8a2f0391f7d675533154f` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — oMLX 순수 튜닝 템플릿 추가 (2026-12-26)
- **`templates/omlx/settings.template.json` · `templates/omlx/model_settings.template.json` 신규** — 라이브 oMLX 설정에서 개인 키·경로·호스트 별칭을 걷어낸 순수 튜닝 템플릿.
  - `settings.template.json`: `auth`(API 키·시크릿·서브 키) · `model.model_dir`/`model_dirs` · `mcp.config_path` · `server.server_aliases` 제거, `huggingface.token` · `integrations.web_search_brave_api_key` · `tls.cert_file`/`key_file` · `logging.log_dir` · `cache.ssd_cache_dir` 비움.
  - 보존값: `sampling.max_context_window` **49152** · `memory`(`memory_guard_tier custom` · `memory_guard_custom_ceiling_gb 26.0` · `soft_threshold 0.95` · `hard_threshold 0.99`) · `scheduler`(`max_concurrent_requests 2` · `chunked_prefill true`) · `cache.*` · `integrations.splash_kv_format int8` · `splash_activations bf16` · `splash_ane_prefill true` · `splash_exact_cached_states false` · `model.hide_helper_models true` · `ui.language ko` · `idle_timeout.idle_timeout_seconds null`.
  - `model_settings.template.json`: Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit(`temperature 0.4` · `top_p 0.9` · `top_k 20` · `repetition_penalty 1.06` · `presence_penalty 0.2` · `thinking_budget_enabled true` · `thinking_budget_tokens 4096` · `dflash_enabled true` · `dflash_draft_model Qwen4-35B-A3B-Dflash2` · `max_context_window 49152` · `trust_remote_code true`) · Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit(`temperature 0.7` · `top_p 0.95` · `top_k 64` · `dflash_enabled true` · `dflash_draft_model Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit` · `dflash_block_size 8` · `dflash_draft_quant_enabled false` · `skip_vision_encoder true` · `trust_remote_code true`) · `text_encoder` · `gemma-3-12b-it-4bit` · `Holo2-4B-4bit`.
- **`scripts/apply_omlx_tuning.py` 신규 — 안전 병합**(DRY-RUN 기본 · `--apply` 반영 · `--omlx-dir`/`--quri-dir`)
  - `~/.omlx/settings.json` 이 있으면 **화이트리스트 튜닝 키만** 병합하고 변경 시 `settings.json.bak-YYYYMMDD-HHMMSS` 로 백업. `auth` · `model_dir(s)` · `mcp.config_path` · `server_aliases` · `cors_origins` · `host`/`port` · TLS·로그 경로 · 토큰 · 프록시 · `cache.ssd_cache_dir` 등은 보존.
  - `~/.omlx/settings.json` 이 없으면 **새로 만들지 않음** — oMLX.app 첫 실행 마법사(모델 폴더·포트·API 키)가 그대로 뜨도록 두고 템플릿을 `~/.quri/omlx/settings.template.json` 에 보관한 뒤, 첫 실행 후 재실행 안내. `model_settings.json` 은 없으면 템플릿으로 바로 생성, 있으면 모델별 튜닝 키만 병합하고 `is_pinned`·`is_default`·`is_hidden`·`is_favorite` 와 다른 모델·추가 키는 보존(백업 생성).
- **`install.sh`** 렌더링 뒤 `[oMLX] 권장 튜닝 템플릿 병합` 단계와 계획·완료 안내 추가 · **`verify.sh`** 필수 파일 목록 + `-- 1b. oMLX 튜닝 템플릿`(JSON·필수 튜닝값·금지 키/토큰) + 전체 모드 `-- 6b. oMLX 권장 튜닝 적용 상태 (참고)` 추가 · **README.md** 팩 구성·`--apply` 단계·oMLX 권장 설정 절 갱신.
- 검증: `secret_and_privacy_scan.sh` **0 hits**(파일 63개 · `auth`·개인어·경로 수동 grep 0건) · `SHA256SUMS.txt` **54/54** · `bash -n` 12/12 · `py_compile` 29/29 · `verify.sh --pack-only` **109/109** · 기존 설정 병합 테스트 **32/32 PASS**(인증·경로·별칭·토큰 보존 · 튜닝 반영 · `.bak-날짜` · 멱등) · `install.sh --dry-run/--apply`(temp HOME) 기존/새 환경 모두 PASS.
- 파일 수 61개(docs/demo 스크린샷 5포함 · 현재 `main` 스냅샷), 압축(`quri-dist-20261225.tar.gz`) 3,072,329 B, SHA-256 `5e4871cfcd5d2b86889f2137896e8ca566744a74d1e104ba89e9ee793b170439` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 2배 업스케일(`2xNomosUni`) 적용 범위 문서화 (2026-12-26)
- **`README.md` · `MODELS_GUIDE.md`** — 2배 업스케일(`2xNomosUni_span_multijpg`) 적용 범위를 도구 표(`video_gen` 설명 "LTX 영상 생성 + 2배 업스케일(기본 자동)") · 상세 안내 `영상·업스케일` · `MODELS_GUIDE.md` Full 프리셋 절에 명시.
  - **영상(`LTX 2.5` · `LTX 2.3 10Eros`)**: 생성 직후 **기본 자동 2배 업스케일**(`UPSCALE=1`, `512×768 → 1024×1536`).
  - **이미지 업스케일링(`image_gen` · `image_edit` · `image_gen_qwen` 이미지)**: 화질 향상을 요청할 때 쓰는 **추가(수동) 기능** — 도구 `upscale_video` 가 확장자로 영상·이미지를 자동 분기.
- 검증: `secret_and_privacy_scan.sh` **0 hits**(파일 63개) · `SHA256SUMS.txt` **54/54** · `verify.sh --pack-only` **PASS=109 WARN=0 FAIL=0**.
- 파일 수 61개, 압축(`quri-dist-20261225.tar.gz`) 3,072,707 B, SHA-256 `0dbf8e35b35d1bce3c615612268682f04ed279a678e7b019b009f3de13b93fd7` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 모델 표시명 `v3` 접미사 제거 (2026-12-26)
- **표시명 `{{AI_NAME}} v3` → `{{AI_NAME}}`** — 모델 드롭다운(`models.smart_router_v3.name`) · 함수 표시명(`functions.smart_router_v3.name` · `meta.manifest.title`) · Pipe 헤더 `title` 에서 `v3` 접미사를 떼어 치환된 AI 이름만 표시.
  - 유지: 내부 ID `smart_router_v3` · 파일명 `smart_router_v3_pipe.py` · 고정 설명 줄 `Quri v3 - Qwen4 35B A3B + Muse Glimmer 1.5 30B` · 일반 `{{AI_NAME}}` 치환(시스템 프롬프트 · 메신저 `[{{AI_NAME}}]` · 숨김 raw 모델 행 이름 등).
  - `install.sh` 계획 출력의 모델 표시 문구는 실제 `$AI_NAME` 값으로 출력 · `verify.sh` · `register_owui.py` · `README.md` · `VERIFY_REPORT.txt` 표기 갱신.
- 검증: `secret_and_privacy_scan.sh` **0 hits**(파일 63개) · `SHA256SUMS.txt` **54/54** · `verify.sh --pack-only` **PASS=109 WARN=0 FAIL=0** · `install.sh --dry-run`(temp HOME) 렌더 확인.
- 파일 수 61개, 압축(`quri-dist-20261225.tar.gz`) 3,072,820 B, SHA-256 `fab85259ad35309d9f99ebc55b21a6ac023de9980ffcae201a25733d7e11f7d3` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 스마트 라우터 v3.2.3 · LCB 50 49/50 · 프록시·벤치 저장·영상 이어붙이기 (2026-12-26)
- **`smart_router_v3` Pipe `v3.2.3` 반영** (`templates/smart_router_v3_pipe.py` · `owui_seed.json` 메타 동기화 · 헤더 `title: {{AI_NAME}}` · 고정 설명 줄 유지)
  - **깊은 추론 라우팅**: 수학 + 5영역(논리 퍼즐 · 과학/통계 · 계약 충돌 분석 · 시스템 설계/트러블슈팅 · 다중 제약 최적화, `score_deep_reasoning`, `math_routing` 기본 True) + 영문 수학 문장제 신호(probability·percent·ratio·fraction·average·speed·distance·integer·equation 등 — 강한 질문/숫자 2개 이상 결합 시에만 +1).
  - **Glimmer 응답**: `temperature 1.0` · `max_tokens 6,144` · `thinking_budget 4,096` · SSE 래퍼로 `finish_reason`(length 포함) 그대로 전달 · `content` 가 없으면 300초 중단/폴백 또는 `EMPTY_NOTICE` 안내.
  - **QURI thinking 동적 배분**: v3.2.3 은 v3.2.1 규칙으로 롤백 — `reserve=min(max(max_tokens//4,128),1024)`, `budget=min(4096,max_tokens-reserve)`, `budget<384` 면 OFF(답 먼저 지시 제거 · `max_tokens` 무변경). 영문 수학 신호는 유지.
  - **오라우팅 방지**: 점수화 전 Open WebUI `<attached_files>` 메타데이터 제거 · 영상 첨부/영상 이어붙이기 작업은 QURI 로 라우팅.
- **LCB 50 실측 신기록 (`v3.2.0` 기준)** — **`49/50 (98.0%) · 37분 58초`** (기존 v3 `48/50 · 38분 44초` 대비 `+1문제 · −46.2초`). `abc337_e` 신규 통과 · 잘림·폴백·오류 0 · 전 64콜 `temp 1.0` · `max_tokens 6,144` · `thinking_budget 4,096`.
- **`glimmer_router_filter` v1.0.1 (레거시) · 기본 비활성** — 단일 라우팅은 `smart_router_v3` 하나가 담당(`is_active=0` · `valves.enabled=false` · `enabled` 기본 False). 재활성화하면 첨부 파일 메타데이터를 무시하고 영상 작업을 fast-pass.
- **OpenAI 호환 라우터 프록시 신규** — `templates/quri_v3_proxy.py`(→ `~/owui_shared/quri_v3_proxy.py`) · `templates/com.quri.quri-v3-proxy.plist.template`(→ `~/.quri/servers/com.quri.quri-v3-proxy.plist`). `127.0.0.1:8010`, `/v1/models` 는 `quri-v3` 1개, `/v1/chat/completions` 는 `smart_router_v3` 라우팅 재사용(일상·비전·도구=QURI · 코딩·깊은 추론=Glimmer · sticky 180초 · 직렬화 락 · 시스템 프롬프트 주입 기본 꺼짐 · API 키 불필요).
- **oMLX 벤치 결과 저장 신규** — `templates/save_bench_results.py` · `templates/벤치결과저장.command`(→ `~/qwen-workspace/`). oMLX Performance/Intelligence 누적 결과를 읽기 전용 API 로 가져와 `~/qwen-workspace/bench-results/` 에 날짜·시각 JSON + 요약 MD 저장(덮어쓰기 없음 · 자격증명 마스킹 · 진행 중 경고 · 결과 없으면 안내).
- **`generate_video`(`templates/video_gen.py`) 업로드 영상 이어붙이기 + 프롬프트 강화** — `__files__`/`__metadata__` 첨부 자동 해석 · 첨부 영상은 ffmpeg 마지막 프레임 추출(`~/images/continue-inputs/`) → 연속 영상 생성 → 원본+연속분을 정규화 concat 해 `*-continued.mp4` 하나로 반환(연속분 단독 파일도 보존 · 가로 원본은 `768×512` 생성). `10Eros`(portrait_nsfw) · `anime` 전용 프롬프트 구체화 규칙 추가(`general` 미적용 · `anime` enum · 9초 단발 217f). `owui_seed.json` 의 `generate_video` specs 동기화.
- **`run_ltx_10eros.sh` 해부학·성별 혼선 방지 네거티브 12개 추가** — `futanari · hermaphrodite · intersex · penis on woman · female with penis · mixed genitalia · fused bodies · bad anatomy · deformed genitalia · extra limbs · extra hands · extra legs`.
- **`install.sh` · `verify.sh` 연결** — 렌더 대상 4개 추가(프록시 · plist · 벤치 저장 스크립트 · `.command` 755) · `verify.sh` 필수 파일 · `-- 1c` 시드/라우터 정합성 검증(라우터 버전 3.2.3 · 표시명 `{{AI_NAME}}` · `glimmer_router` 비활성 · `video_gen` anime · 10Eros 네거티브 · 프록시) · DB 함수 검증(활성 2/3: `smart_router_v3` · `cua_image_window`, `glimmer_router` 레거시 비활성).
- 검증: `secret_and_privacy_scan.sh` **0 hits**(files_scanned=67 · forbidden_literals=25) · `SHA256SUMS.txt` **58/58** · `verify.sh --pack-only` **PASS=118 WARN=0 FAIL=0** · `bash -n` 13/13 · `py_compile` 31/31 · `install.sh --dry-run`(temp HOME) rc=0(렌더 44개 OK) · 격리 모의 설치 4종(`--extras none` / `image_gen,video_gen` / `all` / `1,4`) install rc=0 · verify **PASS=177 WARN=2 FAIL=0**(샌드박스 경고 2: oMLX settings.json 없음 · 모델 프리셋 누락).
- 파일 수 65개, 압축(`quri-dist-20261225.tar.gz`) 3,103,423 B, SHA-256 `bcf0eb366f13211c402a99dadab3cb4d6cb4a3d57ab97867c8bc548d0a459d92` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 하네스 v1.6.3 · 압축 프롬프트 · guides · image_show 비전 입력 (2026-12-26 추가 병합)
- **`cua_image_window` Filter v1.6.2 → v1.6.3** (`templates/cua_image_window_filter.py` · `owui_seed.json` 메타·manifest 1.6.3 동기화)
  - **TURN-BRAKE 임계치 완화** — 연속 오류 하드 4 → **3회** · Soft 셸 6 → **15** · Soft 전체 10 → **20** · Hard 셸 10 → **25** · Hard 전체 16 → **32** (`valves` 기본값·필드 `ge/le` 동일).
  - **반복 감지 복구** — TURN-BRAKE 를 가드 주입 **전 원본 메시지**(`raw_messages`)로 판정(`[USER-INTENT-LOCK]` 주입이 반복 감지를 무력화하던 결함 수정). 무진전 반복은 **정확 일치만**(`norm_sig` 동일 · 유사도 비교 제거 — 좌표만 다른 탭 오탐 방지; 셸 실패 streak 유사도는 유지).
  - **timeout 오탐 방지** — 도구 결과에 `exit_code` 가 있으면 그것을 우선 해석(성공 출력 속 `timeout` 설정값을 오류로 보던 문제).
  - **예외 시 fail-closed** — 브레이커 판정 예외를 통과시키지 않고 로그 + `tool_choice=none` + `tools` 제거 + 도구 잠금(`_turn_brake_fail_closed`).
  - **턴 호출 로그** — `~/qwen-workspace/turn-call-log.jsonl` 에 턴별 도구 이름·횟수·연속 오류·Soft/Hard 만 기록(인자·내용·토큰 없음, chat id 해시).
- **시스템 프롬프트 압축본** (`templates/system_prompt.template.md` 6,208자 · 렌더 시 약 6,700자 · `{{PERMISSION_SECTION}}` · `{{AI_NAME}}` · `{{USER_NAME}}` · `{{USER_ADDRESS}}`)
  - 2장을 **권한·보안 통합본**으로(다른 장·도구 설명·가이드와 충돌하면 2장 우선 · 공통 판단 기준 · 전송 직접 지정 예외를 "이번 채팅에서 수신자와 전문을 둘 다 직접 적은 전송"으로 축소).
  - 4장을 **560자 도구 선택 요약**으로 축소 — 도메인별 상세 규칙은 **도구 설명 11곳**(`web_fetch` · `find_ui_coord` · `show_image` · `edit_image` · `run_python` · `youtube_transcript` · `read_pdf` · `get_weather` · `get_exchange_rate` · `koharu_translate` · `search_personal_files`)과 **`guides/` 4종**으로 이동.
  - **이전 영상 확인 규칙** 추가 — 사용자가 이전에 만든·보낸 영상을 언급하면 추측하지 않고 `~/images/` 의 해당 영상 시작·중간·끝 프레임 콘택트시트를 `~/qwen-workspace/` 에 저장한 뒤 `image_show(local_path=...)` 로 확인.
- **`templates/guides/` 4종 신규** (→ `~/qwen-workspace/guides/`, 읽기 전용 도메인 가이드)
  - `remote-gui.md`(원격 GUI 루프 방지 예산 · `open -a`/`osascript` 우선 · 단계 목록 승인) · `browser.md`(CUA 조작 순서 · `find_ui_coord` · 드롭다운·스크롤 · 읽기 요청 시 입력·전송 금지) · `droidpod.md`(휴대폰 DroidPod 배치 헬퍼 · wake→tree 순서 · 전송 전 `--record-pending` · 메신저 대리 발화 접두어) · `heavy-apps.md`(무거운 로컬 앱은 승인된 언로드 래퍼만).
- **`templates/droidpod_batch.py` 신규** (→ `~/qwen-workspace/`, 755 · 선택) — 휴대폰 DroidPod MCP 호출을 한 셸 호출로 배치 실행(stdin JSON 배열 · `--status`), `--record-pending`/`--record-sent` 전송 기록(해시만 · `BLOCKED duplicate send` 재전송 차단 · `--force`). 주소·토큰은 `DROIDPOD_MCP_URL` · `DROIDPOD_TOKEN_FILE` 환경변수/토큰 파일로만 — 팩에는 플레이스홀더(`https://<your-droidpod-host>/mcp`)만.
- **`image_show.py` 비전 입력 반환** — 표시한 이미지(축소 JPEG 1280px · q82 data URI)를 도구 결과에 함께 반환해 모델이 직접 보고 설명할 수 있게 함(도구 설명 `show_image` 에도 반영).
- **`run_ltx_25.sh` LoRA 지원** — `LTX_LORA`/`LTX_LORA_STRENGTH`(기본 1.0) 가 있으면 `--lora` 로 전달(anime 모드 LoRA 경로 · 없으면 순정). `video_gen.py` 의 anime 모드가 넘기는 `LTX_LORA` 를 실제로 쓰도록 연결.
- **`install.sh` · `verify.sh` 연결** — 렌더 대상 5개 추가(`droidpod_batch.py` 755 + `guides/*.md` 4종, 렌더 49개) · `verify.sh` 필수 파일에 5개 추가 · `-- 1c` 에 `cua_image_window` 1.6.3 · guides/스펙 정합성 추가 · **`-- 1d`** 신설(프롬프트 압축 길이 · 플레이스홀더 · 이전 영상 규칙 · cua 1.6.3 토큰 · guides 4종 · droidpod_batch 플레이스홀더 · run_ltx_25 LoRA) · DB 검증 `cua_image_window` 1.6.3 · `find_ui_coord` 스펙 길이 1,209.
- 문서: `README.md`(팩 구성·상세 안내·변경 이력 요약) · `CHANGELOG.md` · `VERIFY_REPORT.txt` [13] 추가.
- 검증(최종 상태): `secret_and_privacy_scan.sh` **0 hits**(files_scanned=72 · forbidden_literals=25) · `SHA256SUMS.txt` **63/63** · `verify.sh --pack-only` **PASS=125 WARN=0 FAIL=0** · `bash -n` 13/13 · `py_compile` 32/32 · `install.sh --dry-run`(temp HOME) rc=0(렌더 49개 OK · 플레이스홀더 잔존 0) · 격리 모의 설치 4종(`--extras none` / `image_gen,video_gen` / `all` / `1,4`) install rc=0 · verify **PASS=190 WARN=2 FAIL=0**(샌드박스 경고 2: oMLX settings.json 없음 · 모델 프리셋 누락).
- 미실시: 클린 macOS 실기에서 Open WebUI·oMLX 실동작 확인은 샌드박스에서 수행하지 않음(정적·모의 검증만).
- 파일 수 70개(스크린샷 5 포함), 압축(`quri-dist-20261225.tar.gz`) 3,112,250 B, SHA-256 `abffe322ee754c20e155fc41e019e0ca8e259d76eaddfce35c873700a08fdcc0` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 스마트 라우터 v3.2.8 · 최신 video_gen (12:02판) (2026-12-26)
- **`smart_router_v3` Pipe `v3.2.3` → `v3.2.8`** (`templates/smart_router_v3_pipe.py` · `owui_seed.json` 메타 동기화 · 헤더 `title: {{AI_NAME}}` 유지 · 고정 설명 줄 유지)
  - **Glimmer 답변 예약 튜닝 (v3.2.4 → v3.2.8)**: 작은 구간 `max_tokens ≤ 128` 답변 예약 **32** 복원(128 = 생각 96 + 답 32) · 그 외 구간 `reserve = max(32, max_tokens // 4)` 유지(512 = 생각 384) · 큰 상한은 `thinking_budget` 4,096 캡 유지 · QURI 경로·영문 수학 신호 무변경. 상수 `GLIMMER_ANSWER_RESERVE_MIN 32` · `GLIMMER_ANSWER_RESERVE_SMALL_MAX 128` 추가.
- **`video_gen` 12:02 최신판** (`templates/video_gen.py` · `owui_seed.json` `generate_video` specs 동기화)
  - **anime 자동 라우팅(안전망)** — `_ANIME_PROMPT_RE` · `_resolve_video_branch`: 프롬프트에 anime/2D/ANIMSTY/illustration/cartoon/일러스트/카툰/애니메이션 신호가 있으면 `general`·빈 model_type 을 `anime` 으로 자동 라우팅(명시 `portrait_nsfw` 는 유지).
  - **빈 프롬프트 자동 확장** — `_default_video_prompt` · `generate_video(prompt="")`: `prompt` 가 비어도 첨부·영상·모델 유형에 맞는 기본 프롬프트로 채워 실패하지 않음 · `owui_seed.json` 의 `generate_video` `required` 에서 `prompt` 해제.
  - **anime 첨부 캐릭터 특징 명시** — anime 규칙에서 자세/손발/몸 위치 문장을 제거하고, 첨부 이미지가 있으면 먼저 캐릭터를 보고 머리색·헤어스타일(길이·앞머리·트윈테일/포니테일)·눈 색/모양·리본·머리 장식·액세서리·의상 색/컷/디테일을 프롬프트에 명시해 클립 내내 같은 캐릭터를 유지(의상이 바뀌어도 캐릭터는 동일).
  - 10Eros 구체화 문구 "general/LTX 2.5 or anime" 로 정정 · 개인 경로/호스트는 `{{AI_SSD_DIR}}`·`{{IMAGE_BASE_URL}}` 플레이스홀더로 복원.
- **`scripts/verify.sh`** — 1c·DB 검증 버전 3.2.8 · 라우터 상수 토큰 · `video_gen` 새 토큰(자동 감지·기본 프롬프트·첨부 캐릭터 고정) · seed `video_gen` 검증(prompt required 해제·자동 확장·안전망·AUTO 문구) 추가.
- 문서: `README.md` · `VERIFY_REPORT.txt` [14].
- 검증(최종 상태): `secret_and_privacy_scan.sh` **0 hits**(files_scanned=72 · forbidden_literals=25) · 수동 금지어 grep 0건 · `SHA256SUMS.txt` **68/68** · `verify.sh --pack-only` **PASS=125 WARN=0 FAIL=0** · `bash -n` 13/13 · `py_compile` 32/32 · 동작 스모크 PASS · 격리 모의 설치 4종(`none` / `image_gen,video_gen` / `all` / `1,4`) install rc=0 · verify **PASS=190 WARN=2 FAIL=0**.
- 원본: 맥미니 라이브 `smart_router_v3_pipe.py`(65,164자 · SHA-256 `d9cc67d1…18de5103b`) · `_h2s2_tool_video_gen.py`(45,074자 · MD5 `26ce7f39…3d0f2`) 읽기 전용 반출 대조(맥미니 라이브·oMLX·DB 무접촉).
- 파일 수 70개(스크린샷 5 포함), 압축(`quri-dist-20261225.tar.gz`) 3,116,581 B, SHA-256 `0bd6420ee57b457c67081d43348b92f5b2de493d86581fb07eda5de4ef55ab90` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 시스템 프롬프트 '서브' 트리거 문구 통일 (2026-12-26 13:45)
- **시스템 프롬프트 이미지 생성 라우팅 문구 통일** (`templates/system_prompt.template.md`): `Qwen 명시 시에만 image_gen_qwen` → `"서브" 명시 시에만 image_gen_qwen` — 맥미니 라이브의 큐리 본체(Swift-Qwen4) · `smart_router_v3` 두 프롬프트(7,028자 · MD5 `e705b3d01af7a5825bc284d3be7d557e`)와 일치 · 글자 수 변화 없음(6,208자) · `scripts/verify.sh` 1d 에 새 문구 존재·구 문구 부재 검사 추가.
- 파일 수 70개(스크린샷 5 포함), 압축(`quri-dist-20261225.tar.gz`) 3,117,191 B, SHA-256 `26619d1e8953c7b4409d15c3d58ec5cdf5faa2a52e8ae47b0f70ba18c5be7fa0` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 스마트 라우터 v3.2.10 · 이미지 도구 긍정 범위 문구 (2026-12-26 18:06)
- **`smart_router_v3` Pipe `v3.2.8` → `v3.2.10`** (`templates/smart_router_v3_pipe.py` · `owui_seed.json` 메타 동기화 · 헤더 `title: {{AI_NAME}}` 유지): v3.2.9 한중일 객관식 Glimmer 라우팅(`cjk_mc_heuristic`) 롤백 — 한중일 객관식도 기존 경로(QURI) 유지 · `select_target_safe(..., max_tokens=None, has_tools: bool = False)` 추가 + 호출부에서 `max_tokens`(또는 `max_completion_tokens`)·`tools` 전달 · Glimmer 작은 구간 답변 예약 32·QURI thinking v3.2.1 규칙·영문 수학 신호 유지.
- **`quri_v3_proxy.py`** (`templates/quri_v3_proxy.py`): `select_kwargs` 에 `max_tokens`(또는 `max_completion_tokens`)·`has_tools`(=`bool(body.get("tools"))`) 전달 — 라우터 시그니처에 있을 때만.
- **이미지 도구 성인 고정 표현 문구 정리** (`templates/image_gen_qwen.py` · `templates/image_edit.py` · `owui_seed.json` `edit_image`·`generate_image_qwen` specs): `This rule is Qwen-only; never apply it to Z-Image. The` → `Apply this expression when using this tool for adult/exposed prompts. The` · `(Qwen-only, never for Z-Image; also enforced in code)` → `(apply this expression when using this tool for adult/exposed prompts)` (맥미니 라이브 18:06 반영분).
- **`scripts/verify.sh`**: 1c·DB 검증 기대 버전 3.2.10 · 라우터 `max_tokens=None,`·`has_tools: bool = False,` 토큰 · 프록시 `"has_tools"`/`max_completion_tokens` · 이미지 도구 새 문구 존재 + 구 `Qwen-only` 문구 부재 검사 추가.
- 원본: 맥미니 라이브 `~/owui_shared/smart_router_v3_pipe.py`(65,507자 · MD5 `67814d25…e14ba0c`) · `quri_v3_proxy.py`(9,385자) · `_h2s2_tool_image_gen_qwen.py`(26,777자 · MD5 `9bf80d2c…fd971`) · `_h2s2_tool_image_edit.py`(40,140자 · MD5 `eb25cec5…ce9974d`) 읽기 전용 반출 대조(맥미니 라이브·oMLX·DB 무접촉).
- 파일 수 70개(스크린샷 5 포함), 압축(`quri-dist-20261225.tar.gz`) 3,118,010 B, SHA-256 `425cf7c20e7298c2bbca13ddec8e33a4bbd391cb7910d359ffe1e176a3293f71` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

### 배포팩 7판 개편 — 성인 고정 표현을 도구 코드로 이동 · `video_gen` 노출 안전망 (2026-12-26 19:15~19:35)
- **시스템 프롬프트에서 성인 고정 표현 절 제거** (공개 템플릿 `templates/system_prompt.template.md` 는 원래 이 절을 싣지 않아 무변경 · 라이브 기준 본체·라우터 양쪽 프롬프트 7,003자 → 6,512자 · MD5 `96bda404c8806f70717a24a91db2f77a`, 라우팅 규칙 그대로).
- **고정 표현을 이미지 도구 코드가 자동 적용** (`templates/image_gen_qwen.py` · `templates/image_edit.py` · `owui_seed.json` specs):
  - `image_gen_qwen` 26,777자 → **28,222자** (MD5 `70023247…`), specs 1,645 → **1,404자**: `__messages__` 수신 · 성인 판정 우선순위(호출 도구 `USER_ADULT_RE`/부정 `USER_NEGATION_RE` > 사용자 원문 > 모델 문안) · `_adult_state` · `_sanitize_tail`(반환·상태·로그에 고정 표현 비노출) · docstring 에서 고정 문구 나열을 빼고 "Adult/exposed prompts are automatically completed in code with this tool's fixed adult expression." 로 정리.
  - `image_edit` 40,140자 → **41,859자** (MD5 `050c08cf…`), specs 2,567 → **1,942자**: 같은 우선순위 판정 + 얼굴 홍조 문구(`FACE_PHRASE`)도 코드가 자동 적용/제거.
  - `image_gen` (Z-Image) **8,600자** (MD5 `d7ff6bdc…`, specs 1,043자 무변경): `__messages__` 파라미터만 추가 — 성인 고정 표현 로직은 넣지 않음(역유입 안전망 실험 후 제거).
- **`video_gen` 노출 신호 안전망** (`templates/video_gen.py` · `owui_seed.json` `generate_video` specs): 45,074자 → **46,090자** (MD5 `6440d0c6…`), specs 11,328 → **11,682자** (MD5 `d8a593ed…`) — `_NSFW_PROMPT_RE`·`_NSFW_NEG_RE`·`_has_strong_exposure_signal()` 추가로 general/빈 `model_type` + 강한 성인 노출 신호(실사)면 `portrait_nsfw`(10Eros)로 자동 분기, anime 신호 우선. `portrait_nsfw` 기준도 "클로즈업이 아니어도 성인 노출 실사=portrait_nsfw"로 확장.
- **`scripts/verify.sh`**: 템플릿·specs·DB 검증 토큰을 새 문구(`Adult/exposed prompts are automatically completed in code with this`·`USER_ADULT_RE`·`_sanitize_tail`·`FACE_PHRASE`·`_NSFW_PROMPT_RE`·`_has_strong_exposure_signal`·`anime wins over exposure signals` 등)와 구 문구 부재 검사로 교체.
- 파일 수 70개(스크린샷 5 포함), 압축(`quri-dist-20261225.tar.gz`) 3,121,386 B, SHA-256 `7fc98fd8206815127ef4007f65c4ce2e274cb9404c7d31741d778540173b745c` (tar 소유자 `root/wheel` · Release `v2026.12.25` 첨부 교체).

---

## 버전 요약

| 구성 요소 | 변천 |
|---|---|
| `cua_image_window` Filter | v1.0.0 → v1.1.0 → v1.2.0 → v1.3.0 → v1.4.0 → v1.4.1 → v1.5.0 → v1.5.1 → v1.5.2 → v1.5.3 → v1.5.4 → v1.5.5 → v1.5.6 → v1.6.0 → v1.6.1 → v1.6.2 → **v1.6.3** |
| `smart_router_v3` Pipe | v3.1.1 → v3.1.2 → v3.1.3 → v3.2.0 → v3.2.1 → v3.2.2 → v3.2.3 → v3.2.4 → v3.2.5 → v3.2.6 → v3.2.7 → v3.2.8 → **v3.2.10** |
| `glimmer_router_filter` (레거시) | v1.0.0 → **v1.0.1** (기본 비활성 · 단일 라우팅은 `smart_router_v3`) |
| `koharu_translate` 도구 | v1.0.0 → v1.0.1 → v1.0.2 → **v1.0.3** |
| `personal_search` 도구 | v1.0.0 → **v1.1.0** |
| 메모리 가드 | 3계층(pinned_rules Tier1 + 스냅샷 Tier2 + 해시 가드) |
| 배포팩(`quri-dist`) | 초판 → `설치시작.command` → 14/14 완전체 → v1.5.3 → v3.1.2/3.1.3 → 6판 → 7판(2026-12-25) → **7판 개편(2단계 설정: 기본 코어 10 + 선택 확장 6)** → 모델 다운로드 보조 메뉴·install.sh 연동 → qwen-omni-q8 자동 조립·공개 HF LoRA 3종 자동 다운로드 → oMLX 순수 튜닝 템플릿 안전 병합 → 2배 업스케일 적용 범위 문서화 → 모델 표시명 `{{AI_NAME}}`(v3 접미사 제거) → 라우터 v3.2.3 · 프록시 · 벤치 저장 · 영상 이어붙이기 → 하네스 v1.6.3 · 압축 프롬프트 · guides 4종 · droidpod_batch · image_show 비전 입력 → 스마트 라우터 v3.2.8 · 최신 video_gen(anime 자동 감지 · 빈 prompt 자동 확장 · 첨부 캐릭터 특징 고정) → 시스템 프롬프트 이미지 트리거 문구 `"서브"` 통일 → 스마트 라우터 v3.2.10 · 이미지 도구 긍정 범위 문구 |
