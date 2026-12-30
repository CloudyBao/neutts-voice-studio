"""Official NeuTTS inference, reproducible voice measurements, and reader export."""

import io
import json
import math
import os
import re
import struct
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

SAMPLE = "清晨，窗外传来了鸟鸣。这本传记写得很生动。重庆的山路曲曲折折，小周背着行李，朝车站走去。"
MAX_VOICE = 4 * 1024 * 1024
MAX_TEXT = 32 * 1024


def check_mtv(data: bytes) -> None:
    if not 16 < len(data) <= MAX_VOICE:
        raise ValueError("音色文件大小超出阅读器支持范围")
    magic, frames, channels, tokens = struct.unpack_from("<4sIII", data)
    if magic != b"MTV1" or channels != 512 or not frames or not tokens:
        raise ValueError("音色应为 NeuTTS Mini 1 MTV1 格式")
    if len(data) != 16 + 4 * (frames * channels + tokens):
        raise ValueError("音色文件不完整")


def safe_name(name: str) -> str:
    name = name.strip()
    if (
        not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]{1,60}', name)
        or name.endswith(".")
        or name.split(".", 1)[0].upper() in {
            "CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
        }
    ):
        raise ValueError("请输入 1–60 个字符的音色名，避开文件系统保留名称或符号")
    return name


def reference_text(text: str) -> str:
    text = text.strip().removeprefix("\ufeff").strip()
    if not text or len(text.encode("utf-8")) > MAX_TEXT:
        raise ValueError("请填写参考录音的完整原话，逐字稿最多 32 KB")
    return text


def _save_archive(destination: Path, entries: dict[str, bytes]) -> None:
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, data in entries.items():
                    archive.writestr(name, data)
            stream.close()
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


def export_reader(destination: Path, name: str, transcript: str, voice: bytes) -> None:
    name = safe_name(name)
    check_mtv(voice)
    _save_archive(destination, {
        f"{name}.mtv": voice,
        f"{name}.txt": reference_text(transcript).encode("utf-8"),
    })


def save_project(path: Path, name: str, transcript: str, voice: bytes,
                 gender: str, tags: str, profile: dict | None) -> None:
    check_mtv(voice)
    metadata = {
        "version": 1, "name": safe_name(name), "transcript": reference_text(transcript),
        "gender": gender, "tags": tags, "profile": profile,
    }
    _save_archive(path, {"voice.mtv": voice, "project.json": json.dumps(metadata, ensure_ascii=False).encode()})


def load_project(path: Path) -> tuple[dict, bytes]:
    with zipfile.ZipFile(path) as archive:
        for name, limit in (("voice.mtv", MAX_VOICE), ("project.json", 256 * 1024)):
            if archive.getinfo(name).file_size > limit:
                raise ValueError("项目文件过大")
        metadata = json.loads(archive.read("project.json"))
        voice = archive.read("voice.mtv")
    if metadata.get("version") != 1:
        raise ValueError("不支持的项目版本")
    metadata["name"] = safe_name(metadata["name"])
    metadata["transcript"] = reference_text(metadata["transcript"])
    check_mtv(voice)
    return metadata, voice


