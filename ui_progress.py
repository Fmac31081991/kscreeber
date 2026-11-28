"""Janela de progresso para download de modelos (Tkinter em thread propria).

A barra e indeterminada (estilo "marquee" do Windows XP): ela nao mostra
porcentagem nem megabytes, apenas fica animando enquanto o download corre.
Isso evita a sensacao de travamento quando o servidor nao informa tamanho ou
quando o progresso real nao acompanha a interface. Ao terminar, a animacao
para, uma barra determinada em 100% aparece e o botao OK e habilitado.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk


class DownloadProgressWindow:
    """Mostra uma barra indeterminada enquanto o modelo e baixado.

    A janela roda em sua propria thread (o mesmo padrao de ui_settings.py),
    pois o kscreeber bloqueia a thread principal no icone do tray. Todas as
    atualizacoes passam por uma fila e sao aplicadas apenas na thread do Tk.
    """

    def __init__(self) -> None:
        self._queue: queue.Queue[tuple] = queue.Queue()
        self._closed = False
        self._finished = False
        self._thread = threading.Thread(
            target=self._run, name="kscreeberProgressUI", daemon=False
        )
        self._thread.start()

    def update(self, label: str, percent: float, detail: str) -> None:
        """Recebe um evento de download; ``percent`` e ignorado de proposito."""
        if not self._closed:
            self._queue.put(("update", label, percent, detail))

    def finish(self) -> None:
        """Marca conclusao: barra em 100% e botao OK habilitado.

        Nao encerra a janela: o usuario precisa ver que o processo terminou
        e clicar em OK. Um fechamento automatico de 2 minutos evita prender
        a thread do Tk se ninguem estiver na frente do PC.
        """
        if not self._closed and not self._finished:
            self._finished = True
            self._queue.put(
                ("finish", "O modelo ja esta pronto para uso.", 100.0, "")
            )

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._queue.put(("close", None, None, None))
            # Encerra a thread do Tk antes que o processo termine; sem isso o
            # interpretador pode reclamar de Tcl_AsyncDelete na saida.
            self._thread.join(timeout=2)

    def _run(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError:
            return  # ambiente sem UI: o download continua normalmente

        root.title("kscreeber - Baixando modelo")
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.configure(padx=6, pady=6)

        frame = ttk.Frame(root, padding=12)
        frame.grid(row=0, column=0, sticky="nsew")

        heading = ttk.Label(
            frame,
            text="O kscreeber esta preparando um modelo de transcricao.",
            font=("Segoe UI", 10, "bold"),
        )
        heading.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        name = ttk.Label(frame, text="Preparando...", wraplength=360, justify="left")
        name.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 8))

        # Barra indeterminada: fica animando sem prometer um percentual falso.
        marquee = ttk.Progressbar(frame, mode="indeterminate", length=360)
        marquee.grid(row=2, column=0, columnspan=2, sticky="ew")
        marquee.start()

        # So aparece no final, para deixar claro que o processo concluiu.
        done_bar = ttk.Progressbar(
            frame, mode="determinate", length=360, maximum=100
        )
        done_bar["value"] = 100
        done_bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        done_bar.grid_remove()

        detail = ttk.Label(frame, text="Aguarde...", foreground="#555555", wraplength=360)
        detail.grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(
            frame,
            text="Aguarde: os modelos maiores tem mais de 2 GB.\n"
            "Nao feche o kscreeber. O audio continua sendo processado localmente.",
            foreground="#555555",
            justify="left",
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 0))

        ok_button = ttk.Button(
            frame,
            text="OK",
            state="disabled",
            width=12,
            command=lambda: self._queue.put(("done", None, None, None)),
        )
        ok_button.grid(row=5, column=1, sticky="e", pady=(12, 0))

        root.update_idletasks()
        width = root.winfo_width()
        height = root.winfo_height()
        x = (root.winfo_screenwidth() // 2) - (width // 2)
        y = (root.winfo_screenheight() // 2) - (height // 2)
        root.geometry(f"+{x}+{y}")
        root.focus_force()
        root.protocol("WM_DELETE_WINDOW", lambda: None)  # download nao e cancelavel aqui

        def poll() -> None:
            try:
                while True:
                    kind, text, _value, extra = self._queue.get_nowait()
                    if kind in ("close", "done"):
                        root.quit()
                        return
                    if kind == "finish":
                        marquee.stop()
                        marquee.grid_remove()
                        done_bar.grid()
                        done_bar["value"] = 100
                        heading.config(text="Download concluido - modelo pronto")
                        name.config(text="Clique em OK para fechar esta janela.")
                        detail.config(text=text or "")
                        ok_button.config(state="normal")
                        ok_button.focus_set()
                        root.after(120_000, root.quit)  # nunca prende a thread
                        continue
                    name.config(text=text)
                    detail.config(text=extra or "Aguarde...")
            except queue.Empty:
                pass
            root.after(100, poll)

        root.after(100, poll)
        try:
            root.mainloop()
        finally:
            # Libera as closures registradas via after() antes de destruir o
            # root, evitando Tcl_AsyncDelete no encerramento do processo.
            del poll
            root.destroy()
