"""What your own commits tell anyone who looks: emails, time zone, travel, working hours, machine names.

By design this only reads YOUR commits (matched to the name and emails in your own git config) in repos already on
this machine. It never fetches anyone's history from the internet.
"""
from __future__ import annotations

import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

NOREPLY = re.compile(r"@users\.noreply\.github\.com$|@noreply\.gitlab\.com$|noreply", re.I)
MACHINE = re.compile(r"\(none\)$|@([\w-]+)\.(local|lan|home|localdomain|internal)$|@(?:[\w-]+-)?(mbp|macbook|imac|laptop|desktop|"
                     r"pc|thinkpad|ubuntu|debian|fedora|arch|raspberrypi|DESKTOP-[A-Z0-9]+)[\w-]*$", re.I)
# (a bare host name only: with a dot after it, "debian" or "arch" is the start of a real domain like debian.org)
FREEMAIL = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com",
            "me.com", "mac.com", "proton.me", "protonmail.com", "pm.me", "aol.com", "gmx.com", "gmx.de", "fastmail.com",
            "hey.com", "yandex.ru", "qq.com", "163.com", "mail.com", "zoho.com"}
EDU = re.compile(r"\.(edu|ac\.[a-z]{2}|edu\.[a-z]{2})$", re.I)
PUBLIC_HOSTS = re.compile(r"github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|sr\.ht|gitee\.com", re.I)

# a few well-known cities per UTC offset, for the "your commits say you live near…" line
CITIES = {
    -10: "Honolulu", -9: "Anchorage", -8: "Los Angeles, Vancouver, Seattle", -7: "Denver, Phoenix, Calgary",
    -6: "Chicago, Mexico City, Dallas", -5: "New York, Toronto, Bogotá", -4: "Halifax, Santiago, Caracas",
    -3: "São Paulo, Buenos Aires", 0: "London, Lisbon, Accra", 1: "Berlin, Paris, Lagos", 2: "Athens, Cairo, Kyiv",
    3: "Istanbul, Moscow, Nairobi", 4: "Dubai, Yerevan, Tbilisi", 5: "Karachi, Tashkent", 5.5: "Bangalore, Mumbai, Delhi",
    6: "Dhaka, Almaty", 7: "Bangkok, Jakarta, Ho Chi Minh City", 8: "Singapore, Beijing, Perth", 9: "Tokyo, Seoul",
    9.5: "Adelaide", 10: "Sydney, Melbourne", 12: "Auckland",
}


@dataclass
class Commit:
    repo: str
    sha: str
    name: str
    email: str
    committer_email: str
    when: datetime  # with its original UTC offset
    signed: bool


@dataclass
class Finding:
    severity: str  # "high" | "medium" | "low" | "info"
    title: str
    detail: str
    fix: str = ""


@dataclass
class Report:
    commits: list[Commit]
    repos: list[str]
    public_repos: list[str]
    me: set[str]
    findings: list[Finding] = field(default_factory=list)
    emails: Counter = field(default_factory=Counter)
    offsets: Counter = field(default_factory=Counter)  # hours -> commits
    hours: Counter = field(default_factory=Counter)  # local hour -> commits
    weekend_share: float = 0.0
    trips: list[tuple[str, float, datetime, datetime, int]] = field(default_factory=list)  # (label, offset, start, end, n)

    def share(self) -> str:
        what = []
        if self.offsets:
            what.append("my time zone")
        if any(f.title.startswith("Your laptop") for f in self.findings):
            what.append("my laptop's name")
        leaked = [e for e in self.emails if not NOREPLY.search(e)]
        if leaked:
            what.append(f"{len(leaked)} email address{'es' * (len(leaked) != 1)}")
        if self.trips:
            what.append(f"{len(self.trips)} trip{'s' * (len(self.trips) != 1)}")
        if not what:
            return "My public commits give away almost nothing. Check yours: uvx gitreveal"
        listed = ", ".join(what[:-1]) + (" and " if len(what) > 1 else "") + what[-1]
        return f"My public commits reveal {listed}. Check what yours give away: uvx gitreveal"


