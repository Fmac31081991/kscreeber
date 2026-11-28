"""Teste rapido de ambiente: GPU CUDA (RTX 3050) + microfone padrao.

Uso:  venv\\Scripts\\python.exe selftest.py
"""

from __future__ import annotations

import platform
import subprocess
import sys

# Nomes de dispositivos de audio podem conter caracteres nao representaveis
# no codepage do console do Windows (cp1252). Forca UTF-8 com substituicao.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _clean(value: object) -> str:
    """Remove quebras de linha e caracteres de controle de nomes de devices."""
    text = str(value)
    return "".join(" " if ord(char) < 32 else char for char in text)


def check_gpu() -> bool:
    print("--- GPU / CUDA ---")
    print(f"Python: {platform.python_version()} ({sys.executable})")

    from transcriber import cuda_device_count, register_cuda_dlls, venv_site_packages

    print(f"site-packages: {venv_site_packages()}")
    dll_dirs = register_cuda_dlls()
    print(f"Diretorios de DLL NVIDIA registrados: {len(dll_dirs)}")
    for directory in dll_dirs:
        print(f"  - {directory}")

    try:
        import ctranslate2

        print(f"ctranslate2: {ctranslate2.__version__}")
    except Exception as exc:  # noqa: BLE001
        print(f"ctranslate2: ERRO ao importar - {exc}")

    # Contar dispositivos nao basta: o ctranslate2 so carrega cublas/cudnn
    # durante a inferencia. Confirmamos que as DLLs abrem de fato.
    import ctypes

    dll_loader = getattr(ctypes, "WinDLL", ctypes.CDLL)
    dlls_ok = True
    for dll_name in ("cublas64_12.dll", "cudnn64_9.dll"):
        try:
            dll_loader(dll_name)
            print(f"DLL {dll_name}: carregada")
        except OSError as exc:
            dlls_ok = False
            print(f"DLL {dll_name}: ERRO - {exc}")

    count = cuda_device_count()
    print(f"Dispositivos CUDA visiveis para o ctranslate2: {count}")

    gpu_name = None
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        gpu_name = result.stdout.strip().splitlines()[0]
        print(f"GPU (nvidia-smi): {_clean(gpu_name)}")
    except Exception as exc:  # noqa: BLE001
        print(f"GPU (nvidia-smi): indisponivel - {exc}")

    ok = dlls_ok and count > 0 and gpu_name is not None
    print(f"Resultado CUDA: {'OK' if ok else 'FALHOU'}\n")
    return ok


def check_microphone() -> bool:
    print("--- Microfone ---")
    try:
        import sounddevice as sd
    except Exception as exc:  # noqa: BLE001
        print(f"ERRO ao importar sounddevice: {exc}\n")
        return False

    print(f"PortAudio: {sd.get_portaudio_version()}")
    try:
        devices = sd.query_devices()
        inputs = [d for d in devices if d["max_input_channels"] > 0]
        print(f"Dispositivos de entrada encontrados: {len(inputs)}")
        for device in inputs:
            print(
                f"  [{device['index']}] {_clean(device['name'])} "
                f"({device['max_input_channels']} canais)"
            )

        index = sd.default.device[0]
        info = sd.query_devices(index if index is not None and index >= 0 else None, kind="input")
        print(f"Microfone padrao: {_clean(info['name'])}")
        print(f"  canais de entrada: {info['max_input_channels']}")
        print(f"  sample rate padrao: {info['default_samplerate']} Hz")
    except Exception as exc:  # noqa: BLE001
        print(f"ERRO ao consultar microfone: {exc}\n")
        return False

    ok = bool(info["max_input_channels"] > 0)
    if ok:
        try:
            with sd.InputStream(device=index, channels=1, samplerate=16000, dtype="int16"):
                print("Stream de teste 16 kHz / mono: ABERTA com sucesso")
        except Exception as exc:  # noqa: BLE001
            print(f"Aviso: microfone detectado, mas a stream nao abriu: {exc}")

    print(f"Resultado microfone: {'OK' if ok else 'FALHOU'}\n")
    return ok


def main() -> int:
    print("=== kscreeber - Selftest de ambiente ===\n")
    gpu_ok = check_gpu()
    mic_ok = check_microphone()
    if gpu_ok and mic_ok:
        print("SUCESSO: GPU CUDA e microfone padrao detectados corretamente.")
        return 0
    print("FALHA: verifique os itens marcados acima.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
