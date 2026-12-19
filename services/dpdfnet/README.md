# dpdfnet

Speech denoising on your own node. It removes background noise and competing
voices (crowds, offices, traffic) from 8 or 16 kHz speech and runs on CPU only.

- **Model:** Ceva [DPDFNet](https://github.com/ceva-ip/DPDFNet) baseline, a
  causal speech enhancer building on DeepFilterNet2 (Apache-2.0).
- **Runtime:** [fast-dpdfnet](https://github.com/suyash-singh101/fast-dpdfnet)
  (Apache-2.0, pinned by commit). It rebuilds the upstream single-frame ONNX
  graph with dynamic batch and chunk length, so one inference call covers
  100 ms of audio instead of 10 ms. Its FP32 output matches upstream, and the
  image build fails if the two disagree (`build/export_model.py`).

The optimized model is baked into the image at build time. The service needs
no GPU, no network and no writable filesystem at runtime.

## Quick start

```bash
docker compose up -d --build
curl -s localhost:8080/health
curl -s --data-binary @noisy.wav -H 'Content-Type: audio/wav' \
  localhost:8080/v1/audio/denoise -o clean.wav
```

## API

| Method | Path | Notes |
|--------|------|-------|
| `POST` | `/v1/audio/denoise` | Body: 16-bit PCM WAV, mono or stereo, 8000 or 16000 Hz. Returns a mono 16-bit WAV. Optional query `output_sample_rate=8000\|16000` (defaults to the input rate). |
| `GET` | `/health` | `{"status", "model_loaded", "model", "sample_rates", "slots"}` |

Errors: `400` unreadable WAV or bad `output_sample_rate`, `413` longer than
`DENOISE_MAX_SECONDS` or body too large, `415` unsupported sample width, rate
or channel count, `429` all slots busy (with `Retry-After`), `503` model not
loaded yet.

Other formats (mp3, opus, 48 kHz) need conversion first, for example
`ffmpeg -i in.m4a -ac 1 -ar 16000 -sample_fmt s16 in.wav`.

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `DENOISE_SLOTS` | `2` | Concurrent requests; extra requests get `429`. |
| `DENOISE_MAX_SECONDS` | `600` | Longest audio per request. |
| `DENOISE_THREADS_PER_REQUEST` | `1` | CPU threads one request may use. |
| `CITADEL_DENOISE_HOST_PORT` | `8080` | Loopback host port (citadel sets 8220). |

## Performance

These figures are from one core of a desktop x86 CPU, using the fast-dpdfnet
benchmark on 8 s of synthetic speech:

| Configuration | Throughput | vs upstream |
|---------------|-----------:|------------:|
| Upstream DPDFNet ONNX, frame by frame | 15x real time | 1.0x |
| This service's path (one stream, 100 ms steps, FP32) | 45x real time | 2.9x |
| Eight streams batched, 100 ms steps, FP32 | 90x real time | 5.9x |

The service processes each request as one stream. It does not use the INT8
variant: in our test that variant drifted further from FP32 than its own test
threshold allows.

## Testing

```bash
cd build && pip install numpy fastapi uvicorn httpx pytest && pytest -q tests
```

The tests use a stub engine and need no model.

## Attribution

DPDFNet: Daniel Rika, Nino Sapir and Ido Gus, "DPDFNet: Boosting DeepFilterNet2
via Dual-Path RNN" (2025), Ceva, Inc., Apache-2.0. fast-dpdfnet: Suyash Singh,
Apache-2.0. The source ONNX is the `dpdfnet_baseline.onnx` export published in
the k2-fsa/sherpa-onnx `speech-enhancement-models` release, pinned by sha256.
