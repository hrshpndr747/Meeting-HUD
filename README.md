# Meeting HUD 1.6.0

Meeting HUD is a compact Windows overlay for live captions and questions about the current meeting. **Ask meeting** replaces English translation. Both your microphone and Windows playback keep transcribing while you ask a question.

[Install on Windows](SETUP.md) · [Update an existing installation](UPGRADE.md) · [Test the HUD](TESTING-1.6.md)

## Follow the conversation

Hover over the HUD to reveal the controls. The active caption stays centered in the window. If it wraps beyond the available height, the latest complete lines stay visible. Scroll up to read earlier captions without being pulled forward by new words. **Back to live**, scrolling to the end or **Ctrl+1** resumes following.

Drag the caption area to move the window. Use its corner grip to resize. Settings offers 11–22 pt captions and two or three lines at the initial size. The HUD remembers your compact height while chat is open.

## Ask about the meeting

Press **Ctrl+2** or select **Ask meeting**. Captions remain visible above chat.

- **Catch up** immediately shows recent words with elapsed timestamps and their audio source. It works without a chat model, key or network connection. Try “What was he saying earlier?” or “अभी क्या कहा?”
- For a specific point, type a question and press **Enter**. Try “What changed about the Friday deadline?” or “बजट के बारे में क्या तय हुआ?” Matching captions appear while the answer streams. Ask a follow-up or use **Decisions** or **Next steps**.
- **Stop** or **Escape** cancels a pending answer. Returning to Live transcript lets the answer finish in the background.
- Choose **New meeting**, then confirm **Clear chat & captions?** to start fresh. This clears both histories and discards outstanding speech and chat results.

Timestamps indicate when captions arrived relative to starting the HUD or a new meeting. **Meeting** identifies playback and **Mic** identifies microphone input. The app cannot reliably identify individual voices. Interim words may change. Check important details against the source captions.

## Choose a chat model

Chat defaults to **Local Ollama** even if a previous release used a cloud translator. Install [Ollama for Windows](https://ollama.com/download/windows), start it and run `ollama pull qwen3:4b-instruct` if that model is missing. Choose a different installed model in **Settings → Meeting chat**. If the model is unavailable, chat shows the error and any matching text. Live captions and Catch up still work.

For cloud chat, select Groq or Gemini under **Meeting chat**, supply the provider key, load a compatible text model and explicitly enable cloud services. Saving restarts the HUD and clears the session. Configure this before your meeting. Speech and chat providers are independent.

Responses start streaming as soon as the provider returns text. A small warm model or fast cloud endpoint can help. The first local question may wait for the model to load. A one- or two-second answer depends on hardware, context length, provider and network. See [timing checks](TESTING-1.6.md).

## Controls

| Action | Control |
| --- | --- |
| Compact view and resume following | Ctrl+1 or Live transcript |
| Open chat and focus the question | Ctrl+2 or Ask meeting |
| Submit a question | Enter or Ask |
| Stop an answer | Escape or Stop |
| Pause or resume both audio sources | Pause or play icon |
| Open or close Settings | Ctrl+, or gear icon |
| Hide or restore globally | Ctrl+Shift+H or tray icon |

Keyboard commands other than the global shortcut require focus on the HUD. Hiding the window leaves capture running. Opening Settings pauses it and cancels a pending answer. Closing Settings restores the previous pause state.

## Privacy and limits

- Captions and chat stay in memory until cleared or the app exits. Scrollback keeps 500 completed captions. Questions can search up to 15,000 completed captions or one million characters, whichever fills first, plus current interim text. Catch up shows up to 16 snippets from the 30 seconds ending at the latest caption.
- Chat selects recent passages, keyword matches, nearby lines and a sample across the meeting. Long meetings, paraphrases and recognition errors can leave out context. Ask about a specific name or phrase to narrow the search.
- Cloud speech sends audio. Cloud chat sends the question, selected excerpts and up to two recent chat turns when you ask. Catch up runs locally. The HUD never automatically switches to a paid provider. Provider policies and charges apply. Use only with appropriate permission.
- The HUD saves keys using Windows account encryption. It does not write captions or chat to its logs. The window uses Windows capture exclusion. Verify this with your actual sharing software before relying on it.

Launch via the existing shortcut or `Launch_HUD.vbs`. Use `--paused` to start paused or `main.py --smoke-ui` for a UI check without starting workers. The source targets Windows x64, Python 3.11 and the existing dependency lock.
