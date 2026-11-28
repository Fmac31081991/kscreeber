"""Dialogo de confirmacao simples (Tkinter em thread propria).

Usado para acoes destrutivas, como limpar os modelos baixados. O kscreeber
fica bloqueado no icone do tray, entao o dialogo roda em sua propria thread e
devolve o resultado por callback, exatamente como ui_settings.py/ui_progress.py.
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable


def confirm_async(
    title: str,
    message: str,
    on_result: Callable[[bool], None],
    confirm_label: str = "Confirmar",
    cancel_label: str = "Cancelar",
) -> None:
    """Abre um dialogo Sim/Cancelar sem travar a thread do tray."""

    def run() -> None:
        result = False
        try:
            root = tk.Tk()
        except tk.TclError:
            on_result(False)  # ambiente sem UI: nunca destrói sem confirmacao
            return

        root.title(title)
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.configure(padx=6, pady=6)

        frame = ttk.Frame(root, padding=14)
        frame.grid(row=0, column=0, sticky="nsew")

        label = ttk.Label(
            frame,
            text=message,
            wraplength=380,
            justify="left",
        )
        label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 14))

        def answer(value: bool) -> None:
            nonlocal result
            result = value
            root.quit()

        cancel = ttk.Button(frame, text=cancel_label, width=14, command=lambda: answer(False))
        confirm = ttk.Button(frame, text=confirm_label, width=18, command=lambda: answer(True))
        cancel.grid(row=1, column=0, sticky="w")
        confirm.grid(row=1, column=1, sticky="e")
        confirm.focus_set()

        root.update_idletasks()
        width = root.winfo_width()
        height = root.winfo_height()
        x = (root.winfo_screenwidth() // 2) - (width // 2)
        y = (root.winfo_screenheight() // 2) - (height // 2)
        root.geometry(f"+{x}+{y}")
        root.protocol("WM_DELETE_WINDOW", lambda: answer(False))

        try:
            root.mainloop()
        finally:
            root.destroy()
        on_result(result)

    threading.Thread(
        target=run, name="kscreeberConfirmUI", daemon=True
    ).start()
