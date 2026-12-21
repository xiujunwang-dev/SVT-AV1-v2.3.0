"""Run a deterministic capped CRF regression with SvtAv1EncApp and FFmpeg."""

import argparse
from pathlib import Path
import random
import re
import subprocess
import tempfile


WIDTH, HEIGHT, FRAMES = 320, 192, 48
MAX_QP = 50
# AV1's quantizer-to-qindex table maps QP 50 to base_q_idx 200.
MAX_QINDEX = 200


def make_clip(path):
    # Cut from a flat lead-in to independent noise to exhaust the small budget.
    rng = random.Random(42)
    pixels = WIDTH * HEIGHT
    with path.open('wb') as stream:
        for i in range(FRAMES):
            stream.write(bytes([96]) * pixels if i < 8 else rng.randbytes(pixels))
            stream.write(bytes([128]) * (pixels // 2))


def encode(encoder, source, ceiling, overshoot):
    label = f'max-qp={ceiling}, overshoot={overshoot}'
    output = source.with_suffix('.ivf')
    output.unlink(missing_ok=True)
    cmd = [encoder, '-i', source, '-b', output, '-w', str(WIDTH), '-h', str(HEIGHT),
           '-n', str(FRAMES), '--fps', '30', '--preset', '10', '--lp', '2',
           '--crf', '46', '--tune', '0', '--max-qp', str(ceiling), '--progress', '0']
    if overshoot is not None:
        cmd += ['--mbr', '80', '--mbr-overshoot-pct', str(overshoot)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if overshoot == 501:
        if result.returncode <= 0 or 'max bitrate overshoot percentage' not in result.stderr:
            raise AssertionError(f'{label}: expected a range error\n{result.stderr}')
        print(f'{label}: rejected as expected')
        return
    if result.returncode:
        raise AssertionError(f'{label}: encoder failed\n{result.stderr}')

    # Inspect coded headers and independently count decoded display frames. Hidden
    # frames and show_existing_frame need not have a one-to-one correspondence.
    trace = subprocess.run(
        ['ffmpeg', '-hide_banner', '-xerror', '-i', output,
         '-map', '0:v', '-c:v', 'copy', '-bsf:v', 'trace_headers', '-f', 'null', '-',
         '-map', '0:v', '-fps_mode', 'passthrough', '-f', 'framecrc', '-'],
        capture_output=True, text=True, timeout=60)
    if trace.returncode:
        raise AssertionError(f'{label}: FFmpeg failed\n{trace.stderr[-2000:]}')
    frames = sum(line.startswith('0,') for line in trace.stdout.splitlines())
    indices = [int(x) for x in re.findall(r'\bbase_q_idx\s+[01]+\s*=\s*(\d+)', trace.stderr)]
    if frames != FRAMES or not indices:
        raise AssertionError(f'{label}: {frames} decoded frames, {len(indices)} headers')
    size = output.stat().st_size
    print(f'{label}: {frames} frames, base_q_idx={min(indices)}..{max(indices)}, {size} bytes')
    return indices, size


def check(encoder, source):
    make_clip(source)
    tight, tight_size = encode(encoder, source, 63, 100)
    relaxed, relaxed_size = encode(encoder, source, 63, 500)
    if min(max(tight), max(relaxed)) <= MAX_QINDEX:
        raise AssertionError('Control clip did not stress the QP ceiling')
    if relaxed_size <= tight_size:
        raise AssertionError('Overshoot 500 did not relax the budget relative to 100 on this clip')
    for pct in (0, 100, 500):
        indices, _ = encode(encoder, source, MAX_QP, pct)
        if max(indices) > MAX_QINDEX:
            raise AssertionError(f'overshoot={pct}: base_q_idx exceeded {MAX_QINDEX}')
    encode(encoder, source, MAX_QP, 501)

    # Without MBR, a low max-qp must not clamp ordinary CRF.
    plain, _ = encode(encoder, source, 63, None)
    low, _ = encode(encoder, source, 35, None)
    if max(plain) <= 35 * 4 or low != plain:
        raise AssertionError('Plain CRF control failed or was affected by max-qp')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('encoder', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        check(args.encoder.resolve(), Path(tmp) / 'pressure.yuv')
