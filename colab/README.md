# Train NH voice with Piper on Colab

[Open the notebook in Colab](https://colab.research.google.com/github/hantuyet425/SANH-TRUYEN-AUDIO/blob/main/colab/Train_NHnew_Piper.ipynb).

This notebook prepares a single-speaker Vietnamese dataset, runs a short training preflight, fine-tunes Piper, saves rotating checkpoints to Drive, and exports ONNX plus its matching JSON. It does not replace the deployed Cloud voice.

Use the separately supplied `NHnew_Colab_Data.zip` or a clean reference recording. ASR transcripts are drafts. Automatic mode selects high-confidence clips but records them as unverified. To improve English/name pronunciation, include correctly spoken training examples; Vietnamese-only data cannot guarantee English accuracy.

The trainer is pinned to OHF-Voice/piper1-gpl commit `f75591b90419460f8ae6414389ebe313b6cfbe73`. If an original NH checkpoint is available, set `INITIAL_CHECKPOINT`. Otherwise the default is the official Lessac medium checkpoint, pinned to dataset revision `97200aff5bea3736d7eb75488b56cc6f50af9cab`; the NH voice is learned from the reference audio. This is not direct continuation of an ONNX model.

Select a T4 GPU and run the cells in order. `RUN_MODE=train` performs a technical smoke run before the long run. The two-epoch smoke model is not a finished voice. Training can need several Colab sessions. With Drive enabled, keep RUN_NAME and the dataset/configuration unchanged to resume; three complete checkpoints are retained. Without Drive, Colab storage is temporary and the final download includes the checkpoint.

Exported models are tested using an isolated Piper 1.3.0 runtime and the same speech frontend as the desktop Cloud worker. Compare the supplied Vietnamese, foreign-name, and continuous-reading samples before using a checkpoint in production.

Local validation covers notebook syntax and dataset helper tests. GPU execution and speech quality must be verified in Colab; no trained model is included in this repository.

If Colab refuses a GPU because of usage limits, [prepare the data on CPU](https://colab.research.google.com/github/hantuyet425/SANH-TRUYEN-AUDIO/blob/main/colab/Prepare_NHnew_Data_CPU.ipynb). This uses the same Whisper model with CPU int8, saves the source ZIP and prepared dataset to Drive, and does not train or export a voice. When a GPU becomes available, use the training notebook with the same RUN_NAME to restore the dataset.

Each training session has a fresh six-hour budget, checked at epoch boundaries. Resuming a checkpoint starts a new session budget, while retaining the optimizer, epoch and learning-rate progress. This avoids restoring an exhausted cumulative Lightning timer and stopping immediately after resuming.
