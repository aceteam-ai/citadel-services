"""Build-time export of the batched DPDFNet graph, with a parity gate.

Rebuilds the upstream single-frame ONNX as fast-dpdfnet's dynamic [B, T] graph,
then runs both on the same synthetic signal and fails the build unless the
outputs match. The upstream graph is the reference; a mismatch means the export
changed the model and the image must not ship.
"""

import sys
from pathlib import Path

import numpy as np
from fast_dpdfnet import FastDPDFNet
from fast_dpdfnet.batched_export import export_batched_baseline
from fast_dpdfnet.cli import _run_reference_t1_16k, _synthetic_noisy_speech_16k

MIN_SNR_DB = 60.0


def main(src: str, dst: str) -> None:
    out = export_batched_baseline(Path(src), Path(dst), pad8_simd=True)

    pcm = _synthetic_noisy_speech_16k(4.0)
    pcm = pcm[: (len(pcm) // 1600) * 1600]
    _, ref = _run_reference_t1_16k(Path(src), pcm)

    # Stream in 100 ms chunks (the server's step size); streaming output has
    # the same alignment as the upstream frame-by-frame reference.
    engine = FastDPDFNet(out, intra_op_threads=1)
    state = engine.create_stream()
    got = np.concatenate(
        [
            engine.process_batch(pcm[None, pos : pos + 1600], [state], sample_rate=16000)[0]
            for pos in range(0, len(pcm), 1600)
        ]
    )

    n = min(len(ref), len(got))
    err = np.sum((got[:n] - ref[:n]) ** 2) + 1e-12
    snr = float(10.0 * np.log10(np.sum(ref[:n] ** 2) / err))
    print(f"exported {out} ({out.stat().st_size} bytes), SNR vs upstream {snr:.1f} dB")
    if snr < MIN_SNR_DB:
        sys.exit(f"parity gate failed: {snr:.1f} dB < {MIN_SNR_DB} dB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
