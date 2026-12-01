#!/usr/bin/env python3
"""Clés d'API rangées en lieu sûr, jamais dans un fichier.
Mac : trousseau (commande security). Windows : Gestionnaire d'identification (module keyring).
  python3 cle.py lire [service]            -> affiche la clé (vide si absente), code 1 si absente
  python3 cle.py ranger [service] < cle    -> range la clé lue sur l'entrée
Service par défaut : elevenlabs-api-key.
"""
import getpass, subprocess, sys

DEFAUT = "elevenlabs-api-key"


def lire(service=DEFAUT):
    if sys.platform == "darwin":
        return subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                              capture_output=True, text=True).stdout.strip()
    try:
        import keyring
        return (keyring.get_password(service, getpass.getuser()) or "").strip()
    except Exception:
        return ""


def ranger(cle, service=DEFAUT):
    cle = "".join(cle.split())
    if sys.platform == "darwin":
        subprocess.run(["security", "add-generic-password", "-U", "-a", getpass.getuser(), "-s", service, "-w", cle],
                       check=True)
    else:
        import keyring
        keyring.set_password(service, getpass.getuser(), cle)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "lire"
    service = sys.argv[2] if len(sys.argv) > 2 else DEFAUT
    if action == "ranger":
        ranger(sys.stdin.read(), service)
    else:
        k = lire(service)
        if k:
            print(k)
        sys.exit(0 if k else 1)
