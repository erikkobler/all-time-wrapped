"""Command-line entry point.

    all-time-wrapped                 interactive script (same as `run`)
    all-time-wrapped web             start the web app (GUI) in your browser
    all-time-wrapped import-excel F  import the original Excel workbook as data
    all-time-wrapped export          write the stored songs to a CSV file
    all-time-wrapped withdraw        withdraw consent and delete data shared with the project
    all-time-wrapped setup-browser   find (or download) the browser used for Spotify
    all-time-wrapped shortcut        put a start shortcut on the desktop
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import getpass
import os
import sys
import webbrowser
from contextlib import contextmanager
from pathlib import Path

from rich.console import Console
from rich.progress import BarColumn, Progress, TextColumn
from rich.prompt import Confirm, FloatPrompt, IntPrompt, Prompt
from rich.table import Table

from . import config
from .llm import ClaudeHelper
from .models import parse_playlist_id
from .params import QUESTIONS, Likert, ScoreParams, describe_mapping, likert_to_params
from .pipeline import compute, discover_wrappeds, publish_playlist, scrape_and_store, track_links
from .report import build_report
from .scoring import AGGREGATIONS, ARTIST_YEAR_FORMULAS, SONG_YEAR_FORMULAS
from .spotify import LoginCancelled, SpotifySession
from .sharing import Sharer, consent_text
from .storage import Storage

console = Console()


@contextmanager
def _progress(title: str):
    with Progress(TextColumn("[bold]{task.description}"), BarColumn(), TextColumn("{task.completed}/{task.total}"), console=console, transient=True) as prog:
        task = prog.add_task(title, total=1)

        def cb(done: int, total: int, msg: str) -> None:
            prog.update(task, completed=done, total=max(total, 1), description=msg)

        yield cb


# ----------------------------------------------------------------------- helpers
def _ask_claude() -> ClaudeHelper | None:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    while True:
        if not key:
            key = getpass.getpass("Anthropic API key (input hidden; Enter = continue without Claude): ").strip()
        if not key:
            console.print("[yellow]Continuing without Claude: Wrapped playlists are matched by simple rules.[/]")
            return None
        helper = ClaudeHelper(key)
        try:
            with console.status("Checking the API key…"):
                helper.verify()
            console.print(f"[green]Claude is ready[/] (model {helper.model}).")
            return helper
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]That key did not work:[/] {exc}")
            key = ""


def _show_discoveries(found) -> None:
    t = Table(title="Wrapped playlists found")
    for c in ("Year", "Playlist", "Songs", "Checked", "Link"):
        t.add_column(c)
    for d in found:
        if d.playlist_id:
            t.add_row(str(d.year), d.title or "?", str(d.expected or "?"), "✓" if d.verified else "?", f"https://open.spotify.com/playlist/{d.playlist_id}")
        else:
            t.add_row(str(d.year), "[red]not found[/]", "", "", "")
    console.print(t)


def _edit_selection(found) -> list[tuple[int | None, str]]:
    sel: dict[int, str] = {d.year: d.playlist_id for d in found if d.playlist_id}
    console.print(
        "Press [bold]Enter[/] to use this list. Type a [bold]year[/] to drop it, or paste a "
        "[bold]playlist link[/] to add a missing year (or replace one)."
    )
    while True:
        ans = Prompt.ask("Change", default="").strip()
        if not ans:
            break
        if ans.isdigit() and int(ans) in sel:
            sel.pop(int(ans))
            console.print(f"Removed {ans}.")
            continue
        pid = parse_playlist_id(ans)
        if pid:
            year = IntPrompt.ask("Which year is this playlist from?")
            sel[year] = pid
            console.print(f"{year} → {pid}")
        else:
            console.print("[red]Not a year from the list and not a playlist link.[/]")
    return [(y, p) for y, p in sorted(sel.items())]


def _ask_sharing(storage: Storage, profile: str) -> Sharer | None:
    if not config.sharing_configured():
        return None
    c = consent_text()
    console.rule(c["title"])
    console.print(c["intro"])
    for point in c["points"]:
        console.print(f"  • {point}")
    if Confirm.ask(f"\n[bold]{c['accept']}?[/] (no = {c['decline'].lower()})", default=False):
        return Sharer.consent(storage, profile)
    return None


def _ask_likert(current: Likert) -> Likert:
    out = Likert.from_dict(current.to_dict())
    console.rule("Your taste (−5 … +5)")
    for q in QUESTIONS:
        console.print(f"\n[bold]{q['text']}[/]")
        console.print(f"  [italic]“{q['left']}”[/]  ⟷  [italic]“{q['right']}”[/]")
        console.print(f"  −5 = {q['low']}   ·   0 = {q['mid']}   ·   +5 = {q['high']}")
        while True:
            val = FloatPrompt.ask("  Your answer (−5 … +5, decimals allowed)", default=getattr(out, q["key"]))
            if -5 <= val <= 5:
                break
            console.print("  [red]Please enter a number from −5 to +5.[/]")
        setattr(out, q["key"], round(val, 1))
    return out


def _ask_advanced(p: ScoreParams) -> ScoreParams:
    console.rule("Formulas and numbers")

    def pick(title, registry, cur):
        for k, f in registry.items():
            console.print(f"  {k}: {f.label}  [dim]{f.description}[/]")
        return IntPrompt.ask(title, default=cur, choices=[str(k) for k in registry], show_choices=False)

    p.song_year_formula = pick("Song yearly score", SONG_YEAR_FORMULAS, p.song_year_formula)
    p.song_agg_formula = pick("Song aggregation", AGGREGATIONS, p.song_agg_formula)
    p.base = float(Prompt.ask("Base (for base − rank)", default=f"{p.base:g}"))
    p.exponent_p = float(Prompt.ask("Rank exponent p", default=f"{p.exponent_p:g}"))
    p.decay = float(Prompt.ask("Song decay factor d", default=f"{p.decay:g}"))
    p.artist_year_formula = pick("Artist yearly score", ARTIST_YEAR_FORMULAS, p.artist_year_formula)
    p.artist_exp_q = float(Prompt.ask("Artist exponent q", default=f"{p.artist_exp_q:g}"))
    p.artist_agg_formula = pick("Artist aggregation", AGGREGATIONS, p.artist_agg_formula)
    p.artist_decay = float(Prompt.ask("Artist decay factor d", default=f"{p.artist_decay:g}"))
    return p


def _print_results(a) -> None:
    t = Table(title="Top 20 songs")
    for c in ("#", "Title", "Artists", "Score", "Years"):
        t.add_column(c, justify="right" if c in ("#", "Score", "Years") else "left")
    for r in a.songs.head(20).itertuples():
        t.add_row(str(r.rank), r.title, r.artist_str, f"{r.total:,.0f}", str(r.n_years))
    console.print(t)
    t = Table(title="Top 10 artists")
    for c in ("#", "Artist", "Score", "Songs", "Entries"):
        t.add_column(c, justify="left" if c == "Artist" else "right")
    for r in a.artists.head(10).itertuples():
        t.add_row(str(r.rank), r.artist, f"{r.total:,.0f}", str(r.n_songs), str(r.n_entries))
    console.print(t)


def _parse_ranks(text: str, max_n: int) -> list[int]:
    out = []
    for part in text.replace(" ", "").split(","):
        if part.isdigit() and 1 <= int(part) <= max_n:
            out.append(int(part) - 1)
    return out[:10]


# --------------------------------------------------------------------- commands
async def run_interactive(profile: str | None) -> int:
    config.ensure_dirs()
    storage = Storage()
    console.rule(f"[bold green]{config.APP_NAME}[/] [dim]{config.APP_SUBTITLE}[/]")
    profiles = storage.list_profiles()
    profile = profile or Prompt.ask("Profile name (your data is stored under it)", default=profiles[0] if profiles else "me")
    storage.ensure_profile(profile)
    if config.sharing_configured() and (sharer := Sharer.active(storage, profile)):
        if sharer.retry_pending():
            console.print("[dim]Sent Wrapped data that could not be shared last time.[/]")

    session = SpotifySession()
    try:
        stored = storage.load_playlists(profile)
        scrape = True
        if stored:
            years = ", ".join(str(s["year"]) for s in stored)
            console.print(f"Stored Wrappeds for [bold]{profile}[/]: {years}")
            scrape = Confirm.ask("Read your Wrappeds from Spotify again (e.g. to add a new year)?", default=False)

        if scrape:
            claude = _ask_claude()
            console.print("\nA browser window opens now. [bold]Sign in to Spotify there[/] — this script never sees your password.")
            await session.login()
            storage.set_display_name(profile, session.display_name)
            console.print(f"[green]Signed in{(' as ' + session.display_name) if session.display_name else ''}.[/]")
            with _progress("Looking for your Wrapped playlists") as cb:
                found = await discover_wrappeds(session, claude, progress=cb)
            _show_discoveries(found)
            selection = _edit_selection(found)
            if not selection:
                console.print("[red]Nothing selected.[/]")
                return 1
            sharer = _ask_sharing(storage, profile)
            with _progress("Reading playlists") as cb:
                pls = await scrape_and_store(session, storage, profile, selection, progress=cb, sharer=sharer)
            for pl in pls:
                warn = f" [yellow](Spotify shows {pl.expected_count})[/]" if pl.expected_count and pl.expected_count != len(pl.entries) else ""
                console.print(f"  {pl.year}: {len(pl.entries)} songs{warn}")
            console.print(f"[green]Saved permanently[/] in {storage.path}")

        likert_d, params_d = storage.load_settings(profile)
        likert = Likert.from_dict(likert_d)
        params = ScoreParams.from_dict(params_d)
        song_sel: list[int] | None = None
        artist_sel: list[str] | None = None
        ask = True
        while True:
            if ask:
                likert = _ask_likert(likert)
                params = likert_to_params(likert, params)
                for line in describe_mapping(likert):
                    console.print(f"[dim]{line}[/]")
                if Confirm.ask("Also change the formulas or numbers directly?", default=False):
                    params = _ask_advanced(params)
            a = compute(storage, profile, params)
            storage.save_settings(profile, likert.to_dict(), params.to_dict())
            _print_results(a)
            ids = [int(a.songs.loc[i, "song_id"]) for i in song_sel] if song_sel else None
            report = build_report(a, likert, profile, song_ids=ids, artists=artist_sel)
            webbrowser.open(report.as_uri())
            console.print(f"Report with all tables and plots: [link={report.as_uri()}]{report}[/link]")
            choice = Prompt.ask(
                "[bold]a[/]djust answers · [bold]p[/]lot other songs/artists · [bold]c[/]onfirm & create playlist · [bold]q[/]uit",
                choices=["a", "p", "c", "q"], default="c",
            )
            if choice == "a":
                ask = True
                continue
            if choice == "p":
                s = Prompt.ask("Song ranks to plot (e.g. 1,4,7; Enter = top 10)", default="")
                song_sel = _parse_ranks(s, len(a.songs)) or None
                s = Prompt.ask("Artist ranks to plot (Enter = top 10)", default="")
                idx = _parse_ranks(s, len(a.artists))
                artist_sel = [a.artists.loc[i, "artist"] for i in idx] or None
                ask = False
                continue
            if choice == "q":
                return 0
            break

        links = track_links(a)
        links_file = config.REPORT_DIR / f"top{len(links)}-links-{profile}.txt"
        links_file.write_text("\n".join(links), encoding="utf-8")
        if not Confirm.ask(f"Create the private playlist “{config.PLAYLIST_NAME}” with your top {len(links)} songs on Spotify?", default=True):
            console.print(f"No playlist created. The links are in {links_file}")
            return 0
        if not session.logged_in:
            console.print("A browser window opens. [bold]Sign in to Spotify there.[/]")
            await session.login()
        delete = []
        previous = storage.created_playlists(profile)
        if previous and Confirm.ask(
            f"You created {len(previous)} all-time-wrapped playlist(s) before. Delete the old one(s) from your Spotify account first?",
            default=False,
        ):
            delete = [p["playlist_id"] for p in previous]
        try:
            with _progress("Creating playlist") as cb:
                result = await publish_playlist(session, storage, profile, a, delete_previous=delete, progress=cb)
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]Creating the playlist failed:[/] {exc}")
            console.print(
                f"Fallback: the {len(links)} song links are in [bold]{links_file}[/]. Copy them all and paste "
                "them into an empty playlist in the Spotify desktop app."
            )
            return 1
        console.print(f"[green]Done:[/] {result.added} songs added → {result.url}")
        if result.private is None:
            console.print("[yellow]Could not set the playlist to private automatically — please check it in Spotify.[/]")
        if result.failed:
            console.print(f"[yellow]{len(result.failed)} songs could not be added.[/]")
        return 0
    except LoginCancelled as exc:
        console.print(f"[red]{exc}[/]")
        return 1
    finally:
        if session.is_open:
            await session.logout()
            console.print("Signed out of Spotify and closed the browser.")


def cmd_import_excel(path: str, profile: str) -> int:
    from .excel_import import read_excel

    storage = Storage()
    pls = read_excel(path)
    for pl in pls:
        storage.save_playlist(profile, pl)
    console.print(f"Imported {sum(len(p.entries) for p in pls)} rows ({pls[0].year}–{pls[-1].year}) into profile '{profile}'.")
    return 0


def cmd_export(profile: str, out: str | None) -> int:
    storage = Storage()
    entries = storage.load_entries(profile)
    path = Path(out or f"all-time-wrapped-{profile}.csv")
    with path.open("w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel on Windows reads UTF-8 correctly
        w = csv.writer(fh)
        w.writerow(["year", "rank", "title", "artists", "album", "track_url"])
        for e in entries:
            w.writerow([e.year, e.rank, e.title, ", ".join(e.artists), e.album, f"https://open.spotify.com/track/{e.track_id}" if e.track_id else ""])
    console.print(f"Wrote {len(entries)} rows to {path}")
    return 0


def cmd_withdraw(profile: str) -> int:
    storage = Storage()
    sharer = Sharer.active(storage, profile) if config.sharing_configured() else None
    if sharer is None:
        console.print(f"Nothing is shared for profile '{profile}'.")
        return 0
    if not Confirm.ask("Withdraw your consent and delete all Wrapped data you shared with the project?", default=False):
        return 0
    sharer.withdraw()
    console.print("[green]Done:[/] your shared data was deleted from the project database.")
    return 0


def cmd_check_sharing() -> int:
    from .sharing import ShareClient

    console.print(f"Project: {config.SHARE_URL}")
    results = ShareClient().check()
    for ok, msg in results:
        console.print(f"  {'[green]✓' if ok else '[red]✗'}[/] {msg}")
    return 0 if all(ok for ok, _ in results) else 1


def cmd_setup_browser() -> int:
    from .spotify.session import find_browser

    with console.status("Looking for a browser for the Spotify login (downloads one the first time if needed)…"):
        name = asyncio.run(find_browser())
    console.print(f"[green]Browser ready:[/] {name}")
    return 0


def cmd_shortcut() -> int:
    from .desktop import create_shortcut

    path = create_shortcut()
    console.print(f"[green]Shortcut created:[/] {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="all-time-wrapped", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd")
    p_run = sub.add_parser("run", help="interactive script (default)")
    p_run.add_argument("--profile")
    p_web = sub.add_parser("web", help="start the web app")
    p_web.add_argument("--port", type=int, default=config.WEB_PORT)
    p_web.add_argument("--no-open", action="store_true", help="do not open the browser automatically")
    p_imp = sub.add_parser("import-excel", help="import the original Excel workbook")
    p_imp.add_argument("path")
    p_imp.add_argument("--profile", default="me")
    p_exp = sub.add_parser("export", help="export stored songs as CSV")
    p_exp.add_argument("--profile", default="me")
    p_exp.add_argument("--out")
    p_wd = sub.add_parser("withdraw", help="withdraw consent and delete your shared data")
    p_wd.add_argument("--profile", default="me")
    sub.add_parser("check-sharing", help="check the project database (writes nothing)")
    sub.add_parser("setup-browser", help="find (or download) the browser used for the Spotify login")
    sub.add_parser("shortcut", help="put a start shortcut on the desktop")
    args = parser.parse_args(argv)

    if args.cmd == "withdraw":
        return cmd_withdraw(args.profile)
    if args.cmd == "check-sharing":
        return cmd_check_sharing()
    if args.cmd == "setup-browser":
        return cmd_setup_browser()
    if args.cmd == "shortcut":
        return cmd_shortcut()

    if args.cmd == "web":
        from .web.app import serve

        return serve(port=args.port, open_browser=not args.no_open)
    if args.cmd == "import-excel":
        return cmd_import_excel(args.path, args.profile)
    if args.cmd == "export":
        return cmd_export(args.profile, args.out)
    try:
        return asyncio.run(run_interactive(getattr(args, "profile", None)))
    except KeyboardInterrupt:
        console.print("\nCancelled.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
