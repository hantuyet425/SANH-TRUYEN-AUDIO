# SANH-TRUYEN-AUDIO

Public GitHub Actions worker for the SẢNH TRUYỆN Windows desktop app.

- Receives a plain UTF-8 JSON job payload from a temporary branch.
- Creates one audio job and MP3 per chapter for Nam Minh and Hoài My; Piper and Truyện Đọc Việt (VieNeu v3 Turbo) keep up to two consecutive chapters per group.
- Combines any introductory narration before the first chapter with that first chapter, without adding a separate introductory job.
- Sends each group to Vietnamese Edge TTS in one synthesis stream, or to Piper for Ngọc Huyền / VieNeu v3 Turbo for Truyện Đọc Việt. Edge TTS handles its own protocol-sized text messages inside that stream; SẢNH TRUYỆN does not create extra MP3 files for those internal messages.
- Creates one visible GitHub Actions matrix job per chapter group, named `TTS 001/015`, `TTS 002/015`, and so on.
- Uploads one chapter MP3 per job, then merges all chapter files in source order with FFmpeg into exactly one final `auN.mp3` file (`au1.mp3`, `au2.mp3`, `au3.mp3`, ...).
- Publishes `auN.mp3` and `manifest.json` as the final artifact named `auN`.
- Deletes the temporary input branch after the workflow.

**No AES key, encryption secret, or decryption step is required.** The desktop app needs only a GitHub Fine-grained Personal Access Token.

## Workflow settings

Open **Actions → Generate Audio MP3 → Run workflow**.

| Workflow input | Default | Purpose |
|---|---:|---|
| `max_parallel` | `50` | Maximum number of chapter jobs requested to run simultaneously; actual concurrency depends on GitHub runner/account limits |

GitHub may queue jobs when runner capacity or account concurrency limits are reached. A workflow run can contain at most 256 matrix jobs; the preparation step stops with an error if the story would exceed that limit.

## One-time setup

1. Create a Fine-grained Personal Access Token for this repository only.
2. Grant **Contents: Read and write** and **Actions: Read and write**.
3. In the desktop app, open **Phòng thu audio → CẤU HÌNH GITHUB**, paste the token, then click **KIỂM TRA & LƯU TOKEN**.
4. Ensure GitHub Actions are enabled for this repository. The workflow has `contents: write` permission so its cleanup job can delete the temporary input branch.

There is no `AUDIO_SHARED_KEY` repository secret to create.

## Wire protocol

The desktop app creates a random branch named `audio-job-<uuid>` and uploads:

`audio_jobs/<uuid>/payload.json`

The file is plain UTF-8 JSON:

```json
{
  "job_id": "uuid",
  "text": "Vietnamese novel text",
  "voice": "vi-VN-NamMinhNeural",
  "rate": 1.0
}
```

The app dispatches `.github/workflows/generate-audio-mp3.yml` on `main`, passing `job_id` and `payload_branch`. The preparation job creates one matrix entry per chapter for Nam Minh and Hoài My, or per group of up to two chapters for Piper and Truyện Đọc Việt. The worker derives this policy from the voice even if an older app sends chapters_per_group=2. Each matrix job downloads the payload, synthesizes its whole chapter group into a single MP3, and uploads a file such as `tts 001-015.mp3`. The workflow requests up to 50 chapter jobs at once, subject to GitHub runner and account concurrency limits. The merge job downloads all chapter artifacts, validates that every expected chapter exists exactly once, and concatenates them in source order.

The final artifact is named `auN` and contains the ordinary files `auN.mp3` and `manifest.json`; the desktop app downloads the artifact ZIP and saves the MP3 locally as `au1.mp3`, `au2.mp3`, and so on.

## Privacy and retention

**This repository is public and this workflow does not encrypt story text or audio.** While a job is running, the source text is present in its temporary public Git branch and in the short-lived payload artifact. The generated chapter MP3 artifacts and final audiobook artifact are also ordinary, unencrypted files. Anyone who can read this public repository may be able to access branch contents while published and workflow artifacts while they remain available.

