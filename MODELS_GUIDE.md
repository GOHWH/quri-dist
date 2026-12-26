# 모델 안내 — `MODELS_GUIDE.md`

이 팩에는 **모델 파일이 들어 있지 않습니다.** 아래 프리셋(`lite` / `standard` / `full`) 중 하나를 골라 모델을 직접 받고, 받은 폴더를 마법사에서 지정하세요.

- 경로 표기에서 `<MODEL_ROOT>` 는 사용자가 지정하는 **모델 루트 폴더**입니다(예: `/Volumes/<VOLUME>/models` 또는 `~/models`).
- 설치 마법사는 지정한 폴더에서 찾은 모델을 `~/models/<모델명>` 심링크로 연결해 oMLX가 한 곳(`~/models`)에서 보도록 합니다.
- 한 폴더에 다 넣기 어려우면 **내장 `~/models` + 외장 `<MODEL_ROOT>/models`** 처럼 2곳으로 나눠 받고, 마법사에서 경로를 두 번 지정해도 됩니다.
- 폴더 이름은 아래 표의 **모델명과 정확히 같아야** `check_models.py` 가 인식합니다.

```bash
# 검증 (읽기 전용)
python3 scripts/check_models.py --preset full --model-dir ~/models --model-dir /Volumes/<VOLUME>/models

# 다운로드 명령 미리보기 / 실행 (선택형 보조)
bash scripts/download_models.sh --list
bash scripts/download_models.sh --preset lite --dest "<MODEL_ROOT>" --dry-run
bash scripts/download_models.sh --preset lite --dest "<MODEL_ROOT>"

# qwen-omni-q8 자동 조립 (미리보기 / 실행 · download_models.sh --preset full 에서도 자동 호출)
bash scripts/assemble_qwen_omni.sh --model-dir "<MODEL_ROOT>" --dry-run
bash scripts/assemble_qwen_omni.sh --model-dir "<MODEL_ROOT>"
```
> `download_models.sh` 는 Hugging Face CLI(`hf` 또는 `huggingface-cli`)가 필요합니다. 공개 배포가 없거나 수동 확보가 필요한 모델(Civitai LoRA 2종)은 `[수동]`으로 표시됩니다.
> **자동 처리 3가지**: ① `qwen-2.1-turbo-q8` 은 `mflux-save`(mflux==0.24.0)로 q8 저장본을 직접 생성, ② `qwen-omni-q8` 은 `scripts/assemble_qwen_omni.sh` 가 자동 조립, ③ 공개 HF LoRA 3종은 해당 파일 1개씩만 revision 고정으로 받고 SHA-256 검증 후 저장합니다.

---

## 1. 프리셋 3종 한눈에

| 프리셋 | 누적 구성 | 모델 수 | 예상 용량 | 디스크 권장 |
|---|---|---:|---:|---|
| **Lite** | 핵심 대화·코딩·좌표 찾기 | 5 | 약 **60.5 GB** | 80GB 이상 여유 |
| **Standard** | Lite + 이미지 생성(Z-Image) | 7 | 약 **68.2 GB** | 100GB 이상 여유 |
| **Full** | Standard + 영상·Qwen 이미지·텍스트 인코더 | 12 | 약 **253.5 GB (236.1 GiB)** | 외장 SSD 권장 (280GB 이상) |

프리셋은 **누적형**입니다: `standard` 는 Lite 모델을 포함하고, `full` 은 12개 전부를 요구합니다.

---

## 2. Lite 프리셋 — 핵심 5개 (약 60.5GB)

