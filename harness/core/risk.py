"""Risk rules in code. They can raise the model's risk, never lower it."""
import re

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

# New pictures or words about people, animals or symbols can carry a meaning
# nobody intended, such as a monkey as the only animal face. The owner decides.
_SENSITIVE_WORDS = re.compile(
    r"\b(faces?|avatars?|portraits?|characters?|mascots?|skin (colou?r|tone)s?|animals?|monkeys?|apes?|pigs?|hijabs?|veils?"
    r"|turbans?|tarboosh(es)?|fez(zes)?|religio\w*|politic\w*|ethnic\w*|races?|racial|gender\w*|national\w*"
    r"|visages?|personnages?|animaux|singes?|cochons?|voiles?|religieu\w*)\b"
    r"|للوجه|وجوه|حجاب|طربوش|عمامة|حيوان|قرد|خنزير|ديني|سياسي",
    re.I,
)

#: Areas that no allowed file belongs to. A request for one needs a person.
LOCKED_AREAS = {"engine", "server", "ai", "infra"}

#: The only files a build may change. Everything else is refused, so a file that
#: nobody thought of is safe. A name has one dot, which keeps tests
#: (`x.test.ts`) and type stubs (`x.d.ts`) out.
_ALLOWED = re.compile(r"client/src/(ui|table|audio|i18n|game)/[A-Za-z0-9_-]+\.(ts|tsx|css)")
#: Allowed, but always high risk: rules shown to players, statistics and saves.
_HIGH_PATHS = re.compile(r"client/src/game/.*")

def assess(claimed: str, flaggable: bool, areas: list[str], *texts: str) -> tuple[str, list[str]]:
    """The final risk, and the reasons it was raised."""
    why = []
    if touched := sorted(HIGH_AREAS & set(areas)):
        why.append(f"touches {', '.join(touched)}")
    if locked := sorted(LOCKED_AREAS & set(areas)):
        why.append(f"the builder may not change {', '.join(locked)}")
    if not flaggable:
        why.append("cannot be switched off with a flag")
    if any(_HIGH_WORDS.search(t) for t in texts):
        why.append("mentions rules, scores, saves or private data")
    if any(_SENSITIVE_WORDS.search(t) for t in texts):
        why.append("could carry a sensitive meaning: people, animals or symbols")
    return ("high" if why else claimed), why


def check_paths(paths: list[str]) -> tuple[list[str], bool]:
    """The files a build had no right to change, and whether the rest is high
    risk. A path must match exactly as Git writes it: nothing is tidied first."""
    return sorted({p for p in paths if not _ALLOWED.fullmatch(p)}), any(_HIGH_PATHS.fullmatch(p) for p in paths)