The cleanup job deletes the temporary branch reference, but deleting a branch is not a guarantee that the underlying Git objects are immediately erased. Artifacts expire after **1 day**. Do not use this workflow for private, confidential, or copyrighted text/audio that must not be publicly accessible. To reduce exposure without AES, make this worker repository private before sending story text to it.

During synthesis, each segment is sent to the online Edge TTS service. Do not use this workflow for content that must not be processed by a third-party TTS provider.

## Local development

```bash
python -m pip install -r requirements.txt
```

`worker/run_job.py` runs inside GitHub Actions and needs `ffmpeg` for audiobook merging. GitHub Actions packages artifacts as ZIP downloads; the files inside those ZIPs are plain `.mp3` files.

## Ngọc Huyền Cloud — restored original Piper

Existing voices remain `piper-ngochuyen`, `vi-VN-HoaiMyNeural`, and `vi-VN-NamMinhNeural`. Previously removed VieNeu IDs are still rejected; the new Truyện Đọc Việt ID below is separate.

Ngọc Huyền uses the original `nmh19xx/mhtools-piper-voices/ngochuyennew.onnx` model (SHA-256 `88bc21477831dd99759cff164f0ab270e258faf435d01741f0211ff8620255e2`) and matching config (`c5d8d0f6564925f7b5933a6baf2dcb1529dd06fb6922da4a13ca3d6e7f09a26c`).

The synthesis path is restored from commit `9d6bb56f0e3d3b801d4c65851291896bf0412aa0`: Piper 1.3.0 CLI, native model settings, length-scale speed control, 0.24-second sentence silence and direct 128 kbps MP3 encoding. The PCM alignment fix is retained. Later model replacements, phoneme modifications, EQ and compression profiles are not applied.

The app defaults NH Cloud to 1.25x. Nam Minh and Hoài My keep one chapter per matrix group; NH Cloud keeps two. Existing `auN.mp3`, history and artifact download behavior are retained.

CI renders a short sample through the production entry point and uploads `ngoc-huyen-cloud-original`. Technical checks do not establish perceptual voice quality.



## Truyện Đọc Việt — VieNeu v3 Turbo (sample 02)

New optional engine, independent of the three existing voices. It uses the approved sample 02 voice profile from the private Kaggle experiment. No voice embedding, reference recording, or sample audio is stored in Git.

1. Extract `profiles/truyen_doc_viet_v3_02.json` from your private Kaggle output ZIP.
2. Under **Settings → Secrets and variables → Actions → New repository secret**, create `TDV_VIENEU_PROFILE`. Paste the entire JSON file as its value. The worker validates the exact selected sample without printing its content. Do not put this value in a Git commit or job payload.
3. Use **Actions → Test Truyen Doc Viet → Run workflow** to check that the engine can synthesize a short MP3. This manual test neither uploads audio nor stores the secret in cache.
4. For production audio requests, use the new voice ID `vieneu-truyendocviet` in the normal JSON payload. Default `rate: 1.0` matches the Kaggle voice; 0.5–2.0 adjusts tempo through FFmpeg without pitch shifting. The worker uses two consecutive chapters per group and retains the same final MP3 and manifest protocol. The desktop app must expose this voice ID separately to select it from the UI.

The worker installs `vieneu==3.9.1` only for this voice, runs CPU/ONNX fp32, and caches only the public model weights. Nam Minh, Hoài My, Ngọc Huyền and the original Piper model/runtime are unchanged. A missing or incorrect secret fails closed; there is no fallback to another voice.

**Privacy:** The profile is private, but the existing audio workflow runs in this public repository and its story payload and audio artifacts have the exposure described above. Do not send private content or use the voice if this exposure is not acceptable. The manual test does not upload generated audio.
