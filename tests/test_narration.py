from __future__ import annotations
import io
import sys
import types
import unittest
from unittest.mock import patch
import wave

import narration


class _FakeVoiceToken:
    def __init__(self, description: str, language_hex: str):
        self.description = description
        self._language_hex = language_hex

    def GetDescription(self) -> str:
        return self.description

    def GetAttribute(self, key: str) -> str:
        if key != "Language":
            raise KeyError(key)
        return self._language_hex


class _FakeVoiceCollection(list):
    def Item(self, index: int):
        return self[index]


class _FakeAudioFormat:
    def __init__(self):
        self.Type = None


class _FakeMemoryStream:
    def __init__(self):
        self.Format = None
        self._data = b""

    def GetData(self):
        return memoryview(self._data)


class _FakeSpVoice:
    def __init__(self, tokens, pcm_bytes: bytes = b"", error: Exception | None = None):
        self._tokens = _FakeVoiceCollection(tokens)
        self._pcm_bytes = pcm_bytes
        self._error = error
        self.Voice = None
        self.AudioOutputStream = None
        self.calls: list[tuple[str, int, int | None]] = []

    def GetVoices(self):
        return self._tokens

    def Speak(self, text: str, flags: int = 0):
        if self._error is not None:
            raise self._error
        fmt_type = getattr(getattr(self.AudioOutputStream, "Format", None), "Type", None)
        self.calls.append((text, flags, fmt_type))
        if self.AudioOutputStream is not None:
            self.AudioOutputStream._data = self._pcm_bytes


class _FakeWinRTVoiceInfo:
    def __init__(self, language: str, display_name: str):
        self.language = language
        self.display_name = display_name