def measure(samples: np.ndarray, rate: int) -> dict:
    audio = np.asarray(samples, dtype=np.float64).reshape(-1)
    if not audio.size or not np.isfinite(audio).all():
        raise ValueError("合成结果为空或含无效音频")
    energy = float(np.mean(audio ** 2))
    if energy < 1e-10:
        raise ValueError("合成结果近乎静音")
    downsample = max(1, rate // 4000)
    low = audio[::downsample]
    pitch_rate = rate / downsample
    width = round(pitch_rate * .045)
    minimum = max(1, round(pitch_rate / 420))
    maximum = round(pitch_rate / 65)
    pitches = []
    for index in range(0, len(low) - width + 1, width // 2):
        frame = low[index:index + width]
        if float(np.mean(frame ** 2)) < max(1e-7, energy * .04):
            continue
        frame = frame - np.mean(frame)
        if np.dot(frame, frame) < 1e-12:
            continue
        correlations = np.zeros(maximum + 1)
        for lag in range(minimum, maximum + 1):
            left, right = frame[:-lag], frame[lag:]
            normalization = math.sqrt(float(np.dot(left, left) * np.dot(right, right)))
            if normalization > 1e-12:
                correlations[lag] = np.dot(left, right) / normalization
        peaks = [lag for lag in range(minimum + 1, maximum)
                 if correlations[lag - 1] <= correlations[lag] > correlations[lag + 1]]
        strongest = max((correlations[lag] for lag in peaks), default=0)
        if strongest >= .7:
            period = next(lag for lag in peaks if correlations[lag] >= max(.7, .92 * strongest))
            pitches.append(pitch_rate / period)
    if rate != 16000:
        points = np.arange(0, len(audio), rate / 16000)
        brightness_audio = np.interp(points, np.arange(len(audio)), audio)
    else:
        brightness_audio = audio
    diff = float(np.mean(np.diff(brightness_audio) ** 2)) if len(brightness_audio) > 1 else 0
    duration = len(audio) / rate
    return {
        "pitch_hz": round(float(np.median(pitches))) if len(pitches) >= 5 else None,
        "duration_seconds": round(duration, 2),
        "characters_per_second": round(sum(char.isalpha() for char in SAMPLE) / duration, 1),
        "rms_dbfs": round(10 * math.log10(energy), 1),
        "brightness_db": round(10 * math.log10(max(diff / energy, 1e-10)), 1),
    }


class Engine:
    def __init__(self):
        self.model = None
        self.folder = None
        self.asset = None

    def _prepare(self, folder: str):
        folder = folder.strip()
        if folder and not Path(folder).is_dir():
            raise ValueError("请选择有效的 NeuTTS 模型目录")
        if self.model is None or self.folder != folder:
            from neutts import NeuTTSMini
            if self.model is not None:
                self.model.close()
                self.model = None
            self.asset = None
            self.model = NeuTTSMini(folder or "neuphonic/neutts-mini-1", language="zh",
                                    seed=42, neural_engine="off", telemetry=False)
            self.folder = folder

    def clone(self, folder: str, path: Path, transcript: str) -> bytes:
        transcript = reference_text(transcript)
        self._prepare(folder)
        if path.suffix.lower() == ".mtv":
            voice = path.read_bytes()
            check_mtv(voice)
            self._load_voice(voice, transcript)
            return voice
        with sf.SoundFile(path) as source:
            if not 2 <= len(source) / source.samplerate <= 20:
                raise ValueError("参考录音需要 2–20 秒，建议是清晰的 5–8 秒独白")
            samples = source.read(dtype="float32", always_2d=True)
            if not np.isfinite(samples).all() or np.max(np.abs(samples)) < .001:
                raise ValueError("参考录音无有效声音")
            sample_rate = source.samplerate
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, "voice.mtv")
            self.asset = None
            self.model.add_voice("studio", (samples.mean(axis=1), sample_rate), transcript,
                                 language="zh", save_as=target)
            voice = target.read_bytes()
        check_mtv(voice)
        self.asset = (voice, transcript)
        return voice

    def _load_voice(self, voice: bytes, transcript: str):
        if self.asset == (voice, transcript):
            return
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "voice.mtv")
            path.write_bytes(voice)
            self.model.add_voice("studio", path, reference_text(transcript), language="zh")
        self.asset = (voice, transcript)

    def render(self, folder: str, voice: bytes, transcript: str, text: str) -> tuple[np.ndarray, int]:
        self._prepare(folder)
        self._load_voice(voice, transcript)
        text = text.strip()
        if not text or len(text) > 240:
            raise ValueError("请输入 1–240 个字的试听文案")
        return self.model.infer(text, speaker="studio"), self.model.sample_rate

    def preview(self, folder: str, voice: bytes, transcript: str, text: str) -> bytes:
        samples, rate = self.render(folder, voice, transcript, text)
        stream = io.BytesIO()
        sf.write(stream, samples, rate, format="WAV", subtype="PCM_16")
        return stream.getvalue()
