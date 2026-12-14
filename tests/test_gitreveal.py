import io
import json
import os
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from rich.console import Console

from gitreveal import cli, reveal

ME, EMAIL = "Sam Example", "sam@example-mail.com"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    cfg = h / ".gitconfig"
    cfg.write_text(f"[user]\n\tname = {ME}\n\temail = {EMAIL}\n[init]\n\tdefaultBranch = main\n")
    for k, v in {"HOME": str(h), "USERPROFILE": str(h), "GIT_CONFIG_GLOBAL": str(cfg),
                 "GIT_CONFIG_NOSYSTEM": "1"}.items():
        monkeypatch.setenv(k, v)
    for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "TZ"):
        monkeypatch.delenv(k, raising=False)
    return h


def make_repo(path: Path, commits, remote: str = "") -> Path:
    """commits: (name, email, datetime with tz)"""
    path.mkdir(parents=True)
    run = lambda *a, **env: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True,
                                           env={**os.environ, **env})
    run("init", "-q")
    if remote:
        run("remote", "add", "origin", remote)
    for i, (name, email, when) in enumerate(commits):
        iso = when.isoformat()
        run("commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", f"c{i}", GIT_AUTHOR_NAME=name,
            GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email, GIT_AUTHOR_DATE=iso,
            GIT_COMMITTER_DATE=iso)
    return path


def at(day: int, hour: int, off: float) -> datetime:
    tz = timezone(timedelta(hours=off))
    return datetime(2025, 1, 1, hour, 0, tzinfo=tz) + timedelta(days=day)


def history():
    cs = []
    for d in range(0, 300, 10):  # New York: EST in winter, EDT in summer
        off = -4 if 70 <= d < 300 else -5
        cs.append((ME, EMAIL, at(d, 23 if d % 20 else 14, off)))
    for d in (133, 134, 135, 136):  # a trip to Tokyo
        cs.append((ME, EMAIL, at(d, 10, 9)))
    cs.append((ME, "sam@acme-corp.com", at(40, 11, -5)))
    cs.append(("sam", "sam@Sams-MacBook-Pro.local", at(41, 12, -5)))
    return cs


def test_only_reads_your_own_commits(home):
    other = [("Someone Else", "else@elsewhere.org", at(d, 3, 8)) for d in range(20)]
    make_repo(home / "code" / "shared", history() + other, "git@github.com:sam/shared.git")
    repos = reveal.find_repos([home])
    me = reveal.my_identity(repos)
    assert me == {ME.lower(), EMAIL}
    rep = reveal.analyze(repos, me)
    assert "else@elsewhere.org" not in rep.emails
    assert all(c.name in (ME, "sam") for c in rep.commits)
    assert not any(c.email.endswith(".local") for c in rep.commits)


def test_findings(home, monkeypatch):
    # the laptop-name commit counts as yours when your config once had that address
    make_repo(home / "code" / "app", history(), "https://github.com/sam/app")
    make_repo(home / "code" / "work", [(ME, "sam@acme-corp.com", at(5, 10, -5))])
    repos = reveal.find_repos([home / "code"])
    me = reveal.my_identity(repos) | {"sam@sams-macbook-pro.local"}
    rep = reveal.analyze(repos, me)
    titles = [f.title for f in rep.findings]
    assert rep.public_repos == ["app"]
    assert any(t.startswith("A work email") for t in titles)
    assert any(t.startswith("Your personal email") for t in titles) is False  # example-mail.com isn't a freemail
    assert "Your laptop's name is in your commits" in titles
    assert any(t.startswith("Your commits say you live in UTC-05:00 (UTC-04:00 in summer)") for t in titles)
    assert [(o, n) for _, o, _, _, n in rep.trips] == [(9.0, 4)]
    assert "Tokyo" in rep.trips[0][0]
    assert any("unsigned" in t for t in titles)
    assert rep.findings[0].severity == "high"
    assert "time zone" in rep.share() and "1 trip" in rep.share() and "laptop" in rep.share()


def test_clones_and_worktrees_count_once(home):
    src = make_repo(home / "code" / "app", history(), "https://github.com/sam/app")
    subprocess.run(["git", "clone", "-q", str(src), str(home / "backup" / "app")], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(src), "worktree", "add", "-q", str(home / "code" / "app-wt")], check=True,
                   capture_output=True)
    repos = reveal.find_repos([home])
    assert len(repos) == 3
    me = reveal.my_identity(repos)
    rep = reveal.analyze(repos, me)
    assert len(rep.commits) == len(reveal.read_commits(src, me)) == 35  # history() minus the unconfigured "sam"
    assert [(o, n) for _, o, _, _, n in rep.trips] == [(9.0, 4)]


