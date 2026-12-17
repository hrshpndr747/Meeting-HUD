# Windows setup and model selection

For an installed copy, follow [UPGRADE.md](UPGRADE.md). These instructions are for a fresh installation of Meeting HUD 1.6.

## 1. Choose a folder

Extract the GitHub ZIP to a writable folder under your Windows account. Work in the folder containing `main.py`. The target is Windows 11 x64 or Windows 10 build 19041 and above. Generate a fresh shortcut for this location and create the virtual environment here. Reuse a complete Whisper cache if available.

Non-secret preferences live under `%APPDATA%\MeetingHUD`. Provider keys are stored separately with Windows account encryption. Avoid storing plaintext keys in project files.

## 2. Prerequisites

- Install 64-bit CPython 3.11 including the `py` launcher.
- Install/repair the x64 [Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
- For CUDA, install an [NVIDIA driver](https://www.nvidia.com/Download/index.aspx) compatible with CUDA 12.8. Check `nvidia-smi`; the integrated Radeon GPU does not provide CUDA.
- Allow desktop microphone access in Windows privacy settings. Select the intended default microphone and output device in Windows and use the same output in your meeting app.
- Use a headset to reduce duplicate capture of speakers through the microphone. No virtual audio cables are required.

Run `setup.bat` once. It creates the venv, installs the pinned packages, runs `pip check`, and creates `Meeting HUD.lnk`. Setup intentionally shows a console so installation errors are visible. Large downloads are expected: the three NVIDIA runtime wheels alone are about 1.33 GB compressed, plus speech and language models. Allow at least 12 GB free disk space for the recommended setup and caches.

Equivalent PowerShell installation, from the project folder:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt -r requirements-gpu.txt
.\.venv\Scripts\python.exe -m pip check
```

The GPU pins are cuBLAS `12.8.5.5`, cuDNN `9.10.2.21`, and NVRTC `12.8.93`. No CUDA compiler/toolkit or PyTorch is required by the application. PyTorch's optional file is only for separate diagnostics. CPU-only users can omit `requirements-gpu.txt` and select CPU in Settings; inference can be substantially slower.

The dependency metadata and Windows CPython 3.11 wheel availability were checked during the earlier dependency audit. A full Windows installation is still an acceptance test, not something proved by the Linux unit tests.

## 3. Completely local, no API payment

Install [Ollama for Windows](https://ollama.com/download/windows). Run:

```powershell
ollama pull qwen3:4b-instruct
```

Keep Ollama running at `127.0.0.1:11434`. The HUD checks the model before sending questions and rejects remote aliases and models without text-generation capability. Local chat follows no redirects or proxy settings. For captions and **Catch up** alone you can skip Ollama.

| Setting | Provider | Default model |
| --- | --- | --- |
| Live transcript | Local Whisper | `small` |
| Meeting chat | Local Ollama | `qwen3:4b-instruct` |

Whisper weights download to the project’s `models` folder on first use. Ollama manages its own cache. Set `HUD_OFFLINE=1` after caching to prevent Whisper downloads. This flag alone does not disable explicitly selected cloud services.

Whisper and chat run concurrently. Ollama keeps its model warm for five minutes after a request. Both models may compete for memory. For limited graphics memory try a smaller local model or select CPU for Whisper. A cold start can take several seconds. Compare warm and cold latency separately using [TESTING-1.6.md](TESTING-1.6.md).

## 4. Optional cloud providers

1. Open Settings with **Ctrl+,**. Select **Live transcript** or **Meeting chat**. You can keep either one local.
2. Choose Gemini or Groq, enter the corresponding key in the masked field and select **Load models**. This checks the model list without sending meeting content. Choose a compatible model available to your account. Quotas, access and pricing depend on the provider.
3. For Gemini captions choose a transcribe-live model with bidirectional support. For Groq captions choose a Whisper model. Chat requires a text-generation model. Gemini chat requests low thinking settings where supported.
4. Enable cloud services and save before a meeting. Saving restarts the app and clears the session. Cloud speech sends audio. Cloud chat sends selected transcript excerpts, recent chat context and your question. No automatic provider switch occurs.

### Microphone selection, Hindi/Hinglish and noise

1. Open Settings → Live transcript. Click **Select mic**, choose your headset, then **Test 5 sec**. Speak normally; the level meter stays local and no test audio goes to a model.
2. If quiet, move the mic nearer or adjust Windows input level. If clipping, lower gain. Keep the meeting on headphones; RNNoise is not acoustic echo cancellation.
3. Local Hindi ASR uses `hi`; compare `auto` on your mixed-language speech. Gemini live ASR uses Hindi plus Indian English hints for `hi`, automatic detection for other language codes.
4. Add a short comma-separated glossary of your names/technical terms. Vocabulary is a hint, not a replacement for clear speech.
5. Optional: close the app, run **setup_noise.bat**, relaunch, enable **Reduce microphone noise**, and repeat the test. This downloads a hash-verified PyRNNoise 0.4.5 Windows wheel and extracts only its native RNNoise DLL/license; unrelated Python plotting/FFmpeg packages are not installed. The DLL and models are not shipped in this source ZIP.
6. Compare noise suppression off/on with the same phrases, then Save and restart. Suppression affects the mic only, runs at 48 kHz before ASR resampling to 16 kHz. It may harm very quiet speech; leave it off if recognition worsens.

The saved microphone name is resolved against fresh WASAPI enumeration, never a stale numeric device index. If names are duplicated, rename one in Windows or follow the Windows default. A missing selected mic is reported; the app does not quietly record another device.

### Prepare the selected local models

After choosing and saving your models, run **prepare_models.bat** before the first meeting. It downloads only the selected local Whisper models and pulls the selected Ollama tag. Keep Ollama running. It shows download progress in a console and performs no cloud speech or chat request. Downloads may be several GB and are intentionally separate from normal quiet launch.

## 5. Run without CMD

Use **Meeting HUD.lnk** created by setup. Alternatively use `Launch_HUD.vbs` where Windows Script Host is enabled. These launch `.venv\Scripts\pythonw.exe` through the supervisor, keep no CMD open, prevent duplicate instances of the same project on the same Windows desktop and restart after saved settings.

`run.bat` is a compatibility launcher; Windows may briefly flash a console when a batch file is double-clicked. Use the shortcut or VBS for zero-console launching. `run_debug.bat` intentionally keeps diagnostic output visible on failure. When starting `main.py` directly, settings save exits with code 75; launch it again to apply settings. The supervisor handles that restart automatically.

Double-clicking the shortcut while the HUD is running sends a restore request instead of opening a second HUD or showing a blocking “already running” message. The supervisor keeps that event alive across startup and Settings restart. The HUD verifies capture protection before becoming visible. Foreground focus is best effort.

Startup fixes include returning `(False, 0)` for unhandled native events (instead of the SIP base call implicated in your report), and preloading ONNX Runtime before Qt. These preserve the workarounds from the supplied Windows report; the exact cause of every earlier crash is not independently proven here.

Logs go into `meeting_hud/logs`: `startup.log`, `console.log`, `native.log`, and the supervisor's `launcher.log`. The app does not log transcript/audio/key values. Native crash traces and model-download failures may contain local paths. Rotate/review logs before sharing. A startup failure produces a launcher message with the log folder instead of silently disappearing.

## 6. Diagnostics and operation

```powershell
.\.venv\Scripts\python.exe main.py --version
.\.venv\Scripts\python.exe main.py --diagnose --report diagnostics.json
.\.venv\Scripts\python.exe main.py --diagnose --check-model --report diagnostics.json
```

Ordinary diagnostics enumerate devices, inspect native packages and test Silero with generated silence. The local Ollama probe checks model metadata without sending speech or questions. The optional `--check-model` loads the selected local Whisper model and may download it. Inspect `model.stages.live`. A first download can exceed the 300-second probe timeout.

Minimize or press Ctrl+Shift+H to hide the overlay. Restore with the same shortcut or the tray icon. Captions continue while hidden and while chatting. Opening Settings pauses capture and cancels a pending answer. Closing Settings restores the preceding pause state.

## 7. Advanced environment settings

UI settings persist across restarts. Explicit environment variables take precedence; the UI reports a conflict instead of pretending a changed value will apply. Variables below affect the current shell and its child processes when set with PowerShell `$env:NAME = 'value'`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `HUD_BACKEND`, `HUD_MODEL` | `local`, `small` | Live recognition provider/model |
| `HUD_CHAT_PROVIDER` | `ollama` | `ollama`, `gemini` or `groq` |
| `HUD_OLLAMA_MODEL` | `qwen3:4b-instruct` | Explicit local model:tag |
| `HUD_GEMINI_MODEL` | empty | Exact returned Gemini model ID |
| `HUD_TEXT_MODEL` | `llama-3.3-70b-versatile` | Groq text model; use discovery to check availability |
| `HUD_CLOUD_ENABLED` | `0` | Must be `1` for cloud speech/text generation |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | unset | Optional environment credentials; never paste keys into source files |
| `HUD_DEVICE`, `HUD_CPU_THREADS` | `auto`, `6` | Compute choice and CPU thread count |
| `HUD_TRANSCRIPT_LANGUAGE` | `auto` | Recognition language |
| `HUD_INITIAL_PROMPT` | empty | Fixed glossary of names/terms, at most 200 characters |
| `HUD_MICROPHONE` | empty | Stable `wasapi:` name; empty follows Windows default |
| `HUD_NOISE_SUPPRESSION` | `0` | `1` enables the optional RNNoise mic filter |
| `HUD_CAPTION_FONT_PT`, `HUD_CAPTION_LINES` | `15`, `2` | 11–22 pt, two or three lines |
| `HUD_MIN_CHUNK_MS`, `HUD_MAX_CHUNK_MS`, `HUD_PAUSE_MS` | `800`, `3000`, `240` | Live caption segmentation only |
| `HUD_ENERGY_FLOOR` | `0.003` | Capture threshold; lower slightly for quiet microphones |
| `HUD_MODEL_CACHE` | project `models` folder | Whisper download/cache directory |
| `HUD_OFFLINE` | `0` | `1` requires already-cached Whisper weights |
| `HUD_CUDA_BIN` | unset | Optional absolute DLL directories, separated by semicolons |

Use a glossary like `Project Lotus, Rohan, Kubernetes, invoice reconciliation.` It biases recognition toward vocabulary but does not guarantee exact names. No old transcript is accumulated into the glossary.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| App immediately exits | Use the newly generated shortcut; open `logs`, then run `run_debug.bat` |
| ONNX/Qt startup error | Repair pinned packages and x64 VC++ runtime; do not move Qt imports before bootstrap |
| Missing CUDA DLL / loader error 126 | Install GPU requirements in the same venv; remove stale `HUD_CUDA_BIN`; inspect diagnostics |
| CPU on the RTX laptop | Check driver, available VRAM, diagnostic fallback reason and selected device |
| No meeting audio | Match the meeting output to the Windows default output; inspect WASAPI loopback in diagnostics |
| No mic captions | Use Select mic and Test 5 sec, then check permissions, mute and input volume |
| Ollama unavailable or model missing | Start Ollama, pull the configured tag and ask again |
| Chat model slow | Check local memory, try a smaller model and use Catch up to see immediate quotes |
| Model list empty/HTTP error | Check provider key/access/quota; model discovery does not prove generation entitlement |
| Save blocked by environment | Remove the named environment override or edit that variable before restarting |
| Double meeting text | Use a headset; acoustic echo cancellation is not implemented |
| Display-affinity/hotkey failure | Fix the reported Windows/hotkey issue; no unprotected display bypass is offered |

Primary references: [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [CTranslate2](https://opennmt.net/CTranslate2/installation.html), [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch), [Gemini models API](https://ai.google.dev/api/models), [Gemini billing](https://ai.google.dev/gemini-api/docs/billing), [Groq models](https://console.groq.com/docs/models), [Ollama API](https://docs.ollama.com/api), [Windows display affinity](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowdisplayaffinity).

Gemini speech references: [audio transcription](https://ai.google.dev/gemini-api/docs/transcribe), [live transcription](https://ai.google.dev/gemini-api/docs/live-api/live-transcribe), [Interactions API](https://ai.google.dev/api/interactions-api). Noise: [RNNoise](https://github.com/xiph/rnnoise), [pinned PyRNNoise wheel](https://pypi.org/project/pyrnnoise/0.4.5/).
