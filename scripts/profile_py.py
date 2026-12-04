#!/usr/bin/env python3
"""Profil compact d'un programme Python : les fonctions où le temps passe, en quelques lignes.

La sortie brute de cProfile fait des centaines de lignes : la lire coûterait des milliers de tokens.
Ce script n'affiche que le top N par temps propre (tottime), avec le pourcentage du total,
et peut se limiter aux fichiers du projet.

Usage :
    python profile_py.py [--top 12] [--projet DOSSIER] -- script.py [args…]
    python profile_py.py [--top 12] [--projet DOSSIER] -m module [args…]
    python profile_py.py [--top 12] [--projet DOSSIER] -c "code Python"
"""
import argparse
import cProfile
import os
import pstats
import runpy
import sys


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--projet", help="n'afficher que les fonctions des fichiers sous ce dossier")
    ap.add_argument("-m", dest="module")
    ap.add_argument("-c", dest="code")
    ap.add_argument("cible", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cible = [x for x in a.cible if x != "--"]

    pr = cProfile.Profile()
    pr.enable()
    try:
        if a.code:
            exec(compile(a.code, "<-c>", "exec"), {"__name__": "__main__"})
        elif a.module:
            sys.argv = [a.module, *cible]
            runpy.run_module(a.module, run_name="__main__", alter_sys=True)
        elif cible:
            sys.argv = cible
            runpy.run_path(cible[0], run_name="__main__")
        else:
            ap.error("donnez un script, -m module ou -c code")
    except SystemExit:
        pass
    finally:
        pr.disable()

    st = pstats.Stats(pr)
    total = sum(v[2] for v in st.stats.values()) or 1e-9
    projet = os.path.abspath(a.projet) if a.projet else None
    lignes = []
    for (fichier, ligne, nom), (cc, nc, tt, ct, _) in st.stats.items():
        if projet and not os.path.abspath(fichier).startswith(projet):
            continue
        lignes.append((tt, ct, nc, fichier, ligne, nom))
    lignes.sort(reverse=True)
    base = projet or os.getcwd()
    print(f"# temps total profilé : {total:.3f} s · top {a.top} par temps propre"
          + (f" · fichiers sous {base}" if projet else ""))
    print("#  propre%   propre s   cumulé s     appels  fonction")
    for tt, ct, nc, fichier, ligne, nom in lignes[: a.top]:
        if fichier.startswith("~") or fichier.startswith("<"):
            ou = nom
        else:
            try:
                ou = f"{os.path.relpath(fichier, base)}:{ligne}({nom})"
            except ValueError:
                ou = f"{fichier}:{ligne}({nom})"
        print(f"{100 * tt / total:8.1f} {tt:10.3f} {ct:10.3f} {nc:10d}  {ou.replace(os.sep, '/')}")


if __name__ == "__main__":
    main()
