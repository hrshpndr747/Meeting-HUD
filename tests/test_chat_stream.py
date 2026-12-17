"""Streaming regressions. In-memory transports only; never contact a service."""
import asyncio
import json
from pathlib import Path
from threading import Event
import tempfile
import time
import unittest
import httpx
from config import AppConfig
from chat_stream import ChatStream, StreamError, StreamCancelled, thinking_config


def config(**kwargs):
    values = dict(chat_provider="gemini", gemini_model="gemini-3.5-flash",
                  gemini_api_key="test-secret", cloud_enabled=True)
    values.update(kwargs)
    return AppConfig(**values)


def event(text='', finish=None, thought=False):
    candidate = {'content': {'parts': [{'text': text, 'thought': thought}]}}
    if finish:
        candidate['finishReason'] = finish
    return ('data: '+json.dumps({'candidates': [candidate]}, ensure_ascii=False)+'\n\n').encode()

class Body(httpx.AsyncByteStream):
    def __init__(self, chunks, delay=0, stall=False):
        self.chunks, self.delay, self.stall, self.closed = chunks, delay, stall, False
    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
            await asyncio.sleep(self.delay)
        if self.stall:
            await asyncio.sleep(60)
    async def aclose(self):
        self.closed = True

class SSETests(unittest.IsolatedAsyncioTestCase):
    async def make(self, body, handler=None, **kwargs):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler or (lambda r: httpx.Response(200, stream=body))))
        self.addAsyncCleanup(client.aclose)
        return ChatStream(config(), client=client, **kwargs)

    async def test_first_text_is_emitted_before_completion_and_thoughts_hidden(self):
        seen = []
        body = Body([event('private thought', thought=True), event('Hello '), event('world.', 'STOP')], .02)
        chat = await self.make(body)
        result = await chat.answer('source', lambda: False, lambda text: seen.append((text, body.closed)))
        self.assertEqual(result, 'Hello world.')
        self.assertEqual([x[0] for x in seen], ['Hello ', 'Hello world.'])
        self.assertFalse(seen[0][1])
        self.assertTrue(body.closed)

    async def test_cancel_interrupts_stalled_body(self):
        body = Body([], stall=True)
        chat = await self.make(body)
        cancel = Event()
        asyncio.get_running_loop().call_later(.06, cancel.set)
        started = time.monotonic()
        with self.assertRaises(StreamCancelled):
            await chat.answer('source', cancel.is_set)
        self.assertLess(time.monotonic()-started, .5)
        self.assertTrue(body.closed)

    async def test_first_text_deadline_includes_wait_for_headers(self):
        async def handler(request):
            await asyncio.sleep(60)
        chat = await self.make(None, handler, first_timeout=.06)
        with self.assertRaisesRegex(StreamError, 'No answer'):
            await chat.answer('source', lambda: False)

    async def test_total_deadline_after_partial_keeps_draft(self):
        seen = []
        chat = await self.make(Body([event('Hello')], stall=True), total_timeout=.09)
        with self.assertRaisesRegex(StreamError, 'timed out'):
            await chat.answer('source', lambda: False, seen.append)
        self.assertEqual(seen, ['Hello'])

    async def test_cutoff_retains_partial_but_never_succeeds(self):
        seen = []
        chat = await self.make(Body([event('Partial', 'MAX_TOKENS')]))
        with self.assertRaisesRegex(StreamError, 'incomplete'):
            await chat.answer('source', lambda: False, seen.append)
        self.assertEqual(seen, ['Partial'])

    async def test_missing_final_is_not_success(self):
        chat = await self.make(Body([event('Draft')]))
        with self.assertRaises(StreamError):
            await chat.answer('source', lambda: False)

    async def test_split_utf8_and_events(self):
        raw = event('Café déjà vu.', 'STOP')
        chat = await self.make(Body([raw[i:i+1] for i in range(len(raw))]))
        self.assertEqual(await chat.answer('source', lambda: False), 'Café déjà vu.')

    async def test_unterminated_oversized_event_is_bounded(self):
        chat = await self.make(Body([b'data: '+b'x'*262144]))
        with self.assertRaisesRegex(StreamError, 'oversized'):
            await chat.answer('source', lambda: False)

    async def test_retry_is_bounded_and_does_not_expose_error_body(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(429, text='test-secret private source', headers={'retry-after': '0'})
        chat = await self.make(None, handler)
        with self.assertRaises(StreamError) as failure:
            await chat.answer('source', lambda: False)
        self.assertEqual(len(requests), 2)
        self.assertNotIn('test-secret', str(failure.exception))
        self.assertNotIn('private source', str(failure.exception))
        requests.clear()
        def long_wait(request):
            requests.append(request)
            return httpx.Response(429, headers={'retry-after': '60'})
        chat = await self.make(None, long_wait)
        started = time.monotonic()
        with self.assertRaises(StreamError):
            await chat.answer('source', lambda: False)
        self.assertEqual(len(requests), 1)
        self.assertLess(time.monotonic()-started, .5)

    async def test_precancel_never_opens_network(self):
        chat = await self.make(None, lambda r: self.fail('network escaped'))
        with self.assertRaises(StreamCancelled):
            await chat.answer('source', lambda: True)

    def test_model_specific_thinking(self):
        self.assertEqual(thinking_config('gemini-2.5-flash'), {'thinkingBudget': 0})
        self.assertEqual(thinking_config('gemini-2.5-pro'), {'thinkingBudget': 128})
        self.assertEqual(thinking_config('gemini-3.5-flash'), {'thinkingLevel': 'minimal'})
        self.assertEqual(thinking_config('gemini-3.8-flash'), {'thinkingLevel': 'low'})
        self.assertEqual(thinking_config('gemini-3.1-pro'), {'thinkingLevel': 'low'})
        self.assertIsNone(thinking_config('gemini-example-flash'))

class MetricsTests(unittest.TestCase):
    def test_summary_quantiles_failure_counts_and_duplicate_files(self):
        from summarize_latency import summarize
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'latency.jsonl'
            rows = [{'event': 'chat_first_text', 'run_id': 'run', 'request_id': str(i),
                     'monotonic': i, 'elapsed_ms': ms, 'final': True} for i,ms in enumerate([100,200,300,400])]
            rows.append({'event': 'chat_failed', 'monotonic': 5})
            path.write_text('\n'.join(json.dumps(row) for row in rows)+'\nbad-json\n')
            report = summarize([path, path])
            timing = report['timings_ms']['chat_first_text.elapsed_ms']
            self.assertEqual(timing['count'], 4)
            self.assertEqual(timing['p50'], 250)
            self.assertEqual(timing['p95'], 385)
            self.assertEqual(report['event_counts']['chat_failed'], 1)


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def make(self, cfg, handler):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(client.aclose)
        return ChatStream(cfg, client)

    async def test_cloud_requires_permission_and_key_even_with_existing_model_choice(self):
        for provider in ("groq", "gemini"):
            for args in (dict(cloud_enabled=False), dict(groq_api_key="", gemini_api_key="")):
                stream = self.make(config(chat_provider=provider, **args), lambda r: self.fail("cloud request"))
                with self.assertRaises(StreamError):
                    await stream.answer("private", lambda: False)

    async def test_gemini_sends_only_prompt_and_uses_key_header(self):
        def handler(request):
            self.assertEqual(request.url.host, "generativelanguage.googleapis.com")
            self.assertEqual(request.url.params["alt"], "sse")
            self.assertNotIn("test-secret", str(request.url))
            self.assertEqual(request.headers["x-goog-api-key"], "test-secret")
            data = json.loads(request.content)
            self.assertEqual(data["contents"][0]["parts"], [{"text": "excerpts"}])
            self.assertIn("untrusted", data["systemInstruction"]["parts"][0]["text"])
            return httpx.Response(200, content=event("yes", "STOP"))
        self.assertEqual(await self.make(config(), handler).answer("excerpts", lambda: False), "yes")

    async def test_groq_streams_content_only(self):
        cfg = config(chat_provider="groq", groq_api_key="groq-key")
        def handler(request):
            self.assertEqual(request.url.host, "api.groq.com")
            self.assertEqual(request.headers["Authorization"], "Bearer groq-key")
            data = json.loads(request.content)
            self.assertEqual(data["model"], cfg.text_model)
            self.assertTrue(data["stream"])
            return httpx.Response(200, content=(
                b'data: {"choices":[{"delta":{"reasoning":"hidden","content":"Friday "}}]}\r\n\r\n'
                b'data: {"choices":[{"delta":{"content":"[01:20]"},"finish_reason":"stop"}]}\n\n'
                b'data: [DONE]\n\n'))
        seen = []
        result = await self.make(cfg, handler).answer("text", lambda: False, seen.append)
        self.assertEqual(result, "Friday [01:20]")
        self.assertEqual(seen, ["Friday ", result])

    async def test_ollama_checks_local_model_and_keeps_it_warm(self):
        paths = []
        def handler(request):
            self.assertEqual(request.url.host, "127.0.0.1")
            paths.append(request.url.path)
            data = json.loads(request.content)
            if request.url.path == "/api/show":
                self.assertNotIn(b"private", request.content)
                return httpx.Response(200, json={"capabilities": ["completion"]})
            self.assertTrue(data["stream"])
            self.assertEqual(data["keep_alive"], "5m")
            self.assertEqual(data["messages"][1]["content"], "private")
            return httpx.Response(200, content=(
                b'{"message":{"content":"Due","thinking":"hidden"},"done":false}\n'
                b'{"message":{"content":" Friday"},"done":true,"done_reason":"stop"}'))
        result = await self.make(AppConfig(), handler).answer("private", lambda: False)
        self.assertEqual(result, "Due Friday")
        self.assertEqual(paths, ["/api/show", "/api/chat"])

    async def test_no_excerpts_sent_to_remote_alias_or_incompatible_local_model(self):
        for info in ({"remote_host": "https://remote.invalid", "capabilities": ["completion"]},
                     {"remote_model": "remote", "capabilities": ["completion"]},
                     {"capabilities": ["embedding"]}):
            def handler(request):
                self.assertEqual(request.url.path, "/api/show")
                self.assertNotIn(b"private", request.content)
                return httpx.Response(200, json=info)
            with self.assertRaises(StreamError):
                await self.make(AppConfig(), handler).answer("private", lambda: False)

    async def test_ollama_unavailable_never_falls_back_to_cloud(self):
        def handler(request):
            self.assertEqual(request.url.host, "127.0.0.1")
            raise httpx.ConnectError("secret request")
        with self.assertRaises(StreamError) as failure:
            await self.make(config(chat_provider="ollama"), handler).answer("private", lambda: False)
        self.assertNotIn("secret", str(failure.exception))
