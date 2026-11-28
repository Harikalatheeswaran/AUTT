"""``autt setup``: download a speech model, the one step that needs the internet."""

from __future__ import annotations

import argparse
from collections.abc import Callable

from autt import models, paths


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autt setup",
        description="Download a speech model so AUTT can run fully offline.",
    )
    parser.add_argument("--model", default=None, help="Model id to download (see --list). Default: the Parakeet V3 model.")
    parser.add_argument("--yes", "-y", action="store_true", help="Do not ask for confirmation.")
    parser.add_argument("--list", action="store_true", help="Show the available models and whether they are downloaded.")
    return parser


def _status(spec: models.ModelSpec) -> str:
    return "downloaded" if models.is_downloaded(spec) else "not downloaded"


def _print_catalog(out: Callable[[str], None]) -> None:
    out(f"Models are stored in {paths.models_dir()}")
    for spec in models.catalog():
        out(f"  {spec.id:<22} {spec.size_mb:>5} MB  {_status(spec):<14}  {spec.label}")


def _progress_printer(out: Callable[[str], None]) -> Callable[[float, str], None]:
    last_step = -1

    def report(fraction: float, text: str) -> None:
        nonlocal last_step
        step = int(fraction * 10)
        if step != last_step or fraction >= 1.0:
            last_step = step
            out(f"  {int(fraction * 100):>3}%  {text}")

    return report


def _print_now(text: str) -> None:
    print(text, flush=True)


def run(
    argv: list[str],
    *,
    download: Callable[..., object] = models.download,
    ask: Callable[[str], str] = input,
    out: Callable[[str], None] = _print_now,
) -> int:
    args = _parser().parse_args(argv)

    if args.list:
        _print_catalog(out)
        return 0

    try:
        spec = models.get_spec(args.model) if args.model else models.default_model_for("parakeet")
    except models.ModelError as exc:
        out(str(exc))
        return 2

    if models.is_downloaded(spec):
        out(f"{spec.label} is already downloaded in {models.model_path(spec)}. Nothing to do.")
        return 0

    out(f"{spec.label}: about {spec.size_mb} MB from {spec.host} ({spec.license}).")
    out("This is the only step that uses the internet. Once it is done AUTT runs fully offline.")

    if not args.yes:
        try:
            answer = ask("Download it now? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            out(f"Model not downloaded. AUTT cannot transcribe until one is installed; run `{paths.cli_command()} setup` when you are ready.")
            return 1

    try:
        download(spec, _progress_printer(out))
    except models.ModelDownloadError as exc:
        out(str(exc))
        return 1
    except KeyboardInterrupt:
        out(f"Stopped. Run `{paths.cli_command()} setup` again to continue where it left off.")
        return 1

    out(f"Done. Saved to {models.model_path(spec)}")
    return 0
