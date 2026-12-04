#!/usr/bin/env python3
"""Test différentiel : prouve qu'une fonction optimisée rend exactement la même chose que l'originale.

On compare les deux versions sur des milliers d'entrées aléatoires (et quelques cas limites).
Au premier écart, le script affiche l'entrée minimale trouvée et s'arrête avec le code 1.

Récupérer l'ancienne version sans toucher au code :  git show HEAD:chemin/module.py > /tmp/ancien.py

Usage :
    python difftest.py ANCIEN.py:fonction NOUVEAU.py:fonction --gen str  [--alphabet "[]ab\\\\"] [--max-len 30]
    python difftest.py ANCIEN.py:Classe.methode NOUVEAU.py:Classe.methode --gen ints [--max-len 50]
    python difftest.py ANCIEN.py:f NOUVEAU.py:f --gen lines   (listes de petites chaînes)
Options : --n 100000 (nombre d'essais), --seed 42, --package PKG (fichiers d'un paquet à imports relatifs).
Une méthode statique se donne comme Classe.methode ; le module doit être importable seul.
"""
import argparse
import importlib.util
import random
import sys


def charger(spec, paquet=None, rang=0):
    chemin, _, nom = spec.rpartition(":")
    if not chemin:
        sys.exit(f"Format attendu : fichier.py:fonction (reçu {spec})")
    nom_module = f"{paquet}._difftest_{rang}" if paquet else f"difftest_{rang}"
    if paquet:
        importlib.import_module(paquet)  # les imports relatifs (from . import x) se résolvent dans ce paquet
    sp = importlib.util.spec_from_file_location(nom_module, chemin)
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    obj = mod
    for part in nom.split("."):
        obj = getattr(obj, part)
    return obj


def generateur(kind, alphabet, max_len, rnd):
    if kind == "str":
        return lambda: "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, max_len)))
    if kind == "ints":
        return lambda: [rnd.randint(-5, 5) for _ in range(rnd.randint(0, max_len))]
    if kind == "lines":
        mots = ["", "a", "b", "fin", "[", "]", "x y"]
        return lambda: [rnd.choice(mots) for _ in range(rnd.randint(0, max_len))]
    sys.exit(f"Générateur inconnu : {kind}")


def resultat(f, x):
    try:
        return ("ok", f(x))
    except Exception as e:  # une exception identique est un comportement identique
        return ("exception", type(e).__name__)


def reduire(entree, ancien, nouveau):
    """Raccourcit l'entrée tant que l'écart persiste (plus facile à comprendre)."""
    courant = entree
    change = True
    while change and len(courant) > 0:
        change = False
        for i in range(len(courant)):
            essai = courant[:i] + courant[i + 1:]
            if resultat(ancien, essai) != resultat(nouveau, essai):
                courant, change = essai, True
                break
    return courant


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ancien")
    ap.add_argument("nouveau")
    ap.add_argument("--gen", default="str", choices=["str", "ints", "lines"])
    ap.add_argument("--alphabet", default="[]()ab \\!*_`<>&\n")
    ap.add_argument("--max-len", type=int, default=30)
    ap.add_argument("--n", type=int, default=100000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--package", help="paquet importable dont font partie les deux fichiers (imports relatifs)")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ancien, nouveau = charger(a.ancien, a.package, 1), charger(a.nouveau, a.package, 2)
    rnd = random.Random(a.seed)
    gen = generateur(a.gen, a.alphabet, a.max_len, rnd)
    limites = {"str": ["", a.alphabet, a.alphabet * 50], "ints": [[], [0], list(range(1000))],
               "lines": [[], [""], ["fin"] * 1000]}[a.gen]
    entrees = limites + [gen() for _ in range(a.n)]
    for k, x in enumerate(entrees, 1):
        r1, r2 = resultat(ancien, x), resultat(nouveau, x)
        if r1 != r2:
            mini = reduire(x, ancien, nouveau)
            print(f"ÉCART après {k} essais. Entrée minimale : {mini!r}")
            print(f"  ancien  → {resultat(ancien, mini)!r}"[:500])
            print(f"  nouveau → {resultat(nouveau, mini)!r}"[:500])
            return 1
    print(f"IDENTIQUE sur {len(entrees)} entrées ({len(limites)} cas limites + {a.n} aléatoires, graine {a.seed}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