| # | 모델명(폴더명) | 역할 | 예상 용량 | Hugging Face 저장소 (참고) | 배치 경로 |
|---|---|---|---:|---|---|
| 1 | `Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit` | 메인 LLM (Qwen4 35B A3B, MLX Splash 4bit) | 35.37 GB | `CreeJee/Swift-Qwen4-35B-A3B-Multilingual-Fix-MLX-Splash-4bit` *(대응 변환본)* | `~/models/` |
| 2 | `Qwen4-35B-A3B-Dflash2` | 메인 LLM DFlash2 드래프터 | 0.79 GB | `RadixArk/Qwen4-35B-A3B-Dflash2` | `~/models/` |
| 3 | `Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit` | 보조 LLM Glimmer 1.5 30B | 19.54 GB | `mlx-community/Muse-Glimmer-1.5-30B-Uncensored-MLX-4bit` | `<MODEL_ROOT>/models/` |
| 4 | `Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit` | Glimmer DFlash2 드래프터 | 1.71 GB | `kaisers/Muse-Glimmer-1.5-30B-DFlash2-MLX-8bit` *(4bit 변환본 구성 확인)* | `<MODEL_ROOT>/models/` |
| 5 | `Holo2-4B-4bit` | GUI 좌표 워커 (`find_ui_coord`) | 3.11 GB | `mlx-community/Holo2-4B-4bit` | `~/models/` |

> 1·2·5는 내장 `~/models`에 두는 구성이 원본이고, 3·4는 외장 `<MODEL_ROOT>/models`에 둡니다. 한 폴더에 모두 받아도 됩니다(마법사가 심링크로 연결).

---

## 3. Standard 프리셋 — Lite + 2개 (약 68.2GB)

| # | 모델명(폴더명) | 역할 | 예상 용량 | Hugging Face 저장소 (참고) | 배치 경로 |
|---|---|---|---:|---|---|
| 6 | `z-image-turbo-4bit` | 이미지 생성 Z-Image-Turbo 4bit | 5.90 GB | `Tongyi-MAI/Z-Image-Turbo` *(mflux 4bit 변환본)* | `~/models/` |
| 7 | `loras` | LoRA 모음 (Z-Image · Qwen · LTX · Omni, 5개 구성) | 1.78 GB (애니메 LoRA 2개 포함 시 약 2.0 GB) | *(Civitai 2 · Hugging Face 3 — 아래 `loras` 5개 구성 표 참고)* | `~/models/` |

- `z-image-turbo-4bit` 는 `transformer/`, `text_encoder/`, `vae/`, `tokenizer/` 하위 폴더와 인덱스 파일이 있어야 합니다.
- `loras` 는 `.safetensors` 파일이 4개 이상 있는 폴더입니다.

**`loras` 5개 구성 (약 2.0 GB)** — 기록된 구성이며, 각 출처에서 받아 `loras` 폴더에 모읍니다. 이 중 **공개 HF LoRA 3종(1.73 GB)은 `download_models.sh` 가 자동으로 받습니다** (리포 전체가 아니라 해당 파일 1개씩만 · revision 고정 · SHA-256 검증 · 일부는 로컬 이름으로 rename). Civitai 2종은 직접 링크가 없어 `[수동]` 안내만 출력합니다.

| # | 로컬 저장 파일명 (`<MODEL_ROOT>/loras/`) | 처리 | 출처 · 원본 파일 · 크기 |
|---|---|---|---|
| 1 | `Z_Image_NSFW_Unlocked_V1.safetensors` | `[수동]` | Civitai — `The_Midnight_Lab` 계열 (직접 링크 없음) · 약 224 MB |
| 2 | `Qwen_2.1_Unlocked_V1.safetensors` | `[수동]` | Civitai — `The_Midnight_Lab` 계열 (직접 링크 없음) · 약 50 MB |
| 3 | `chatrlabs-omni-turbo-8step-fp32.safetensors` | **자동** | HF `chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1` · 원본 파일명 동일 · rev `a0a789472436e4b350472cbcff63d8731324d2b4` · `671,148,320` B · sha256 `77e8863bed85e7baebd31e242810a708e11071674e42b7c21b0ff9c88cd94b43` (Omni Turbo 8-step · `image_edit`용, 강도 1.0) |
| 4 | `retro-90s-anime-ltx23.safetensors` | **자동 (rename)** | HF `Muapi/retro-90-s-anime-style-lora-ltx-2.3` · 원본 `retro-90-s-anime-style-lora-ltx-2.3.safetensors` · rev `0bb5535189490cf15411d55febe80065518093fe` · `705,198,960` B · sha256 `fd3e6a2cc43ffc2619e880259940ac26985336b593230ad0657d04ccc0df4a26` (retro-90s anime · `video_gen` anime 기본 · 트리거 `ANIMSTY`) |
| 5 | `fantasy-anime-ltx23.safetensors` | **자동 (rename)** | HF `vrgamedevgirl84/LTX_2.3_Fantasy_Anime_Style_LoRa` · 원본 `Fantasy_Anime.safetensors` · rev `b4853b426fb37c7f4f0c28bf477c98a25aafeba3` · `352,679,880` B · sha256 `8e0d80a8ee65a2d76057f6cdbc2ba125f56385624040bca67cadddd16d10187a` (Fantasy Anime Style · 예비 후보 · 트리거 `f4nt4sy4n1m6`) |