class _FakeWinRTStream:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.size = len(payload)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _make_wav(pcm: bytes, rate: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setparams((1, 2, rate, 0, "NONE", ""))
        wf.writeframes(pcm)
    return buf.getvalue()


def _build_env(
    winrt_voices=(),
    sapi_tokens=(),
    pcm_bytes: bytes = b"",
    winrt_wav: bytes = b"",
    sapi_error: Exception | None = None,
    winrt_error: Exception | None = None,
):
    com_events: list[str] = []
    speaker = _FakeSpVoice(sapi_tokens, pcm_bytes=pcm_bytes, error=sapi_error)
    synthesized: list[tuple[object, str]] = []

    pythoncom = types.ModuleType("pythoncom")
    pythoncom.CoInitialize = lambda: com_events.append("init")
    pythoncom.CoUninitialize = lambda: com_events.append("uninit")

    def dispatch(prog_id: str):
        if prog_id == "SAPI.SpVoice":
            return speaker
        if prog_id == "SAPI.SpMemoryStream":
            return _FakeMemoryStream()
        if prog_id == "SAPI.SpAudioFormat":
            return _FakeAudioFormat()
        raise ValueError(prog_id)

    win32com = types.ModuleType("win32com")
    win32com_client = types.ModuleType("win32com.client")
    win32com_dynamic = types.ModuleType("win32com.client.dynamic")
    win32com_dynamic.Dispatch = dispatch
    win32com_client.dynamic = win32com_dynamic
    win32com.client = win32com_client

    class FakeSynthesizer:
        all_voices = list(winrt_voices)

        def __init__(self):
            self.voice = None

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        async def synthesize_text_to_stream_async(self, text: str):
            if winrt_error is not None:
                raise winrt_error
            synthesized.append((self.voice, text))
            return _FakeWinRTStream(winrt_wav)

    class FakeDataReader:
        def __init__(self, stream: _FakeWinRTStream):
            self._stream = stream
            self._loaded = 0

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        async def load_async(self, count: int) -> int:
            self._loaded = min(count, len(self._stream.payload))
            return self._loaded

        def read_bytes(self, buffer: bytearray):
            buffer[: self._loaded] = self._stream.payload[: self._loaded]

    winrt = types.ModuleType("winrt")
    winrt_windows = types.ModuleType("winrt.windows")
    winrt_media = types.ModuleType("winrt.windows.media")
    winrt_speech = types.ModuleType("winrt.windows.media.speechsynthesis")
    winrt_storage = types.ModuleType("winrt.windows.storage")
    winrt_streams = types.ModuleType("winrt.windows.storage.streams")
    winrt_speech.SpeechSynthesizer = FakeSynthesizer
    winrt_streams.DataReader = FakeDataReader
    winrt_media.speechsynthesis = winrt_speech
    winrt_storage.streams = winrt_streams
    winrt_windows.media = winrt_media
    winrt_windows.storage = winrt_storage
    winrt.windows = winrt_windows

    modules = {
        "pythoncom": pythoncom,
        "win32com": win32com,
        "win32com.client": win32com_client,
        "win32com.client.dynamic": win32com_dynamic,
        "winrt": winrt,
        "winrt.windows": winrt_windows,
        "winrt.windows.media": winrt_media,
        "winrt.windows.media.speechsynthesis": winrt_speech,
        "winrt.windows.storage": winrt_storage,
        "winrt.windows.storage.streams": winrt_streams,
    }
    return modules, speaker, com_events, synthesized


class NarrationTests(unittest.TestCase):
    def setUp(self):
        narration._cached_voices.cache_clear()

    def tearDown(self):
        narration._cached_voices.cache_clear()

    def test_render_rejects_invalid_length_and_unknown_voice(self):
        tokens = [_FakeVoiceToken("Microsoft Zira Desktop - English (United States)", "409")]
        modules, speaker, _, _ = _build_env(sapi_tokens=tokens, pcm_bytes=b"\x01\x00" * 100)
        with patch.object(narration, "os", types.SimpleNamespace(name="nt")), patch.dict(sys.modules, modules):
            for bad_text in ("", "   \t\n  ", "x" * 2001, "x" + " " * 2000, None):
                with self.assertRaisesRegex(ValueError, "讲解句子为空或过长"):
                    narration.render({"voice": "sapi-0", "text": bad_text})
            for bad_voice in ("sapi-9", "local-0", "cloud-0", "", None):
                with self.assertRaisesRegex(ValueError, "本机没有找到这项语音"):
                    narration.render({"voice": bad_voice, "text": "plain check"})
            self.assertEqual(speaker.calls, [])

        narration._cached_voices.cache_clear()
        with patch.object(narration, "os", types.SimpleNamespace(name="posix")), patch.dict(sys.modules, modules):
            self.assertEqual(narration.voices(), [])
            with self.assertRaisesRegex(ValueError, "本机没有找到这项语音"):
                narration.render({"voice": "sapi-0", "text": "plain check"})

    def test_voices_merges_winrt_and_deduplicates_sapi_desktop(self):
        winrt_voices = [
            _FakeWinRTVoiceInfo("zh-CN", "Microsoft Huihui"),
            _FakeWinRTVoiceInfo("fr-FR", "Microsoft Hortense"),
            _FakeWinRTVoiceInfo("en-US", "Microsoft Zira"),
        ]
        sapi_tokens = [
            _FakeVoiceToken("Microsoft Huihui Desktop - Chinese (Simplified)", "804"),
            _FakeVoiceToken("Contoso Neural Desktop - English", "409"),
            _FakeVoiceToken("Microsoft Xiaoxiao Online - Chinese", "804"),
            _FakeVoiceToken("Microsoft Haruka Desktop - Japanese", "411"),
            _FakeVoiceToken("Microsoft David Desktop - English (United States)", "409;9"),
        ]
        modules, _, com_events, _ = _build_env(winrt_voices=winrt_voices, sapi_tokens=sapi_tokens)
        with patch.object(narration, "os", types.SimpleNamespace(name="nt")), patch.dict(sys.modules, modules):
            scratch = narration.voices()
            scratch[0].clear()
            merged = narration.voices()
        self.assertEqual(
            merged,
            [
                {"id": "local-0", "lang": "zh", "name": "Microsoft Huihui"},
                {"id": "local-2", "lang": "en", "name": "Microsoft Zira"},
                {"id": "sapi-4", "lang": "en", "name": "Microsoft David Desktop"},
            ],
        )
        self.assertEqual(com_events, ["init", "uninit"])

    def test_simulated_sapi_outputs_plain_text_22050hz_mono_wav(self):
        pcm = b"\x20\x01\xe0\xfe" * 160
        tokens = [_FakeVoiceToken("Microsoft Huihui Desktop - Chinese (Simplified)", "804")]
        modules, speaker, _, _ = _build_env(sapi_tokens=tokens, pcm_bytes=pcm)
        markup_input = '<voice required="Gender=Female">1 < 2 & 3</voice>'
        with patch.object(narration, "os", types.SimpleNamespace(name="nt")), patch.dict(sys.modules, modules):
            wav_bytes = narration.render({"voice": "sapi-0", "text": markup_input})

        self.assertEqual(speaker.calls, [(markup_input, 16, 18)])
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 22050)
            self.assertEqual(wf.getcomptype(), "NONE")
            self.assertEqual(wf.getnframes(), 320)
            self.assertEqual(wf.readframes(320), pcm)

    def test_simulated_winrt_synthesizes_selected_voice_stream(self):
        expected_wav = _make_wav(b"\x05\x00" * 120)
        winrt_voices = [
            _FakeWinRTVoiceInfo("zh-CN", "Microsoft Huihui"),
            _FakeWinRTVoiceInfo("en-US", "Microsoft Zira"),
        ]
        modules, _, _, synthesized = _build_env(winrt_voices=winrt_voices, winrt_wav=expected_wav)
        with patch.object(narration, "os", types.SimpleNamespace(name="nt")), patch.dict(sys.modules, modules):
            out = narration.render({"voice": "local-1", "text": "check stream"})

        self.assertEqual(out, expected_wav)
        self.assertEqual(len(synthesized), 1)
        self.assertEqual(synthesized[0][0].display_name, "Microsoft Zira")
        self.assertEqual(synthesized[0][1], "check stream")

    def test_render_sanitizes_internal_errors_and_rejects_bad_audio(self):
        tokens = [_FakeVoiceToken("Microsoft Zira Desktop - English (United States)", "409")]
        err = RuntimeError(r"COM 0x8004503a C:\Users\alice\private_voice.dll")
        modules, _, com_events, _ = _build_env(sapi_tokens=tokens, sapi_error=err)
        with patch.object(narration, "os", types.SimpleNamespace(name="nt")), patch.dict(sys.modules, modules):
            with self.assertRaises(ValueError) as ctx:
                narration.render({"voice": "sapi-0", "text": "test error masking"})
        self.assertEqual(str(ctx.exception), "这句讲解暂时无法合成，请换一个本机语音。")
        self.assertEqual(com_events, ["init", "uninit", "init", "uninit"])

        narration._cached_voices.cache_clear()
        empty_modules, _, _, _ = _build_env(
            winrt_voices=[_FakeWinRTVoiceInfo("en-US", "Microsoft Zira")],
            sapi_tokens=[_FakeVoiceToken("Microsoft David Desktop - English", "409")],
            pcm_bytes=b"",
            winrt_error=OSError(r"WinRT failure D:\secret\token"),
        )
        with patch.object(narration, "os", types.SimpleNamespace(name="nt")), patch.dict(sys.modules, empty_modules):
            for vid in ("local-0", "sapi-0"):
                with self.assertRaises(ValueError) as ctx:
                    narration.render({"voice": vid, "text": "test bad output"})
                self.assertEqual(str(ctx.exception), "这句讲解暂时无法合成，请换一个本机语音。")
            tokens_live = empty_modules["win32com.client.dynamic"].Dispatch("SAPI.SpVoice").GetVoices()
            tokens_live[0].description = "Microsoft Changed Desktop - English"
            with self.assertRaises(ValueError) as ctx:
                narration.render({"voice": "sapi-0", "text": "test drifted token"})
            self.assertEqual(str(ctx.exception), "这句讲解暂时无法合成，请换一个本机语音。")


if __name__ == "__main__":
    unittest.main()
