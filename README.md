# SANH-TRUYEN-AUDIO

Public GitHub Actions worker for the SẢNH TRUYỆN Windows desktop app.

- Receives a plain UTF-8 JSON job payload from a temporary branch.
- Creates one audio job and MP3 per chapter for Nam Minh and Hoài My; Piper and VieNeu keep up to two consecutive chapters per group.
- Combines any introductory narration before the first chapter with that first chapter, without adding a separate introductory job.
- Sends each group to Vietnamese Edge TTS in one synthesis stream, or to Piper for Ngọc Huyền. Edge TTS handles its own protocol-sized text messages inside that stream; SẢNH TRUYỆN does not create extra MP3 files for those internal messages.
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

The app dispatches `.github/workflows/generate-audio-mp3.yml` on `main`, passing `job_id` and `payload_branch`. The preparation job creates one matrix entry per chapter for Nam Minh and Hoài My, or per group of up to two chapters for Piper and VieNeu. The worker derives this policy from the voice even if an older app sends chapters_per_group=2. Each matrix job downloads the payload, synthesizes its whole chapter group into a single MP3, and uploads a file such as `tts 001-015.mp3`. The workflow requests up to 50 chapter jobs at once, subject to GitHub runner and account concurrency limits. The merge job downloads all chapter artifacts, validates that every expected chapter exists exactly once, and concatenates them in source order.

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

## Ngọc Huyền (Piper)

The client can send `"voice": "piper-ngochuyen"` with the existing numeric `rate` field (e.g. 1.15). The workflow installs Piper 1.3.0 only for this voice, downloads the user-approved **sample 4** Ngọc Huyền ONNX model and its matching config from [goodaisss/Model-Piper](https://huggingface.co/goodaisss/Model-Piper) at revision `3c6610c80a69476e03f8678f8b7076d5d5d8e5e6` (repository declares Apache-2.0), verifies both SHA-256 hashes, and caches this model separately from the previous NHnew voice. The model SHA-256 is `5bbefc3f04100e09c2ca8af55cb93e100df0f227cd2ef3c3d5062145d5c25a52`; the config SHA-256 is `47d31566787ff1f8a5697ffe392ee6918c706971e901498191ae60adce648874`. The `piper-soft-v3-even` profile keeps the approved sample 4 model, noise 0.5/0.5, punctuation pauses, pitch-preserving playback speed, and gentle EQ. A downward RMS compressor (threshold 0.16, ratio 4:1, attack 5 ms, release 180 ms, unity makeup gain) attenuates isolated loud syllables before the final limiter. After suppressing sudden loud syllables, EBU R128 loudness normalization targets -18 LUFS, a 4 LU loudness range, and -2 dBTP. This restores a clear listening level instead of leaving the whole audiobook quiet. Audio is resampled to 22.05 kHz before the final limiter; no pitch shifting is applied. Existing MP3 files need a separate audio pass; new Cloud jobs apply this control during encoding. The desktop Cloud selection defaults to 1.25x. CI generates the approved reference through `worker.run_job.synthesize_piper` at 1.25x and uploads it as `ngoc-huyen-cloud-approved-sample4`. Each two-chapter group is synthesized on CPU and encoded as mono 22.05 kHz MP3, 128 kbps. The existing final artifact protocol is unchanged. Piper runs as a separate GPL-3.0-or-later program. The client must explicitly send this voice ID to use cloud synthesis. Respect GitHub Actions usage policies and only submit text you are authorized to process and disclose.

## Ngọc Huyền VieNeu mới

Select **Ngọc Huyền VieNeu mới** in the desktop app. The voice ID is `vieneu-ngochuyen-v2`. It replaces the retired `vieneu-ngochuyen` built-in preset path with a freshly enrolled voice in `voices/ngoc-huyen-v2.vieneu.json`, derived from the user's supplied 30.08-second WAV recording. The enrollment uses a 6.9-second excerpt between pauses (12.4–19.3 seconds). The user approved publishing voice presets in this repository.

Both VieNeu voices use version **3.8.7**, ONNX CPU FP32, with explicit speaker embeddings and reference codes. No name-based built-in speaker lookup or fallback to a different voice is used. Foreign names are kept intact and native punctuation handling is retained. The updated app initially selects 1.25x for Ngọc Huyền VieNeu mới and 1.0x for Giọng riêng VieNeu. A bad preset stops the job before matrix synthesis.

Requests from older or already-running desktop apps that still send `vieneu-ngochuyen` are normalized to `vieneu-ngochuyen-v2`. Dependency installation, synthesis, and merging use the same normalized ID, so these requests use the rebuilt voice. Unknown voice IDs fail during preparation with the requested ID in the error message.

**Ngọc Huyền Cloud (`piper-ngochuyen`) remains the existing Piper voice.** Its model, checksum verification, synthesis settings, and routing are unchanged.

## Giọng riêng VieNeu Cloud

Select **Giọng riêng VieNeu** in the updated Windows app. It sends `"voice": "vieneu-giong-rieng"` using the same job, two-chapter grouping, MP3 merge and artifact-download protocol as the other cloud voices. The default playback speed for this selection is 1.0x, matching the approved listening previews.

This voice uses VieNeu v3 Turbo **3.8.7**, ONNX CPU FP32, with the enrolled speaker embedding and reference codes in `voices/giong-rieng.vieneu.json`. The user explicitly approved publishing this voice preset in this public repository. The preset is reusable without the original reference recording and requires no Actions Secret. A missing or invalid preset stops the job instead of falling back to a different speaker. Native Vietnamese/English phonemization and punctuation handling are retained; unusual names still need listening checks.

The **Custom VieNeu voice check** workflow validates the preset and synthesizes a two-chapter listening sample after relevant changes. Download the `giong-rieng-cloud-listening-test` artifact to hear it.

## Ngọc Huyền Cloud — approved soft Piper profile

The `piper-ngochuyen` voice uses the original verified Piper model with the user-approved listening sample #1 settings: generator noise 0.5/0.5, native Vietnamese phonemes, and a gentle high-pass / treble EQ / peak limiter. Foreign-name phrases retain the mixed English/Vietnamese phonemizer. No VieNeu clone is used for this voice.

Speech is generated at the model's natural pace, globally levelled with bounded memory, and sped up with FFmpeg `atempo`, preserving pitch. The updated desktop app defaults this voice to 1.25x when selected. Existing apps can select 1.25x manually.

At base speed, commas pause 180 ms; periods and explicit line breaks pause 380 ms. A period followed by line breaks creates one pause. Repeated spaces stay silent. Exceptional unpunctuated long phrases use a 40 ms continuation gap without adding a full stop. All pauses scale with the selected playback speed.

The worker keeps one Piper model load per chapter group, the same model checksum and voice ID, and two chapters per group for Piper. Nam Minh and Hoài My retain one chapter per group. Existing workflow runs stay pinned to their starting commit.

Worker checks synthesize real Piper chapter groups and a foreign-name / punctuation sample, validate PCM levels and playback speed, and publish `piper-prosody-listening-test` for review.

