import traceback
from concurrent.futures import ThreadPoolExecutor

from gi.repository import GLib

work_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="liner-work")
image_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="liner-img")


def _call(fn, arg):
    try:
        fn(arg)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    return GLib.SOURCE_REMOVE


def run_async(func, *args, on_done=None, on_error=None, pool=None):
    """func(*args) in een achtergrondthread; de callbacks draaien op de GTK-thread."""

    def task():
        try:
            result = func(*args)
        except Exception as e:  # noqa: BLE001
            if on_error:
                GLib.idle_add(_call, on_error, e)
            else:
                traceback.print_exc()
            return
        if on_done:
            GLib.idle_add(_call, on_done, result)

    (pool or work_pool).submit(task)


def shutdown_pools():
    image_pool.shutdown(wait=False, cancel_futures=True)
    work_pool.shutdown(wait=False, cancel_futures=True)


def format_time(seconds):
    seconds = max(0, int(seconds or 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def quality(track):
    """'FLAC · 24-bit · 96 kHz' of 'MP3 · 320 kbps'."""
    parts = [track.get("codec")]
    lossless = quality_tag(track) is not None
    if lossless:
        if track.get("bit_depth"):
            parts.append(f"{track['bit_depth']}-bit")
        if track.get("sample_rate"):
            parts.append(f"{track['sample_rate'] / 1000:g} kHz")
    elif track.get("bitrate"):
        kbps = track["bitrate"] // 1000 if track["bitrate"] > 10_000 else track["bitrate"]
        parts.append(f"{kbps} kbps")
    return " · ".join(p for p in parts if p)


LOSSLESS = ("FLAC", "ALAC", "WAV", "AIFF", "APE", "WavPack", "DSD", "PCM_S16LE", "PCM_S24LE")


def quality_tag(track):
    """'Hi-Res' (meer dan cd-kwaliteit), 'Lossless' of None."""
    codec = (track.get("codec") or "").upper()
    if not any(codec == c.upper() or codec.startswith("PCM") for c in LOSSLESS):
        return None
    if (track.get("bit_depth") or 0) > 16 or (track.get("sample_rate") or 0) > 48000:
        return "Hi-Res"
    return "Lossless"
