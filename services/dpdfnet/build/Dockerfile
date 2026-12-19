# DPDFNet speech denoising service.
#
# Model: Ceva DPDFNet baseline (Apache-2.0), the 16 kHz causal speech enhancer
# from https://github.com/ceva-ip/DPDFNet. Runtime: fast-dpdfnet (Apache-2.0),
# which rebuilds the upstream streaming graph with dynamic batch and chunk
# length so a CPU core processes 100 ms of audio per inference call instead of
# 10 ms. FP32 output matches the upstream model.
#
# Two stages: the exporter needs torch + onnx to rebuild the graph; the runtime
# needs only numpy + onnxruntime, so torch never reaches the final image.
#
# Pins: fast-dpdfnet by commit, the source ONNX by URL + sha256. The source is
# the sherpa-onnx release copy of dpdfnet_baseline.onnx, which is the export
# fast-dpdfnet's graph rebuild is written against (the Hugging Face
# onnx/baseline.onnx export uses different initializer names and fails the
# rebuild).
ARG FAST_DPDFNET_REF=87b4d587038bf1c64cc5473da5c1af39cd970329

FROM python:3.12-slim AS export
ARG FAST_DPDFNET_REF
COPY --from=ghcr.io/astral-sh/uv:0.9.10 /uv /usr/local/bin/uv
ENV UV_SYSTEM_PYTHON=1
RUN uv pip install --system \
        --index-url https://download.pytorch.org/whl/cpu \
        --extra-index-url https://pypi.org/simple \
        "torch==2.16.0" "onnx==1.24.0" "onnxscript==0.7.2" \
        "numpy==2.5.5" "onnxruntime==1.32.0" \
        "fast-dpdfnet @ https://github.com/suyash-singh101/fast-dpdfnet/archive/${FAST_DPDFNET_REF}.tar.gz"
ADD --checksum=sha256:debaf0e8893479fca91b8b4c1eae8db195aa8980ccc9012f5809fde2b738151a \
    https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/dpdfnet_baseline.onnx \
    /src/dpdfnet_baseline.onnx
COPY export_model.py /tmp/export_model.py
RUN python /tmp/export_model.py /src/dpdfnet_baseline.onnx /models/dpdfnet_baseline_bt_fp32.onnx

FROM python:3.12-slim
ARG FAST_DPDFNET_REF
COPY --from=ghcr.io/astral-sh/uv:0.9.10 /uv /usr/local/bin/uv
ENV UV_SYSTEM_PYTHON=1 \
    PORT=8080 \
    DPDFNET_MODEL=/models/dpdfnet_baseline_bt_fp32.onnx
RUN uv pip install --system \
        "numpy==2.5.5" "onnxruntime==1.32.0" \
        "fastapi==0.128.0" "uvicorn==0.38.0" \
        "fast-dpdfnet @ https://github.com/suyash-singh101/fast-dpdfnet/archive/${FAST_DPDFNET_REF}.tar.gz"
COPY --from=export /models /models
WORKDIR /app
COPY server.py ./

# Run as an unprivileged user; the service writes nothing to disk.
RUN useradd --system --uid 10001 dpdfnet
USER dpdfnet

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=10s --retries=5 --start-period=30s \
    CMD python -c "import urllib.request,json,sys; d=json.load(urllib.request.urlopen('http://localhost:8080/health')); sys.exit(0 if d.get('model_loaded') else 1)"
CMD ["python", "server.py"]
