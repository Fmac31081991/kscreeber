"""Backend Parakeet via transcribe.cpp / GGUF (o mesmo caminho do Handy).

Diferente do Whisper/faster-whisper, nao ha ctranslate2 nem DLLs CUDA: o
runtime e o ``transcribe_cpp`` (ggml), com backends CPU, Vulkan e CUDA. Isso
permite usar Parakeet em maquinas antigas, desde que o GGUF seja baixado uma
vez (o app mostra a barra de carregamento na primeira execucao).

O import de ``transcribe_cpp`` e propositalmente lazy: o app continua abrindo
mesmo se o pacote opcional nao estiver instalado.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Sequence

from transcriber import (
    ModelDownloadProgress,
    download_files_with_progress,
    load_wav_pcm16k,
)

# Chaves amigaveis usadas no config.json e no menu do tray.
# Todos os GGUFs sao publicados por handy-computer no Hugging Face.
PARAKEET_MODELS: dict[str, dict[str, str]] = {
    "parakeet-ultra-Q8_0": {
        "repo": "handy-computer/parakeet-ultra-gguf",
        "file": "parakeet-ultra-Q8_0.gguf",
        "label": "Parakeet Ultra (portugues, Q8)",
        "notes": "25 idiomas, melhor precisao",
        "size": "~740 MB",
    },
    "parakeet-ultra-Q4_K_M": {
        "repo": "handy-computer/parakeet-ultra-gguf",
        "file": "parakeet-ultra-Q4_K_M.gguf",
        "label": "Parakeet Ultra (portugues, Q4 leve)",
        "notes": "25 idiomas, menor consumo de RAM",
        "size": "~486 MB",
    },
    "parakeet-tdt-v3-Q8_0": {
        "repo": "handy-computer/parakeet-tdt-0.6b-v3-gguf",
        "file": "parakeet-tdt-0.6b-v3-Q8_0.gguf",
        "label": "Parakeet TDT v3 (portugues, Q8)",
        "notes": "25 idiomas, alternativa ao Ultra",
        "size": "~740 MB",
    },
    "parakeet-110m-Q8_0": {
        "repo": "handy-computer/parakeet-tdt_ctc-110m-gguf",
        "file": "parakeet-tdt_ctc-110m-Q8_0.gguf",
        "label": "Parakeet 110M (somente ingles, leve)",
        "notes": "modelo menor para testes",
        "size": "~135 MB",
    },
}

# Modelo primario: o mais leve e obrigatorio na primeira execucao. Nao pode
# ser limpo/removido pela interface; apenas atualizado.
DEFAULT_PARAKEET_MODEL = "parakeet-110m-Q8_0"

INSTALL_HINT = (
    "instale com: venv\\Scripts\\python.exe -m pip install transcribe-cpp==0.4.2"
)


def parakeet_spec(model_name: str) -> dict[str, str]:
    """Retorna os metadados do GGUF ou levanta erro com nomes validos."""
    spec = PARAKEET_MODELS.get(model_name)
    if spec is None:
        raise ValueError(
            f"modelo Parakeet desconhecido: {model_name!r} "
            f"(validos: {', '.join(PARAKEET_MODELS)})"
        )
    return spec


def gguf_path(model_name: str, download_root: Path | str | None) -> Path | None:
    """Caminho do GGUF ja em cache, ou None se ainda nao foi baixado."""
    if not download_root:
        return None
    spec = parakeet_spec(model_name)
    try:
        from huggingface_hub import try_to_load_from_cache

        cached = try_to_load_from_cache(
            spec["repo"], spec["file"], cache_dir=str(download_root)
        )
        if isinstance(cached, str) and Path(cached).is_file():
            return Path(cached)
        return None
    except Exception:  # noqa: BLE001 - fallback para o layout do cache abaixo
        cache_root = Path(download_root) / (
            "models--" + spec["repo"].replace("/", "--")
        )
        matches = sorted((cache_root / "blobs").glob("*"))
        for candidate in matches:
            if candidate.is_file() and candidate.stat().st_size > 10_000_000:
                return candidate
        return None


def gguf_is_cached(model_name: str, download_root: Path | str | None) -> bool:
    return gguf_path(model_name, download_root) is not None


def gguf_cache_dir(model_name: str, download_root: Path | str | None) -> Path | None:
    """Pasta do cache Hugging Face do GGUF selecionado (usada na limpeza)."""
    if not download_root:
        return None
    spec = parakeet_spec(model_name)  # valida o nome antes de montar o caminho
    return Path(download_root) / ("models--" + spec["repo"].replace("/", "--"))


def download_parakeet_with_progress(
    model_name: str,
    download_root: Path | str,
    on_progress: Callable[[ModelDownloadProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    """Baixa um unico GGUF com progresso real de bytes."""
    spec = parakeet_spec(model_name)
    download_files_with_progress(
        spec["label"],
        spec["repo"],
        [spec["file"]],
        download_root,
        on_progress,
        cancel_event,
    )


def transcribe_cpp_info() -> tuple[str, str]:
    """Versao do transcribe_cpp e mensagem de erro (para diagnostico)."""
    try:
        import transcribe_cpp

        return str(getattr(transcribe_cpp, "__version__", "desconhecida")), ""
    except Exception as exc:  # noqa: BLE001
        return "", f"{type(exc).__name__}: {exc}. {INSTALL_HINT}"


class ParakeetTranscriber:
    """Interface compativel com WhisperTranscriber para o menu do kscreeber."""

    def __init__(
        self,
        model: str = DEFAULT_PARAKEET_MODEL,
        language: str = "pt",
        download_root: Path | str | None = None,
        local_files_only: bool = False,
        allow_initial_download: bool = False,
        backend: str = "auto",
        progress_callback: Callable[[ModelDownloadProgress], None] | None = None,
        on_attempt: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ):
        self.spec = parakeet_spec(model)
        self.model_name = model
        self.language = (language or "auto").lower()
        self.download_root = str(download_root) if download_root else None
        self.local_files_only = bool(local_files_only)
        # Permissao unica para baixar o GGUF escolhido em modo Offline.
        self.allow_initial_download = bool(allow_initial_download)
        self.backend = (backend or "auto").strip().lower()
        self.compute_type = self.spec["file"].rsplit("-", 1)[-1].removesuffix(".gguf")
        self.device = self.backend
        self.fallback_reason: str | None = None
        self.attempts: list[str] = []
        self.on_attempt = on_attempt
        self.cancel_event = cancel_event
        self.model = None
        self._gguf_path: Path | None = None

        self._prepare_model(progress_callback)
        self._load()

    def _prepare_model(self, progress_callback) -> None:
        path = gguf_path(self.model_name, self.download_root)
        if path is not None:
            self._gguf_path = path
            return
        if self.local_files_only and not self.allow_initial_download:
            raise RuntimeError(
                f"GGUF {self.spec['file']!r} nao esta no cache local "
                "(Acesso ao Modelo = Offline, sem permissao de primeiro download)"
            )
        if not self.download_root:
            raise RuntimeError("pasta de modelos nao foi informada")
        download_parakeet_with_progress(
            self.model_name, self.download_root, progress_callback, self.cancel_event
        )
        path = gguf_path(self.model_name, self.download_root)
        if path is None:
            raise RuntimeError(
                f"download de {self.spec['file']!r} terminou, mas o arquivo nao foi encontrado"
            )
        self._gguf_path = path
        # Ja esta em disco: nao consulta a rede novamente ao carregar o modelo.
        self.local_files_only = True

    def _load(self) -> None:
        if self.backend == "cpu":
            # Evita inicializar Vulkan em maquinas antigas que nao tem runtime.
            os.environ.setdefault("TRANSCRIBE_BACKEND", "cpu")
        try:
            import transcribe_cpp
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                f"backend Parakeet indisponivel: {type(exc).__name__}: {exc}. {INSTALL_HINT}"
            ) from exc

        policies: list[str] = [self.backend]
        if self.backend != "cpu":
            # Um PC antigo pode nao ter Vulkan/CUDA utilizavel: CPU e o plano B.
            policies.append("cpu")

        last_reason = "nenhuma tentativa registrada"
        for index, policy in enumerate(dict.fromkeys(policies)):
            label = f"{self.model_name} @ transcribe.cpp/{policy}"
            try:
                model = transcribe_cpp.Model(str(self._gguf_path), backend=policy)
            except Exception as exc:  # noqa: BLE001 - fallback e intencional
                last_reason = f"{type(exc).__name__}: {exc}"
                self.attempts.append(f"FALHOU: {label} -> {last_reason}")
                if self.on_attempt is not None:
                    self.on_attempt(f"Fallback: {self.attempts[-1]}")
                continue

            self.model = model
            self.backend = policy
            self.device = policy
            self.backend_device = str(getattr(model, "device", policy))
            if index > 0:
                self.fallback_reason = last_reason
            self.attempts.append(f"OK: {label}")
            if self.on_attempt is not None:
                self.on_attempt(f"Modelo em uso: {label}")
            return

        raise RuntimeError(
            "Nenhum backend transcribe.cpp funcionou: " + " | ".join(self.attempts)
        )

    def warmup(self) -> None:
        """Sem kernels externos: nao ha aquecimento necessario."""
        return None

    def transcribe(self, wav_path: Path | str) -> str:
        if self.model is None:
            raise RuntimeError("modelo Parakeet nao carregado")
        pcm = load_wav_pcm16k(wav_path)
        # O Parakeet multilíngue detecta o idioma sozinho; nas variantes
        # English-only um hint "pt" nao ajudaria e pode ser rejeitado.
        with self.model.session() as session:
            result = session.run(pcm, language=None)
        return str(result.text).strip()
