"""Make a few repos for a made-up developer in a temp home folder, then run gitreveal on them.
Used to record the README GIF. Nobody real is in here."""
import os
import random
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

random.seed(7)
H = Path(tempfile.mkdtemp(prefix="gitreveal-demo-"))
NAME, EMAIL = "Jordan Rivera", "jordan.rivera.dev@gmail.com"
cfg = H / ".gitconfig"
cfg.write_text(f"[user]\n\tname = {NAME}\n\temail = {EMAIL}\n[init]\n\tdefaultBranch = main\n")
env = {**os.environ, "HOME": str(H), "USERPROFILE": str(H), "GIT_CONFIG_GLOBAL": str(cfg), "GIT_CONFIG_NOSYSTEM": "1"}
env.pop("TZ", None)


def commits(repo, rows, remote):
    d = H / "code" / repo
    d.mkdir(parents=True)
    g = lambda *a, **e: subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, env={**env, **e})
    g("init", "-q")
    g("remote", "add", "origin", remote)
    lines = [f"commit refs/heads/main\nauthor {n} <{e}> {int(t.timestamp())} {t.strftime('%z')}\n"
             f"committer {n} <{e}> {int(t.timestamp())} {t.strftime('%z')}\ndata 1\nx\n" for n, e, t in rows]
    subprocess.run(["git", "-C", str(d), "fast-import", "--quiet"], input="".join(lines), text=True, check=True,
                   env=env)


def when(day, off):
    hour = random.choice([9, 10, 11, 14, 15, 16, 20, 21, 22, 23, 23, 0, 1])
    return datetime(2025, 1, 1, tzinfo=timezone(timedelta(hours=off))) + timedelta(days=day, hours=hour,
                                                                                    minutes=random.randint(0, 59))


def chicago(day):  # CST, CDT from mid-March to early November
    return -5 if 68 <= day < 306 else -6


rows = []
for day in range(0, 365):
    if 200 <= day < 211:  # two weeks in Lisbon
        rows += [(NAME, EMAIL, when(day, 1)) for _ in range(random.randint(1, 2))]
    elif random.random() < 0.55:
        rows += [(NAME, EMAIL, when(day, chicago(day))) for _ in range(random.randint(1, 3))]
rows += [("jordan", "jordan@Jordans-MacBook-Pro.local", when(d, -6)) for d in range(3, 12)]
rows += [(NAME, "jrivera@northwind-logistics.com", when(d, chicago(d))) for d in range(90, 160, 3)]
rows.sort(key=lambda r: r[2].astimezone(timezone.utc))
cut = [rows[i::3] for i in range(3)]
for name, part in zip(["dotfiles", "budget-app", "trail-map"], cut):
    commits(name, part, f"https://github.com/jordanrivera/{name}.git")
# the laptop-name address really was this person's (git made it up before user.email was set)
subprocess.run(["git", "-C", str(H / "code" / "dotfiles"), "config", "user.email", "jordan@Jordans-MacBook-Pro.local"],
               check=True, env=env)
os.chdir(H)
sys.exit(subprocess.call(["gitreveal", "code", *sys.argv[1:]], env=env))
