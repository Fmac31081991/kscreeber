"""Gerenciamento do inicializador automatico do Windows via winreg (HKCU)."""

from __future__ import annotations

import os
from pathlib import Path

if os.name == "nt":  # pragma: no cover - garantido no alvo Windows 11
    import winreg
else:  # permite importar/testar o modulo em outros sistemas
    winreg = None  # type: ignore[assignment]

APP_NAME = "kscreeber"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launcher_path() -> Path:
    """Caminho absoluto do launcher silencioso .vbs."""
    return Path(__file__).resolve().parent / "Iniciar_kscreeber.vbs"


def registry_command() -> str:
    """Comando gravado no Registro (abre o VBS sem janela de terminal)."""
    return f'wscript.exe "{launcher_path()}"'


def is_enabled() -> bool:
    """True quando a chave Run aponta para o launcher deste projeto."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
    except (FileNotFoundError, OSError):
        return False

    expected = str(launcher_path()).replace("/", "\\").lower()
    return expected in str(value).replace("/", "\\").lower()


def set_enabled(enabled: bool) -> bool:
    """Ativa/desativa 'Iniciar com o Windows'. Nao exige Administrador."""
    if winreg is None:
        return False

    if enabled:
        launcher = launcher_path()
        if not launcher.is_file():
            raise FileNotFoundError(f"Launcher nao encontrado: {launcher}")
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, registry_command())
            return True
        except OSError:
            return False

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
        return True
    except OSError:
        return False
