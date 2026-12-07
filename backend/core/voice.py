"""Offline English speech for structured NWS alerts. Device formats: 8 kHz U8 or 16 kHz G.711 mu-law."""
from array import array
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata

RATE = 8000
MAX_BYTES = 60 * RATE
WIDE_RATE = 16000
MAX_WIDE_BYTES = 60 * WIDE_RATE
CHUNK = 16384
MAX_CLIPS = 128
# The longest device command lives for 10 minutes. Leave additional time for transfer.
KEEP_SECONDS = 15 * 60
_prepare_lock = threading.Lock()


def _field(value, limit):
    if not isinstance(value, str):
        return ""
    ascii_text = unicodedata.normalize("NFKD", value[:256]).encode("ascii", "ignore").decode()
    clean = " ".join(re.sub(r"[^A-Za-z0-9 ,.'-]", " ", ascii_text).split()).strip(" ,.-")
    if len(clean) > limit:
        clean = clean[:limit + 1].rsplit(" ", 1)[0][:limit]
    return clean.strip(" ,.-")


def _announcement(item, preview):
    if not isinstance(item, dict):
        raise ValueError("expected an NWS alert item")
    event = _field(item.get("event"), 64)
    if not event:
        raise ValueError("missing NWS event")
    parts = ["Alert preview" if preview else "National Weather Service alert", event]
    raw_area = item.get("area")
    area = _field(raw_area.replace(";", ","), 90) if isinstance(raw_area, str) else ""
    if area:
        from .alerts import STATES
        area = re.sub(r"\b[A-Z]{2}\b", lambda m: STATES.get(m[0], m[0]), area)
        parts.append("Affected area, " + area)
    for field, label in (("ends", "In effect until"), ("expires", "This bulletin expires")):
        try:
            ends = datetime.fromisoformat(item[field].replace("Z", "+00:00"))
            if ends.utcoffset() is None:
                continue
            utc = ends.astimezone(timezone.utc)
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
            continue
        # Keep the month and clock independent of the host locale.
        month = "January February March April May June July August September October November December".split()[utc.month-1]
        clock = f"{utc.hour % 12 or 12}:{utc.minute:02d} {'AM' if utc.hour < 12 else 'PM'}"
        parts.append(f"{label} {month} {utc.day}, {clock} UTC")
        break
    return ". ".join(parts) + "."


