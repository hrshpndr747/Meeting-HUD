# Meeting HUD 1.6 checks

Use a short synthetic conversation and headphones. Check permissions before using real audio or a cloud provider.

## Windows checks

1. Follow [UPGRADE.md](UPGRADE.md) for package, diagnostic and smoke checks. Verify the compact overlay, hover controls, resizing, shortcut, tray restore and close. Check capture exclusion separately in every sharing tool you use, including chat and Settings.
2. Select your microphone and test its meter. Configure chat before starting. Start captions with the intended default output and microphone. Confirm that both channels receive speech.
3. Speak a short phrase, a long sentence and a Hindi/English phrase. Keep the HUD open through a long transcript. Test narrow and wide windows and 11, 15 and 22 pt. Verify that the active words are centered, the last line is fully visible and moving the pointer does not move text.
4. Scroll up, continue speaking and check that the line under review stays put. Click **Back to live**. Repeat with interim recognition and while chat is open.
5. Play “Dev will prepare the presentation. It was due Thursday. We moved it to Friday at 3 PM.” Select **Catch up**. Verify the timestamps and the audio source. Ask “When is it due?” and “Who will prepare it?” Check the correction and follow-up. Ask “बजट कितना है?” and check that the answer acknowledges missing information.
6. Keep speaking during an answer. Switch views, ask about the new speech, stop a request and retry. Check that a cancelled answer never replaces the new one. Pause capture, switch views and confirm that capture stays paused.
7. Start a new meeting while a request is pending. Confirm clearing. Verify no old question, answer, draft or audio appears. Close and restart to confirm the history is empty.
8. With Ollama unavailable, try Catch up and a topic question. Expect recent words or an actionable error with any matching captions. Check that captions continue and cloud services stay off. If testing a cloud provider, explicitly choose it and verify the account, quota and model in use.

## Measure latency

Close the HUD and use `run_latency.bat` to launch paused with metadata-only timing enabled. Resume and repeat short and long questions. Keep the first cold request separate from warm requests. Then run the summarizer from the application directory.

```powershell
.\.venv\Scripts\python.exe summarize_latency.py --logs logs --out logs\latency-summary.json
```

Compare p50 and p95 for `chat_replay` (direct quotes), `chat_matches` (initial matching passages), `chat_first_text` (first generated text) and `chat_completed` (full generated answer). Timings start at submission, before the background queue. They exclude physical display delay. Review failures and cancellations separately. Older timing logs may include historical metrics.

## Development verification

Linux, Python 3.11, PyQt 6.9.1 offscreen and simulated Windows devices were used for the automated tests. A separate controller check exercised smoke mode and both speech routes with simulated capture. PowerShell 7 on Linux applied the update to a disposable 1.5 installation with a simulated process list. A forced version failure restored the original files. A separate check preserved a customized retired module.

A synthesized voice clip also passed through the local Whisper small model, the live HUD and Ollama. The answer correctly cited the launch date. A matching excerpt arrived about 4 ms after asking and the cold model began generating after 19 seconds.

A CPU-only run using local Ollama and `qwen3:4b-instruct` with synthetic captions correctly handled the moved deadline, owner, missing budget and a Hindi question. A cold request took about 23 seconds to start. Generated text appeared in about 2.4–3.8 seconds for the warm interactive sequence. After 12,000 simulated captions, 21 Catch up actions took a median of about 3.5 ms from submission to the Qt result handler. These are examples on one test machine. Windows audio hardware, GPU behavior, screen sharing and live cloud accounts require separate checks.
