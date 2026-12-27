"""The terminal side: pick a device, then redraw one coloured line until Ctrl+C."""

from __future__ import annotations

import argparse
import sys
import time
from typing import Callable

from rich import box
from rich.console import Console
from rich.live import Live
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from .audio import AudioError, Device, LevelReader, list_devices, opener
from .levels import FLOOR_DB, ZONE_STYLE, ZONE_WORD, Reading, render_line, zone

FPS = 20  # the reader makes a new number every 50 ms, so drawing faster than 20 times a second shows nothing new


class UsageError(Exception):
    """The command line asked for something that does not exist."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="level-meter", description="Show how loud a microphone or a speaker is, as one coloured line."
    )
    parser.add_argument("--list", action="store_true", help="show the devices and exit")
    parser.add_argument("--device", type=int, metavar="N", help="listen to device number N from --list, skipping the question")
    parser.add_argument("--seconds", type=float, metavar="S", help="stop by itself after S seconds (default: until Ctrl+C)")
    return parser.parse_args(argv)


def print_devices(console: Console, devices: list[Device]) -> None:
    table = Table(box=box.ROUNDED, caption="A speaker is measured by the sound it is playing right now.")
    table.add_column("#", justify="right")
    table.add_column("Type")
    table.add_column("Device")
    table.add_column("Windows default")
    for number, device in enumerate(devices, 1):
        table.add_row(
            str(number), device.kind.capitalize(), Text(device.label), "yes" if device.is_default else ""
        )  # Text, not str: a device name with [brackets] must not be read as styling
    console.print(table)


def _default_number(devices: list[Device]) -> int:
    for kind in ("microphone", "speaker"):
        for number, device in enumerate(devices, 1):
            if device.kind == kind and device.is_default:
                return number
    return 1


def choose_device(console: Console, devices: list[Device], requested: int | None) -> Device:
    if requested is not None:
        if not 1 <= requested <= len(devices):
            raise UsageError(f"--device must be a number from 1 to {len(devices)} (see --list), not {requested}.")
        return devices[requested - 1]
    print_devices(console, devices)
    answer = Prompt.ask(
        "Which one?",
        console=console,
        choices=[str(number) for number in range(1, len(devices) + 1)],
        default=str(_default_number(devices)),
        show_choices=False,
    )
    return devices[int(answer) - 1]


def run_meter(
    console: Console,
    reader,
    *,
    seconds: float | None = None,
    fps: int = FPS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Reading:
    """Start the reader thread, redraw one line from its latest numbers, and always stop the reader again."""
    began = clock()
    reading = Reading()
    reader.start()
    try:
        # auto_refresh=False: this loop draws, so Rich does not start a refresh thread of its own.
        with Live(console=console, auto_refresh=False, redirect_stdout=False, redirect_stderr=False) as live:
            while True:
                reading = reader.snapshot()
                live.update(render_line(reading, console.width), refresh=True)
                if reading.error is not None or (seconds is not None and clock() - began >= seconds):
                    break
                sleep(1 / fps)
    except KeyboardInterrupt:
        pass  # Ctrl+C is the normal way to stop
    finally:
        reader.stop()
    return reading


def _summary(reading: Reading) -> Text:
    if reading.max_db <= FLOOR_DB:
        return Text(
            f"Stopped after {reading.seconds:.1f} s. Nothing was heard (it never rose above {FLOOR_DB:.0f} dBFS). "
            "If you expected sound, check mute and volume, or pick another device."
        )
    return Text.assemble(
        f"Stopped after {reading.seconds:.1f} s. Loudest moment: ",
        (f"{reading.max_db:.1f} dBFS ({ZONE_WORD[zone(reading.max_db)]})", ZONE_STYLE[zone(reading.max_db)]),
        ".",
    )


def _tolerate_odd_characters() -> None:
    """A device name with a character the console cannot show must not crash the program."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(errors="replace")


def main(
    argv: list[str] | None = None,
    *,
    console: Console | None = None,
    devices_fn: Callable[[], list[Device]] = list_devices,
    make_reader: Callable[[Device], object] = lambda device: LevelReader(opener(device)),
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    if console is None:
        _tolerate_odd_characters()
        console = Console()
    args = parse_args(argv)
    try:
        if args.seconds is not None and args.seconds <= 0:
            raise UsageError("--seconds must be more than 0.")
        devices = devices_fn()
        if args.list:
            print_devices(console, devices)
            return 0
        device = choose_device(console, devices, args.device)
        console.print(Text.assemble("Listening to ", (device.label, "bold"), f" ({device.kind}). Press Ctrl+C to stop."))
        final = run_meter(console, make_reader(device), seconds=args.seconds, sleep=sleep, clock=clock)
    except UsageError as error:
        console.print(Text(str(error), style="red"))
        return 2
    except AudioError as error:
        console.print(Text(str(error), style="red"))
        return 1
    except (KeyboardInterrupt, EOFError):
        console.print()
        return 130
    if final.error is not None:
        console.print(Text(f"Stopped: {final.error}", style="red"))
        return 1
    console.print(_summary(final))
    return 0