def _synthesize(text, wideband=False):
    root = os.environ.get("ALTERMATER_PIPER_DIR")
    executable = str(Path(root) / "venv" / "bin" / "python") if root else sys.executable
    argv = [executable, __file__, "--piper-worker" if root else "--worker"]
    if wideband:
        argv.append("--wideband")
    try:
        result = subprocess.run(argv, input=text.encode("ascii"),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                check=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("offline alert speech synthesis failed") from exc
    if not 0 < len(result.stdout) <= (MAX_WIDE_BYTES if wideband else MAX_BYTES):
        raise RuntimeError("invalid alert speech length")
    return result.stdout


def _cache_path():
    # Resolve on each call because demo and isolated instances configure their own store.
    from . import store
    return Path(store.STATE_FILE).parent / "voice-cache" / "alerts.sqlite3"


def prepare_alert(item, preview=False, *, wideband=False):
    """Return a replay-safe content digest. Call outside the device state lock."""
    text = _announcement(item, preview)
    # Including the renderer version avoids reusing an obsolete voice/encoding after upgrades.
    engine = "piper-ljspeech-medium" if os.environ.get("ALTERMATER_PIPER_DIR") else "espeak"
    encoding = "mulaw16" if wideband else "u8-8k"
    phrase = hashlib.sha256(f"{engine}/{encoding}/v2\0{text}".encode("ascii")).hexdigest()
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _prepare_lock, closing(sqlite3.connect(path, timeout=15)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS clips (
                phrase TEXT PRIMARY KEY, digest TEXT NOT NULL, pcm BLOB NOT NULL, keep_until REAL NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS clips_digest ON clips(digest)")
            # Serializes concurrent producers including independent service processes. Readers
            # continue using the last committed image while the native worker synthesizes.
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            hit = db.execute("SELECT digest FROM clips WHERE phrase=?", (phrase,)).fetchone()
            if hit:
                db.execute("UPDATE clips SET keep_until=MAX(keep_until,?) WHERE phrase=?",
                           (now + KEEP_SECONDS, phrase))
                return hit[0]
            if db.execute("SELECT COUNT(*) FROM clips").fetchone()[0] >= MAX_CLIPS:
                deleted = db.execute("""DELETE FROM clips WHERE phrase=(
                    SELECT phrase FROM clips WHERE keep_until<=? ORDER BY keep_until LIMIT 1
                )""", (now,)).rowcount
                if not deleted:
                    raise RuntimeError("alert speech cache is full of pending clips")
            pcm = _synthesize(text, wideband=wideband)
            digest = hashlib.sha256(pcm).hexdigest()
            db.execute("INSERT INTO clips VALUES(?,?,?,?)",
                       (phrase, digest, pcm, time.time() + KEEP_SECONDS))
            return digest
    except (sqlite3.Error, OSError) as exc:
        raise RuntimeError("alert speech cache unavailable") from exc


def read_chunk(digest, offset):
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("invalid alert speech digest")
    if type(offset) is not int or not 0 <= offset < MAX_WIDE_BYTES:
        raise ValueError("invalid alert speech offset")
    path = _cache_path()
    if not path.is_file():
        raise FileNotFoundError(digest)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='clips'").fetchone():
            raise FileNotFoundError(digest)
        row = db.execute("SELECT substr(pcm,?,?), length(pcm) FROM clips WHERE digest=? LIMIT 1",
                         (offset + 1, CHUNK, digest)).fetchone()
    if row is None:
        raise FileNotFoundError(digest)
    data, total = row
    if offset >= total:
        raise ValueError("offset beyond end of alert speech")
    return data, total


def _ulaw(sample):
    # ITU G.711: 14-bit linear amplitude, biased logarithmic segments, complemented code.
    linear = sample >> 2
    level = min(abs(linear) + 33, 8191)
    segment = min(level.bit_length() - 6, 7)
    interval = (level >> (segment + 1)) & 15
    return ((segment << 4) | interval) ^ (0x7f if linear < 0 else 0xff)


def _render_piper(text, wideband):
    import numpy as np
    import onnxruntime as ort
    from piper import PiperVoice, SynthesisConfig
    from piper.config import PiperConfig

    root = Path(os.environ["ALTERMATER_PIPER_DIR"])
    model = root / "en_US-ljspeech-medium.onnx"
    config = PiperConfig.from_dict(json.loads(Path(str(model) + ".json").read_text()))
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    ort.set_seed(1)
    session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    voice = PiperVoice(session=session, config=config)
    setting = SynthesisConfig(length_scale=1.10, noise_scale=0.55, noise_w_scale=0.65,
                              normalize_audio=False)
    rate = config.sample_rate
    chunks = []
    total = 0
    gap = np.zeros(rate // 7, dtype=np.float32)
    for chunk in voice.synthesize(text.decode("ascii"), syn_config=setting):
        samples = chunk.audio_float_array
        total += len(samples) + len(gap)
        if total > 60 * rate:
            raise RuntimeError("alert speech exceeds 60 seconds")
        chunks.extend((samples, gap))
    if not chunks:
        raise RuntimeError("Piper returned no audio")
    samples = np.concatenate(chunks)
    output_rate = WIDE_RATE if wideband else RATE
    # Windowed-sinc bandpass: attenuate low rumble and frequencies above the device Nyquist limit.
    t = np.arange(-85, 86)
    window = np.hamming(len(t))
    def lowpass(cutoff):
        kernel = 2 * cutoff / rate * np.sinc(2 * cutoff / rate * t) * window
        return kernel / np.sum(kernel)
    filtered = np.convolve(samples, lowpass(0.45 * output_rate) - lowpass(130), mode="same")
    count = len(filtered) * output_rate // rate
    signal = np.interp(np.arange(count) * rate / output_rate, np.arange(len(filtered)), filtered)
    voiced = signal[np.abs(signal) >= 0.015]
    if not len(voiced):
        raise RuntimeError("Piper returned silence")
    gain = min(4.0, 0.20 / np.sqrt(np.mean(voiced ** 2)), 0.95 / np.max(np.abs(signal)))
    pcm = np.rint(signal * gain * 32767).astype(np.int16)
    if wideband:
        return bytes(_ulaw(int(value)) for value in pcm)
    return ((pcm.astype(np.int32) + 32768) >> 8).astype(np.uint8).tobytes()


def _render_native(text, wideband=False):
    # One short-lived process per miss isolates native global state and bounds a stalled call.
    import ctypes as c
    lib = c.CDLL("libespeak-ng.so.1")
    callback_type = c.CFUNCTYPE(c.c_int, c.POINTER(c.c_short), c.c_int, c.c_void_p)
    lib.espeak_Initialize.argtypes = [c.c_int, c.c_int, c.c_char_p, c.c_int]
    lib.espeak_SetSynthCallback.argtypes = [callback_type]
    lib.espeak_SetSynthCallback.restype = None
    lib.espeak_SetVoiceByName.argtypes = [c.c_char_p]
    lib.espeak_SetParameter.argtypes = [c.c_int, c.c_int, c.c_int]
    lib.espeak_ng_SetRandSeed.argtypes = [c.c_long]
    lib.espeak_Synth.argtypes = [c.c_char_p, c.c_size_t, c.c_uint, c.c_int, c.c_uint,
                                 c.c_uint, c.c_void_p, c.c_void_p]
    rate = lib.espeak_Initialize(2, 0, None, 0x8000)  # synchronous retrieval; report missing data
    if not RATE <= rate <= 96000 or lib.espeak_SetVoiceByName(b"en-us") != 0:
        raise RuntimeError("eSpeak NG English voice unavailable")
    if lib.espeak_ng_SetRandSeed(1) or lib.espeak_SetParameter(1, 150, 0):
        raise RuntimeError("eSpeak NG voice configuration failed")
    samples = array("h")
    too_long = False

    @callback_type
    def collect(wave, count, events):
        nonlocal too_long
        if wave and count:
            if len(samples) + count > 60 * rate:
                too_long = True
                return 1
            samples.frombytes(c.string_at(wave, count * 2))
        return 0

    lib.espeak_SetSynthCallback(collect)
    if lib.espeak_Synth(text, len(text) + 1, 0, 1, 0, 1, None, None) or too_long or not samples:
        raise RuntimeError("invalid eSpeak NG output")
    # Box-filter each output interval before quantizing to the DAC stream.
    output_rate = WIDE_RATE if wideband else RATE
    pcm = bytearray(len(samples) * output_rate // rate)
    start = 0
    for i in range(len(pcm)):
        end = (i + 1) * rate // output_rate
        sample = sum(samples[start:end]) // (end - start)
        pcm[i] = _ulaw(sample) if wideband else (sample + 32768) >> 8
        start = end
    return pcm


if __name__ == "__main__" and sys.argv[1:2] in (["--worker"], ["--piper-worker"]):
    text = sys.stdin.buffer.read(512)
    if not text or len(text) >= 512:
        raise ValueError("invalid alert text length")
    render = _render_piper if sys.argv[1] == "--piper-worker" else _render_native
    sys.stdout.buffer.write(render(text, sys.argv[2:] == ["--wideband"]))
