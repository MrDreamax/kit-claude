"""Mots + temps de chaque mot, pour tous les outils du Monteur : ElevenLabs Scribe d'abord, Whisper small du Mac en secours.
  from mots import transcrire
  words, moteur = transcrire("rush.mp4", debut=12.0, fin=18.5, langue="fr")   # temps relatifs au début de l'extrait
langue=None = détection automatique. mac=True = Whisper forcé.
ElevenLabs (rush RUSH) : 16/16 vraies pauses contre 8/16 pour Whisper, bords à 0,03 s, 2 s au lieu de 39 s.
Envoi en Opus 32 kb/s mono : 45 min de podcast = ~11 Mo au lieu de 88 Mo en WAV (l'envoi WAV expirait).
Clé lue dans le trousseau (service elevenlabs-api-key), jamais dans un fichier. Pas de clé, quota vide, pas d'internet
ou toute autre erreur -> : le montage S'ARRÊTE (SansElevenLabs) ; Whisper seulement si secours=True ou mac=True.
"""
import os, subprocess, sys, tempfile, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # cle.py


def _extrait(src, debut, fin):
    cut = []
    if debut is not None: cut += ["-ss", str(debut)]
    if fin is not None: cut += ["-t", str(fin - (debut or 0))]
    return cut + ["-i", src, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000"]


def elevenlabs(src, debut=None, fin=None, langue="fr", infos=None):
    """infos = dict rempli avec la langue détectée (« langue » en 2 lettres), utile quand langue=None (SuperVeille)."""
    key = __import__("cle").lire()
    if not key:
        raise RuntimeError("pas de clé dans le trousseau")
    import requests
    with tempfile.TemporaryDirectory() as tmp:
        ogg = os.path.join(tmp, "a.ogg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", *_extrait(src, debut, fin), "-c:a", "libopus", "-b:a", "32k", ogg],
                       check=True)
        data = {"model_id": "scribe_v1", "timestamps_granularity": "word", "tag_audio_events": "false"}
        if langue: data["language_code"] = langue
        for attente in (3, 8, None):                              # 429 « system_busy » passager -> 2 nouveaux essais
            with open(ogg, "rb") as f:
                r = requests.post("https://api.elevenlabs.io/v1/speech-to-text", headers={"xi-api-key": key},
                                  files={"file": ("a.ogg", f, "audio/ogg")}, data=data, timeout=900)
            if r.status_code not in (429, 500, 502, 503, 504) or attente is None: break
            print(f"ElevenLabs occupé ({r.status_code}), nouvel essai dans {attente} s", file=sys.stderr)
            time.sleep(attente)
    if r.status_code != 200:
        raise RuntimeError(f"ElevenLabs {r.status_code} : {r.text[:200]}")
    rep = r.json()
    if infos is not None:                                             # SuperVeille a besoin de la langue (eng -> en)
        code = (rep.get("language_code") or "").lower()
        infos["langue"] = {"eng": "en", "fra": "fr", "spa": "es", "por": "pt", "deu": "de", "ita": "it"}.get(code, code[:2])
    words = []
    for w in rep["words"]:
        t = w["text"].strip()
        if w.get("type") != "word" or not t: continue
        if not any(c.isalnum() for c in t):                          # « ? » renvoyé seul = sous-titre « ? » à l'écran
            if words: words[-1]["text"] = (words[-1]["text"].rstrip(",") if t[:1] in ".!?" else words[-1]["text"]) + t   # -> collé au mot d'avant (0 -> « Oh. »)
            continue
        words.append({"text": t, "start": round(w["start"], 3), "end": round(w["end"], 3)})
    return words


def whisper(src, debut=None, fin=None, langue="fr", modele="small", **opts):
    from faster_whisper import WhisperModel
    raw = subprocess.check_output(["ffmpeg", "-v", "error", *_extrait(src, debut, fin), "-f", "f32le", "-"])
    segs, _ = WhisperModel(modele, compute_type="int8").transcribe(np.frombuffer(raw, np.float32), language=langue,
                                                                   word_timestamps=True, **opts)
    return [{"text": w.word.strip(), "start": round(float(w.start), 3), "end": round(float(w.end), 3)} for s in segs for w in s.words]