- 자동 3종 합계 `1,729,027,160` B (1.73 GB). 이미 받은 파일이 있고 크기·SHA-256 이 일치하면 건너뜁니다.
- `chatrlabs/…-LoRA-v0.1` 리포에는 `omni_v0.2` 등 다른 파일도 있지만 **root 의 위 8step 파일 1개만** 받습니다. `retro-90s-anime` · `fantasy-anime` 은 원격 이름과 로컬 이름이 달라 받은 뒤 rename 합니다.
- 위 프리셋 합계(Standard 약 68.2 GB · Full 약 253.5 GB)는 기존 1.78 GB 기준 값입니다.

---

## 4. Full 프리셋 — Standard + 5개 (약 253.5GB / 236.1GiB)

| # | 모델명(폴더명) | 역할 | 예상 용량 | Hugging Face 저장소 (참고) | 배치 경로 |
|---|---|---|---:|---|---|
| 8 | `ltx-2.5-q8` | 영상 생성 LTX 2.5 q8 | 74.72 GB | `dgrauet/ltx-2.5-mlx-q8` *(base: `Lightricks/LTX-2.5`)* | `<MODEL_ROOT>/models/` |
| 9 | `LTX-2.3-10Eros-MLX-q8` | 영상 생성 LTX 2.3 10Eros q8 | 66.90 GB | `TenStrip/LTX2.3-10Eros` *(MLX int8 변환본)* | `<MODEL_ROOT>/models/` |
| 10 | `qwen-2.1-turbo-q8` | Qwen-Image-2.1-Turbo q8 | 17.79 GB | `Qwen/Qwen-Image-2.1-Turbo` *(mflux 0.24.0 `mflux-save` 로 q8 저장본 생성)* | `<MODEL_ROOT>/models/` |
| 11 | `qwen-omni-q8` | Qwen-Image-2.1 Omni q8 | 17.79 GB | `chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized` *(BF16 transformer + `qwen-2.1-turbo-q8` 로 로컬 자동 조립)* | `<MODEL_ROOT>/models/` |
| 12 | `text-encoders` | LTX 텍스트 인코더 번들 (`gemma-3-12b-it-4bit`) | 8.07 GB | `mlx-community/gemma-3-12b-it-4bit` | `<MODEL_ROOT>/models/` |

- `text-encoders` 는 폴더 안에 `gemma-3-12b-it-4bit/` 하위 폴더가 있는 구조입니다:
  `<MODEL_ROOT>/models/text-encoders/gemma-3-12b-it-4bit/model-00001-of-00002.safetensors`
- `ltx-2.5-q8` · `LTX-2.3-10Eros-MLX-q8` 는 파일이 커서 다운로드·복사 중 잘림이 생기기 쉽습니다. 받은 뒤 `check_models.py` 로 용량을 꼭 확인하세요.
- **2배 업스케일(`2xNomosUni_span_multijpg`)** — 업스케일 모델 `~/upscalers/models/2xNomosUni_span_multijpg.pth`(Spandrel `spandrel-venv`)는 프리셋 12개에 포함되지 않는 별도 준비물입니다. **영상(`LTX 2.5` · `LTX 2.3 10Eros`)은 생성 직후 기본 자동 2배 업스케일**(`UPSCALE=1`, `512×768 → 1024×1536`). **이미지 업스케일링(`image_gen` · `image_edit` · `image_gen_qwen` 이미지)은 화질 향상을 요청할 때 쓰는 추가(수동) 기능** — 도구 `upscale_video` 가 확장자로 영상·이미지를 자동 분기해 2배 업스케일합니다.

