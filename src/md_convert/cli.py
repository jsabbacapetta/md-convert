"""CLI di md-convert."""

from __future__ import annotations

import logging
import os
import shutil
import sys
import warnings
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from .config import load_settings
from .llm import LLM
from .pipeline import Options, iter_sources, process
from .state import StateStore

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Converte qualsiasi file in Markdown: versione fedele + versione LLM-ready nel vault.",
)
console = Console()
err_console = Console(stderr=True)

STATUS_STYLE = {"converted": "green", "skipped": "yellow", "failed": "red"}


def _setup_logging(verbose: bool) -> None:
    # docling tira dentro torch, che senza questo riversa a schermo i suoi warning
    for var, value in (("TQDM_DISABLE", "1"), ("HF_HUB_DISABLE_PROGRESS_BARS", "1"),
                       ("TRANSFORMERS_VERBOSITY", "error"), ("TOKENIZERS_PARALLELISM", "false")):
        os.environ.setdefault(var, value)
    for noisy in ("torch", "torch._dynamo", "torch._inductor", "transformers", "docling",
                  "docling_ibm_models", "rapidocr", "RapidOCR", "PIL", "httpx", "urllib3", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    warnings.filterwarnings("ignore", category=UserWarning)
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(console=err_console, show_path=verbose, rich_tracebacks=True)],
    )


