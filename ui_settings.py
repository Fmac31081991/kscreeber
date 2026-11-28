"""Janela Tkinter para captura visual de um novo atalho global."""

from __future__ import annotations

import threading
import tkinter as tk
from typing import Callable

from pynput import keyboard

from hotkeys import canonical_combo, canonical_key, format_hotkey, parse_combo


class HotkeyDialog:
    """Dialogo modal simples: pressione a tecla/combinacao e clique em Salvar."""

    def __init__(self, current: str, on_capture_state_change: Callable[[bool], None] | None = None):
        self.current = canonical_combo(parse_combo(current))
        self._tokens: set[str] = parse_combo(current)
        self._pressed: set[str] = set()
        self._listener: keyboard.Listener | None = None
        self._on_capture_state_change = on_capture_state_change
        self.root: tk.Tk | None = None
        self._label: tk.Label | None = None
        self.result: str | None = None

    def _on_press(self, key) -> None:
        token = canonical_key(key)
        if token is None or token in self._pressed:
            return  # ignora key-repeat
        self._pressed.add(token)
        self._tokens.add(token)
        self._refresh()

    def _on_release(self, key) -> None:
        token = canonical_key(key)
        if token is not None:
            self._pressed.discard(token)
            # nao removemos de _tokens: o usuario pode soltar e clicar em Salvar

    def _refresh(self) -> None:
        if self.root is None or self._label is None:
            return
        combo = canonical_combo(self._tokens)
        text = format_hotkey(combo) if combo else "Pressione uma tecla ou combinacao..."
        try:
            self.root.after(0, lambda: self._label.config(text=text))
        except tk.TclError:
            pass

    def _clear(self) -> None:
        self._tokens.clear()
        self._pressed.clear()
        self._refresh()

    def _save(self) -> None:
        self.result = canonical_combo(self._tokens) or None
        self._close()

    def _cancel(self) -> None:
        self.result = None
        self._close()

    def _close(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
        if self.root is not None:
            try:
                self.root.quit()
                self.root.destroy()
            except tk.TclError:
                pass

    def show(self) -> str | None:
        """Exibe a janela e bloqueia ate o usuario Salvar/Cancelar."""
        if self._on_capture_state_change:
            self._on_capture_state_change(True)
        try:
            self.root = tk.Tk()
            self.root.title("kscreeber - Configurar Atalho")
            self.root.resizable(False, False)
            self.root.attributes("-topmost", True)
            self.root.configure(padx=8, pady=8)

            tk.Label(
                self.root,
                text="Pressione a tecla desejada (ou a combinacao) e clique em Salvar.",
                wraplength=360,
                justify="left",
            ).pack(padx=10, pady=(10, 4))

            self._label = tk.Label(
                self.root,
                text=format_hotkey(self.current) if self.current else "Pressione uma tecla ou combinacao...",
                font=("Consolas", 16, "bold"),
                foreground="#135c9d",
                relief="sunken",
                width=34,
                height=2,
            )
            self._label.pack(padx=10, pady=8)

            buttons = tk.Frame(self.root)
            buttons.pack(pady=(2, 10))
            tk.Button(buttons, text="Salvar", width=10, command=self._save).grid(row=0, column=0, padx=4)
            tk.Button(buttons, text="Limpar", width=10, command=self._clear).grid(row=0, column=1, padx=4)
            tk.Button(buttons, text="Cancelar", width=10, command=self._cancel).grid(row=0, column=2, padx=4)

            self.root.protocol("WM_DELETE_WINDOW", self._cancel)
            self.root.update_idletasks()
            width = self.root.winfo_width()
            height = self.root.winfo_height()
            x = (self.root.winfo_screenwidth() // 2) - (width // 2)
            y = (self.root.winfo_screenheight() // 2) - (height // 2)
            self.root.geometry(f"+{x}+{y}")
            self.root.focus_force()

            self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
            self._listener.start()
            self.root.mainloop()
            return self.result
        finally:
            self._close()
            if self._on_capture_state_change:
                self._on_capture_state_change(False)


def ask_hotkey(
    current: str,
    on_capture_state_change: Callable[[bool], None] | None = None,
) -> str | None:
    """Versao sincrona (util para scripts): retorna o atalho canonico ou None."""
    dialog = HotkeyDialog(current, on_capture_state_change)
    return dialog.show()


def ask_hotkey_async(
    current: str,
    on_result: Callable[[str | None], None],
    on_capture_state_change: Callable[[bool], None] | None = None,
) -> None:
    """Abre a janela em outra thread e devolve o resultado via callback."""

    def runner() -> None:
        result = HotkeyDialog(current, on_capture_state_change).show()
        on_result(result)

    threading.Thread(target=runner, name="kscreeberHotkeyUI", daemon=True).start()
