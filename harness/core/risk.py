"""Risk rules in code. They can raise the model's risk, never lower it."""
import re
from fnmatch import fnmatchcase

HIGH_AREAS = {"engine", "saves", "server", "ai", "player_data", "infra"}

# Words that hint at rules, scores, saves, the network or player data. They are
# broad on purpose: a needless second look is cheaper than a missed one.
_HIGH_WORDS = re.compile(
    r"\b(rules?|scor(e|es|ing)|points?|penalt(y|ies)|deal(s|ing)?|shuffl\w*|sav(e|ed|es|ing)|replays?|seeds?"
    r"|encod\w*|neural|retrain\w*|passwords?|secrets?|tokens?|e-?mails?|accounts?|workflows?|deploy\w*"
    r"|r[eè]gles?|scores?|sauvegard\w*|mots? de passe|comptes?)\b"
    r"|قواعد|قاعدة|نقاط|نقطة|حفظ|حساب|كلمة السر",
    re.I,
)

#: The builder may never touch these: they are what checks its work.
PROTECTED = (
    ".github/*", ".claude/*", "*CLAUDE.md", "infra/*", "*/tests/*", "tests/*", "*golden*",
    "client/scripts/*", "*package.json", "*package-lock.json", "*Cargo.toml", "*Cargo.lock", "*build.rs",
    "*vite.config.ts", "*tsconfig.json", "*.gitattributes", "*.gitmodules", "*CODEOWNERS",
)
HIGH_PATHS = ("crates/*", "client/public/models/*", "client/src/engine/*", "client/src/game/stats.ts")


def assess(claimed: str, flaggable: bool, areas: list[str], *texts: str) -> tuple[str, list[str]]:
    """The final risk, and the reasons it was raised."""
    why = []
    if touched := sorted(HIGH_AREAS & set(areas)):
        why.append(f"touches {', '.join(touched)}")
    if not flaggable:
        why.append("cannot be switched off with a flag")
    if any(_HIGH_WORDS.search(t) for t in texts):
        why.append("mentions rules, scores, saves or private data")
    return ("high" if why else claimed), why


def _match(path: str, patterns) -> bool:
    return any(fnmatchcase(path, p) for p in patterns)


def check_paths(paths: list[str]) -> tuple[list[str], bool]:
    """The protected files a build touched, and whether the rest is high risk."""
    clean = [p.replace("\\", "/").removeprefix("./") for p in paths]
    odd = [p for p in clean if p.startswith("/") or ".." in p.split("/") or ":" in p]
    return sorted({p for p in clean if _match(p, PROTECTED)} | set(odd)), any(_match(p, HIGH_PATHS) for p in clean)
