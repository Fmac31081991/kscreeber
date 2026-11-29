"""Janela unica de configuracoes do kscreeber.

Reune, em um unico Tkinter Notebook, tudo o que antes exigia varios itens do
menu do tray: atalho, motor/modelo, acesso ao modelo, historico, inicializacao
com o Windows e Ajuda/Sobre. Enquanto a janela esta aberta o listener global
do app fica pausado; a captura do atalho usa um listener proprio, ativado
somente quando o usuario clica em "Capturar atalho".
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Callable, Sequence

from pynput import keyboard

from hotkeys import canonical_combo, canonical_key, format_hotkey, parse_combo
from ui_help import create_readonly_text

# Espaco de 2 px na fonte das abas: junto com o espaco comum (3 px), permite
# completar a largura de qualquer aba sem introduzir texto visivel.
THIN_SPACE = "\u2009"


class SettingsWindow:
    """Configuracoes em uma so janela, rodando em thread Tk propria."""

    def __init__(
        self,
        *,
        hotkey: str,
        retention_days: int,
        help_text: str,
        version: str = "",
        icon_path: str | None = None,
        banner_path: str | None = None,
        busy_action: str = "block",
        whisper_options: Sequence[tuple[str, str]],
        parakeet_options: Sequence[tuple[str, str]],
        access_options: Sequence[tuple[str, str]],
        backend: str,
        whisper_key: str,
        parakeet_key: str,
        access: str,
        auto_start_check: Callable[[], bool],
        on_hotkey: Callable[[str], None],
        on_model: Callable[[str, str], None],
        on_access: Callable[[str], None],
        on_retention: Callable[[int], None],
        on_clear_history: Callable[[], None],
        on_clear_model: Callable[[], None],
        on_auto_start: Callable[[bool], None],
        on_busy_action: Callable[[str], None] | None = None,
        on_capture_state_change: Callable[[bool], None] | None = None,
        primary_model_key: str = "",
    ) -> None:
        self._hotkey = hotkey
        self._retention_days = retention_days
        self._help_text = help_text
        self._version = version
        self._icon_path = icon_path
        self._banner_path = banner_path
        self._busy_action = busy_action if busy_action in ("queue", "block") else "block"
        self._whisper_options = list(whisper_options)
        self._parakeet_options = list(parakeet_options)
        self._access_options = list(access_options)
        self._backend = backend
        self._whisper_key = whisper_key
        self._parakeet_key = parakeet_key
        self._access = access
        self._primary_model_key = primary_model_key
        self._auto_start_check = auto_start_check
        self._on_hotkey = on_hotkey
        self._on_model = on_model
        self._on_access = on_access
        self._on_retention = on_retention
        self._on_clear_history = on_clear_history
        self._on_clear_model = on_clear_model
        self._on_auto_start = on_auto_start
        self._on_busy_action = on_busy_action
        self._on_capture_state_change = on_capture_state_change

        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, name="kscreeberSettingsUI", daemon=False
        )
        self._thread.start()

    # --------------------------------------------------------------- API externa
    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def focus(self) -> None:
        """Traz a janela existente para a frente em vez de abrir outra."""
        if not self._closed:
            self._queue.put(("focus", None))

    def refresh_model_options(
        self,
        whisper_options: Sequence[tuple[str, str]],
        parakeet_options: Sequence[tuple[str, str]],
    ) -> None:
        """Atualiza os rotulos com Instalado / Não baixado após download/limpeza."""
        if not self._closed:
            self._queue.put(
                ("models", (list(whisper_options), list(parakeet_options)))
            )

    def set_selected_model(
        self, backend: str, whisper_key: str, parakeet_key: str
    ) -> None:
        """Realinha os radiobuttons com a seleção vigente após um cancelamento."""
        if not self._closed:
            key = (
                whisper_key
                if backend == "whisper"
                else parakeet_key
            )
            self._queue.put(("selection", f"{backend}:{key}"))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put(("close", None))
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=3)

    # ------------------------------------------------------------------ execucao
    def _run(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError:
            self._closed = True
            return

        if self._on_capture_state_change is not None:
            self._on_capture_state_change(True)

        root.title(
            f"kscreeber {self._version} - Configurações"
            if self._version
            else "kscreeber - Configurações"
        )
        self._apply_window_icon(root)
        root.geometry("1080x720")
        root.minsize(900, 600)
        root.attributes("-topmost", True)
        root.configure(padx=8, pady=8)

        self._build_banner(root)

        # Reserva o espaco do botao antes do Notebook: assim ele nunca fica
        # fora da area visivel quando as abas crescem.
        buttons = ttk.Frame(root)
        buttons.pack(side="bottom", fill="x", pady=(6, 0))
        ttk.Button(buttons, text="Fechar", width=14, command=self.close).pack(side="right")
        root.bind("<Escape>", lambda _event: self.close())

        notebook = ttk.Notebook(root)
        notebook.pack(side="top", fill="both", expand=True, pady=(0, 8))

        tab_general = ttk.Frame(notebook, padding=10)
        tab_models = ttk.Frame(notebook, padding=10)
        tab_access = ttk.Frame(notebook, padding=10)
        tab_help = ttk.Frame(notebook, padding=6)
        notebook.add(tab_general, text="Geral")
        notebook.add(tab_models, text="Motor / Modelo")
        notebook.add(tab_access, text="Acesso ao Modelo")
        notebook.add(tab_help, text="Ajuda / Sobre")
        # A largura real das abas so pode ser medida depois que o Notebook
        # tiver sido mapeado na tela.
        root.after(120, lambda: self._equalize_tab_widths(notebook, root))

        self._build_general_tab(tab_general, root)
        self._build_models_tab(tab_models)
        self._build_access_tab(tab_access)
        self._build_help_tab(tab_help)

        listener = keyboard.Listener(
            on_press=self._on_key_press, on_release=self._on_key_release
        )
        listener.start()

        auto_start_last = self._safe_auto_start()
        auto_start_var = self._auto_start_var

        def poll() -> None:
            nonlocal auto_start_last
            try:
                while True:
                    kind, _value = self._queue.get_nowait()
                    if kind == "close":
                        root.quit()
                        return
                    if kind == "focus":
                        root.lift()
                        root.attributes("-topmost", True)
                        root.focus_force()
                    if kind == "selection":
                        if hasattr(self, "_model_var"):
                            self._model_var.set(str(_value))
                            self._update_clear_button()
                    if kind == "models":
                        whisper_options, parakeet_options = _value  # type: ignore[misc]
                        for backend, options in (
                            ("whisper", whisper_options),
                            ("parakeet", parakeet_options),
                        ):
                            for key, label in options:
                                radio = self._model_radios.get(f"{backend}:{key}")
                                if radio is not None:
                                    try:
                                        radio.configure(text=label)
                                    except tk.TclError:
                                        pass
            except queue.Empty:
                pass

            # reflexo de mudancas feitas fora da janela (ex.: registro do Windows)
            current = self._safe_auto_start()
            if auto_start_var is not None and current != auto_start_last:
                auto_start_last = current
                auto_start_var.set(current)

            root.after(250, poll)

        root.protocol("WM_DELETE_WINDOW", self.close)
        root.update_idletasks()
        root.focus_force()
        root.after(250, poll)
        try:
            root.mainloop()
        finally:
            try:
                listener.stop()
            except Exception:  # noqa: BLE001
                pass
            if self._on_capture_state_change is not None:
                self._on_capture_state_change(False)
            self._closed = True
            # Variaveis Tk precisam ser liberadas na propria thread do Tk;
            # se ficarem ate o GC final, o Python as destri na thread errada.
            for attr in (
                "_hotkey_var",
                "_retention_var",
                "_auto_start_var",
                "_model_var",
                "_access_var",
                "_capture_button",
                "_save_hotkey_button",
                "_cancel_capture_button",
                "_model_radios",
                "_clear_model_button",
                "_root_ref",
                "_busy_var",
                "_window_icon",
                "_banner_photo",
                "_help_viewer",
            ):
                if hasattr(self, attr):
                    delattr(self, attr)
            try:
                del poll
            except NameError:  # pragma: no cover
                pass
            root.destroy()

    def _safe_auto_start(self) -> bool:
        try:
            return bool(self._auto_start_check())
        except Exception:  # noqa: BLE001
            return False

    def _apply_window_icon(self, root: tk.Tk) -> None:
        """Usa o icone de janela (SVG dedicado) na janela de configuracoes."""
        if not self._icon_path:
            return
        try:
            from PIL import Image, ImageTk

            image = Image.open(self._icon_path).convert("RGBA")
            self._window_icon = ImageTk.PhotoImage(image)
            root.iconphoto(True, self._window_icon)
        except Exception:  # noqa: BLE001 - segue sem icone se o arquivo falhar
            pass

    @staticmethod
    def _tab_run_widths(notebook: ttk.Notebook) -> list[int] | None:
        """Largura real de cada aba, medidas na faixa de botões do Notebook.

        O tema Vista do Windows devolve ``(0, 0, 0, 0)`` para ``bbox``; varrer
        a faixa com ``index('@x,y')`` funciona e mede o botao como o usuario o
        ve, incluindo o preenchimento extra da aba selecionada.
        """
        count = notebook.index("end")
        width = notebook.winfo_width()
        height = notebook.winfo_height()
        if count <= 0 or width <= 0 or height <= 0:
            return None

        rows = [10] + [row for row in range(2, min(height, 40)) if row != 10]
        for row in rows:
            runs: list[tuple[int, int, int]] = []
            current: int | None = None
            start = 0
            for x in range(width):
                try:
                    index = int(notebook.index(f"@{x},{row}"))
                except (ValueError, TypeError, tk.TclError):
                    index = -1
                if index != current:
                    if current is not None and current >= 0:
                        runs.append((current, start, x - 1))
                    current = index
                    start = x
            if current is not None and current >= 0:
                runs.append((current, start, width - 1))

            by_index: dict[int, int] = {}
            for index, first, last in runs:
                by_index[index] = last - first + 1
            if all(by_index.get(index, 0) > 0 for index in range(count)):
                return [by_index[index] for index in range(count)]
        return None

    @staticmethod
    def _padded_tab_text(label: str, desired_width: int, font: tkfont.Font) -> str:
        """Completa o texto da aba ate ``desired_width`` com espacos invisiveis."""
        delta = desired_width - font.measure(label)
        if delta <= 0:
            return label

        # 3*a + 2*b representa qualquer largura a partir de 2 pixels.
        quotient, remainder = divmod(delta, 3)
        if remainder == 0:
            spaces, thin = quotient, 0
        elif remainder == 1:
            spaces, thin = quotient - 1, 2
        else:
            spaces, thin = quotient, 1
        if spaces < 0:  # salvaguarda para delta == 1
            spaces, thin = 0, 2

        best: tuple[tuple[int, int], int, int] | None = None
        for left_spaces in range(spaces + 1):
            for left_thin in range(thin + 1):
                left_width = 3 * left_spaces + 2 * left_thin
                key = (abs(delta - 2 * left_width), abs(left_width - delta // 2))
                if best is None or key < best[0]:
                    best = (key, left_spaces, left_thin)
        assert best is not None
        _, left_spaces, left_thin = best
        return (
            " " * left_spaces
            + THIN_SPACE * left_thin
            + label
            + " " * (spaces - left_spaces)
            + THIN_SPACE * (thin - left_thin)
        )

    def _equalize_tab_widths(self, notebook: ttk.Notebook, root: tk.Tk) -> None:
        """Iguala as quatro abas usando o preenchimento real de cada uma."""
        try:
            style = ttk.Style(root)
            font_spec = style.lookup("TNotebook.Tab", "font")
            font = (
                tkfont.Font(root=root, font=font_spec)
                if font_spec
                else tkfont.Font(root=root)
            )
            labels = [
                str(notebook.tab(index, "text"))
                for index in range(notebook.index("end"))
            ]

            for _attempt in range(4):
                root.update_idletasks()
                widths = self._tab_run_widths(notebook)
                if not widths or len(set(widths)) == 1:
                    return

                # Folga de 4 px garante que todas as diferencas sejam
                # representaveis pelos espacos de 2 e 3 px.
                target = max(widths) + 4
                for index, label in enumerate(labels):
                    current = str(notebook.tab(index, "text"))
                    extra = widths[index] - font.measure(current)
                    desired = max(font.measure(label), target - extra)
                    notebook.tab(
                        index, text=self._padded_tab_text(label, desired, font)
                    )
        except Exception:  # noqa: BLE001 - nunca impede a janela de abrir
            pass

    def _build_banner(self, root: tk.Tk) -> None:
        """Banner proporcional, de borda a borda, acima de todas as abas."""
        if not self._banner_path:
            return
        try:
            from PIL import Image, ImageTk

            image = Image.open(self._banner_path).convert("RGBA")
            root.update_idletasks()
            target_width = max(320, root.winfo_width() - 16)  # padx=8 de cada lado
            target_height = max(1, round(target_width * image.height / image.width))
            image = image.resize((target_width, target_height), Image.Resampling.LANCZOS)
            self._banner_photo = ImageTk.PhotoImage(image)
            ttk.Label(root, image=self._banner_photo).pack(
                side="top", fill="x", pady=(0, 6)
            )
        except Exception:  # noqa: BLE001 - segue sem banner se o arquivo falhar
            pass

    def _build_help_tab(self, parent: ttk.Frame) -> None:
        """Somente o README; o banner ja fica acima das abas."""
        self._help_viewer = create_readonly_text(
            parent, self._help_text, available_width=1000
        )

    # --------------------------------------------------------------------- abas
    def _build_general_tab(self, parent: ttk.Frame, root: tk.Tk) -> None:
        self._root_ref = root
        hotkey_box = ttk.LabelFrame(parent, text="Atalho de gravação", padding=10)
        hotkey_box.pack(fill="x", pady=(0, 10))

        self._hotkey_var = tk.StringVar(value=format_hotkey(self._hotkey))
        self._tokens: set[str] = parse_combo(self._hotkey)
        self._pressed: set[str] = set()
        self._capturing = False
        self._original_hotkey = self._hotkey

        ttk.Label(
            hotkey_box,
            text=(
                "Clique em Capturar e pressione a tecla ou combinação desejada. "
                "O atalho global fica pausado enquanto esta janela está aberta."
            ),
            wraplength=940,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        ttk.Label(
            hotkey_box,
            textvariable=self._hotkey_var,
            font=("Consolas", 15, "bold"),
            foreground="#135c9d",
            relief="sunken",
            padding=8,
            anchor="center",
            justify="center",
        ).pack(fill="x", pady=(0, 8))

        # Quatro botoes distribuidos igualmente na largura util: nenhum fica
        # cortado no limite da janela, mesmo com rotulos longos.
        actions = ttk.Frame(hotkey_box)
        actions.pack(fill="x")
        for column in range(4):
            actions.columnconfigure(column, weight=1, uniform="hotkey_actions")
        self._capture_button = ttk.Button(
            actions, text="Capturar atalho", command=self._begin_capture
        )
        self._capture_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self._save_hotkey_button = ttk.Button(
            actions, text="Salvar", command=self._save_hotkey, state="disabled"
        )
        self._save_hotkey_button.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self._cancel_capture_button = ttk.Button(
            actions,
            text="Cancelar",
            command=self._cancel_capture,
            state="disabled",
        )
        self._cancel_capture_button.grid(row=0, column=2, sticky="ew", padx=(0, 6))
        ttk.Button(actions, text="Limpar", command=self._clear_hotkey).grid(
            row=0, column=3, sticky="ew"
        )

        busy_box = ttk.LabelFrame(parent, text="Durante uma transcrição", padding=10)
        busy_box.pack(fill="x", pady=(0, 10))
        ttk.Label(
            busy_box,
            text="Se você apertar o atalho antes de a transcrição terminar:",
            wraplength=940,
            justify="left",
        ).pack(anchor="w", pady=(0, 6))
        self._busy_var = tk.StringVar(value=self._busy_action)
        for value, label in (
            (
                "queue",
                "Gravar outra mensagem e transcrever em segundo plano "
                "(a saída sai na ordem das gravações)",
            ),
            (
                "block",
                "Bloquear uma segunda gravação/transcrição enquanto uma transcrição "
                "estiver ativa ou processando, e avisar com som e aviso no ícone "
                "da bandeja",
            ),
        ):
            ttk.Radiobutton(
                busy_box,
                text=label,
                variable=self._busy_var,
                value=value,
                command=lambda selected=value: self._select_busy_action(selected),
            ).pack(anchor="w", pady=2)

        history_box = ttk.LabelFrame(parent, text="Histórico de transcrições", padding=10)
        history_box.pack(fill="x", pady=(0, 10))
        ttk.Label(
            history_box,
            text=(
                "O arquivo 00_historico_geral.txt fica em transcriptions/notes/ "
                "e acumula todas as transcrições: uma linha por gravação, com "
                "data/hora e modo. A limpeza por tempo só é avaliada na "
                "inicialização do app seguinte a um reinício do computador — "
                "nunca durante o uso."
            ),
            wraplength=940,
            justify="left",
        ).pack(anchor="w", pady=(0, 8))

        days_row = ttk.Frame(history_box)
        days_row.pack(fill="x")
        ttk.Label(days_row, text="Apagar em:").pack(side="left", padx=(0, 8))
        self._retention_var = tk.IntVar(value=int(self._retention_days))
        ttk.Spinbox(
            days_row,
            from_=0,
            to=30,
            width=5,
            textvariable=self._retention_var,
        ).pack(side="left", padx=(0, 8))
        ttk.Label(days_row, text="dias").pack(side="left", padx=(0, 12))
        # Os dois botoes finais dividem o espaco restante da linha.
        day_actions = ttk.Frame(days_row)
        day_actions.pack(side="left", fill="x", expand=True)
        day_actions.columnconfigure(0, weight=1, uniform="history_actions")
        day_actions.columnconfigure(1, weight=1, uniform="history_actions")
        ttk.Button(day_actions, text="Aplicar", command=self._apply_retention).grid(
            row=0, column=0, sticky="ew", padx=(0, 8)
        )
        ttk.Button(
            day_actions, text="Limpar agora", command=self._on_clear_history
        ).grid(row=0, column=1, sticky="ew")

        ttk.Label(
            history_box,
            text=(
                "Se você definir 0 dias, o histórico nunca será apagado "
                "automaticamente. Use Limpar agora se quiser zerá-lo imediatamente."
            ),
            wraplength=940,
            justify="left",
            foreground="#555555",
        ).pack(anchor="w", pady=(8, 0))

        # Caixa mantida sem titulo: o texto "Sistema" sugeria um painel de
        # diagnostico vazio e gerava confusao. O conteudo (inicio automatico)
        # continua exatamente onde estava.
        startup_box = ttk.LabelFrame(parent, padding=10)
        startup_box.pack(fill="x")
        self._auto_start_var = tk.BooleanVar(value=self._safe_auto_start())
        ttk.Checkbutton(
            startup_box,
            text="Iniciar com o Windows",
            variable=self._auto_start_var,
            command=lambda: self._on_auto_start(bool(self._auto_start_var.get())),
        ).pack(anchor="w")

    def _build_models_tab(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text=(
                "Selecione o motor e o modelo. O tamanho no final de cada opção é "
                "o arquivo baixado na primeira vez; o selo Instalado ✓ / Não baixado "
                "mostra se os pesos já estão no cache (útil antes de limpar)."
            ),
            wraplength=940,
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        self._model_var = tk.StringVar(
            value=f"{self._backend}:"
            f"{self._whisper_key if self._backend == 'whisper' else self._parakeet_key}"
        )

        self._model_radios: dict[str, ttk.Radiobutton] = {}

        whisper_box = ttk.LabelFrame(parent, text="Whisper (faster-whisper / CUDA ou CPU)", padding=10)
        whisper_box.pack(fill="x", pady=(0, 10))
        for key, label in self._whisper_options:
            radio = ttk.Radiobutton(
                whisper_box,
                text=label,
                variable=self._model_var,
                value=f"whisper:{key}",
                command=lambda k=key: self._selected_model_changed("whisper", k),
            )
            radio.pack(anchor="w", pady=2)
            self._model_radios[f"whisper:{key}"] = radio

        parakeet_box = ttk.LabelFrame(parent, text="Parakeet (transcribe.cpp / GGUF)", padding=10)
        parakeet_box.pack(fill="x", pady=(0, 10))
        for key, label in self._parakeet_options:
            radio = ttk.Radiobutton(
                parakeet_box,
                text=label,
                variable=self._model_var,
                value=f"parakeet:{key}",
                command=lambda k=key: self._selected_model_changed("parakeet", k),
            )
            radio.pack(anchor="w", pady=2)
            self._model_radios[f"parakeet:{key}"] = radio

        self._clear_model_button = ttk.Button(
            parent, text="Limpar modelo selecionado...", command=self._on_clear_model
        )
        self._clear_model_button.pack(anchor="w")
        self._update_clear_button()

    def _selected_model_changed(self, backend: str, key: str) -> None:
        self._on_model(backend, key)
        self._update_clear_button()

    def _update_clear_button(self) -> None:
        """O modelo primario e obrigatorio: so pode ser atualizado, nao limpo."""
        button = getattr(self, "_clear_model_button", None)
        if button is None:
            return
        selected = ""
        if hasattr(self, "_model_var"):
            selected = str(self._model_var.get())
        is_primary = bool(self._primary_model_key) and selected == self._primary_model_key
        try:
            button.config(state="disabled" if is_primary else "normal")
        except tk.TclError:  # janela ja fechada
            pass

    def _build_access_tab(self, parent: ttk.Frame) -> None:
        ttk.Label(
            parent,
            text=(
                "Controla apenas o download/verificação dos pesos. Nenhuma opção "
                "envia áudio para a internet; a transcrição é sempre local."
            ),
            wraplength=940,
            justify="left",
        ).pack(anchor="w", pady=(0, 10))

        self._access_var = tk.StringVar(value=self._access)
        for value, label in self._access_options:
            ttk.Radiobutton(
                parent,
                text=label,
                variable=self._access_var,
                value=value,
                command=lambda v=value: self._on_access(v),
            ).pack(anchor="w", pady=3)

    # --------------------------------------------------------------- captura/UI
    def _on_key_press(self, key) -> None:
        if not self._capturing:
            return
        token = canonical_key(key)
        if token is None or token in self._pressed:
            return
        self._pressed.add(token)
        self._tokens.add(token)
        self._refresh_hotkey_label()

    def _on_key_release(self, key) -> None:
        token = canonical_key(key)
        if token is not None:
            self._pressed.discard(token)

    def _refresh_hotkey_label(self) -> None:
        combo = canonical_combo(self._tokens)
        text = format_hotkey(combo) if combo else "Pressione uma tecla ou combinação..."
        self._queue_of_ui(lambda: self._hotkey_var.set(text))

    def _queue_of_ui(self, callback: Callable[[], None]) -> None:
        """Executa no loop Tk mesmo quando chamado pela thread do teclado."""
        root = getattr(self, "_root_ref", None)
        if root is None:
            callback()
            return
        try:
            root.after(0, callback)
        except tk.TclError:
            pass

    def _begin_capture(self) -> None:
        if self._capturing:
            return
        self._capturing = True
        self._tokens.clear()
        self._pressed.clear()
        self._hotkey_var.set("Pressione uma tecla ou combinação...")
        self._capture_button.configure(state="disabled")
        self._save_hotkey_button.configure(state="normal")
        self._cancel_capture_button.configure(state="normal")

    def _end_capture(self) -> None:
        self._capturing = False
        self._pressed.clear()
        self._capture_button.configure(state="normal")
        self._save_hotkey_button.configure(state="disabled")
        self._cancel_capture_button.configure(state="disabled")

    def _save_hotkey(self) -> None:
        combo = canonical_combo(self._tokens)
        if combo:
            self._original_hotkey = combo
            self._hotkey_var.set(format_hotkey(combo))
            self._on_hotkey(combo)
        else:
            self._hotkey_var.set(format_hotkey(self._original_hotkey))
        self._end_capture()

    def _cancel_capture(self) -> None:
        self._tokens = parse_combo(self._original_hotkey)
        self._hotkey_var.set(format_hotkey(self._original_hotkey))
        self._end_capture()

    def _clear_hotkey(self) -> None:
        self._tokens.clear()
        self._pressed.clear()
        self._hotkey_var.set("(nenhum)")

    def _select_busy_action(self, value: str) -> None:
        """Persiste a escolha feita nos radiobuttons de transcrição ocupada."""
        if value not in ("queue", "block"):
            return
        self._busy_action = value
        if self._on_busy_action is not None:
            self._on_busy_action(value)

    def _apply_retention(self) -> None:
        try:
            days = int(self._retention_var.get())
        except (tk.TclError, ValueError):
            days = 0
        days = min(30, max(0, days))
        self._retention_var.set(days)
        self._on_retention(days)
