"""Text styles taken from the active theme."""

from rich.style import Style
from textual.app import App
from textual.color import Color

def theme_style(app: App, variable: str, bold: bool = False) -> Style:
    colour = Color.parse(app.theme_variables[variable])
    return Style(color=colour.rich_color, bold=bold)
