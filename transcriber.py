"""Wrapper do faster-whisper com registro de DLLs CUDA e fallback para CPU.

Importante: as pastas ``nvidia/*/bin`` do venv precisam ser registradas ANTES
de importar ``faster_whisper``/``ctranslate2`` no Windows (RF05). Por isso o
import e propositalmente lazy, dentro das funcoes abaixo.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import numpy as np
from scipy.io import wavfile

# O Xet acelera downloads, mas cria barras de progresso propias e quebra a
# leitura de bytes baixados. Para termos progresso confiavel usamos HTTP.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

_DLL_DIRS: list[str] = []
_DLL_REGISTERED = False

# Mesmo mapeamento usado pelo faster-whisper (faster_whisper.utils._MODELS).
MODEL_REPOS: dict[str, str] = {
    "tiny.en": "Systran/faster-whisper-tiny.en",
    "tiny": "Systran/faster-whisper-tiny",
    "base.en": "Systran/faster-whisper-base.en",
    "base": "Systran/faster-whisper-base",
    "small.en": "Systran/faster-whisper-small.en",
    "small": "Systran/faster-whisper-small",
    "medium.en": "Systran/faster-whisper-medium.en",
    "medium": "Systran/faster-whisper-medium",
    "large-v1": "Systran/faster-whisper-large-v1",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large": "Systran/faster-whisper-large-v3",
    "distil-large-v2": "Systran/faster-distil-whisper-large-v2",
    "distil-medium.en": "Systran/faster-distil-whisper-medium.en",
    "distil-small.en": "Systran/faster-distil-whisper-small.en",
    "distil-large-v3": "Systran/faster-distil-whisper-large-v3",
    "distil-large-v3.5": "distil-whisper/distil-large-v3.5-ct2",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}


class DownloadCancelled(BaseException):
    """Sinaliza que o usuario cancelou o download em andamento.

    Deriva de BaseException (nao de Exception) para nao ser engolida pelos
    fallbacks dos transcribers e chegar ao worker que faz a limpeza do cache.
    """


@dataclass(frozen=True)
class ModelDownloadProgress:
    """Evento de progresso de um arquivo do modelo."""

    model: str
    filename: str
    index: int
    count: int
    done: int
    total: int | None
    finished: bool = False


def model_repo_id(model: str) -> str:
    return MODEL_REPOS.get(model, model)


def model_is_cached(model: str, download_root: Path | str | None) -> bool:
    """True quando o arquivo principal do modelo ja esta no cache local."""
    if not download_root:
        return False
    repo_dir = "models--" + model_repo_id(model).replace("/", "--")
    return any((Path(download_root) / repo_dir / "snapshots").glob("*/model.bin"))


def download_files_with_progress(
    model_label: str,
    repo_id: str,
    files: Sequence[str],
    download_root: Path | str,
    on_progress: Callable[[ModelDownloadProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    """Baixa arquivos de um repo reportando bytes reais (para a janela de UI).

    Usado tanto pelos pesos do faster-whisper quanto pelos GGUF do Parakeet.
    """
    import io

    from huggingface_hub import hf_hub_download
    from tqdm import tqdm

    wanted = list(files)
    if not wanted:  # pragma: no cover
        return

    def check_cancelled() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled(f"Download de {model_label!r} cancelado pelo usuario")

    def emit(filename: str, index: int, done: int, total: int | None, finished: bool) -> None:
        check_cancelled()
        if on_progress is None:
            return
        try:
            on_progress(
                ModelDownloadProgress(
                    model=model_label,
                    filename=filename,
                    index=index,
                    count=len(wanted),
                    done=int(done),
                    total=int(total) if total else None,
                    finished=finished,
                )
            )
        except Exception:  # noqa: BLE001 - UI nunca deve quebrar o download
            pass

    for index, filename in enumerate(wanted, 1):
        check_cancelled()
        emit(filename, index, 0, None, False)
        last = {"done": 0, "total": None}

        class ReportingTqdm(tqdm):
            def __init__(self, *args, **kwargs):
                # Nao usar disable=True: o tqdm.update() retorna imediatamente
                # quando disable esta ativo e o contador fica preso em zero.
                # Redirecionamos a saida para um StringIO e desativamos o
                # redesenho automatico; o contador continua avancando e nos
                # emitimos os eventos de progresso no update() abaixo.
                kwargs["disable"] = False
                kwargs["file"] = io.StringIO()
                kwargs["leave"] = False
                kwargs["mininterval"] = 3600
                super().__init__(*args, **kwargs)
                last["done"] = int(self.n)
                last["total"] = int(self.total) if self.total else None
                self._last_emit = 0.0
                self._emit()

            def update(self, n=1):
                check_cancelled()
                super().update(n)
                last["done"] = int(self.n)
                last["total"] = int(self.total) if self.total else None
                now = time.monotonic()
                if now - self._last_emit >= 0.1:
                    self._last_emit = now
                    self._emit()

            def close(self):
                last["done"] = int(self.n)
                last["total"] = int(self.total) if self.total else None
                self._emit()
                super().close()

            def _emit(self) -> None:
                emit(filename, index, last["done"], last["total"], False)

        hf_hub_download(
            repo_id,
            filename,
            cache_dir=str(download_root),
            local_files_only=False,
            tqdm_class=ReportingTqdm,
        )
        check_cancelled()
        emit(filename, index, last["total"] or last["done"], last["total"] or last["done"], True)


def download_model_with_progress(
    model: str,
    download_root: Path | str,
    on_progress: Callable[[ModelDownloadProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    """Baixa os arquivos do faster-whisper com progresso real de bytes."""
    from huggingface_hub import list_repo_files

    repo_id = model_repo_id(model)
    repo_files = list_repo_files(repo_id)
    wanted = [
        name
        for name in repo_files
        if name in ("config.json", "preprocessor_config.json", "tokenizer.json", "model.bin")
        or name.startswith("vocabulary.")
    ]
    if not any(name == "model.bin" for name in wanted):
        raise RuntimeError(f"modelo {model!r} nao contem model.bin em {repo_id}")
    # O arquivo grande por ultimo: a janela mostra o progresso mais demorado.
    wanted.sort(key=lambda name: name == "model.bin")
    download_files_with_progress(
        model, repo_id, wanted, download_root, on_progress, cancel_event
    )


def load_wav_pcm16k(wav_path: Path | str) -> np.ndarray:
    """Le um WAV e devolve PCM float32 mono em 16 kHz (formato dos motores)."""
    sample_rate, audio = wavfile.read(wav_path)
    if audio.dtype != np.float32:
        if np.issubdtype(audio.dtype, np.integer):
            info = np.iinfo(audio.dtype)
            audio = audio.astype(np.float32) / float(max(abs(info.min), info.max))
        else:
            audio = audio.astype(np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sample_rate != 16000:
        import scipy.signal as signal

        target = int(len(audio) * 16000 / sample_rate)
        audio = signal.resample(audio, target).astype(np.float32)
    return np.ascontiguousarray(audio, dtype=np.float32)


def venv_site_packages() -> Path:
    """Diretorio site-packages do ambiente virtual atual."""
    for root in (Path(sys.prefix), Path(sys.base_prefix)):
        candidate = root / "Lib" / "site-packages"
        if candidate.is_dir():
            return candidate
    return Path(sys.prefix) / "Lib" / "site-packages"


def register_cuda_dlls() -> list[str]:
    """Registra dinamicamente as DLLs NVIDIA do venv (RF05).

    Retorna a lista de diretorios registrados. Em sistemas sem
    ``os.add_dll_directory`` (nao-Windows) nao faz nada.
    """
    global _DLL_REGISTERED, _DLL_DIRS
    if _DLL_REGISTERED:
        return list(_DLL_DIRS)
    _DLL_REGISTERED = True

    if not hasattr(os, "add_dll_directory"):
        return []

    site_packages = venv_site_packages()
    candidates: list[Path] = []

    nvidia_root = site_packages / "nvidia"
    if nvidia_root.is_dir():
        for package_dir in sorted(nvidia_root.iterdir()):
            if package_dir.is_dir() and (package_dir / "bin").is_dir():
                candidates.append(package_dir / "bin")

    # Alguns wheels colocam DLLs diretamente na raiz do site-packages.
    if site_packages.is_dir():
        candidates.append(site_packages)

    for directory in candidates:
        try:
            os.add_dll_directory(str(directory))
            _DLL_DIRS.append(str(directory))
        except (OSError, ValueError):
            continue

    # O ctranslate2 carrega cublas/cudnn com LoadLibrary() nativo, que no
    # Windows consulta PATH (e nao apenas os diretorios adicionados acima).
    if _DLL_DIRS:
        existing = [part for part in os.environ.get("PATH", "").split(os.pathsep) if part]
        known = {part.replace("/", "\\").lower() for part in existing}
        additions = [part for part in _DLL_DIRS if part.replace("/", "\\").lower() not in known]
        if additions:
            os.environ["PATH"] = os.pathsep.join(additions + existing)
    return list(_DLL_DIRS)


def cuda_device_count() -> int:
    """Quantidade de dispositivos CUDA vistos pelo ctranslate2."""
    register_cuda_dlls()
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return 0


class WhisperTranscriber:
    """Carrega o modelo uma vez e transcreve arquivos WAV 16 kHz mono."""

    def __init__(
        self,
        model: str = "large-v3-turbo",
        device: str = "cuda",
        compute_type: str = "float16",
        language: str = "pt",
        download_root: Path | str | None = None,
        local_files_only: bool = False,
        vad_filter: bool = False,
        beam_size: int = 5,
        initial_prompt: str | None = None,
        condition_on_previous_text: bool = True,
        progress_callback: Callable[[ModelDownloadProgress], None] | None = None,
        fallback_models: Sequence[str] = ("small", "tiny"),
        download_fallbacks: bool = True,
        allow_initial_download: bool = False,
        on_attempt: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ):
        register_cuda_dlls()
        import faster_whisper
        import ctranslate2

        self._faster_whisper = faster_whisper
        self._ctranslate2 = ctranslate2
        self.model_name = model
        self.language = (language or "auto").lower()
        self.download_root = str(download_root) if download_root else None
        self.local_files_only = bool(local_files_only)
        self.vad_filter = bool(vad_filter)
        self.beam_size = int(beam_size)
        self.initial_prompt = initial_prompt or None
        self.condition_on_previous_text = bool(condition_on_previous_text)
        self.device = device
        self.compute_type = compute_type
        self.fallback_models = [name for name in fallback_models if name]
        self.download_fallbacks = bool(download_fallbacks)
        # Usado pelo modo Offline: libera somente o download do modelo escolhido,
        # uma vez. Depois de carregado, a transcricao continua 100% local.
        self.allow_initial_download = bool(allow_initial_download)
        self.on_attempt = on_attempt
        self.cancel_event = cancel_event
        self.fallback_reason: str | None = None
        self.attempts: list[str] = []
        self.model = None
        self._load_with_fallback(progress_callback)

    def _prepare_model(
        self,
        model_name: str,
        progress_callback,
        allow_download: bool,
        is_selected: bool = False,
    ) -> None:
        """Garante que os pesos existam antes de instanciar o WhisperModel."""
        if not self.download_root:
            return
        if model_is_cached(model_name, self.download_root):
            return
        if not (allow_download or (is_selected and self.allow_initial_download)):
            raise RuntimeError(
                f"modelo {model_name!r} nao esta no cache local "
                "(Acesso ao Modelo = Offline, sem permissao de primeiro download)"
            )
        download_model_with_progress(
            model_name, self.download_root, progress_callback, self.cancel_event
        )

    def _make_model(self, model_name: str, device: str, compute_type: str):
        kwargs = {
            "model_size_or_path": model_name,
            "device": device,
            "compute_type": compute_type,
        }
        if self.download_root:
            kwargs["download_root"] = self.download_root
            # Um modelo recem-baixado ja esta no cache: nao consulta a rede de novo.
            kwargs["local_files_only"] = self.local_files_only and model_is_cached(
                model_name, self.download_root
            )
        else:
            kwargs["local_files_only"] = self.local_files_only
        return self._faster_whisper.WhisperModel(**kwargs)

    def _load_with_fallback(self, progress_callback) -> None:
        """Tenta uma sequencia de planos, do melhor para o mais compativel.

        1) dispositivo/preset escolhido no config (ex.: cuda/float16);
        2) CPU/int8 com o mesmo modelo;
        3) CPU/int8 com modelos menores (small, tiny).

        Cada tentativa vai para ``attempts`` e para ``on_attempt``, para que o
        motivo da queda apareca no kscreeber.log em vez de sumir sem mensagem.
        """
        plans: list[tuple[str, str, str, bool]] = [
            (self.device, self.compute_type, self.model_name, not self.local_files_only),
            ("cpu", "int8", self.model_name, not self.local_files_only),
        ]
        for name in self.fallback_models:
            if name != self.model_name:
                plans.append(("cpu", "int8", name, self.download_fallbacks))

        seen: set[tuple[str, str, str]] = set()
        unique: list[tuple[str, str, str, bool]] = []
        for device, compute, name, allow_download in plans:
            key = (device, compute, name)
            if key not in seen:
                seen.add(key)
                unique.append((device, compute, name, allow_download))

        last_reason = "nenhuma tentativa registrada"
        for index, (device, compute, name, allow_download) in enumerate(unique):
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise DownloadCancelled("Download cancelado pelo usuario")
            label = f"{name} @ {device}/{compute}"
            try:
                if device == "cuda" and self._ctranslate2.get_cuda_device_count() < 1:
                    raise RuntimeError("nenhum dispositivo CUDA visivel para o ctranslate2")
                self._prepare_model(
                    name,
                    progress_callback,
                    allow_download,
                    is_selected=(name == self.model_name),
                )
                model = self._make_model(name, device, compute)
            except Exception as exc:  # noqa: BLE001 - fallback e intencional
                last_reason = f"{type(exc).__name__}: {exc}"
                self.attempts.append(f"FALHOU: {label} -> {last_reason}")
                if self.on_attempt is not None:
                    self.on_attempt(f"Fallback: {self.attempts[-1]}")
                continue

            self.model = model
            self.model_name = name
            self.device = device
            self.compute_type = compute
            if index > 0:
                self.fallback_reason = last_reason
            self.attempts.append(f"OK: {label}")
            if self.on_attempt is not None:
                self.on_attempt(f"Modelo em uso: {label}")
            return

        raise RuntimeError(
            "Nenhuma combinacao de modelo/dispositivo funcionou: " + " | ".join(self.attempts)
        )

    def warmup(self) -> None:
        """Aquece os kernels CUDA com um curto trecho de silencio (opcional)."""
        if self.model is None:
            return
        silence = np.zeros(16000, dtype=np.float32)
        try:
            segments, _ = self.model.transcribe(
                silence,
                language=None if self.language == "auto" else self.language,
                beam_size=1,
                vad_filter=False,
            )
            for _ in segments:
                break
        except Exception:
            pass  # warmup e apenas otimizacao

    def transcribe(self, wav_path: Path | str) -> str:
        """Transcreve um WAV e devolve o texto (string vazia se nada detectado)."""
        if self.model is None:
            raise RuntimeError("modelo nao carregado")

        audio = load_wav_pcm16k(wav_path)  # os WAVs do recorder ja sao 16 kHz
        language = None if self.language == "auto" else self.language
        segments, _ = self.model.transcribe(
            audio,
            language=language,
            beam_size=self.beam_size,
            vad_filter=self.vad_filter,
            initial_prompt=self.initial_prompt,
            condition_on_previous_text=self.condition_on_previous_text,
        )
        return "".join(segment.text for segment in segments).strip()