def git(repo: Path, *args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace",
                              timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def my_identity(repos: list[Path]) -> set[str]:
    """Your name and emails, from your own git config (global and each repo's local config). Nothing else."""
    ids = set()
    for key in ("user.email", "user.name"):
        v = subprocess.run(["git", "config", "--global", key], capture_output=True, text=True).stdout.strip()
        if v:
            ids.add(v.lower())
        for r in repos:
            v = git(r, "config", "--local", key).strip()
            if v:
                ids.add(v.lower())
    return ids


def read_commits(repo: Path, me: set[str]) -> list[Commit]:
    out = []
    fmt = "%H%x1f%an%x1f%ae%x1f%ce%x1f%aI%x1f%G?%x1e"
    for rec in git(repo, "log", "--all", f"--format={fmt}").split("\x1e"):
        f = rec.strip("\n").split("\x1f")
        if len(f) < 6:
            continue
        sha, name, email, cemail, iso, sig = f
        if name.lower() not in me and email.lower() not in me:
            continue
        try:
            when = datetime.fromisoformat(iso)
        except ValueError:
            continue
        out.append(Commit(repo.name, sha, name, email.lower(), cemail.lower(), when, sig not in ("N", "")))
    return out


def offset_hours(dt: datetime) -> float:
    off = dt.utcoffset() or timedelta(0)
    return off.total_seconds() / 3600


def fmt_offset(h: float) -> str:
    sign = "+" if h >= 0 else "-"
    a = abs(h)
    return f"UTC{sign}{int(a):02d}:{int(round((a % 1) * 60)):02d}"


def home_zone(offsets: Counter) -> tuple[float, int, bool]:
    """(standard offset, commits in it incl. its summer time, observes DST?). DST adds an hour, so when both h and
    h+1 are common, h is the standard offset."""
    total = sum(offsets.values())
    best, n = offsets.most_common(1)[0]
    for h in (best - 1, best):
        if offsets.get(h, 0) >= 0.1 * total and offsets.get(h + 1, 0) >= 0.1 * total:
            return h, offsets[h] + offsets[h + 1], True
    return best, n, False


def trips(commits: list[Commit], home: float, summer: bool = False,
          min_commits: int = 3) -> list[tuple[str, float, datetime, datetime, int]]:
    """Stretches of commits made in a different time zone than usual. Summer time isn't a trip; neither is a 1-hour
    difference when we don't know whether you observe summer time."""
    lo, hi = (home, home + 1) if summer else (home - 1, home + 1)
    out = []
    run: list[Commit] = []
    for c in sorted(commits, key=lambda c: c.when.astimezone(timezone.utc)):
        off = offset_hours(c.when)
        if not lo <= off <= hi:
            if run and abs(offset_hours(run[-1].when) - off) > 1:
                if len(run) >= min_commits:
                    out.append(run)
                run = []
            run.append(c)
        else:
            if len(run) >= min_commits:
                out.append(run)
            run = []
    if len(run) >= min_commits:
        out.append(run)
    res = []
    for r in out:
        off = offset_hours(r[0].when)
        res.append((CITIES.get(off, CITIES.get(round(off), "")), off, r[0].when, r[-1].when, len(r)))
    return res


def analyze(repos: list[Path], me: set[str]) -> Report:
    commits: list[Commit] = []
    public = []
    seen: set[str] = set()
    for r in repos:
        cs = read_commits(r, me)
        # the same commit in a second clone, a fork or a worktree of the same repo is still one commit
        commits += [c for c in cs if c.sha not in seen]
        seen.update(c.sha for c in cs)
        if cs and PUBLIC_HOSTS.search(git(r, "remote", "-v")):
            public.append(r.name)
    rep = Report(commits, [r.name for r in repos], public, me)
    if not commits:
        return rep
    f = rep.findings
    rep.emails = Counter(c.email for c in commits)
    rep.offsets = Counter(offset_hours(c.when) for c in commits)
    rep.hours = Counter(c.when.hour for c in commits)
    rep.weekend_share = sum(1 for c in commits if c.when.weekday() >= 5) / len(commits)
    where = f"{len(public)} repo{'s' * (len(public) != 1)} pushed to a public host" if public else "these repos"

    # 1. email addresses
    leaked = [(e, n) for e, n in rep.emails.most_common() if not NOREPLY.search(e)]
    for e, n in leaked:
        domain = e.rsplit("@", 1)[-1]
        if MACHINE.search(e):
            continue  # reported below
        if domain in FREEMAIL:
            f.append(Finding("medium", f"Your personal email is in {n:,} commits", f"{e} is visible to anyone who "
                             f"clones {where}. Spammers scrape GitHub for exactly this.",
                             "git config --global user.email <id>+<user>@users.noreply.github.com"))
        elif EDU.search(domain):
            f.append(Finding("medium", "Your school email is in your commits", f"{e} ({n:,} commits) says where you "
                             "study.", "Use your noreply address for personal projects."))
        else:
            f.append(Finding("high", f"A work email is in {n:,} commits", f"{e} names your employer ({domain}) to "
                             "anyone reading the history.",
                             "Set user.email per repo: git config user.email you@work.com only inside work repos."))
    # 2. machine names leaked by an unconfigured git
    for e in sorted({c.email for c in commits} | {c.committer_email for c in commits}):
        m = MACHINE.search(e)
        if m:
            n = sum(1 for c in commits if e in (c.email, c.committer_email))
            f.append(Finding("high", "Your laptop's name is in your commits", f"{e} ({n:,} commits) is git's "
                             "made-up address from your username and computer name, used when user.email wasn't set.",
                             "git config --global user.email <your noreply address>"))
    # 3. names
    names = Counter(c.name for c in commits)
    if len(names) > 1:
        f.append(Finding("low", f"You commit under {len(names)} names", ", ".join(f"{n} ({k})" for n, k in
                                                                                names.most_common(4)),
                         "Pick one: git config --global user.name"))
    # 4. time zone
    home_off, home_n, summer = home_zone(rep.offsets)
    share = home_n / len(commits)
    near = CITIES.get(home_off, CITIES.get(round(home_off), "somewhere at that longitude"))
    dst = f" ({fmt_offset(home_off + 1)} in summer)" if summer else ""
    f.append(Finding("medium", f"Your commits say you live in {fmt_offset(home_off)}{dst}",
                     f"{share:.0%} of your commits carry that offset: {near}. Every commit stores the local time "
                     "zone of the machine that made it.",
                     "Commit in UTC: alias git='TZ=UTC git' (or set TZ=UTC in your shell profile)."))
    # 5. trips
    rep.trips = trips(commits, home_off, summer)
    for label, off, start, end, n in rep.trips[:5]:
        f.append(Finding("medium", f"A trip to {fmt_offset(off)}", f"{start:%b %d %Y} to {end:%b %d}: {n} commits "
                         f"from {label or 'another time zone'}.", ""))
    # 6. working hours
    night = sum(n for h, n in rep.hours.items() if h >= 22 or h < 5) / len(commits)
    office = sum(1 for c in commits if c.when.weekday() < 5 and 9 <= c.when.hour < 17) / len(commits)
    peak = rep.hours.most_common(1)[0][0]
    f.append(Finding("low", "Your schedule is public too", f"Peak hour {peak:02d}:00, {night:.0%} of commits between "
                     f"10pm and 5am, {rep.weekend_share:.0%} on weekends, {office:.0%} during weekday office hours. "
                     "Recruiters and employers can read this.", ""))
    # 7. signing
    signed = sum(1 for c in commits if c.signed)
    if signed / len(commits) < 0.5:
        f.append(Finding("info", f"{1 - signed / len(commits):.0%} of your commits are unsigned",
                         "Anyone can make a commit that says it's from you; signed commits show as Verified.",
                         "git config --global commit.gpgsign true (SSH signing works: gpg.format ssh)"))
    order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    f.sort(key=lambda x: order[x.severity])
    return rep


SKIP = {"node_modules", "Library", "AppData", "Applications", "venv", ".venv", "site-packages", "target", "vendor",
        "Pictures", "Music", "Movies", "Downloads"}


def find_repos(roots: list[Path], max_depth: int = 5) -> list[Path]:
    """Git repos (folders with a .git) under the given folders. Doesn't descend into repos or hidden folders."""
    found: list[Path] = []
    seen: set[Path] = set()

    def is_repo(d: Path) -> bool:
        try:
            return (d / ".git").exists()
        except OSError:  # a folder we may list but not look inside (macOS privacy prompts, other users' files)
            return False

    def walk(d: Path, depth: int) -> None:
        if is_repo(d):
            r = d.resolve()
            if r not in seen:
                seen.add(r)
                found.append(d)
            return
        if depth >= max_depth:
            return
        try:
            subdirs = sorted(e for e in d.iterdir() if e.is_dir() and not e.is_symlink())
        except OSError:
            return
        for e in subdirs:
            if e.name.startswith(".") or e.name in SKIP:
                continue
            walk(e, depth + 1)

    for root in roots:
        walk(root.expanduser(), 0)
    return found