### `qwen-2.1-turbo-q8` — HF 원본(raw bf16)을 그대로 받으면 안 됩니다 (중요)

- `Qwen/Qwen-Image-2.1-Turbo` 리포(32.45GB)를 `hf download` 로 그대로 받은 폴더는 **mflux q8 저장본 구조가 아니라서** `qwen-omni-q8` 조립 입력과 런타임(`image_gen_qwen`)에 쓸 수 없습니다.
- 반드시 `mflux==0.24.0` 의 `mflux-save` 로 q8 저장본을 만듭니다(버전 고정 필수 — 양자화·저장 형식 재현). `download_models.sh --preset full` 이 자동으로 실행합니다.
  ```bash
  uv tool install "mflux==0.24.0"     # mflux-save · hf 가 $(uv tool dir)/mflux/bin 에 생깁니다
  mflux-save --model qwen-image-2.1-turbo --quantize 8 --path "<MODEL_ROOT>/qwen-2.1-turbo-q8"
  ```
- 결과 구조: `transformer/0..3.safetensors` + `transformer/model.safetensors.index.json`(+ `text_encoder/0..4`, `vae/0`, `processor/`, `scheduler/`, `model_index.json`).
- HF 캐시에 원본 약 32.45GB 가 남습니다. 저장 후 정리하려면: `hf cache delete Qwen/Qwen-Image-2.1-Turbo`

### `qwen-omni-q8` — 로컬 자동 조립 (`scripts/assemble_qwen_omni.sh`)

- 완성된 q8 팩은 공개 배포가 없고, **`scripts/assemble_qwen_omni.sh` 가 실측 원문 그대로 자동 조립**합니다. `download_models.sh --preset full` 이 자동 호출하며, `설치시작.command` → `5` → `4` 에서 미리보기/실행도 됩니다.
- 입력: ① `qwen-2.1-turbo-q8`(mflux q8 저장본)의 `processor`·`scheduler`·`text_encoder`·`vae`·`model_index.json` + ② HF `chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized` 리포의 아래 **파일 2개만**(리포 전체 약 187GB 금지):
  - `qwen-image-2.1-step90000-BF16/diffusion_pytorch_model.safetensors` — `14,230,284,680` B · sha256 `97b3ad25796fc4b7d5e2572ffb3bd8560e3c343d79623e2711fabe9ebcf3cfe3` · rev `d0d74a2c0c902631e0865fc589d8ee4a6d52231a`
  - `qwen-image-2.1-step90000-BF16/config.json`
- 절차: 임시 소스 `qwen-omni-src`(basename 고정)에 심링크·config 구성 → `mflux-save --model "…/qwen-omni-src" --base-model qwen-image-2.1 --quantize 8 --path "…/.qwen-omni-q8.tmp"` → 구조 검증(transformer/0..3 · index · `.safetensors` 10개 · `quantization_level: "8"`) → `mv` 로 `qwen-omni-q8` 원자적 교체 → 임시폴더·`qwen-omni-src`·`qwen-omni-dl` 삭제.
- 이미 완성된 `qwen-omni-q8` 가 있으면 **건너뜁니다(덮어쓰지 않음)**. `qwen-2.1-turbo-q8` 이 없으면 먼저 `mflux-save` 로 생성할지 묻고(`--yes` 시 자동), HF 원본 raw 폴더면 중단하고 안내합니다.
- 주의: **통합 메모리 32GB 에서는 조립 전에 oMLX 채팅 모델을 내려 두세요**(예: `~/images/unload_omlx_all.sh`). bf16 transformer(14.23GB)를 올려 8bit 로 굽습니다. 디스크는 turbo 가 있으면 약 49.8GB, 처음이면 HF 캐시 포함 피크 약 82.3GB 여유가 필요합니다. 예상 소요: turbo 약 5분13초 · omni 다운로드 약 2분10초 · `mflux-save` 약 19초.
  ```bash
  bash scripts/assemble_qwen_omni.sh --model-dir "<MODEL_ROOT>" --dry-run   # 실행 예정 명령만
  bash scripts/assemble_qwen_omni.sh --model-dir "<MODEL_ROOT>"            # 실행 (대화형)
  ```

