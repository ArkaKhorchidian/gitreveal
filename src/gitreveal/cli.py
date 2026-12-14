"""gitreveal: see what your own public git history gives away about you."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import __version__
from .reveal import Report, analyze, find_repos, fmt_offset, my_identity

SEV = {"high": ("HIGH", "bold #ff5f5f"), "medium": ("MED", "bold #ffaf5f"), "low": ("LOW", "#87afff"),
       "info": ("INFO", "dim")}
BARS = " ▁▂▃▄▅▆▇█"


def clock(rep: Report) -> Text:
    """24 columns, one per local hour, height = commits in that hour."""
    peak = max(rep.hours.values(), default=1)
    t = Text()
    for h in range(24):
        n = rep.hours.get(h, 0)
        ch = BARS[min(8, round(8 * n / peak))] if n else "·"
        t.append(ch * 2, "#ff5f87" if (h >= 22 or h < 5) else "#5fd7ff")
    return t


def render(rep: Report, console: Console) -> None:
    if not rep.me:
        console.print("[red]git doesn't know who you are.[/] Set it first: [bold]git config --global user.email "
                      "you@example.com[/]")
        return
    if not rep.commits:
        console.print(f"No commits by you in {len(rep.repos)} repo{'s' * (len(rep.repos) != 1)} found. "
                      "Point gitreveal at the folder where you keep code: [bold]gitreveal ~/code[/]")
        return
    head = Text.assemble((f"{len(rep.commits):,}", "bold"), " commits by you in ",
                         (f"{len({c.repo for c in rep.commits})}", "bold"), " repos",
                         (f" ({len(rep.public_repos)} pushed to GitHub, GitLab or similar)" if rep.public_repos else "",
                          "dim"))
    parts: list = [head, Text("Anyone who clones them can read everything below.", "dim"), Text("")]

    t = Table.grid(padding=(0, 2))
    t.add_column(no_wrap=True)
    t.add_column(ratio=1)
    for f in rep.findings:
        label, style = SEV[f.severity]
        body = Text.assemble((f.title, "bold"), "\n" + f.detail)
        if f.fix:
            body += Text("\nFix: ", "dim") + Text(f.fix, "green")
        t.add_row(Text(label, style), body)
        t.add_row("", "")
    parts.append(t)

    parts += [Text("When you commit (local time)", "dim"), clock(rep),
              Text("00    03    06    09    12    15    18    21", "dim"), Text("")]
    emails = Table(box=None, header_style="dim", padding=(0, 2))
    emails.add_column("Emails in your commits")
    emails.add_column("Commits", justify="right")
    for e, n in rep.emails.most_common(8):
        emails.add_row(e, f"{n:,}")
    parts.append(emails)
    parts += [Text(""), Text("History you've already pushed keeps these details. Changing your config fixes new "
                             "commits; rewriting old ones means git filter-repo and a force push.", "dim")]
    console.print(Panel(Group(*parts), title="[bold]What your git history reveals[/]", border_style="#ff5f87",
                        padding=(1, 2)))
    console.print(Text("  Share: ", "dim") + Text(rep.share(), "italic"))
    console.print()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="gitreveal",
        description="See what your own git history gives away: emails, employer, time zone, trips, working hours, "
                    "laptop name. Only your commits (the name and emails in your git config) are read, only from "
                    "repos already on this machine.")
    ap.add_argument("folders", nargs="*", type=Path, help="where to look for repos (default: your home folder)")
    ap.add_argument("--depth", type=int, default=5, help="how deep to look for repos (default 5)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-V", "--version", action="version", version=f"gitreveal {__version__}")
    a = ap.parse_args(argv)
    console = Console(stderr=a.json, highlight=False)
    if not shutil.which("git"):
        console.print("[red]gitreveal needs git, and it isn't installed (or isn't on your PATH).[/]")
        return 2
    roots = a.folders or [Path.home()]
    with console.status("Looking for your repos…"):
        repos = find_repos(roots, a.depth)
        me = my_identity(repos)
        rep = analyze(repos, me)
    if a.json:
        print(json.dumps({
            "identity": sorted(me), "repos": rep.repos, "public_repos": rep.public_repos, "commits": len(rep.commits),
            "emails": dict(rep.emails), "offsets": {fmt_offset(k): v for k, v in rep.offsets.items()},
            "hours": {str(k): v for k, v in sorted(rep.hours.items())},
            "trips": [{"offset": fmt_offset(o), "near": lbl, "from": s.isoformat(), "to": e.isoformat(), "commits": n}
                      for lbl, o, s, e, n in rep.trips],
            "findings": [vars(f) for f in rep.findings]}, indent=2))
        return 0
    render(rep, console)
    return 0


if __name__ == "__main__":
    sys.exit(main())
