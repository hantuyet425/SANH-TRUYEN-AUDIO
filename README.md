# SANH-TRUYEN-AUDIO

Public GitHub Actions worker for the SẢNH TRUYỆN Windows desktop app.

- Receives a plain UTF-8 JSON job payload from a temporary branch.
- Creates one MP3 per chapter for Edge TTS Nam Minh and Hoài My; all Piper voices create one AAC-LC M4A per group of up to two consecutive chapters.
- Combines any introductory narration before the first chapter with that first chapter, without adding a separate introductory job.
- Sends each group to Vietnamese Edge TTS in one synthesis stream, or to Piper for Ngọc Huyền. Edge TTS handles its own protocol-sized text messages inside that stream; SẢNH TRUYỆN does not create extra MP3 files for those internal messages.
- Creates one visible GitHub Actions matrix job per chapter group, named `TTS 001/015`, `TTS 002/015`, and so on.
- Uploads one audio file per job, then merges files in source order with FFmpeg stream copy (no second encode) into exactly one final `auN.mp3` (Edge) or `auN.m4a` (Piper).
- Stores the final audio as a draft GitHub Release asset, or uploads the final artifact named `auN` containing the audio file and `manifest.json` if the Release is unavailable.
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

The app dispatches `.github/workflows/generate-audio-mp3.yml` on `main`, passing `job_id` and `payload_branch`. The preparation job creates one matrix entry per chapter for Nam Minh and Hoài My, or per group of up to two chapters for any Piper voice. The worker derives this policy from the voice even if an older app sends chapters_per_group=2. Each matrix job downloads the payload, synthesizes its whole chapter group into one native-format audio file, and uploads a file such as `tts 001-015.mp3` (Edge) or `tts 001-015.m4a` (Piper). The workflow requests up to 50 chapter jobs at once, subject to GitHub runner and account concurrency limits. The merge job downloads all chapter artifacts, validates that every expected chapter exists exactly once, and concatenates them in source order.

The final file keeps the run number: `auN.mp3` for Edge TTS (native MP3, unchanged) and `auN.m4a` for all Piper voices (AAC-LC, 64 kbps target bitrate, 22,050 Hz mono). The draft Release tag and the fallback artifact name still use `auN`. The fallback ZIP contains the audio file and `manifest.json`, whose `audio_file` field gives the exact filename.

Desktop clients must accept both `.mp3` and `.m4a` Release assets and ZIP audio files, preserve their filename extension, and keep existing MP3 download/history support. The workflow filename and dispatch inputs are unchanged.

## Privacy and retention

**This repository is public and this workflow does not encrypt story text or audio.** While a job is running, the source text is present in its temporary public Git branch and in the short-lived payload artifact. The generated chapter audio artifacts and final audiobook artifact are also ordinary, unencrypted files. Anyone who can read this public repository may be able to access branch contents while published and workflow artifacts while they remain available.

The cleanup job deletes the temporary branch reference, but deleting a branch is not a guarantee that the underlying Git objects are immediately erased. Artifacts expire after **1 day**. Do not use this workflow for private, confidential, or copyrighted text/audio that must not be publicly accessible. To reduce exposure without AES, make this worker repository private before sending story text to it.

During synthesis, each segment is sent to the online Edge TTS service. Do not use this workflow for content that must not be processed by a third-party TTS provider.

## Local development

```bash
python -m pip install -r requirements.txt
```

`worker/run_job.py` runs inside GitHub Actions and needs `ffmpeg` for audiobook merging. GitHub Actions packages artifacts as ZIP downloads; the files inside those ZIPs are plain `.mp3` or `.m4a` files.

## Ngọc Huyền Cloud — restored original Piper

Existing voices remain `piper-ngochuyen`, `vi-VN-HoaiMyNeural`, and `vi-VN-NamMinhNeural`. Two separate community Piper voices, `piper-hoaimy` and `piper-namminh`, are also supported. Removed voice IDs are rejected.

Ngọc Huyền uses the original `nmh19xx/mhtools-piper-voices/ngochuyennew.onnx` model (SHA-256 `88bc21477831dd99759cff164f0ab270e258faf435d01741f0211ff8620255e2`) and matching config (`c5d8d0f6564925f7b5933a6baf2dcb1529dd06fb6922da4a13ca3d6e7f09a26c`).

The synthesis path is restored from commit `9d6bb56f0e3d3b801d4c65851291896bf0412aa0`: Piper 1.3.0 CLI, native model settings, length-scale speed control, 0.24-second sentence silence with direct AAC-LC M4A encoding at a target bitrate of 64 kbps. The PCM alignment fix is retained. Later model replacements, phoneme modifications, EQ and compression profiles are not applied.

The app defaults NH Cloud to 1.25x. Nam Minh and Hoài My keep one chapter per matrix group; NH Cloud keeps two. The workflow and run numbering are retained; new Piper results use `auN.m4a`, while Edge results keep `auN.mp3`.

CI renders a short sample through the production entry point and uploads `ngoc-huyen-cloud-original`. Technical checks do not establish perceptual voice quality.

### Hoài My Piper / Nam Minh Piper

The separate selections use community models from [congchualong/piper-voices](https://huggingface.co/congchualong/piper-voices) (repository declares Apache-2.0), pinned to revision `f792c6a4e0d8c628a109d7b0b54cc4c8ec1726d2`. Both ONNX and matching JSON are independently SHA-256 verified. Models are downloaded only for the selected voice, cached independently, and shared with its chapter jobs. They use Piper 1.3.0, CPU inference, 22,050 Hz mono and AAC-LC M4A with a 64 kbps target bitrate; up to two consecutive chapters per group. These community voices are not Microsoft Edge model weights; speech quality and resemblance can differ. Existing Edge voices and original Ngọc Huyền Cloud routing remain unchanged.

