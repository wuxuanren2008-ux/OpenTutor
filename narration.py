"""On-device Windows voices. Return a WAV held in memory, with no audio output or text log."""
from __future__ import annotations
import asyncio
import io
import os
import threading
import wave
from functools import lru_cache

_LIMIT = threading.BoundedSemaphore(2)


def _platform():
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    return SpeechSynthesizer


def _sapi(fn):
    import pythoncom
    from win32com.client.dynamic import Dispatch
    pythoncom.CoInitialize()
    try:
        return fn(Dispatch, Dispatch("SAPI.SpVoice"))
    finally:
        pythoncom.CoUninitialize()


def _desktop_names(_, speaker):
    result = []
    for i, item in enumerate(speaker.GetVoices()):
        # Only Microsoft's built-in Desktop speech engines. Other engines may use a network.
        name = item.GetDescription()
        if not name.startswith("Microsoft ") or "Desktop" not in name:
            continue
        language = int(item.GetAttribute("Language").split(";")[0], 16) & 0x3ff
        lang = {4: "zh", 9: "en"}.get(language)
        if lang:
            result.append({"id": "sapi-" + str(i), "lang": lang, "name": name.split(" - ")[0]})
    return result


@lru_cache(maxsize=1)
def _cached_voices():
    options = []
    if os.name != "nt":
        return options
    try:
        for i, token in enumerate(_platform().all_voices):
            lang = token.language.split("-")[0].lower()
            if lang in ("zh", "en"):
                options.append({"id": "local-" + str(i), "lang": lang, "name": token.display_name})
    except Exception:
        pass
    try:
        for entry in _sapi(_desktop_names):
            if not any(v["name"] == entry["name"].removesuffix(" Desktop") and
                       v["lang"] == entry["lang"] for v in options):
                options.append(entry)
    except Exception:
        pass
    return options


def voices():
    return [dict(v) for v in _cached_voices()]


async def _local_audio(index, name, text):
    from winrt.windows.storage.streams import DataReader
    engine = _platform()
    with engine() as speaker:
        voice = engine.all_voices[index]
        if voice.display_name != name:
            raise ValueError
        speaker.voice = voice
        with await speaker.synthesize_text_to_stream_async(text) as stream:
            with DataReader(stream) as reader:
                data = bytearray(await reader.load_async(stream.size))
                reader.read_bytes(data)
                return bytes(data)


def _desktop_audio(index, name, text):
    def make(dispatch, speaker):
        token = speaker.GetVoices().Item(index)
        if token.GetDescription().split(" - ")[0] != name:
            raise ValueError
        speaker.Voice = token
        stream = dispatch("SAPI.SpMemoryStream")
        fmt = dispatch("SAPI.SpAudioFormat")
        fmt.Type = 18  # SAFT22kHz16BitMono
        stream.Format = fmt
        speaker.AudioOutputStream = stream
        speaker.Speak(text, 16)  # SPF_IS_NOT_XML. Never parse a lesson as speech markup.
        output = io.BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setparams((1, 2, 22050, 0, "NONE", ""))
            audio.writeframes(bytes(stream.GetData()))
        return output.getvalue()
    return _sapi(make)


def render(body):
    key = body.get("voice")
    text = body.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError("讲解句子为空或过长。")
    choice = next((v for v in voices() if v["id"] == key), None)
    if not choice:
        raise ValueError("本机没有找到这项语音。")
    with _LIMIT:
        try:
            engine, n = key.split("-")
            if engine == "local":
                data = asyncio.run(asyncio.wait_for(_local_audio(int(n), choice["name"], text), timeout=12))
            else:
                data = _desktop_audio(int(n), choice["name"], text)
            if len(data) > 64:
                with wave.open(io.BytesIO(data), "rb") as sample:
                    if sample.getnframes() > 0 and sample.getsampwidth() > 0:
                        return data
        except Exception:
            pass
    raise ValueError("这句讲解暂时无法合成，请换一个本机语音。")
