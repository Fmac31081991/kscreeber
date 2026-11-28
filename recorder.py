"""Captura de audio com sounddevice e gravacao WAV temporaria 16 kHz / mono."""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path

import numpy as np
import sounddevice as sd
from scipy.io import wavfile


class AudioRecorder:
    """Stream de audio simples: start() -> stop() -> caminho do .wav."""

    def __init__(self, temp_dir: Path, sample_rate: int = 16000, channels: int = 1):
        self.temp_dir = Path(temp_dir)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.sample_rate = sample_rate
        self.channels = channels
        self._frames: list[np.ndarray] = []
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()
        self.last_status: str | None = None
        self.started_at: float | None = None

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._stream is not None

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        if status:
            self.last_status = str(status)
        with self._lock:
            self._frames.append(indata.copy())

    def start(self) -> None:
        """Inicia o stream. Chamadas repetidas sao ignoradas."""
        with self._lock:
            if self._stream is not None:
                return
            self._frames.clear()
            self.last_status = None
            self.started_at = time.monotonic()
            stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                callback=self._callback,
            )
            self._stream = stream
        try:
            stream.start()
        except Exception:
            with self._lock:
                self._stream = None
                self.started_at = None
            raise

    def stop(self) -> Path | None:
        """Finaliza o stream e grava os frames em um .wav. None se vazio."""
        with self._lock:
            stream = self._stream
            self._stream = None
            frames = list(self._frames)
            self._frames.clear()
            self.started_at = None

        if stream is None:
            return None

        try:
            if stream.active:
                stream.stop()
            stream.close()
        except Exception:
            pass  # o arquivo ainda pode ser salvo com os frames capturados

        if not frames:
            return None

        data = np.concatenate(frames, axis=0)
        if data.ndim == 2 and data.shape[1] == 1:
            data = data[:, 0]
        data = np.ascontiguousarray(data, dtype=np.int16)

        filename = f"rec_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}.wav"
        path = self.temp_dir / filename
        wavfile.write(path, self.sample_rate, data)
        return path


def wav_duration(path: Path) -> float:
    """Duracao aproximada do WAV em segundos (usada pelo debounce RF03)."""
    sample_rate, data = wavfile.read(path)
    if sample_rate <= 0:
        return 0.0
    return float(len(data)) / float(sample_rate)
