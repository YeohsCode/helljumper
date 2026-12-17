"""Opt-in local speech. Interrupt on voice onset, commit only the final transcript."""

import asyncio
import io
import shutil
import wave
from array import array
from collections import deque
from contextlib import suppress


async def transcribe(model, pcm, language):
    audio = io.BytesIO()
    with wave.open(audio, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        out.writeframes(pcm)
    proc = await asyncio.create_subprocess_exec(
        "whisper-cli",
        "-m",
        str(model),
        "-l",
        language,
        "-np",
        "-nt",
        "-f",
        "-",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(25):
            text, _ = await proc.communicate(audio.getvalue())
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        raise RuntimeError("Local speech transcription failed")
    return text.decode("utf-8").strip()


async def microphone():
    import sounddevice as sd

    loop = asyncio.get_running_loop()
    chunks = asyncio.Queue(100)

    def push(block):
        if chunks.full():
            chunks.get_nowait()
            block = None
        chunks.put_nowait(block)

    def on_audio(data, frames, ts, status):
        loop.call_soon_threadsafe(push, None if status else bytes(data))

    with sd.RawInputStream(
        samplerate=16000, blocksize=640, channels=1, dtype="int16", callback=on_audio
    ):
        while True:
            block = await chunks.get()
            if block is None:
                raise RuntimeError("Microphone overrun. Paused for safety.")
            yield block


async def speech(model, language):
    if not model.is_file() or not shutil.which("whisper-cli"):
        raise ValueError("Voice requires whisper-cli and a local whisper.cpp model")
    pending = None
    next_partial = 32000
    pre = deque(maxlen=6)
    speech_blocks = quiet = 0
    buf = bytearray()
    source = microphone()
    try:
        async for block in source:
            samples = array("h", block)
            loud = sum(v * v for v in samples) > len(samples) * 450**2
            if not buf:
                pre.append(block)
                speech_blocks = speech_blocks + 1 if loud else 0
                if speech_blocks < 2:
                    continue
                yield "interrupt", ""
                buf.extend(b"".join(pre))
                pre.clear()
            else:
                buf.extend(block)
            quiet = 0 if loud else quiet + 1
            if pending and pending.done():
                yield "partial", pending.result()
                pending = None
            if quiet >= 14 or len(buf) >= 16000 * 2 * 20:
                if pending:
                    pending.cancel()
                    with suppress(asyncio.CancelledError):
                        await pending
                    pending = None
                yield "final", await transcribe(model, bytes(buf), language)
                buf.clear()
                next_partial = 32000
                speech_blocks = quiet = 0
            elif len(buf) >= next_partial and not pending:
                next_partial = len(buf) + 32000
                pending = asyncio.create_task(transcribe(model, bytes(buf), language))
    finally:
        if pending:
            pending.cancel()
            with suppress(asyncio.CancelledError):
                await pending
        await source.aclose()
