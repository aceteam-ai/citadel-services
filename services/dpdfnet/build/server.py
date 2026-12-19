"""DPDFNet speech denoising HTTP service.

POST /v1/audio/denoise  body: a 16-bit PCM WAV (mono or stereo, 8 or 16 kHz).
                        Returns a mono 16-bit PCM WAV. Query
                        `output_sample_rate` (8000 or 16000) defaults to the
                        input rate.
GET  /health            {"status", "model_loaded", "model", "slots"}

The model runs in 100 ms steps. Request and response audio are buffered in
memory, so memory grows with length up to the DENOISE_MAX_SECONDS cap.
DENOISE_SLOTS bounds concurrent requests; DENOISE_MAX_SECONDS bounds one
request's audio length.
"""

import io
import os
import threading
import wave

import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

MODEL_PATH = os.environ.get("DPDFNET_MODEL", "/models/dpdfnet_baseline_bt_fp32.onnx")
SLOTS = max(1, int(os.environ.get("DENOISE_SLOTS", "2")))
MAX_SECONDS = max(1, int(os.environ.get("DENOISE_MAX_SECONDS", "600")))
THREADS = max(1, int(os.environ.get("DENOISE_THREADS_PER_REQUEST", "1")))
SAMPLE_RATES = (8000, 16000)
# 16 kHz stereo 16-bit is the largest accepted input; allow the WAV header too.
MAX_BODY_BYTES = MAX_SECONDS * 16000 * 2 * 2 + 4096

app = FastAPI(title="dpdfnet-denoise")
_slots = threading.BoundedSemaphore(SLOTS)
_engine = None


def load_engine():
    global _engine
    from fast_dpdfnet import FastDPDFNet

    engine = FastDPDFNet(MODEL_PATH, intra_op_threads=THREADS)
    engine.fixed_t = 10  # 100 ms per inference step
    _engine = engine


def decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError) as exc:
        raise HTTPException(400, f"body is not a readable WAV file: {exc}") from None
    if width != 2:
        raise HTTPException(415, f"only 16-bit PCM WAV is supported (got {width * 8}-bit)")
    if rate not in SAMPLE_RATES:
        raise HTTPException(415, f"sample rate must be 8000 or 16000 Hz (got {rate})")
    if channels not in (1, 2):
        raise HTTPException(415, f"mono or stereo only (got {channels} channels)")
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels == 2:
        audio = audio[: len(audio) // 2 * 2].reshape(-1, 2).mean(axis=1)
    if len(audio) == 0:
        raise HTTPException(400, "WAV contains no audio")
    if len(audio) > MAX_SECONDS * rate:
        raise HTTPException(413, f"audio longer than DENOISE_MAX_SECONDS={MAX_SECONDS}")
    return audio, rate


def encode_wav(audio: np.ndarray, rate: int) -> bytes:
    pcm = np.clip(audio * 32768.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


async def read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise HTTPException(413, "request body too large")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise HTTPException(413, "request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


@app.get("/health")
def health():
    return {
        "status": "ok" if _engine is not None else "loading",
        "model_loaded": _engine is not None,
        "model": "dpdfnet-baseline",
        "sample_rates": list(SAMPLE_RATES),
        "slots": SLOTS,
    }


@app.post("/v1/audio/denoise")
async def denoise(request: Request, output_sample_rate: int | None = Query(None)):
    if _engine is None:
        raise HTTPException(503, "model not loaded")
    if output_sample_rate is not None and output_sample_rate not in SAMPLE_RATES:
        raise HTTPException(400, "output_sample_rate must be 8000 or 16000")
    audio, rate = decode_wav(await read_body(request))
    out_rate = output_sample_rate or rate
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "all denoise slots are busy", headers={"Retry-After": "1"})
    try:
        clean = await run_in_threadpool(_engine.enhance, audio, rate, out_rate)
    finally:
        _slots.release()
    # The library's 16k->8k path can return one extra sample; keep length exact.
    clean = clean[: len(audio) * out_rate // rate]
    return Response(encode_wav(clean, out_rate), media_type="audio/wav")


if __name__ == "__main__":
    load_engine()
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
