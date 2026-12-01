#!/usr/bin/env python3
"""Copie de dossier façon rsync, pour Windows (Git Bash n'a pas rsync). install.sh et ranger-musiques s'en servent
seulement quand rsync manque ; sur Mac, c'est rsync.
  python3 copie.py [-a] [-b --backup-dir=DOSSIER] [--ignore-existing] [--exclude MOTIF]... SOURCE/ DEST/
Comme rsync : rien n'est jamais supprimé dans DEST ; un motif exclu n'est ni copié ni touché ;
motif sans « / » = nom à n'importe quel niveau ; « /x » = depuis la racine ; « x/ » = dossier seulement ;
« * » ne passe pas les « / ».
"""
import filecmp, fnmatch, os, shutil, sys


def lire_args(argv):
    o = {"exclude": [], "backup": None, "ignore": False, "paths": []}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--exclude":
            i += 1; o["exclude"].append(argv[i])
        elif a.startswith("--exclude="):
            o["exclude"].append(a.split("=", 1)[1])
        elif a.startswith("--backup-dir="):
            o["backup"] = a.split("=", 1)[1]
        elif a == "--ignore-existing":
            o["ignore"] = True
        elif a.startswith("-"):
            pass   # -a, -b, -q : comportement par défaut ici
        else:
            o["paths"].append(a)
        i += 1
    return o


def exclu(rel, est_dossier, motifs):
    parts = rel.split("/")
    for m in motifs:
        dossier_seul = m.endswith("/")
        m = m.rstrip("/")
        if dossier_seul and not est_dossier:
            continue
        ancre = m.startswith("/")
        mp = m.lstrip("/").split("/")
        if ancre:
            if len(parts) == len(mp) and all(fnmatch.fnmatchcase(p, q) for p, q in zip(parts, mp)):
                return True
        else:
            # motif non ancré : comparé à la fin du chemin
            if len(parts) >= len(mp) and all(fnmatch.fnmatchcase(p, q) for p, q in zip(parts[-len(mp):], mp)):
                return True
    return False


def copier(src, dst, o):
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    os.makedirs(dst, exist_ok=True)
    for racine, dossiers, fichiers in os.walk(src):
        rel_r = os.path.relpath(racine, src).replace("\\", "/")
        rel_r = "" if rel_r == "." else rel_r + "/"
        dossiers[:] = [d for d in dossiers if not exclu(rel_r + d, True, o["exclude"])]
        os.makedirs(os.path.join(dst, rel_r), exist_ok=True)
        for f in fichiers:
            rel = rel_r + f
            if exclu(rel, False, o["exclude"]):
                continue
            s, d = os.path.join(src, rel), os.path.join(dst, rel)
            if os.path.exists(d):
                if o["ignore"] or filecmp.cmp(s, d, shallow=False):
                    continue
                if o["backup"]:
                    b = os.path.join(o["backup"], rel)
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.copy2(d, b)
            shutil.copy2(s, d)


if __name__ == "__main__":
    o = lire_args(sys.argv[1:])
    if len(o["paths"]) != 2:
        sys.exit("usage : copie.py [options] SOURCE/ DEST/")
    copier(*o["paths"], o)
