"""Cancellable Ollama, Groq and Gemini chat streams with first-text and overall deadlines."""
from __future__ import annotations

import asyncio
import codecs
import json
import math
import re
import time
from email.utils import parsedate_to_datetime

import httpx

from meeting import SYSTEM_PROMPT
from network_io import provider_error


class StreamError(RuntimeError):
    pass

class StreamCancelled(RuntimeError):
    pass


def thinking_config(model):
    """Only set controls known for this model family; unknown models keep defaults."""
    if re.match(r'^gemini-2\.5-flash(?:-|$)', model):
        return {'thinkingBudget': 0}
    if re.match(r'^gemini-2\.5-pro(?:-|$)', model):
        return {'thinkingBudget': 128}
    if re.match(r'^gemini-(?:3|3\.1|3\.5|3\.6)-flash(?:-|$)', model):
        return {'thinkingLevel': 'minimal'}
    if re.match(r'^gemini-3(?:\.\d+)?-(?:flash|pro)(?:-|$)', model):
        return {'thinkingLevel': 'low'}
    return None


class ChatStream:
    def __init__(self, config, client=None, first_timeout=None, total_timeout=None):
        self.config, self.client = config, client
        self.owns_client = client is None
        local = config.chat_provider == "ollama"
        self.first_timeout = first_timeout if first_timeout is not None else (60. if local else 12.)
        self.total_timeout = total_timeout if total_timeout is not None else (90. if local else 35.)

    async def close(self):
        if self.owns_client and self.client is not None:
            await self.client.aclose()
            self.client = None

    async def _check_ollama(self):
        # Recheck every time in case a local tag has been replaced with a remote alias.
        async with self.client.stream("POST", "http://127.0.0.1:11434/api/show",
                                      json={"model": self.config.ollama_model}) as response:
            if response.status_code != 200:
                raise StreamError("Install the selected chat model in Ollama or choose one in Settings.")
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                raw.extend(chunk)
                if len(raw) > 1_000_000:
                    raise StreamError("Ollama returned an oversized model description.")
            info = json.loads(raw)
            if info.get("remote_host") or info.get("remote_model"):
                raise StreamError("That model uses a remote host. Choose a fully local Ollama model.")
            if "completion" not in info.get("capabilities", []):
                raise StreamError("Selected Ollama model cannot generate text. Choose a chat model.")

    def _request(self, text):
        cfg = self.config
        provider = cfg.chat_provider
        if provider != "ollama":
            if not cfg.cloud_enabled:
                raise StreamError("Cloud services are disabled. Choose local chat or enable cloud in Settings.")
            if not getattr(cfg, provider + "_api_key"):
                raise StreamError(f"Add a {provider} key in Settings or choose local chat.")
        if provider == "gemini":
            if not cfg.gemini_model:
                raise StreamError("Choose a Gemini chat model in Settings.")
            generation = {"temperature": 0, "maxOutputTokens": 512}
            thinking = thinking_config(cfg.gemini_model)
            if thinking:
                generation["thinkingConfig"] = thinking
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{cfg.gemini_model}:streamGenerateContent?alt=sse"
            body = {"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"role": "user", "parts": [{"text": text}]}],
                    "generationConfig": generation}
            return url, {"x-goog-api-key": cfg.gemini_api_key}, body
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}]
        if provider == "groq":
            body = {"model": cfg.text_model, "messages": messages, "stream": True,
                    "temperature": 0, "max_completion_tokens": 384}
            return "https://api.groq.com/openai/v1/chat/completions", {"Authorization": "Bearer " + cfg.groq_api_key}, body
        body = {"model": cfg.ollama_model, "messages": messages, "stream": True,
                "keep_alive": "5m", "options": {"temperature": 0, "num_predict": 384, "num_ctx": 4096}}
        return "http://127.0.0.1:11434/api/chat", {}, body

    async def answer(self, text, cancelled, on_partial=None):
        if cancelled():
            raise StreamCancelled()
        url, headers, body = self._request(text)
        if self.client is None:
            self.client = httpx.AsyncClient(timeout=httpx.Timeout(30, connect=5, write=10, pool=2),
                                            follow_redirects=False, trust_env=False)
        provider = self.config.chat_provider
        started = time.monotonic()
        saw_text = False

        def publish(value):
            nonlocal saw_text
            if cancelled():
                raise StreamCancelled()
            if value.strip():
                saw_text = True
                if on_partial:
                    on_partial(value)

        async def request():
            if provider == "ollama":
                await self._check_ollama()
            for attempt in range(2):
                if cancelled():
                    raise StreamCancelled()
                async with self.client.stream("POST", url, headers=headers, json=body) as response:
                    status = response.status_code
                    if status == 200:
                        return await self._consume(response, publish)
                    if attempt or (status != 429 and status < 500):
                        raise StreamError(provider_error(provider, status))
                    hint = response.headers.get("retry-after", ".4")
                    try:
                        delay = float(hint)
                    except ValueError:
                        try:
                            delay = parsedate_to_datetime(hint).timestamp() - time.time()
                        except (ValueError, TypeError, OverflowError):
                            delay = .4
                    if not math.isfinite(delay) or delay > 2:
                        raise StreamError(provider_error(provider, status))
                await asyncio.sleep(max(.25, delay))

        task = asyncio.create_task(request())
        try:
            while not task.done():
                if cancelled():
                    raise StreamCancelled()
                elapsed = time.monotonic() - started
                if elapsed >= self.total_timeout:
                    raise StreamError("Chat timed out. Try a narrower question.")
                if not saw_text and elapsed >= self.first_timeout:
                    raise StreamError("No answer arrived in time. Check the chat model and retry.")
                await asyncio.wait({task}, timeout=.03)
            if cancelled():
                raise StreamCancelled()
            return task.result()
        except httpx.HTTPError:
            raise StreamError("Start Ollama and pull the model selected in Settings, or choose another chat provider."
                              if provider == "ollama" else "Chat connection failed. Check your network and retry.") from None
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise StreamError("Invalid response from the chat model. Check Settings and retry.") from None
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _delta(self, data):
        if data.get("error") or data.get("promptFeedback", {}).get("blockReason"):
            raise StreamError("The chat model could not answer that question.")
        if self.config.chat_provider == "ollama":
            finish = (data.get("done_reason") or "stop") if data.get("done") else None
            return data.get("message", {}).get("content", ""), finish
        if self.config.chat_provider == "groq":
            choices = data.get("choices")
            if not choices:
                return "", None
            return choices[0].get("delta", {}).get("content") or "", choices[0].get("finish_reason")
        candidates = data.get("candidates")
        if not candidates:
            return "", None
        parts = candidates[0].get("content", {}).get("parts", [])
        return ("".join(part.get("text", "") for part in parts if not part.get("thought")),
                candidates[0].get("finishReason"))

    async def _consume(self, response, publish):
        # Bound bytes before splitting lines so a missing delimiter cannot grow memory.
        decoder = codecs.getincrementaldecoder("utf-8")("strict")
        pending, result, finish = "", "", None
        data_lines = []
        total = 0

        def event():
            nonlocal result, finish
            if not data_lines:
                return
            raw = "\n".join(data_lines)
            data_lines.clear()
            if raw == "[DONE]":
                return
            delta, reason = self._delta(json.loads(raw))
            if delta:
                result += delta
                if len(result) > 6000:
                    raise StreamError("Chat response exceeded its size limit.")
                publish(result)
            if reason:
                finish = reason

        def line(value):
            if not value:
                event()
            elif self.config.chat_provider == "ollama":
                data_lines.append(value)
                event()
            elif value.startswith("data:"):
                data_lines.append(value[5:].lstrip(" "))

        async for chunk in response.aiter_bytes():
            total += len(chunk)
            if total > 262144:
                raise StreamError("Chat returned an oversized response.")
            lines = (pending + decoder.decode(chunk)).split("\n")
            pending = lines.pop()
            for value in lines:
                line(value.rstrip("\r"))
        line((pending + decoder.decode(b"", final=True)).rstrip("\r"))
        event()
        if finish not in ("STOP", "stop") or not result.strip():
            raise StreamError("The answer was incomplete. Try a shorter question.")
        return result.strip()
