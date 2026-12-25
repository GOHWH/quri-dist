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
```
> `download_models.sh` 는 Hugging Face CLI(`hf` 또는 `huggingface-cli`)가 필요합니다. 공개 배포가 없거나 수동 변환이 필요한 모델은 `[수동]`으로 표시됩니다.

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

**`loras` 5개 구성 (약 2.0 GB)** — 기록된 구성이며, 각 출처에서 받아 `loras` 폴더에 모읍니다.

| # | LoRA 이름 | 출처 |
|---|---|---|
| 1 | `Z-Image NSFW UNLOCKED V1` | Civitai — `The_Midnight_Lab` *(직접 다운로드 제한 시 HF 미러 활용)* |
| 2 | `Qwen 2.1 UNLOCKED V1` | Civitai — `The_Midnight_Lab` *(직접 다운로드 제한 시 HF 미러 활용)* |
| 3 | `Omni Turbo 8-step` | Hugging Face `chatrlabs/Qwen-Image-2.1-Uncensored-Omni-LoRA-v0.1` |
| 4 | `retro-90s-anime` 계열 애니메 LoRA | Hugging Face `Muapi/retro-90-s-anime-style-lora-ltx-2.3` |
| 5 | Fantasy Anime Style LoRA | Hugging Face `vrgamedevgirl84/LTX_2.3_Fantasy_Anime_Style_LoRa` |

> 예상 용량 `1.78 GB` 는 애니메 LoRA 2개를 더하기 전 수치일 가능성이 있어, 5개 구성 기준으로는 **약 2.0 GB** 로 봅니다. 위 프리셋 합계(Standard 약 68.2 GB · Full 약 253.5 GB)는 기존 1.78 GB 기준 값입니다.

---

## 4. Full 프리셋 — Standard + 5개 (약 253.5GB / 236.1GiB)

| # | 모델명(폴더명) | 역할 | 예상 용량 | Hugging Face 저장소 (참고) | 배치 경로 |
|---|---|---|---:|---|---|
| 8 | `ltx-2.5-q8` | 영상 생성 LTX 2.5 q8 | 74.72 GB | `dgrauet/ltx-2.5-mlx-q8` *(base: `Lightricks/LTX-2.5`)* | `<MODEL_ROOT>/models/` |
| 9 | `LTX-2.3-10Eros-MLX-q8` | 영상 생성 LTX 2.3 10Eros q8 | 66.90 GB | `TenStrip/LTX2.3-10Eros` *(MLX int8 변환본)* | `<MODEL_ROOT>/models/` |
| 10 | `qwen-2.1-turbo-q8` | Qwen-Image-2.1-Turbo q8 | 17.79 GB | `Qwen/Qwen-Image-2.1-Turbo` *(mflux q8 변환본)* | `<MODEL_ROOT>/models/` |
| 11 | `qwen-omni-q8` | Qwen-Image-2.1 Omni q8 | 17.79 GB | `chatrlabs/Qwen-Image-2.1-Uncensored-Omni` *(원본 — 완성 q8 팩 없음 · 로컬 조립)* | `<MODEL_ROOT>/models/` |
| 12 | `text-encoders` | LTX 텍스트 인코더 번들 (`gemma-3-12b-it-4bit`) | 8.07 GB | `mlx-community/gemma-3-12b-it-4bit` | `<MODEL_ROOT>/models/` |

- `text-encoders` 는 폴더 안에 `gemma-3-12b-it-4bit/` 하위 폴더가 있는 구조입니다:
  `<MODEL_ROOT>/models/text-encoders/gemma-3-12b-it-4bit/model-00001-of-00002.safetensors`
- `ltx-2.5-q8` · `LTX-2.3-10Eros-MLX-q8` 는 파일이 커서 다운로드·복사 중 잘림이 생기기 쉽습니다. 받은 뒤 `check_models.py` 로 용량을 꼭 확인하세요.
- `qwen-omni-q8` — 완성된 `q8` 팩의 직접 다운로드 링크는 없습니다. **로컬 조립·변환 요약**: Hugging Face `chatrlabs/Qwen-Image-2.1-Uncensored-Omni` 병합본 BF16 transformer 를 받은 뒤, `qwen-2.1-turbo-q8`(터보 q8)의 text encoder / VAE 와 조립해 로컬에서 `q8` 팩으로 구성합니다.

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
- `loras` — 통합된 공개 배포는 없습니다. 위 3장의 **5개 구성(약 2.0 GB)** 을 각 출처(Civitai 2 · Hugging Face 3)에서 받아 `loras` 폴더에 모읍니다. Civitai 2종은 직접 다운로드가 제한되면 HF 미러를 활용하세요.
- `qwen-omni-q8` — 완성된 q8 팩은 공개 배포가 없습니다. `chatrlabs/Qwen-Image-2.1-Uncensored-Omni` 의 병합본 BF16 transformer + `qwen-2.1-turbo-q8` 의 text encoder / VAE 로 로컬에서 q8 팩을 조립합니다(4장 참고).
- 모든 모델은 각 출처의 라이선스와 사용 정책을 확인한 뒤 정식 허가된 출처에서 확보하세요.

---

## 7. 라이선스

- 모델 가중치는 각 저장소의 라이선스를 따릅니다. 일부는 비상업·연구용이거나 사용 정책이 다를 수 있습니다.
- 이 팩은 모델을 재배포하지 않으므로, 사용자는 각 저장소에서 직접 다운로드하고 약관을 확인해야 합니다.