@app.command()
def convert(
    targets: Annotated[list[str], typer.Argument(help="File, cartelle o URL da convertire.")],
    recursive: Annotated[bool, typer.Option("--recursive", "-r", help="Scendi nelle sottocartelle.")] = False,
    force: Annotated[bool, typer.Option("--force", "-f", help="Riconverti anche se gia' fatto.")] = False,
    no_vault: Annotated[bool, typer.Option("--no-vault", help="Non scrivere la nota nel vault Obsidian.")] = False,
    no_fidelity: Annotated[bool, typer.Option("--no-fidelity", help="Non scrivere l'output fedele.")] = False,
    no_llm: Annotated[bool, typer.Option("--no-llm", help="Nessuna chiamata cloud: tutto in locale.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Mostra cosa verrebbe convertito.")] = False,
    config: Annotated[Path | None, typer.Option("--config", help="config.toml alternativo.")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Log di dettaglio.")] = False,
) -> None:
    """Converte i TARGETS in Markdown."""
    _setup_logging(verbose)
    settings = load_settings(config)
    if no_llm:
        settings.llm.enabled = False

    llm = LLM(settings.llm)
    if settings.llm.enabled and not llm.usable:
        err_console.print("[yellow]OPENROUTER_API_KEY assente: procedo senza fallback cloud.[/]")

    sources = iter_sources(targets, recursive)
    if not sources:
        err_console.print("[red]Nessuna sorgente convertibile.[/]")
        raise typer.Exit(1)

    opts = Options(force=force, write_vault=not no_vault, write_fidelity=not no_fidelity,
                   use_llm=llm.usable, dry_run=dry_run)
    state = StateStore(settings.state_db)
    outcomes = []

    try:
        with console.status("[bold]Conversione…") as status:
            for n, source in enumerate(sources, 1):
                name = source if isinstance(source, str) else source.name
                status.update(f"[bold]({n}/{len(sources)}) {name}")
                try:
                    outcome = process(source, settings, llm, state, opts)
                except KeyboardInterrupt:
                    raise
                except Exception as e:  # nessun file deve poter interrompere il batch
                    logging.getLogger(__name__).exception("errore non gestito su %s", name)
                    from .pipeline import Outcome

                    outcome = Outcome(str(source), "failed", message=f"{type(e).__name__}: {e}")
                outcomes.append(outcome)
                console.print(_line(outcome))
    except KeyboardInterrupt:
        err_console.print("\n[yellow]Interrotto.[/]")
    finally:
        state.close()

    _summary(outcomes, llm)
    if any(o.status == "failed" for o in outcomes):
        raise typer.Exit(1)


def _line(outcome) -> str:
    style = STATUS_STYLE.get(outcome.status, "white")
    icon = {"converted": "✓", "skipped": "·", "failed": "✗"}[outcome.status]
    name = Path(outcome.source).name if not outcome.source.startswith("http") else outcome.source
    detail = outcome.message or (f"{outcome.engine} → {outcome.vault_path.name}" if outcome.vault_path
                                 else outcome.engine)
    return f"[{style}]{icon}[/] {name} [dim]{detail}[/]"


def _summary(outcomes: list, llm: LLM) -> None:
    counts = {s: sum(o.status == s for o in outcomes) for s in ("converted", "skipped", "failed")}
    console.print(
        f"\n[green]{counts['converted']} convertiti[/] · "
        f"[yellow]{counts['skipped']} saltati[/] · "
        f"[red]{counts['failed']} falliti[/]"
        + (f" · [dim]{llm.calls} chiamate LLM[/]" if llm.calls else "")
    )
    for outcome in outcomes:
        for warning in outcome.warnings:
            console.print(f"  [yellow]![/] {Path(outcome.source).name}: [dim]{warning}[/]")
    for outcome in (o for o in outcomes if o.status == "failed"):
        console.print(f"  [red]![/] {Path(outcome.source).name}: [dim]{outcome.message}[/]")


@app.command()
def watch(
    folder: Annotated[Path | None, typer.Option("--folder", help="Sovrascrive la cartella di [watch].")] = None,
    no_llm: Annotated[bool, typer.Option("--no-llm", help="Nessuna chiamata cloud in questa passata.")] = False,
    config: Annotated[Path | None, typer.Option("--config")] = None,
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
) -> None:
    """Una passata sulla cartella di drop. La invoca launchd, non e' un demone."""
    from . import watch as watch_mod

    _setup_logging(verbose)
    settings = load_settings(config)
    if folder:
        settings.watch["folder"] = str(folder)
    if no_llm:
        settings.llm.enabled = False

    llm = LLM(settings.llm)
    state = StateStore(settings.state_db)
    lock = settings.state_db.parent / "watch.lock"

    try:
        with watch_mod.exclusive(lock) as acquired:
            if not acquired:
                console.print("[dim]passata gia' in corso, esco[/]")
                return
            stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            console.print(f"[dim]--- {stamp} watch {settings.watch_folder}[/]")
            report = watch_mod.run_once(settings, llm, state, use_llm=llm.usable)
    finally:
        state.close()

    for name in report.converted:
        console.print(f"[green]✓[/] {name}")
    for name in report.skipped:
        console.print(f"[yellow]·[/] {name} [dim]gia' convertito, archiviato[/]")
    for name, reason in report.failed:
        console.print(f"[red]✗[/] {name} [dim]{reason}[/]")
    if report.waiting:
        console.print(f"[dim]{len(report.waiting)} in attesa di stabilizzarsi[/]")
    if report.deferred:
        console.print(f"[dim]{report.deferred} rinviati al prossimo giro (max_files_per_run)[/]")
    if not (report.touched or report.waiting):
        console.print("[dim]niente da fare[/]")


@app.command()
def doctor(
    config: Annotated[Path | None, typer.Option("--config")] = None,
) -> None:
    """Verifica dipendenze, percorsi e configurazione."""
    _setup_logging(False)
    settings = load_settings(config)
    table = Table(show_header=True, header_style="bold")
    table.add_column("Componente")
    table.add_column("Stato")
    table.add_column("Dettaglio", overflow="fold")

    def row(name: str, ok: bool, detail: str = "", optional: bool = False) -> None:
        mark = "[green]ok[/]" if ok else ("[yellow]assente[/]" if optional else "[red]manca[/]")
        table.add_row(name, mark, detail)

    for binary, purpose, optional in (
        ("pandoc", "DOCX, ODT, RTF, EPUB", False),
        ("ffmpeg", "audio e video", True),
        ("textutil", ".doc legacy (nativo macOS)", True),
    ):
        path = shutil.which(binary)
        row(binary, bool(path), path or f"serve per: {purpose} — brew install {binary}", optional)

    from . import macvision

    row("Vision.framework", macvision.available(), "OCR locale IT/EN")

    for module, extra in (("pymupdf", "PDF"), ("docling", "PDF: tabelle e struttura"),
                          ("pptx", "PPTX"), ("openpyxl", "XLSX"), ("trafilatura", "web"),
                          ("mlx_whisper", "trascrizione audio")):
        try:
            __import__(module)
            row(module, True, extra)
        except ImportError as e:
            row(module, False, f"{extra} — {e}", optional=module in ("docling", "mlx_whisper"))

    vault_inbox = settings.paths.vault_inbox
    row("vault", vault_inbox.is_dir(), str(vault_inbox))
    row("out_dir", True, str(settings.paths.out_dir))

    agent = Path("~/Library/LaunchAgents/com.jack.md-convert-watch.plist").expanduser()
    watch_folder = settings.watch_folder
    row("cartella watch", watch_folder.is_dir(),
        str(watch_folder) if watch_folder.is_dir() else f"{watch_folder} — scripts/install-watch.sh",
        optional=True)
    row("agent launchd", agent.exists(),
        "attivo su evento + ogni 15 min" if agent.exists() else "non installato", optional=True)
    row("OPENROUTER_API_KEY", bool(settings.llm.api_key),
        f"{settings.llm.text_model} · {settings.llm.vision_model} · {settings.llm.hard_model}",
        optional=True)

    state = StateStore(settings.state_db)
    row("stato", True, f"{state.count()} conversioni registrate in {settings.state_db}")
    state.close()

    console.print(table)


@app.command()
def watch_folder(config: Annotated[Path | None, typer.Option("--config")] = None) -> None:
    """Stampa la cartella di drop configurata (usata da scripts/install-watch.sh)."""
    print(load_settings(config).watch_folder)


@app.command()
def config_path() -> None:
    """Mostra i percorsi di configurazione in uso."""
    from .config import PROJECT_ROOT, USER_CONFIG

    console.print(f"progetto: {PROJECT_ROOT / 'config.toml'}")
    console.print(f"utente:   {USER_CONFIG} {'(presente)' if USER_CONFIG.exists() else '(assente)'}")


def main() -> None:  # pragma: no cover
    sys.exit(app())


if __name__ == "__main__":  # pragma: no cover
    main()