# (crédits vides de 13h26 à 20h28 sans que l’utilisateur le sache, 3 reels publiés sur Whisper) : un refus d'ElevenLabs
# (quota, clé) écrit ALERTE (bandeau rouge de SuperMonteur) et sonne sur son iPhone (ntfy, 1 fois par 3 h max).
# Une transcription ElevenLabs réussie efface l'alerte. Une panne de ffmpeg (vidéo sans son) n'est pas un refus.
ALERTE = os.path.expanduser("~/.claude/skills/supermonteur/.alerte-elevenlabs.json")


def _alerter(e):
    import json
    texte = str(e)
    if "quota" in texte: raison = "plus de crédit"
    elif "pas de clé" in texte: return  # pas de clé = la personne monte sur son Mac, ce n'est pas une panne
    elif "clé" in texte or " 401" in texte: raison = "clé refusée"
    else: return
    vieux = {}
    try: vieux = json.load(open(ALERTE))
    except Exception: pass
    a = {"raison": raison, "depuis": vieux.get("depuis") or time.strftime("%d/%m à %Hh%M"), "detail": texte[:200],
         "sonne": vieux.get("sonne", 0)}
    if time.time() - a["sonne"] > 3 * 3600:
        topic = __import__("cle").lire("ntfy-topic")
        if topic:
            r = subprocess.run(["curl", "-s", "-m", "10", "-o", "/dev/null", "-w", "%{http_code}",
                                "-H", "Title: ElevenLabs : " + raison, "-H", "Tags: warning", "-H", "Priority: high",
                                "-d", "Tes montages passent sur le Mac (plus lent, plus de fautes). Recharge : elevenlabs.io/app/subscription",
                                "https://ntfy.sh/" + topic], capture_output=True, text=True)
            if r.stdout.strip() == "200": a["sonne"] = time.time()
    json.dump(a, open(ALERTE, "w"), ensure_ascii=False)


class SansElevenLabs(RuntimeError):
    pass


# Whisper du Mac = 20 fois plus lent et dérush moins juste (RUSH : une phrase
# entière sautée). ElevenLabs refuse = le MONTAGE s'arrête (SansElevenLabs) au lieu de passer sur Whisper.
# secours=True = Whisper permis (SuperCarrousel, qui n'est pas un montage). mac=True = Whisper forcé, à la main seulement.
def transcrire(src, debut=None, fin=None, langue="fr", modele="small", mac=False, secours=False, **opts):
    """-> (mots, moteur). opts = options Whisper (ex. condition_on_previous_text=False), secours seulement."""
    if not mac:
        try:
            mots = elevenlabs(src, debut, fin, langue)
            if os.path.exists(ALERTE): os.remove(ALERTE)
            return mots, "ElevenLabs"
        except Exception as e:
            try: _alerter(e)
            except Exception: pass
            if not secours and "pas de clé" not in str(e):
                # une coupure réseau n'est PAS un manque de crédit (RUSH, partage iPhone sans IPv4)
                reseau = any(m in str(e) for m in ("Connection aborted", "Network is unreachable", "Max retries", "Failed to establish", "timed out", "Name or service", "nodename"))
                if reseau:
                    raise SansElevenLabs("ElevenLabs injoignable : internet coupé ou partage iPhone instable. Change de wifi puis clique « Monter le reel »")
                raison = "plus de crédit" if "quota" in str(e) else str(e)[:160]
                raise SansElevenLabs(f"ElevenLabs : {raison}. Ajoute du crédit sur elevenlabs.io/app/subscription (ou retire ta clé pour monter sur le Mac), puis clique « Monter le reel »")
            print(f"ElevenLabs indisponible ({e}) -> secours Whisper du Mac", file=sys.stderr)
    return whisper(src, debut, fin, langue, modele, **opts), "Mac (Whisper)"


def segments(mots, blanc=0.6):
    """mots -> phrases [{debut, fin, texte}] (coupe sur . ! ? ou un blanc >= 0,6 s). Pour ceux qui lisaient les
    segments de Whisper (SuperVeille, Tuto vers agent)."""
    out, cur = [], []
    for i, m in enumerate(mots):
        if cur and m["start"] - cur[-1]["end"] >= blanc:
            out.append(cur); cur = []
        cur.append(m)
        if m["text"][-1:] in ".!?":
            out.append(cur); cur = []
    if cur: out.append(cur)
    return [{"debut": round(c[0]["start"], 1), "fin": round(c[-1]["end"], 1), "texte": " ".join(x["text"] for x in c)} for c in out]

