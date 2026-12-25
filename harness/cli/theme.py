"""Общие цвета и типографика терминала PRISM."""

from rich import box
from rich.table import Table
from rich.text import Text

ACCENT = "#22D3EE"
VIOLET = "#b49af5"
GREEN = "#74dbad"
AMBER = "#ffcc76"
DIM = "#94a3b8"
RULE = "#374760"
AXES = dict(S=VIOLET, M=ACCENT, O=GREEN, P=AMBER)


def title(label, *, color=ACCENT):
    return Text.assemble(("◆ PRISM", "bold " + color), ("  " + label, "bold"))


def data_table(**kwargs):
    return Table(
        box=box.SIMPLE_HEAD,
        border_style=RULE,
        header_style="bold " + DIM,
        title_style="bold",
        title_justify="left",
        pad_edge=False,
        **kwargs,
    )


MARGIN = 2


def output(target, content="", **kwargs):
    """Поля добавляются только в терминале. В файле оставляем исходный вывод."""
    if target.is_terminal:
        if isinstance(content, str):
            content = target.render_str(
                content, markup=kwargs.pop("markup", None), highlight=kwargs.pop("highlight", False)
            )
        content = inset(content)
    target.print(content, **kwargs)


def inset(content):
    """Боковые поля интерактивных экранов совпадают с отступом логотипа."""
    from rich.padding import Padding

    return Padding(content, (0, MARGIN), expand=True)
