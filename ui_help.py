"""Visualizador interno do README (texto com rolagem, somente leitura)."""

from __future__ import annotations

import queue
import re
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk


def monospace_family(root: tk.Misc) -> str:
    """Fonte monospace disponivel, para preservar o alinhamento do README."""
    families = set(tkfont.families(root))
    return next(
        (
            name
            for name in ("Cascadia Mono", "Consolas", "Courier New", "Lucida Console")
            if name in families
        ),
        "Courier New",
    )


def format_markdown_tables(text: str) -> str:
    """Converte tabelas Markdown em colunas alinhadas para o widget de texto.

    O visualizador interno usa fonte monospace, mas nao interpreta Markdown:
    sem esta conversao as tabelas do README aparecem com os `|` crus. A
    conversao afeta somente blocos de tabela; o restante do texto segue
    exatamente como esta no README.
    """
    lines = text.splitlines()
    out: list[str] = []
    index = 0
    separator = re.compile(r"^\s*\|?[\s:\-|]+\|?\s*$")

    while index < len(lines):
        line = lines[index]
        is_header = line.strip().startswith("|")
        has_separator = (
            index + 1 < len(lines)
            and separator.match(lines[index + 1]) is not None
            and "-" in lines[index + 1]
        )
        if not (is_header and has_separator):
            out.append(line)
            index += 1
            continue

        block: list[str] = []
        while index < len(lines) and lines[index].strip().startswith("|"):
            block.append(lines[index].strip())
            index += 1

        rows = [
            [cell.strip() for cell in row.strip().strip("|").split("|")]
            for row in block
        ]
        if len(rows) < 3:  # cabecalho + separador + pelo menos uma linha
            out.extend(block)
            continue

        header, body = rows[0], rows[2:]
        widths = [
            max(
                [len(header[col])]
                + [len(row[col]) for row in body if col < len(row)]
            )
            for col in range(len(header))
        ]

        def render(cells: list[str]) -> str:
            return " | ".join(
                cells[col].ljust(widths[col]) if col < len(cells) else " " * widths[col]
                for col in range(len(header))
            )

        out.append(render(header))
        out.append("-+-".join("-" * width for width in widths))
        out.extend(render(row) for row in body)

    return "\n".join(out)


def _plain_cell(cell: str) -> str:
    """Remove marcadores Markdown de uma celula para exibicao na tabela."""
    return cell.strip().replace("**", "").replace("`", "")


def _table_at(lines: list[str], index: int) -> tuple[list[str], list[list[str]], int] | None:
    """Reconhece um bloco de tabela Markdown a partir de `index`."""
    separator = re.compile(r"^\s*\|?[\s:\-|]+\|?\s*$")
    if not lines[index].strip().startswith("|") or index + 1 >= len(lines):
        return None
    if separator.match(lines[index + 1]) is None or "-" not in lines[index + 1]:
        return None

    block: list[str] = []
    cursor = index
    while cursor < len(lines) and lines[cursor].strip().startswith("|"):
        block.append(lines[cursor].strip())
        cursor += 1
    rows = [
        [_plain_cell(cell) for cell in row.strip().strip("|").split("|")]
        for row in block
    ]
    if len(rows) < 3:  # cabecalho + separador + pelo menos uma linha
        return None
    return rows[0], rows[2:], cursor


def _viewer_available_width(viewer: tk.Text) -> int:
    """Largura util do texto, descontando o padding interno do widget."""
    requested = getattr(viewer, "_kscreeber_available_width", 0)
    if requested:
        return max(360, requested)
    width = viewer.winfo_width()
    if width < 100:  # widget ainda nao foi mapeado na primeira insercao
        ancestor = viewer.master
        while ancestor is not None and ancestor.winfo_width() < 100:
            ancestor = ancestor.master
        width = ancestor.winfo_width() if ancestor is not None else 940
    return max(360, width - 28)  # padx=10 de cada lado + borda


def _fit_table_columns(
    tree: ttk.Treeview,
    header: list[str],
    body: list[list[str]],
    font: tkfont.Font,
    available: int,
) -> None:
    """Distribui as colunas dentro da largura util, sem rolagem horizontal."""
    count = len(header)
    desired = [
        max([font.measure(label)] + [font.measure(row[index]) for row in body]) + 20
        for index, label in enumerate(header)
    ]
    usable = max(count * 70, available - 10)
    total = sum(desired) or 1
    scale = usable / total
    widths = [max(60, int(value * scale)) for value in desired]

    # Ajusta o arredondamento para que a soma nao ultrapasse a area util.
    difference = usable - sum(widths)
    index = 0
    while difference != 0 and count:
        if difference > 0:
            widths[index] += difference
            difference = 0
        elif widths[index] > 60:
            step = min(-difference, widths[index] - 60)
            widths[index] -= step
            difference += step
        index = (index + 1) % count

    for column_index, width in enumerate(widths):
        tree.column(
            f"col{column_index}", width=width, minwidth=50, anchor="w", stretch=False
        )


