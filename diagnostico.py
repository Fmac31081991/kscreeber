"""Diagnostico portatil para maquinas antigas (Core 2 Quad, sem GPU CUDA).

Uso (sempre com python.exe, NAO pythonw.exe):

    venv\\Scripts\\python.exe diagnostico.py

Para incluir downloads de teste (Whisper e/ou Parakeet):

    venv\\Scripts\\python.exe diagnostico.py --download-whisper --download-parakeet

O arquivo ``diagnostico.txt`` e criado ao lado deste script. Basta envia-lo.
Se o arquivo parar no meio, a ultima linha gravada mostra onde o processo morreu
(uma falha de instrucao da CPU, por exemplo, nao gera traceback do Python).
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
import traceback
import wave
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
DIAG_PATH = BASE_DIR / "diagnostico.txt"
MODELS_DIR = BASE_DIR / "models"
TEMP_DIR = BASE_DIR / "temp_audio"


def log(message: str = "") -> None:
    """Grava e descarrega imediatamente, para sobreviver a uma queda abrupt."""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with DIAG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"[{stamp}] {message}\n")


def section(title: str) -> None:
    log("=" * 68)
    log(title)
    log("=" * 68)


def cpu_name() -> str:
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        )
        name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0])
        winreg.CloseKey(key)
        return " ".join(name.split())
    except Exception:  # noqa: BLE001 - diagnostico nao pode parar por aqui
        return str(os.environ.get("PROCESSOR_IDENTIFIER") or "desconhecido")


def cpu_features() -> str:
    """Flags relevantes para os binarios precompilados do ctranslate2 4.x."""
    if not hasattr(os, "add_dll_directory") or not hasattr(__import__("ctypes"), "windll"):
        return "nao disponivel neste sistema"
    import ctypes

    # Constantes PF_* de winnt.h (IsProcessorFeaturePresent).
    flags = {
        "SSE2": 10,
        "SSE3": 13,
        "SSSE3": 36,
        "SSE4.1": 37,
        "SSE4.2": 38,
        "AVX": 39,
        "AVX2": 40,
    }
    parts = []
    for name, value in flags.items():
        try:
            present = bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(value))
        except Exception:  # noqa: BLE001
            present = False
        parts.append(f"{name}={'sim' if present else 'nao'}")
    # No Windows, essas consultas so sao confiaveis a partir do 10 2004.
    return ", ".join(parts)


def make_silence(path: Path) -> None:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 16000)


def test_model(model_name: str, allow_download: bool) -> None:
    from transcriber import WhisperTranscriber, model_is_cached

    cached = model_is_cached(model_name, MODELS_DIR)
    log(f"{model_name} em cache: {'sim' if cached else 'nao'}")
    if not cached and not allow_download:
        log(
            "Teste de carga pulado (rode com --download-whisper para baixar e testar)."
        )
        return

    log(f"Carregando {model_name} em CPU/int8 (pode demorar na primeira vez)...")
    wav_path = TEMP_DIR / "diagnostico_silencio.wav"
    make_silence(wav_path)
    try:
        transcriber = WhisperTranscriber(
            model=model_name,
            device="cpu",
            compute_type="int8",
            language="pt",
            download_root=MODELS_DIR,
            local_files_only=not allow_download,
            vad_filter=False,
            beam_size=1,
            initial_prompt=None,
            fallback_models=(),
            download_fallbacks=False,
        )
        log(f"OK: {model_name} carregado | tentativas: {transcriber.attempts}")
        text = transcriber.transcribe(wav_path)
        log(f"OK: transcricao de teste concluida ({len(text)} caracteres)")
    except Exception:  # noqa: BLE001 - queremos o traceback completo no arquivo
        log(f"ERRO ao testar {model_name}:")
        for line in traceback.format_exc().splitlines():
            log("    " + line)
    finally:
        try:
            wav_path.unlink(missing_ok=True)
        except OSError:
            pass


def test_parakeet(config: dict[str, object], allow_download: bool) -> None:
    """Verifica o motor GGUF usado pelo Handy (transcribe.cpp)."""
    from parakeet_transcriber import (
        DEFAULT_PARAKEET_MODEL,
        gguf_is_cached,
        transcribe_cpp_info,
    )

    model_name = str(config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL)
    version, error = transcribe_cpp_info()
    if error:
        log(f"ERRO: {error}")
        return
    log(f"transcribe_cpp: {version}")

    try:
        import transcribe_cpp

        for device in transcribe_cpp.backends():
            log(
                f"Backend: {getattr(device, 'name', '?')} | "
                f"tipo={getattr(device, 'kind', '?')} | "
                f"classe={getattr(device, 'device_type', '?')}"
            )
    except Exception:  # noqa: BLE001
        log("ERRO ao listar backends do transcribe_cpp:")
        for line in traceback.format_exc().splitlines():
            log("    " + line)

    cached = gguf_is_cached(model_name, MODELS_DIR)
    log(f"GGUF {model_name} em cache: {'sim' if cached else 'nao'}")
    if not cached and not allow_download:
        log(
            "Teste de carga pulado (rode com --download-parakeet para baixar e testar; "
            "o app tambem baixa automaticamente na primeira execucao)."
        )
        return

    from parakeet_transcriber import ParakeetTranscriber

    log(f"Carregando {model_name} via transcribe.cpp ...")
    wav_path = TEMP_DIR / "diagnostico_silencio.wav"
    make_silence(wav_path)
    try:
        transcriber = ParakeetTranscriber(
            model=model_name,
            language=str(config.get("language") or "pt"),
            download_root=MODELS_DIR,
            local_files_only=not allow_download,
            backend=str(config.get("parakeet_backend") or "auto"),
        )
        log(f"OK: {model_name} carregado | tentativas: {transcriber.attempts}")
        text = transcriber.transcribe(wav_path)
        log(f"OK: transcricao de teste concluida ({len(text)} caracteres)")
    except Exception:  # noqa: BLE001
        log(f"ERRO ao testar {model_name}:")
        for line in traceback.format_exc().splitlines():
            log("    " + line)
    finally:
        try:
            wav_path.unlink(missing_ok=True)
        except OSError:
            pass


def main() -> int:
    DIAG_PATH.write_text("", encoding="utf-8")
    section("kscreeber - DIAGNOSTICO DE COMPATIBILIDADE")
    log("Se este arquivo terminar no meio, a ultima linha indica onde o processo parou.")
    log(f"Data: {time.strftime('%Y-%m-%d %H:%M:%S')}")

    section("1. SISTEMA")
    log(f"Python: {sys.version.replace(chr(10), ' ')}")
    log(f"Executavel: {sys.executable}")
    log(f"Arquitetura: {platform.machine()}")
    log(f"Sistema: {platform.platform()}")
    log(f"Processador: {cpu_name()}")
    log(f"Nucleos logicos: {os.cpu_count()}")
    log(f"Instrucoes: {cpu_features()}")
    log("ctranslate2 4.9 exige no minimo SSE4.1 nos binarios precompilados.")

    section("2. CONFIGURACAO ATUAL")
    config: dict[str, object] = {}
    config_path = BASE_DIR / "config.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        log("Nao foi possivel ler config.json")
    # Arquivos de versoes anteriores nao tem as chaves novas: mostra os
    # valores que o aplicativo realmente usa (DEFAULT_CONFIG em main.py).
    config.setdefault("backend", "whisper")
    config.setdefault("parakeet_model", "parakeet-ultra-Q8_0")
    config.setdefault("parakeet_backend", "auto")
    for key in (
        "backend",
        "model",
        "device",
        "compute_type",
        "quality_preset",
        "parakeet_model",
        "parakeet_backend",
        "local_files_only",
    ):
        log(f"{key}: {config.get(key, '(ausente)')}")

    section("3. IMPORTACAO DAS BIBLIOTECAS")
    log("Antes de importar ctranslate2 ...")
    try:
        import ctranslate2

        log(f"ctranslate2: {ctranslate2.__version__}")
        try:
            log(f"Dispositivos CUDA visiveis: {ctranslate2.get_cuda_device_count()}")
        except Exception:  # noqa: BLE001
            log("Erro ao consultar CUDA:")
            for line in traceback.format_exc().splitlines():
                log("    " + line)
    except Exception:  # noqa: BLE001
        log("ERRO ao importar ctranslate2:")
        for line in traceback.format_exc().splitlines():
            log("    " + line)

    try:
        import faster_whisper

        log(f"faster-whisper: {faster_whisper.__version__}")
    except Exception:  # noqa: BLE001
        log("ERRO ao importar faster-whisper:")
        for line in traceback.format_exc().splitlines():
            log("    " + line)

    section("4. TESTE DE MODELOS WHISPER EM CPU/INT8")
    allow_whisper = "--download-whisper" in sys.argv
    for candidate in ("small", "tiny"):
        log("")
        test_model(candidate, allow_whisper)

    section("5. PARAKEET (transcribe.cpp / GGUF - mesmo caminho do Handy)")
    test_parakeet(config, "--download-parakeet" in sys.argv)

    section("FIM")
    log("Envie este arquivo (kscreeber/diagnostico.txt) para analise.")
    print(f"Diagnostico gravado em: {DIAG_PATH}")
    try:
        input("Pressione Enter para fechar...")
    except EOFError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
