from rich.console import Console
from rich.markup import escape

class _LazyConsole:
    def __init__(self):
        self._console = None

    def _get(self):
        if self._console is None:
            self._console = Console()
        return self._console

    def print(self, *args, **kwargs):
        return self._get().print(*args, **kwargs)

    def input(self, *args, **kwargs):
        return self._get().input(*args, **kwargs)

    def status(self, *args, **kwargs):
        return self._get().status(*args, **kwargs)


console = _LazyConsole()

ORANGE = "bold color(208)"
WHITE = "bold white"
DIM = "dim"
RED = "bold red"


def heading(text):
    console.print(f"\n[{ORANGE}]▌[/] [{WHITE}]{escape(str(text))}[/]\n")


def message(text):
    console.print(f"\n[{ORANGE}]▌[/] {escape(str(text))}")


def success(text):
    console.print(f"\n[{ORANGE}]✓[/] {escape(str(text))}")


def warning(text):
    console.print(f"\n[{ORANGE}]▌[/] [{WHITE}]Warning[/]\n")
    console.print(f" {escape(str(text))}")


def error(text):
    console.print(f"\n[{RED}]✗[/] {escape(str(text))}")


def fail(text):
    error(text)
    raise SystemExit(1)


def progress(step, label, percent, final=False):
    file = console._get().file
    text = f"▌ Step {step}  {label}  {percent}%"
    if getattr(file, "isatty", lambda: False)():
        text = (
            f"\r\x1b[2K\x1b[1;38;5;208m▌\x1b[0m "
            f"\x1b[2mStep {step}\x1b[0m  {label}  "
            f"\x1b[1;37m{percent}%\x1b[0m"
        )
    else:
        text = f"\r{text}"
    if final:
        text += "\n"
    file.write(text)
    file.flush()


def received_progress(megabytes):
    file = console._get().file
    if getattr(file, "isatty", lambda: False)():
        text = (
            f"\r\x1b[2K \x1b[2mReceived\x1b[0m "
            f"\x1b[1;37m{megabytes:.2f} MB\x1b[0m"
        )
    else:
        text = f"\r Received {megabytes:.2f} MB"
    file.write(text)
    file.flush()


def field(label, value, width=18):
    console.print(f" [{DIM}]{escape(str(label)):<{width}}[/] [{WHITE}]{escape(str(value))}[/]")


def prompt(label, default=None):
    suffix = f" [{DIM}]\\[{escape(str(default))}][/]" if default is not None else ""
    return console.input(
        f"[{ORANGE}]▌[/] [{WHITE}]{escape(str(label))}[/]{suffix} [{DIM}]›[/] "
    )


def download_progress(downloaded, total, speed, final=False):
    file = console._get().file
    downloaded_mb = downloaded / 1024 / 1024
    speed_mb = speed / 1024 / 1024
    if total:
        percent = min(100, downloaded * 100 // total)
        text = f"▌ Downloading  {percent}%  {downloaded_mb:.1f}/{total / 1024 / 1024:.1f} MB  {speed_mb:.1f} MB/s"
    else:
        text = f"▌ Downloading  {downloaded_mb:.1f} MB  {speed_mb:.1f} MB/s"
    if getattr(file, "isatty", lambda: False)():
        text = f"\r\x1b[2K\x1b[1;38;5;208m▌\x1b[0m {text[2:]}"
    else:
        text = f"\r{text}"
    if final:
        text += "\n"
    file.write(text)
    file.flush()