def _insert_table(
    viewer: tk.Text, parent: tk.Misc, header: list[str], body: list[list[str]]
) -> None:
    """Insere uma tabela real (colunas e linhas) no texto somente leitura."""
    count = max([len(header)] + [len(row) for row in body])
    header = (header + [""] * count)[:count]
    body = [(row + [""] * count)[:count] for row in body]

    holder = ttk.Frame(viewer)
    tree = ttk.Treeview(
        holder,
        columns=[f"col{i}" for i in range(count)],
        show="headings",
        height=min(max(len(body), 1), 12),
        selectmode="none",
    )
    font = tkfont.Font(family=monospace_family(parent), size=9)
    for index, label in enumerate(header):
        tree.heading(f"col{index}", text=label or f"Col {index + 1}", anchor="w")
    for row_index, row in enumerate(body):
        tree.insert("", "end", values=row, tags=(f"row{row_index % 2}",))
    tree.tag_configure("row1", background="#f2f5f9")
    _fit_table_columns(tree, header, body, font, _viewer_available_width(viewer))
    tree.pack(side="top", fill="both", expand=True)

    viewer.window_create("end", window=holder, padx=2, pady=3)


def create_readonly_text(
    parent: tk.Misc,
    text: str,
    *,
    height: int | None = None,
    available_width: int | None = None,
) -> tk.Text:
    """Texto somente leitura; tabelas Markdown viram tabelas com colunas.

    Usado pela aba Ajuda/Sobre da janela unica de configuracoes e tambem pela
    janela historica HelpWindow (mesmo aspecto visual).
    """
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)

    viewer = tk.Text(
        frame,
        wrap="word",
        font=(monospace_family(parent), 10),
        bg="#ffffff",
        fg="#202020",
        padx=10,
        pady=10,
        spacing3=2,
        height=height or 18,
    )
    yscroll = ttk.Scrollbar(frame, orient="vertical", command=viewer.yview)
    viewer.configure(yscrollcommand=yscroll.set)
    viewer.grid(row=0, column=0, sticky="nsew")
    yscroll.grid(row=0, column=1, sticky="ns")

    # A largura util e passada na construcao: as colunas sao dimensionadas
    # antes de inserir a tabela, sem guardar referencias a widgets Tk (isso
    # criaria ciclos coletados na thread errada) e sem rolagem horizontal.
    if available_width:
        viewer._kscreeber_available_width = available_width

    lines = text.splitlines()
    index = 0
    table_count = 0
    while index < len(lines):
        table = _table_at(lines, index)
        if table is None:
            viewer.insert("end", lines[index] + "\n")
            index += 1
            continue
        header, body, index = table
        viewer.insert("end", "\n")
        try:
            _insert_table(viewer, parent, header, body)
        except Exception:  # noqa: BLE001 - fallback em texto alinhado
            markdown = "\n".join(
                [f"| {' | '.join(header)} |", "| --- |"]
                + [f"| {' | '.join(row)} |" for row in body]
            )
            viewer.insert("end", format_markdown_tables(markdown))
        table_count += 1
        viewer.insert("end", "\n")
    viewer.kscreeber_tables = table_count
    viewer.configure(state="disabled")
    return viewer


class HelpWindow:
    """Abre o texto do README em uma janela propria, sem Bloco de Notas.

    Segue o mesmo padrao das outras janelas do app: Tk em thread propria e
    atualizacoes/comando de fechamento via fila.
    """

    def __init__(self, title: str, text: str) -> None:
        self._title = title
        self._text = text
        self._queue: queue.Queue[tuple] = queue.Queue()
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, name="kscreeberHelpUI", daemon=False
        )
        self._thread.start()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._queue.put(("close", None))
            # O botao Fechar chama este metodo dentro da thread do Tk.
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=2)

    def is_alive(self) -> bool:
        return self._thread.is_alive()

    def _run(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError:
            return  # sem interface grafica: nada a fazer

        root.title(self._title)
        root.resizable(True, True)
        root.attributes("-topmost", True)
        root.geometry("1080x720")
        root.minsize(760, 480)
        root.configure(padx=6, pady=6)

        frame = ttk.Frame(root, padding=(4, 4, 4, 0))
        frame.pack(fill="both", expand=True)
        create_readonly_text(
            frame, self._text, available_width=1000
        )  # tabelas com colunas, so leitura

        buttons = ttk.Frame(root, padding=(4, 8, 4, 4))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Fechar", width=12, command=self.close).pack(side="right")

        def on_delete_window() -> None:
            self.close()

        root.protocol("WM_DELETE_WINDOW", on_delete_window)

        def poll() -> None:
            try:
                while True:
                    kind, _value = self._queue.get_nowait()
                    if kind == "close":
                        root.quit()
                        return
            except queue.Empty:
                pass
            root.after(100, poll)

        root.after(100, poll)
        root.update_idletasks()
        root.focus_force()
        try:
            root.mainloop()
        finally:
            # Remove callbacks Python registrados no Tcl antes de destruir.
            del poll, on_delete_window
            root.destroy()
