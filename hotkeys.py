"""Utilitarios compartilhados para representacao de atalhos globais.

Um atalho e guardado no config.json como uma string canonica em minusculas,
ex.: ``f8``, ``alt+v``, ``ctrl+shift+space``.  Esta ordem e fixa para que a
comparacao com os eventos do pynput seja deterministica.
"""

from __future__ import annotations

from typing import Iterable

from pynput import keyboard

MODIFIER_ORDER = ("ctrl", "alt", "shift", "win", "altgr")
_MODIFIERS = set(MODIFIER_ORDER)


def _build_modifier_map() -> dict[object, str]:
    mapping: dict[object, str] = {}
    pairs = (
        ("ctrl", "ctrl"),
        ("ctrl_l", "ctrl"),
        ("ctrl_r", "ctrl"),
        ("alt", "alt"),
        ("alt_l", "alt"),
        ("alt_r", "alt"),
        ("alt_gr", "altgr"),
        ("shift", "shift"),
        ("shift_l", "shift"),
        ("shift_r", "shift"),
        ("cmd", "win"),
        ("cmd_l", "win"),
        ("cmd_r", "win"),
    )
    for attr, token in pairs:
        key = getattr(keyboard.Key, attr, None)
        if key is not None:
            mapping[key] = token
    return mapping


def _build_special_map() -> dict[object, str]:
    mapping: dict[object, str] = {}
    named = {
        "space": "space",
        "enter": "enter",
        "tab": "tab",
        "esc": "esc",
        "escape": "esc",
        "backspace": "backspace",
        "delete": "delete",
        "insert": "insert",
        "home": "home",
        "end": "end",
        "page_up": "pageup",
        "page_down": "pagedown",
        "up": "up",
        "down": "down",
        "left": "left",
        "right": "right",
        "pause": "pause",
        "scroll_lock": "scrolllock",
        "print_screen": "printscreen",
        "caps_lock": "capslock",
        "num_lock": "numlock",
        "menu": "menu",
    }
    for attr, token in named.items():
        key = getattr(keyboard.Key, attr, None)
        if key is not None:
            mapping[key] = token
    for index in range(1, 25):
        key = getattr(keyboard.Key, f"f{index}", None)
        if key is not None:
            mapping[key] = f"f{index}"
    return mapping


_MODIFIER_MAP = _build_modifier_map()
_SPECIAL_MAP = _build_special_map()

_DISPLAY = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "altgr": "AltGr",
    "space": "Espaço",
    "esc": "Esc",
    "enter": "Enter",
    "tab": "Tab",
    "backspace": "Backspace",
    "delete": "Del",
    "insert": "Ins",
    "home": "Home",
    "end": "End",
    "pageup": "PageUp",
    "pagedown": "PageDown",
    "up": "↑",
    "down": "↓",
    "left": "←",
    "right": "→",
    "pause": "Pause",
    "scrolllock": "Scroll Lock",
    "printscreen": "Print Screen",
    "capslock": "Caps Lock",
    "numlock": "Num Lock",
    "menu": "Menu",
}


def is_modifier(token: str) -> bool:
    """Retorna True para tokens de modificador (Ctrl, Alt, Shift, Win)."""
    return token in _MODIFIERS


def canonical_key(key: object) -> str | None:
    """Converte um evento do pynput em token canonico (ou None se ignorado)."""
    if key is None:
        return None
    try:
        if key in _MODIFIER_MAP:
            return _MODIFIER_MAP[key]
        if key in _SPECIAL_MAP:
            return _SPECIAL_MAP[key]
    except TypeError:
        pass

    if isinstance(key, keyboard.KeyCode):
        char = key.char
        if char:
            return "space" if char == " " else char.lower()
        if key.vk is not None:
            return f"vk{key.vk}"
    return None


def parse_combo(value: str | Iterable[str] | None) -> set[str]:
    """Converte 'Ctrl + Shift + Space' ou ['ctrl', 'shift'] em um conjunto."""
    if not value:
        return set()
    if isinstance(value, str):
        parts = value.split("+")
    else:
        parts = []
        for item in value:
            parts.extend(str(item).split("+"))
    return {part.strip().lower() for part in parts if part and part.strip()}


def canonical_combo(tokens: Iterable[str]) -> str:
    """Ordena os tokens (modificadores primeiro) e devolve 'a+b+c'."""
    unique = parse_combo(tokens)
    modifiers = [token for token in MODIFIER_ORDER if token in unique]
    others = sorted(token for token in unique if token not in _MODIFIERS)
    return "+".join(modifiers + others)


def normalize_hotkey(value: str | None) -> str:
    """Normaliza um valor vindo do config.json / UI."""
    return canonical_combo(parse_combo(value))


def format_hotkey(value: str | None) -> str:
    """Versao amigavel para exibicao no tray/UI."""
    tokens = parse_combo(value)
    ordered = [token for token in MODIFIER_ORDER if token in tokens]
    ordered += sorted(token for token in tokens if token not in _MODIFIERS)
    parts = []
    for token in ordered:
        if token in _DISPLAY:
            parts.append(_DISPLAY[token])
        elif len(token) == 1:
            parts.append(token.upper())
        else:
            parts.append(token.capitalize())
    return " + ".join(parts) if parts else "(nenhum)"


def combo_is_held(required: str, pressed: Iterable[str]) -> bool:
    """True quando todos os tokens do atalho ainda estao pressionados."""
    wanted = parse_combo(required)
    return bool(wanted) and wanted.issubset(set(pressed))