---

## 5. 검증 기준 (`check_models.py`)

각 모델은 아래 3가지를 모두 만족해야 `[OK]` 입니다.
1. 지정한 루트(들)에서 **모델명과 같은 폴더**가 존재
2. 폴더 전체 용량이 **최소 크기** 이상 (예상 용량의 약 80~85%)
3. **핵심 파일** 존재 (`config.json`, `*.safetensors`, `model.safetensors.index.json` 등) + `.safetensors` 최소 개수

출력 예:
```
상태       모델                                                              기대       실제  비고
[OK]      Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit    32.9 GB    32.9 GB
...
결과: 12/12 OK
  프리셋 lite      5/5
  프리셋 standard  7/7
  프리셋 full      12/12
```
종료 코드: `0` = 선택한 프리셋 충족, `1` = 누락/불완전.

---

## 6. 공개 저장소가 모호한 모델

아래 모델은 원본과 변환본 이름이 다르거나 공개 배포가 없어, 저장소 ID를 참고용으로만 적었습니다. 받은 뒤 폴더 이름을 표의 모델명으로 맞추고 `check_models.py` 로 확인하세요.

- `Swift-Qwen4-35B-A3B-Heretic-Multilingual-Fix-MLX-Splash-4bit` — "Heretic" 변형은 공개 저장소의 파일 구성과 다를 수 있습니다.
- `Muse-Glimmer-1.5-30B-DFlash2-MLX-4bit` — 공개된 DFlash2 변환본은 8bit 이름으로 올라와 있을 수 있습니다.
- `LTX-2.3-10Eros-MLX-q8` — 10Eros 원본 + LTX 2.3 MLX int8 변환 구성입니다.
- `loras` — 공개 통합 배포는 없습니다. 위 3장의 **5개 구성(약 2.0 GB)** 중 공개 HF 3종(1.73 GB)은 `download_models.sh` 가 파일 1개씩만 revision 고정·SHA-256 검증으로 자동 다운로드(2종은 rename)하고, Civitai 2종(`Z_Image_NSFW_Unlocked_V1.safetensors` · `Qwen_2.1_Unlocked_V1.safetensors`)만 직접 링크가 없어 수동 확보입니다.
- `qwen-2.1-turbo-q8` — HF 원본 raw 리포(32.45GB bf16)를 그대로 받으면 안 되고, `mflux==0.24.0` 의 `mflux-save --model qwen-image-2.1-turbo --quantize 8` 로 q8 저장본을 만듭니다(4장 참고 · `download_models.sh --preset full` 자동 실행).
- `qwen-omni-q8` — 완성된 q8 팩은 공개 배포가 없습니다. `scripts/assemble_qwen_omni.sh` 가 `chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized` 의 BF16 transformer 1파일(+config)과 `qwen-2.1-turbo-q8` 을 조립해 로컬에서 q8 팩을 만듭니다(4장 참고).
- 모든 모델은 각 출처의 라이선스와 사용 정책을 확인한 뒤 정식 허가된 출처에서 확보하세요.

---

## 7. 라이선스

- 모델 가중치는 각 저장소의 라이선스를 따릅니다. 일부는 비상업·연구용이거나 사용 정책이 다를 수 있습니다.
- 이 팩은 모델을 재배포하지 않으므로, 사용자는 각 저장소에서 직접 다운로드하고 약관을 확인해야 합니다.