def test_freemail_and_noreply(home):
    make_repo(home / "a", [(ME, "sam.example@gmail.com", at(d, 10, 1)) for d in range(3)] +
              [(ME, "123+sam@users.noreply.github.com", at(d, 10, 1)) for d in range(5)])
    rep = reveal.analyze([home / "a"], {ME.lower()})
    titles = [f.title for f in rep.findings]
    assert "Your personal email is in 3 commits" in titles
    assert not any("noreply" in f.detail for f in rep.findings if f.title.startswith("Your personal"))
    assert "Berlin" in next(f.detail for f in rep.findings if "live in" in f.title)


@pytest.mark.parametrize("email", ["sam@sams-macbook-pro.local", "sam@sam-ThinkPad-X1", "sam@DESKTOP-4F2K9QZ",
                                   "pi@raspberrypi", "sam@ubuntu", "sam@sams-mbp", "sam@box.(none)"])
def test_machine_addresses(email):
    assert reveal.MACHINE.search(email)


@pytest.mark.parametrize("email", ["sam@debian.org", "sam@fedoraproject.org", "sam@ubuntu.com", "sam@archive.org",
                                   "sam@archlinux.org", "sam@pcworld.com", "sam@desktopmetal.com"])
def test_real_domains_are_not_machine_names(email):
    assert not reveal.MACHINE.search(email)


def test_project_email_is_not_a_laptop_name(home):
    make_repo(home / "a", [(ME, "sam@debian.org", at(d, 10, 1)) for d in range(3)])
    titles = [f.title for f in reveal.analyze([home / "a"], {ME.lower()}).findings]
    assert "Your laptop's name is in your commits" not in titles and "A work email is in 3 commits" in titles


def test_home_zone():
    assert reveal.home_zone(Counter({-5: 40, -4: 50, 9: 4})) == (-5, 90, True)
    assert reveal.home_zone(Counter({5.5: 30})) == (5.5, 30, False)
    assert reveal.home_zone(Counter({1: 100, 2: 3})) == (1, 100, False)
    assert reveal.fmt_offset(5.5) == "UTC+05:30" and reveal.fmt_offset(-3) == "UTC-03:00"


def test_find_repos_skips_junk(home):
    make_repo(home / "code" / "a", [])
    make_repo(home / "code" / "a" / "nested", [])  # inside a repo: not descended into
    make_repo(home / "code" / "web" / "node_modules" / "dep", [])
    make_repo(home / ".hidden" / "x", [])
    assert [p.name for p in reveal.find_repos([home])] == ["a"]


def test_find_repos_survives_unreadable_folders(home, monkeypatch):
    make_repo(home / "code" / "a", [])
    (home / "Desktop").mkdir()  # e.g. a macOS folder the terminal has no permission for
    real_exists = Path.exists

    def exists(self, *a, **k):
        if "Desktop" in self.parts:
            raise PermissionError(1, "Operation not permitted", str(self))
        return real_exists(self, *a, **k)
    monkeypatch.setattr(Path, "exists", exists)
    assert [p.name for p in reveal.find_repos([home])] == ["a"]


def test_render_and_json(home, capsys):
    make_repo(home / "code" / "app", history(), "https://github.com/sam/app")
    c = Console(width=120, record=True, file=io.StringIO())
    rep = reveal.analyze(reveal.find_repos([home]), reveal.my_identity([]))
    cli.render(rep, c)
    out = c.export_text()
    assert "What your git history reveals" in out and "uvx gitreveal" in out and "sam@acme-corp.com" in out
    assert cli.main([str(home), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["commits"] == len(rep.commits) and data["trips"][0]["offset"] == "UTC+09:00"


def test_git_not_installed(home, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(home / "empty-bin"))
    assert cli.main([str(home)]) == 2
    assert "needs git" in capsys.readouterr().out


def test_no_identity(home, monkeypatch):
    (home / ".gitconfig").write_text("")
    make_repo(home / "r", [("X", "x@y.org", at(1, 1, 0))])
    c = Console(width=100, record=True, file=io.StringIO())
    cli.render(reveal.analyze([home / "r"], reveal.my_identity([home / "r"])), c)
    assert "doesn't know who you are" in c.export_text()
