"""SuperMonteur : la partie machine derrière l'écran. Ne réécrit PAS le moteur : il enchaîne les scripts du
skill supermonteur (transcription, dérush, plan.json, monte.sh) et tient à jour etat.json, que la page lit.

    python3 monter.py regarder <dossier du reel>    écran 0 : transcription + devine_format -> style conseillé
    python3 monter.py monter   <dossier du reel>    « Monter le reel » : dérush + plan.json + monte.sh -> versions/v1.mp4
    python3 monter.py suite    <dossier du reel>    après le Derush Lab, si le monter.py qui attendait est mort
    python3 monter.py remonter <dossier du reel>    après les retours corrigés par Claude dans plan.json -> version N+1

Un seul montage à la fois sur le Mac (8 Go) : on attend qu'aucun autre rendu HyperFrames ne tourne.
"""
import datetime, json, os, re, shutil, subprocess, sys, threading, time, unicodedata
try:
    import fcntl
except ImportError:   # Windows : même verrou avec msvcrt (1 octet en tête de fichier)
    import msvcrt
    class fcntl:
        LOCK_EX, LOCK_NB = 2, 4
        @staticmethod
        def flock(f, op):
            f.seek(0)
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1); return
                except OSError:
                    if op & 4: raise BlockingIOError
                    time.sleep(0.5)

APP = os.path.dirname(os.path.abspath(__file__))
SK = os.path.expanduser("~/.claude/skills/supermonteur")
S = os.path.join(SK, "scripts")
ENV = dict(os.environ, PATH=os.pathsep.join([os.path.expanduser("~/.local/bin"), os.path.expanduser("~/.local/node/bin"), os.environ.get("PATH", "")]), PYTHONUTF8="1")
os.environ["PATH"] = ENV["PATH"]   # a_du_son lançait ffprobe sans ENV, tout rush plantait quand le serveur démarre sans PATH
sys.path.insert(0, APP)
import da as DA
import reglages_apps

STYLES = ["Dynamique", "Minimaliste", "Comparatif", "Interview", "Inspiration"]
# recette de devine_format.py -> un des 4 styles de base (devine-format.md, tableau 4 ; : « Autre » devient Inspiration,
# qu'on ne conseille pas : il faut un reel à reprendre, donc voix off / green screen / B-roll texte -> Dynamique)
RECETTE = {"face-cam": "Dynamique", "raw": "Minimaliste", "montage-viral": "Comparatif", "a-plusieurs": "Interview",
           "podcast": "Interview", "voix-off": "Dynamique", "green-screen": "Dynamique", "broll-texte": "Dynamique"}


def lire(p, d=None):
    try:
        return json.load(open(p))
    except Exception:
        return d


def ecrire(p, o):
    t = p + ".tmp"
    json.dump(o, open(t, "w"), ensure_ascii=False, indent=1)
    os.replace(t, p)


def etat(D, **k):
    e = lire(os.path.join(D, "etat.json"), {})
    e.update(k)
    ecrire(os.path.join(D, "etat.json"), e)
    return e


def run(D, cmd, log):
    with open(os.path.join(D, log), "w") as f:
        r = subprocess.run(cmd, cwd=D, env=ENV, stdout=f, stderr=subprocess.STDOUT)
    if r.returncode:
        fin = open(os.path.join(D, log)).read().strip().splitlines()[-6:]
        if r.returncode == 3 and fin and fin[-1].startswith("ElevenLabs"):   # montage bloqué sans ElevenLabs
            raise RuntimeError(fin[-1])
        if any(re.search(r"Error|Traceback|File \"", l) for l in fin):
            raise RuntimeError(f"Le montage a planté ({os.path.basename(cmd[1]) if len(cmd) > 1 else cmd[0]}). Réessaie, ou écris « répare mon montage » "
                               f"dans Claude : le détail est dans {log}, dans le dossier du reel.")
        raise RuntimeError(f"{os.path.basename(cmd[1]) if len(cmd) > 1 else cmd[0]} : " + " / ".join(fin))


def duree(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]).strip() or 0)


def norm(t):
    t = unicodedata.normalize("NFD", t.lower())
    return re.sub(r"[^a-z0-9' ]", "", "".join(c for c in t if unicodedata.category(c) != "Mn")).strip()


def phrases(words):
    """[(i0, i1)] : indices des mots de chaque phrase (fin = . ! ? …)."""
    P, i0 = [], 0
    for i, w in enumerate(words):
        if re.search(r"[.!?…]\s*$", w["text"].strip()):
            P.append((i0, i))
            i0 = i + 1
    if i0 < len(words): P.append((i0, len(words) - 1))
    return P


# ---------------------------------------------------------------------------------------------------- écran 0 : regarder
def a_du_son(p):
    return bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", p],
                               capture_output=True, text=True).stdout.strip())


def regarder(D):
    """une panne ici laissait l'écran sur « Je regarde ta vidéo… » pour toujours : elle s'affiche maintenant."""
    try:
        _regarder(D)
    except Exception as x:
        etat(D, statut="erreur", etape="", erreur=str(x)[:600])
        log_erreur(f"SuperMonteur {os.path.basename(D)} : regarder bloqué : {str(x)[:200]}")
        raise


def _choix(D):
    """Un montage déjà lancé (par l'API pendant l'analyse) garde son statut : l'analyse ajoute seulement son conseil,
    sinon l'écran repasse en « choix » et un 2e montage part pour rien."""
    e = lire(os.path.join(D, "etat.json"), {}) or {}
    return {} if e.get("statut") in ("montage", "retours", "correction") or e.get("style") else {"statut": "choix", "etape": ""}


def _regarder(D):
    e = lire(os.path.join(D, "etat.json"), {})
    rush = e["rush"]
    etat(D, statut="regarde", etape="Je regarde ta vidéo…")
    if not a_du_son(rush):   # B-roll muet = B-roll + texte (la transcription plantait et l'écran restait bloqué)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{duree(rush) / 3:.2f}", "-i", rush, "-frames:v", "1",
                        "-vf", "scale=540:-2", os.path.join(D, "apercu.jpg")], env=ENV)
        return etat(D, **_choix(D), conseil="Inspiration", muet=True, duree_rush=round(duree(rush), 1),
                    pourquoi="vidéo sans voix : B-roll + texte, colle le reel à reprendre")
    d = duree(rush)
    # une image du rush pour les aperçus des 5 styles (vraie image, pas un dessin)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{d / 3:.2f}", "-i", rush, "-frames:v", "1",
                    "-vf", "scale=540:-2", os.path.join(D, "apercu.jpg")], env=ENV)
    if not os.path.exists(os.path.join(D, "words.rush.json")):
        run(D, ["python3", os.path.join(S, "transcribe.py"), rush, "words.rush.json"], "transcribe.log")
    conseil, pourquoi = "Dynamique", "toi seul face caméra"
    try:
        run(D, ["python3", os.path.join(S, "devine_format.py"), rush, "--words", "words.rush.json", "--out", "."], "devine.log")
        dv = lire(os.path.join(D, "devine.json"), {})
        p = (dv.get("propositions") or [{}])[0]
        conseil = RECETTE.get(p.get("recette"), "Dynamique")
        pourquoi = ", ".join(p.get("pourquoi", [])) or pourquoi
    except Exception as x:
        pourquoi = f"devine_format indisponible ({x})"
    W = (lire(os.path.join(D, "words.rush.json"), {}) or {}).get("words", [])
    P = phrases(W)
    # une question posée en 1re phrase, vidéo courte = FAQ = Minimaliste (devine-format.md : « FAQ = Minimaliste »)
    if conseil == "Dynamique" and P and W[P[0][1]]["text"].strip().endswith("?") and d < 90:
        conseil, pourquoi = "Minimaliste", "tu poses une question au début : format FAQ"
    # Minimaliste par défaut, toujours.
    # Le reste (images, cartons, zooms…) se demande dans Cut Notes ou au studio, jamais d'office.
    conseil, pourquoi = "Minimaliste", "par défaut : toi + sous-titres ; demande le reste dans Cut Notes"
    etat(D, **_choix(D), conseil=conseil, pourquoi=pourquoi, duree_rush=round(d, 1))
    preparer_prises(D)


def cle_mots(D):
    import hashlib
    return hashlib.sha1(open(os.path.join(D, "words.rush.json"), "rb").read()).hexdigest()


def mots_verifies(D, rush):
    """Une seule fois par reel : passages mal calés retranscrits seuls (recaler). -> les mots du rush."""
    W = lire(os.path.join(D, "words.rush.json"))["words"]
    if not os.path.exists(os.path.join(D, "words.rush.brut.json")):
        shutil.copy2(os.path.join(D, "words.rush.json"), os.path.join(D, "words.rush.brut.json"))
        W, n = recaler(D, rush, W)
        if n: ecrire(os.path.join(D, "words.rush.json"), dict(lire(os.path.join(D, "words.rush.json")), words=W))
    return W


def preparer_prises(D):
    """(accélérer, RUSH) : pendant que l’utilisateur choisit son style à l'écran 0, les mots sont vérifiés et Claude choisit les
    prises (~17 s au calme, 40 s Mac chargé) : rien de cela ne dépend du style. « Monter le reel » reprend drop.prepare.json
    (même words.rush.json) ou attend la fin de ce travail (verrou), jamais en double. Une panne ici ne bloque rien."""
    with open(os.path.join(D, ".prises.lock"), "w") as v:
        fcntl.flock(v, fcntl.LOCK_EX)
        try:
            W = mots_verifies(D, lire(os.path.join(D, "etat.json"), {})["rush"])
            ecrire(os.path.join(D, "drop.prepare.json"), {"cle": cle_mots(D), "drop": _p if (_p := prises_par_claude(D, W)) is not None else drop_auto(W)})
        except Exception as x:
            log_erreur(f"SuperMonteur {os.path.basename(D)} : prises pas préparées à l'écran 0 : {str(x)[:200]}")


# ------------------------------------------------------------------------------------------------- le dérush automatique
# (RUSH, Claude à sa limite : le secours gardait la version anglaise lue de la référence et 20 prises ratées -> 2 min
# de reel, 3 mots coupés) : mots-outils qui disent la langue d'un morceau
MOTS_EN = set("the you your is are it it's will of to and a an that this if so in into which be gonna don't make sure type".split())
MOTS_FR = set("tu te ta ton le la les de des du que qui et si ça ce c'est est une un en pour à il je mon ma va vas t'as".split())


# (studio Super, « Pas le temps de filmer » : « en fait, faut Faut leur proposer » gardé, ni Claude ni le secours ne
# voyaient le mot doublé) : un mot dit deux fois de suite (même mot, moins de 1,5 s entre les deux) = bégaiement, le 1er saute.
# Jamais pour les doublons qui se disent en français (« nous nous », « vous vous », « très très », « non non »…).
DOUBLES_OK = set("nous vous très tres non oui si ha haha bla hop allez vite trop beaucoup".split())


def mots_doubles(words, drop):
    deja = {i for a, b in (drop or []) for i in range(a, b + 1)}
    res = []
    for i in range(len(words) - 1):
        x, y = norm(words[i]["text"]), norm(words[i + 1]["text"])
        if not x or x != y or x in DOUBLES_OK or i in deja or i + 1 in deja: continue
        if words[i + 1]["start"] - words[i]["end"] < 1.5: res.append([i, i])
    return res


def drop_auto(words):
    """Secours quand Claude ne répond pas (limite d'usage) : garder la dernière prise réussie de chaque idée, comme Claude.
    Testé sur RUSH, RUSH, RUSH, RUSH : jamais un mot jeté que Claude garde.
    Coupe toujours sur une fin de phrase (jamais au milieu, règle )."""
    import difflib
    P, F = phrases(words), fragments(words)
    mots = lambda a, b: [x for x in (norm(words[i]["text"]) for i in range(a, b + 1)) if x]
    morts = set()
    # SKILL étape 3 : une phrase reprise juste après (mêmes 3 premiers mots) = l'ancienne saute
    for k, (a, b) in enumerate(P):
        tete = " ".join(norm(words[i]["text"]) for i in range(a, min(a + 3, b + 1)))
        if len(tete.split()) < 3: continue
        for a2, b2 in P[k + 1:k + 4]:
            if " ".join(norm(words[i]["text"]) for i in range(a2, min(a2 + 3, b2 + 1))) == tete:
                morts |= set(range(a, b + 1))
                break
    # Un morceau dans l'autre langue que le reel (version anglaise de la référence lue) saute
    lg = lambda a, b: (sum(x in MOTS_EN for x in mots(a, b)), sum(x in MOTS_FR for x in mots(a, b)))
    tot = [sum(x) for x in zip(*(lg(a, b) for a, b in F))] or [0, 0]
    autre = 0 if tot[1] >= tot[0] else 1   # langue minoritaire (0 = anglais)
    for a, b in F:
        L = lg(a, b)
        if L[autre] >= 2 and L[autre] > L[1 - autre]: morts |= set(range(a, b + 1))
    # Dernière prise de chaque idée. Un morceau repris dans les 8 morceaux / 90 s suivants saute :
    # même 1er mot et 60 % des mots dans l'ordre (« or ce que j'observe… » puis « Or de ce que j'observe… »), ou début de prise
    # court (10 mots max) pas fini (sans . ? !) qui repart pareil (« Si tu mets /flash, »), ou morceau contenu en entier dans un
    # suivant. Sinon, une phrase de 4 mots ou plus reprise dans un morceau suivant saute seule (« Autres codes. Et je t'envoie… »).
    G = [(a, b) for a, b in F if not all(i in morts for i in range(a, b + 1))]
    fini = lambda i: words[i]["text"].rstrip(" »\"'")[-1:] in ".?!"
    dans = lambda p, q: len(p) <= len(q) and any(q[j:j + len(p)] == p for j in range(len(q) - len(p) + 1))
    for k, (a, b) in enumerate(G):
        p = mots(a, b)
        if len(p) < 2: continue
        suite = [(c, d) for c, d in G[k + 1:k + 9] if words[c]["start"] - words[b]["end"] <= 90]
        for c, d in suite:
            q = mots(c, d)
            if not q: continue
            debut2 = len(q) >= 2 and p[0] == q[0] and q[1].startswith(p[1])
            if ((p[0] == q[0] and difflib.SequenceMatcher(None, p, q[:len(p)]).ratio() >= .6)
                    or (debut2 and not fini(b) and len(p) <= 10) or (len(p) >= 3 and dans(p, q))):
                morts |= set(range(a, b + 1))
                break
        else:
            for pa, pb in P:
                ph = mots(pa, pb)
                ph = ph[1:] if ph and ph[0] in {"et", "mais", "donc", "alors", "or", "puis"} else ph   # « Et je t'envoie… »
                if pa >= a and pb <= b and len(ph) >= 4 and any(dans(ph, mots(c, d)) for c, d in suite):
                    morts |= set(range(pa, pb + 1))
    drop = [[i, i] for i in sorted(morts)]
    # (RUSH : Claude à sa limite d'usage -> ce repli, v1 bloquée par le Gardien « Micro-coupes » (0,47 et 0,2 s) et
    # « flash ») : comme après le choix de Claude, une prise abandonnée encore gardée saute (reprises_restantes)
    F = [(a, b) for a, b in F if not all(i in morts for i in range(a, b + 1))]
    drop += [[i, i] for i in sorted(reprises_restantes(words, F)) if i not in morts]
    morts = {i for a, b in drop for i in range(a, b + 1)}
    runs, r = [], []   # morceaux gardés = mots gardés qui se suivent dans le rush sans blanc de plus de 0,5 s
    for i in (k for k in range(len(words)) if k not in morts):
        if r and (i != r[-1] + 1 or words[i]["start"] - words[r[-1]]["end"] > .5): runs.append(r); r = []
        r.append(i)
    runs += [r] if r else []
    # un morceau isolé plus court que 0,6 s (« Oui. », mesure du Gardien) saute, et un morceau de moins de 2 s qui n'est pas
    # une phrase entière (début de phrase, fin sur . ? ! … : ,) aussi : règle « Plans ≥ 2 s » du Gardien (phrase entière)
    fin = lambda i: words[i]["text"].rstrip(" »\"'")[-1:] in ".?!…:,"
    if len(runs) > 1:
        for x in runs:
            d = words[x[-1]]["end"] - words[x[0]]["start"]
            entiere = (x[0] == 0 or fin(x[0] - 1) or x[0] - 1 in morts) and fin(x[-1])
            # (seul entre 2 pauses, 0,42 s, jeté = phrase amputée « …au hasard. si tu postes ») :
            # un morceau court qui finit par une virgule après une phrase finie, suivi d'un morceau en minuscule, est le DÉBUT
            # de la phrase suivante (« Forcément, », « Bref, », « Donc, ») : il est gardé.
            suite = x[-1] + 1 < len(words) and words[x[-1]]["text"].rstrip(" »\"'").endswith(",") \
                and words[x[-1] + 1]["text"][:1].islower() and (x[0] == 0 or fin(x[0] - 1))
            if suite: continue
            if d < 0.6 or (d < 2 and not entiere): drop.append([x[0], x[-1]])
    # Chaque « euh / heu / hum » seul saute
    gardes = {i for a, b in drop for i in range(a, b + 1)}
    drop += [[i, i] for i, w in enumerate(words) if i not in gardes and norm(w["text"]) in {"euh", "heu", "hum", "euhm", "bah"}]
    return sorted(drop)


def suspect(words, i):
    """Mot mal calé par la transcription du rush entier : il dure plus d'1 s, ou une pause d'1 s le suit en pleine phrase."""
    w, t = words[i], words[i]["text"].strip()
    if not re.search(r"\w", t): return False
    pause = words[i + 1]["start"] - w["end"] if i + 1 < len(words) else 0
    return w["end"] - w["start"] > 1.0 or (pause > 1.0 and not re.search(r"[.!?…,;:]\s*$", t))


def recaler(D, rush, words):
    """(RUSH : « la » de 1,85 s cachait une 2e prise entière, « portes » fantôme après une pause d'1,5 s) : chaque
    passage suspect est retranscrit seul (3 mots de chaque côté, fenêtres fusionnées). Sur 4 s de son, les mots tombent juste."""
    from concurrent.futures import ThreadPoolExecutor
    F = []
    def blanc(k):   # silence entre words[k-1] et words[k]
        return 9 if k <= 0 or k >= len(words) else words[k]["start"] - words[k - 1]["end"]
    for i in (k for k in range(len(words)) if suspect(words, k)):
        a, b = max(0, i - 3), min(len(words) - 1, i + 3)
        for _ in range(6):   # bords posés dans un vrai blanc, jamais au milieu d'un mot voisin (« parce Parce »)
            if blanc(a) >= .15: break
            a -= 1
        for _ in range(6):
            if blanc(b + 1) >= .15: break
            b += 1
        a, b = max(0, a), min(len(words) - 1, b)
        if F and a <= F[-1][1] + 1: F[-1][1] = max(F[-1][1], b)
        else: F.append([a, b])
    if not F: return words, 0

    def un(f):
        a, b = f
        t0 = max(0, (words[a - 1]["end"] + words[a]["start"]) / 2 if a else words[a]["start"] - .05)
        t1 = (words[b]["end"] + words[b + 1]["start"]) / 2 if b + 1 < len(words) else words[b]["end"] + .3
        wav = os.path.join(D, f"_recale_{a}.wav")
        js = wav[:-4] + ".json"
        try:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}", "-i", rush, "-vn", "-ac", "1",
                            "-ar", "16000", wav], env=ENV, check=True)
            subprocess.run(["python3", os.path.join(S, "transcribe.py"), wav, js], env=ENV, capture_output=True, timeout=180)
            new = [{"text": x["text"], "start": round(x["start"] + t0, 3), "end": round(x["end"] + t0, 3)}
                   for x in (lire(js, {}) or {}).get("words", [])]
        except Exception:
            new = []
        finally:
            for p in (wav, js):
                if os.path.exists(p): os.remove(p)
        if len(new) < .3 * (b - a + 1): return None   # retranscription ratée = on garde l'ancienne
        # la fin de phrase compte pour le dérush (il ne coupe qu'après . , ! ?) : une phrase qui repart en majuscule après un
        # blanc prend un point, et la ponctuation du dernier mot d'avant est gardée
        for k in range(len(new) - 1):
            if not re.search(r"[.!?…,;:]$", new[k]["text"]) and new[k + 1]["start"] - new[k]["end"] > .3 and new[k + 1]["text"][:1].isupper():
                new[k]["text"] += "."
        p = re.search(r"[.!?…,;:]+$", words[b]["text"].strip())
        if p and not re.search(r"[.!?…,;:]$", new[-1]["text"]): new[-1]["text"] += p.group()
        return new

    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(un, F))
    out, k, n = [], 0, 0
    for (a, b), new in zip(F, res):
        out += words[k:a] + (new or words[a:b + 1])
        k, n = b + 1, n + bool(new)
    return out + words[k:], n


def fragments(words):
    """Morceaux de parole séparés par plus de 0,5 s de silence (une prise, ou un bout de prise)."""
    F, a = [], 0
    for i in range(1, len(words) + 1):
        if i == len(words) or words[i]["start"] - words[i - 1]["end"] > .5:
            F.append((a, i - 1))
            a = i
    return F


def reprises_restantes(words, gardes):
    """(RUSH, vu en réécoutant clip.mp4) : Claude gardait encore une prise abandonnée juste avant sa reprise.
    A : « Mais le 2e coach lui aussi il a eu un prospect. » puis « Mais le 2e coach lui aussi il a eu un prospect en appel… »
        = le 1er morceau est le début du suivant -> tout le 1er saute.
    B : « …avec ses enfants et que même les médecins. » puis « que même les médecins lui disent… »
        = la fin du 1er (4 mots ou plus) = le début du suivant -> cette fin saute.
    Mots comparés sans ponctuation ni majuscules. -> indices de mots à retirer."""
    def mots(a, b): return [norm(words[i]["text"]) for i in range(a, b + 1)]
    out = set()
    for (a, b0), (c, d) in zip(gardes, gardes[1:]):
        # un « euh » en fin de morceau ne cache pas une reprise : comparé sans lui, et il saute avec la reprise
        b = b0
        while b > a and norm(words[b]["text"]) in {"euh", "heu", "hum", "euhm", "bah"}: b -= 1
        p, q = mots(a, b), mots(c, d)
        # Ex. : « En sep... » puis « En septembre, des chercheurs… » = mot coupé net, repris juste après -> tout le 1er saute
        if words[b]["text"].strip().endswith(("...", "…", "-")) and len(p) <= len(q) and p[:-1] == q[:len(p) - 1] and q[len(p) - 1].startswith(p[-1]):
            out |= set(range(a, b + 1))
            continue
        # (puis « mais si ta stratégie est
        # mauvaise… ») : morceau coupé net, repris au milieu -> la fin depuis le dernier « mais si » (2 mots = le début du suivant) saute
        if words[b]["text"].strip().endswith(("...", "…", "-")) and len(q) >= 2:
            j = next((j for j in range(len(p) - 2, 0, -1) if p[j:j + 2] == q[:2]), None)
            if j is not None:
                out |= set(range(a + j, b + 1))
                continue
        if 3 <= len(p) < len(q) and q[:len(p)] == p:
            out |= set(range(a, b0 + 1))
            continue
        for k in range(min(len(p) - 1, len(q)), 3, -1):   # 4 mots mini : « …vers le premier coach. Le premier coach le prend » est voulu
            if p[-k:] == q[:k]:
                out |= set(range(b - k + 1, b0 + 1))
                break
    return out


def prises_par_claude(D, words):
    """(RUSH : 13 min, ~40 reprises, drop_auto gardait des bouts ratés -> Gardien bloquant 2 fois) : Claude (Sonnet)
    lit les morceaux numérotés et garde la dernière prise réussie de chaque idée, comme au dérush à la main. None = repli drop_auto."""
    F = fragments(words)
    if len(F) < 3: return None
    liste = "\n".join(f"{n}. {texte(words, a, b)}" for n, (a, b) in enumerate(F, 1))
    prompt = ("l’utilisateur a filmé un reel face caméra en refaisant ses phrases plusieurs fois. Voici sa transcription, coupée en morceaux "
              f"numérotés, dans l'ordre du tournage :\n{liste}\n\nChoisis les morceaux à GARDER pour la vidéo finale :\n"
              "- pour chaque idée, garde la DERNIÈRE prise complète et fluide, jamais une prise abandonnée (qui finit par « ... », "
              "coupée, bafouillée ou reprise juste après) ;\n"
              "- tu peux enchaîner 2 ou 3 morceaux voisins quand une phrase réussie est coupée par une pause "
              "(ex. « c'est là qu » + « on lui annonce le prix… ») ;\n"
              "- garde toutes les idées de la vidéo, dans l'ordre, et chaque phrase une seule fois ;\n"
              "- un mot d'enchaînement seul (« Forcément, », « Donc, », « Bref, ») qui ouvre la phrase suivante en fait partie : garde-le ;\n"
              "- après l'appel à l'action final (abonne-toi…), enlève « merci » et ce qui suit.\n"
              "Réponds SEULEMENT par les numéros gardés, dans l'ordre, séparés par des virgules. Rien d'autre.")
    try:
        sys.path.insert(0, os.path.dirname(APP))
        import ouvrier_claude
        ok, sortie = ouvrier_claude.lancer(prompt, D, ["Read"], delai=300, modele="sonnet")
    except Exception:
        return None
    lignes = [l for l in (sortie or "").strip().splitlines() if re.fullmatch(r"[\d,\s]+", l.strip())] if ok else []
    nums = sorted({int(x) for x in re.findall(r"\d+", lignes[-1])} & set(range(1, len(F) + 1))) if lignes else []
    if not nums: return None
    garde = {i for n in nums for i in range(F[n - 1][0], F[n - 1][1] + 1)}
    # un morceau jeté par Claude mais gardé par le calcul (drop_auto), dont le texte n'est redit nulle part dans ce qui est
    # gardé, est une idée perdue (souvent l'accroche), pas une reprise : il revient.
    try:
        mort_auto = {i for x, y in drop_auto(words) for i in range(x, y + 1)}
        tri = lambda ids: {tuple(norm(words[i]["text"]) for i in ids[k:k + 3]) for k in range(max(0, len(ids) - 2))}
        for a, b in F:
            ids = list(range(a, b + 1))
            if len(ids) < 4 or any(i in garde for i in ids) or any(i in mort_auto for i in ids): continue
            mien = tri(ids)
            if mien and len(mien & tri(sorted(garde))) / len(mien) < 0.5: garde |= set(ids)
    except Exception:
        pass
    garde -= reprises_restantes(words, [F[n - 1] for n in nums])
    # (seul entre 2 pauses, jeté par Sonnet = « …au hasard. si tu postes au hasard ») : un morceau
    # de 1 à 3 mots qui finit par une virgule, coincé entre une phrase gardée finie et un morceau gardé en minuscule, ouvre la
    # phrase suivante : il revient.
    for a, b in F:
        if a in garde or b - a > 2 or b + 1 >= len(words) or a == 0: continue
        if (words[b]["text"].rstrip(" »\"'").endswith(",") and words[b + 1]["text"][:1].islower() and b + 1 in garde
                and a - 1 in garde and words[a - 1]["text"].rstrip(" »\"'")[-1:] in ".?!…"):
            garde |= set(range(a, b + 1))
    drop, a = [], None
    for i in range(len(words) + 1):
        if i < len(words) and i not in garde:
            a = i if a is None else a
        elif a is not None:
            drop.append([a, i - 1])
            a = None
    # les « euh » seuls sautent aussi dans les prises gardées
    drop += [[i, i] for i in sorted(garde) if norm(words[i]["text"]) in {"euh", "heu", "hum", "euhm", "bah"}]
    return sorted(drop)


def titre_auto(words):
    """Titre = 1re phrase (la question du hook), 2 lignes équilibrées, sans , . : (build.mjs les retire de toute façon)."""
    P = phrases(words)
    if not P: return None
    # (juge Super 1.7 : « SALUT À TOUS AUJOURD 'HUI JE VOUS ») : une phrase de salut n'est pas un titre, on prend la suivante
    # salut seul (« Salut à tous. ») = phrase suivante ; salut + virgule (« Salut à tous, aujourd'hui… ») = on retire le salut
    salut = lambda ab: re.match(r"(salut|bonjour|hello|coucou|hey|yo)\b", words[ab[0]]["text"].strip().lower())
    a, b = P[0]
    for x in P[:3]:
        a, b = x
        if not salut(x): break
        v = next((i for i in range(a, b) if words[i]["text"].strip()[-1:] == ","), None)
        if v is not None and b - v >= 4:
            a = v + 1
            break
    brut = []
    for i in range(a, b + 1):   # « aujourd » + « 'hui » (Whisper) = un seul mot
        t = words[i]["text"].strip()
        if brut and t[:1] in "'’": brut[-1] += t
        elif t: brut.append(t)
    # « Aujourd'hui je vous montre l'erreur qui… » -> « L'erreur qui… » : l'annonce n'est pas le titre, la promesse l'est
    ann = re.match(r"((aujourd['’]hui|dans cette vidéo)\W+)?(je|on) (vais |va )?(vous|te) (montre|montrer|explique|expliquer|dis|dire|donne|donner|partage|partager)\b\W*",
                   " ".join(brut).lower())
    if ann and len(" ".join(brut)) - ann.end() >= 12:
        n = len(" ".join(brut)[:ann.end()].split())
        brut = brut[n:]
    mots = [re.sub(r"[,.:;…?!]", "", m) for m in brut]
    mots = [m for m in mots if m]
    q = words[b]["text"].strip().endswith("?") and len(mots) <= 9
    if len(mots) > 9:   # trop long : coupe à une virgule, sinon avant « mais / et / car / parce / donc / alors »
        virg = [k + 1 for k, m in enumerate(brut[:9]) if m[-1:] in ",;:" and k >= 2]
        liens = [k for k, m in enumerate(mots[:10]) if k >= 3 and m.lower() in ("mais", "et", "car", "parce", "donc", "alors", "sauf")]
        if virg or liens:
            mots = mots[:virg[-1]] if virg else mots[:liens[0]]
        else:   # sinon le plus de mots qui tiennent en 2 lignes (48 signes), sans finir sur un petit mot (« votre », « de »…)
            k = 0
            while k < len(mots) and len(" ".join(mots[:k + 1])) <= 48: k += 1
            faibles = {"le", "la", "les", "l", "un", "une", "des", "de", "du", "d", "à", "au", "aux", "et", "ou", "qui", "que", "qu",
                       "ton", "ta", "tes", "votre", "vos", "mon", "ma", "mes", "son", "sa", "ses", "ce", "cette", "ces", "en", "pour", "sur", "dans", "avec",
                       # (chrono-test : titre « …LE TEMPS DE SE ») : un pronom collé au verbe qui suit ne finit jamais un titre
                       "se", "s", "me", "m", "te", "t", "ne", "n", "y", "je", "j", "tu", "il", "ils", "elle", "elles", "on", "nous", "vous", "lui", "leur", "est", "sont", "a", "ont", "comme"}
            while k > 3 and mots[k - 1].lower().strip("'’") in faibles: k -= 1
            mots = mots[:max(k, 3)]
    if mots: mots[0] = mots[0][:1].upper() + mots[0][1:]
    best, cut = 9e9, 1
    for c in range(1, len(mots)):
        g = abs(len(" ".join(mots[:c])) - len(" ".join(mots[c:])))
        if g < best: best, cut = g, c
    l1, l2 = " ".join(mots[:cut]), " ".join(mots[cut:])
    return {"l1": l1, "l2": l2 + (" ?" if q else "")}


def musique_auto(D, rid):
    """Dossier music_reels seulement (MUSIQUE ) : jamais utilisées d'abord, jamais une des 3 derniers reels, tirage propre au reel."""
    out = subprocess.run(["python3", os.path.join(S, "musiques.py")], capture_output=True, text=True, env=ENV).stdout
    dossier = None
    try:
        sys.path.insert(0, S)
        import reglages
        dossier = reglages.config().get("music_reels") or reglages.config().get("music_epidemic")
    except Exception:
        pass
    L = [l for l in out.splitlines() if l.strip()]
    # plus de découpe à la colonne 39 (un nom de reel long y collait « 0047-xxx) » devant le morceau -> mix.py planté)
    # music_reels = 100 MUSIQUES, rangé en sous-dossiers par ambiance -> chemins « sous-dossier/fichier »
    fics = sorted([os.path.relpath(os.path.join(r, f), dossier) for r, _, fs in os.walk(dossier) for f in fs if not f.startswith(".")],
                  key=len, reverse=True) if dossier and os.path.isdir(dossier) else []
    nom = lambda l: next((f for f in fics if l.endswith(" " + f)), None)
    neuves = [nom(l) for l in L if l.startswith("jamais utilisée") and nom(l)]
    vieilles = [nom(l) for l in L if l.startswith("utilisée le") and nom(l)]
    pool = neuves or vieilles
    if not pool or not dossier: raise RuntimeError("pas de musique : mets des musiques dans ~/Documents/Montage/MUSIQUE (music_reels du config.json du skill supermonteur)")
    # « la musique qui correspond le mieux à l'ambiance » : mots du rush contre la fiche d'écoute de chaque morceau, à égalité tirage propre au reel
    fiches = lire(os.path.join(dossier, "musiques-ambiance.json"), {}) or {}
    texte = " ".join(w.get("text", "") for w in (lire(os.path.join(D, "words.rush.json"), {}) or {}).get("words", [])).lower()
    fi = lambda f: fiches.get(os.path.basename(f), {})
    score = lambda f: sum(m.lower() in texte for m in fi(f).get("mots", [])) - 3 * bool(fi(f).get("chant"))
    top = max(map(score, pool))
    pool = [f for f in pool if score(f) == top]
    src = os.path.join(dossier, pool[sum(map(ord, rid)) % len(pool)])
    att = subprocess.run(["python3", os.path.join(S, "attaque.py"), src, "0", "60"], capture_output=True, text=True, env=ENV).stdout
    m = re.search(r"^\s*([\d.]+) s", att, re.M)
    return {"src": src, "from": float(m.group(1)) if m else 0.0,
            "emotion": f"choisie par SuperMonteur dans {os.path.basename(dossier)} (jamais utilisée d'abord, selon l'ambiance du rush), part sur son temps fort (attaque.py)"}


# ------------------------------------------------------------------------------------------------------- le montage
def attendre_le_mac(D, dire=None):
    """Mac 8 Go : un rendu à la fois. Un autre chat rend déjà ? On attend (le dire à l'écran)."""
    dire = dire or (lambda t: etat(D, etape=t))
    verrou = open(os.path.join(APP, ".rendu.lock"), "w")
    while True:
        try:
            autres = subprocess.run(["pgrep", "-f", "hyperframes.*render"], capture_output=True, text=True).stdout.split()
        except FileNotFoundError:   # Windows : pas de pgrep, le verrou de fichier suffit
            autres = []
        if not autres:
            try:
                fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return verrou
            except BlockingIOError:
                pass
        dire("J'attends que l'autre rendu du Mac finisse (un seul à la fois)…")
        time.sleep(10)


MIX_SEUL = ("music", "music_zones", "sfx", "silences", "voice_lufs", "fin_musique")   # clés que seul mix.py lit (le son, pas l'image)


def son_seul(D):
    """(studio Super : « baisse la musique » repassait par 1 min de rendu Chrome) : True si la vidéo rendue qui est dans
    renders/ a été faite avec un plan IDENTIQUE à l'actuel hors son (renders/rendu.plan.json, écrit par monte.sh juste après
    le rendu), et que rien de ce qu'on voit n'a bougé depuis (face cam, sous-titres, DA, B-rolls, polices, cadre, coupes).
    Alors monte.sh garde l'image et refait seulement le son + les 2 Gardiens."""
    R = os.path.join(D, "renders")
    rendus = sorted((os.path.join(R, f) for f in os.listdir(R) if f.endswith(".mp4")), key=os.path.getmtime) if os.path.isdir(R) else []
    avant, plan = lire(os.path.join(R, "rendu.plan.json")), lire(os.path.join(D, "plan.json"))
    if not rendus or not avant or not plan or len(rendus) > 1: return False
    sans = lambda p: {k: v for k, v in p.items() if k not in MIX_SEUL}
    if sans(avant) != sans(plan) or avant == plan: return False
    t = os.path.getmtime(rendus[-1])
    vus = [plan.get("cam", "clip.mp4"), plan.get("words", "words.json"), plan.get("da") or "da-supermonteur.json", "index.html",
           "cadre.json", "cut.segments.json"]
    vus += [os.path.join(dd, f) for dd in ("broll", "fonts") if os.path.isdir(os.path.join(D, dd)) for f in os.listdir(os.path.join(D, dd))]
    return all(not os.path.exists(os.path.join(D, f)) or os.path.getmtime(os.path.join(D, f)) <= t + 1 for f in vus if f)


def monte_sh(D, ici, dire):
    """monte.sh dans le dossier ici : un rendu à la fois sur le Mac. titre + sous-titres seuls = express.py d'abord (~1 min au
    lieu de 6, sans rendu Chrome) ; il sort en code 2 dès que le plan a autre chose (B-roll, mots géants…) -> monte.sh. : seul le son a changé = monte.sh en MIXSEUL (vidéo rendue gardée, ~20 s)."""
    verrou = attendre_le_mac(D, dire)
    try:
        if son_seul(ici):
            dire("Je refais seulement le son : la vidéo reste la même (~20 s)…")
            r = subprocess.run([shutil.which("bash") or "bash", os.path.join(S, "monte.sh"), "."], cwd=ici, env=dict(ENV, MIXSEUL="1"), capture_output=True, text=True)
        else:
            dire("Je monte en express : titre + sous-titres (~1 min)…")
            r = subprocess.run(["python3", os.path.join(S, "express.py"), "."], cwd=ici, env=ENV, capture_output=True, text=True)
        if r.returncode == 2:
            dire("Je monte : composition, Gardien, rendu, son (~1 min 30)…")
            r = subprocess.run([shutil.which("bash") or "bash", os.path.join(S, "monte.sh"), "."], cwd=ici, env=ENV, capture_output=True, text=True)
        open(os.path.join(ici, "monte.log"), "w").write(r.stdout + r.stderr)
        if r.returncode or not os.path.exists(os.path.join(ici, "final.mp4")):
            stop = [l for l in (r.stdout + r.stderr).splitlines() if "⛔" in l or "❌" in l]
            raise RuntimeError(" / ".join(stop[-4:]) or "monte.sh a échoué (voir monte.log)")
    finally:
        verrou.close()


def monte(D):
    """monte.sh = B-rolls, composition, Gardien AVANT, rendu, mix, Gardien final, planche. Puis versions/vN.mp4."""
    e = lire(os.path.join(D, "etat.json"), {})
    # reel monté dans un chat (importer_montages) : pas de plan.json, son propre monte.py = sa recette, qu'on relance
    recette = "plan.json" if os.path.exists(os.path.join(D, "plan.json")) else "monte.py"
    # (test-images : face cam + b-rolls choisis à l'écran « Tes images » partait dans brolltexte.py) : B-roll + texte = pas de cam
    p = lire(os.path.join(D, "plan.json"), {}) or {}
    if recette == "plan.json" and (p.get("famille") == "broll-texte" or ("brolls" in p and not p.get("cam"))):
        verrou = attendre_le_mac(D, lambda t: etat(D, etape=t))
        try:
            etat(D, etape="Je monte le B-roll + texte (~30 s)…")
            run(D, ["python3", os.path.join(S, "brolltexte.py"), "plan.json"], "monte.log")
        finally:
            verrou.close()
        zones = "brolltexte : zone sûre contrôlée"
    elif recette == "plan.json" and p.get("format") == "16:9":   # vidéo horizontale, sans Chrome (~30 s)
        verrou = attendre_le_mac(D, lambda t: etat(D, etape=t))
        try:
            etat(D, etape="Je pose les sous-titres 16:9 (~30 s)…")
            run(D, ["python3", os.path.join(S, "soustitres169.py"), D], "monte.log")
        finally:
            verrou.close()
        zones = "16:9 : sous-titres en bas de l'image"
    elif recette == "plan.json":
        monte_sh(D, D, lambda t: etat(D, etape=t))
        # le Gardien final vient de passer zones.mjs ; son verdict est repris (avant : 2e passage, Chrome relancé pour rien)
        g = next((x for x in (lire(os.path.join(D, "gardien.json"), []) or []) if x.get("controle") == "Zones mortes Insta"), None)
        if g:
            zones = g.get("detail") or "?"
        else:
            zones = subprocess.run(["node", os.path.join(S, "zones.mjs"), "."], cwd=D, env=ENV, capture_output=True, text=True)
            zones = (zones.stdout.strip().splitlines() or ["?"])[-1]
    else:
        verrou = attendre_le_mac(D, lambda t: etat(D, etape=t))
        try:
            etat(D, etape="Je monte (recette du chat, monte.py)…")
            os.replace(os.path.join(D, "final.mp4"), os.path.join(D, "final.mp4.avant"))   # lien dur vers vN : ne pas l'écraser
            try:
                run(D, ["python3", "monte.py"], "monte.log")
            except Exception:
                os.replace(os.path.join(D, "final.mp4.avant"), os.path.join(D, "final.mp4"))
                raise
            os.remove(os.path.join(D, "final.mp4.avant"))
        finally:
            verrou.close()
        zones = "?"
    n = len(e.get("versions", [])) + 1
    os.makedirs(os.path.join(D, "versions"), exist_ok=True)
    shutil.copy2(os.path.join(D, "final.mp4"), os.path.join(D, "versions", f"v{n}.mp4"))
    shutil.copy2(os.path.join(D, recette), os.path.join(D, "versions", f"v{n}.{recette}"))
    # (disque plein : 20 Go d'essais) : on garde la vidéo des 2 dernières versions seulement ; les recettes .json restent
    for k in range(1, n - 1):
        try: os.remove(os.path.join(D, "versions", f"v{k}.mp4"))
        except OSError: pass
    v = e.get("versions", []) + [{"n": n, "fichier": f"versions/v{n}.mp4", "date": datetime.datetime.now().isoformat(timespec="seconds"),
                                   "duree": round(duree(os.path.join(D, "final.mp4")), 2), "zones": zones}]
    etat(D, statut="retours", etape="", version=n, versions=v, erreur=None)


DERUSH_LAB = False


def attendre_derush(D, rush, vf, e):
    """après le 1er dérush de
    Claude, l'écran montre le DERUSH LAB (skill outils/cockpit, cockpit.py --lab, lancé par serveur.py) ; l’utilisateur retouche au
    pixel, « ✓ Valider le dérush » (clip.mp4 recoupé + Gardien du dérush), puis « Monter le reel » (serveur : derush_ok).
    Pour tous les reels, clients compris. On attend ici (le fil de la référence continue). False = projet supprimé."""
    # un nouveau 1er dérush (reel remonté dans un autre style) : le Lab repart de lui, pas des plages d'avant
    shutil.rmtree(os.path.join(D, "_cockpit"), ignore_errors=True)
    for f in ("cockpit-etat.json", "plages.json", "gardien-derush.json", "bords.json"):
        if os.path.exists(os.path.join(D, f)): os.remove(os.path.join(D, f))
    shutil.copy2(os.path.join(D, "words.rush.json"), os.path.join(D, "words_rush.json"))   # nom lu par cockpit.py
    cadre = lire(os.path.join(D, "cadre.json"), {}) or {}
    if cadre.get("vf") != vf:   # Minimaliste : pas de cadre.py, le Lab doit recouper avec le même vf que le 1er dérush
        ecrire(os.path.join(D, "cadre.json"), dict(cadre, vf=vf, source=rush))
    ecrire(os.path.join(D, "cockpit.json"), {"rush": rush, "titre": e.get("nom", e["id"]), "hooks": [{"id": "lab", "texte": ""}]})
    etat(D, statut="derush", etape="", derush_ok=False, erreur=None, pid_derush=os.getpid())
    while True:
        time.sleep(2)
        x = lire(os.path.join(D, "etat.json"), {}) or {}
        if x.get("cache"): return False
        if x.get("derush_ok"): return True


def rallonge_60(D, rush, vf):
    """(RUSH : dérush à 58,4 s, Gardien « plus d'1 minute » bloquant, montage arrêté sans que rien ne rallonge) :
    entre 58 et 60 s (sous 58 s, plan_auto lève la règle), la fin passe seule au-dessus de 60 s (mémoire reels-61s-tiktok).
    1) dérush relancé avec une traîne plus longue : vraie image après le dernier mot, coupe sur l'image immobile gardée ;
    2) s'il manque encore (rush arrêté juste après le dernier mot), la dernière image est tenue, la musique finit dessus."""
    clip = os.path.join(D, "clip.mp4")
    d = duree(clip)
    if d < 58 or d >= 60.3: return
    run(D, ["python3", os.path.join(S, "derush.py"), rush, "words.rush.json", "cut.mp4", "--drop", "drop.json", "--vf", vf,
            "--tail", f"{0.6 + 60.6 - d:.2f}"], "derush-tail.log")
    os.replace(os.path.join(D, "cut.mp4"), clip)
    shutil.copy2(os.path.join(D, "cut.words.json"), os.path.join(D, "words.json"))
    d = duree(clip)
    if d >= 60.3: return
    x = f"{60.6 - d:.2f}"
    tmp = os.path.join(D, "clip.tenu.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-vf", f"tpad=stop_mode=clone:stop_duration={x}", "-af", f"apad=pad_dur={x}",
                    *(["-c:v", "h264_videotoolbox"] if sys.platform == "darwin" else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]), "-q:v", "75", "-g", "60", "-color_range", "tv", "-color_primaries", "bt709",
                    "-color_trc", "bt709", "-colorspace", "bt709", "-c:a", "aac", "-b:a", "192k", tmp], check=True)
    os.replace(tmp, clip)
    with open(os.path.join(D, "derush-tail.log"), "a") as f:
        f.write(f"dernière image tenue {x} s -> {duree(clip):.1f} s\n")


def monter(D):
    e = lire(os.path.join(D, "etat.json"), {})
    rid, rush, style, cases = e["id"], e["rush"], e.get("style", "Minimaliste"), e.get("cases", {})
    if e.get("muet") or not a_du_son(rush):
        return monter_broll(D, e)
    ref = {}
    if e.get("reference"):   # téléchargement + planche + mesures pendant la transcription et le dérush (avant : après la v1)
        ref["fil"] = threading.Thread(target=lambda: ref.update(erreur=preparer_ref(D, e)), daemon=True)
        ref["fil"].start()
    try:
        if not os.path.exists(os.path.join(D, "words.rush.json")):
            etat(D, etape="Je transcris ta vidéo…")
            run(D, ["python3", os.path.join(S, "transcribe.py"), rush, "words.rush.json"], "transcribe.log")
        etat(D, etape="Je vérifie chaque mot de ta vidéo…")
        with open(os.path.join(D, ".prises.lock"), "w") as v:   # préparé à l'écran 0 (preparer_prises) ? on attend sa fin
            fcntl.flock(v, fcntl.LOCK_EX)
            W = mots_verifies(D, rush)
            prep = lire(os.path.join(D, "drop.prepare.json"), {}) or {}
            etat(D, etape="Je dérushe : dernière prise gardée, blancs coupés…")
            drop = prep["drop"] if prep.get("cle") == cle_mots(D) and "drop" in prep else (_p if (_p := prises_par_claude(D, W)) is not None else drop_auto(W))   # Claude garde TOUT = [] : pas de repli
        drop = drop + mots_doubles(W, drop)
        ecrire(os.path.join(D, "drop.json"), drop)
        # Minimaliste = cadre d'origine (styles/raw.md : le cadre serré met les cheveux dans le titre) ; sinon cadre.py
        st = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", rush]))["streams"][0]
        w, h = st["width"], st["height"]
        if any(abs(int(sd.get("rotation", 0))) == 90 for sd in st.get("side_data_list", [])): w, h = h, w
        horizontal = w > h
        if horizontal:   # rush horizontal = vidéo 16:9 sous-titrée (soustitres169.py), plus de crash de cadre.py
            if style != "Minimaliste":
                raise RuntimeError("Rush horizontal : choisis le style Minimaliste (vidéo 16:9 sous-titrée). "
                                   "Pour un reel vertical tiré d'un rush horizontal, demande le style horizontal dans un chat Claude.")
            vf = "scale=1920:1080:flags=lanczos,fps=30"
            etat(D, format="16:9")
        elif style == "Minimaliste" and h > w and cases.get("titre", True):   # sans titre, cadre serré (sous-titres sur le t-shirt)
            vf = "scale=1080:1920:flags=lanczos,fps=30"
        else:
            run(D, ["python3", os.path.join(S, "cadre.py"), rush], "cadre.log")
            vf = lire(os.path.join(D, "cadre.json"))["vf"]
        run(D, ["python3", os.path.join(S, "derush.py"), rush, "words.rush.json", "cut.mp4", "--drop", "drop.json", "--vf", vf], "derush.log")
        os.replace(os.path.join(D, "cut.mp4"), os.path.join(D, "clip.mp4"))
        shutil.copy2(os.path.join(D, "cut.words.json"), os.path.join(D, "words.json"))
        # : derush.py laisse 0,2-0,4 s de blanc à chaque raccord ;
        # serrer.py les ramène au ras de la voix (plans >= 2 s, jamais en milieu de phrase, queue muette finale coupée).
        run(D, ["python3", os.path.join(S, "serrer.py"), D], "serrer.out.log")
        if not horizontal: rallonge_60(D, rush, vf)   # la règle des 60 s (TikTok) ne vaut que pour un reel

        # plus d'attente sous le Lab, le dérush de Claude part direct au montage. Pour le remettre : DERUSH_LAB = True.
        if DERUSH_LAB and not attendre_derush(D, rush, vf, e):
            return
    except Exception as x:
        etat(D, statut="erreur", etape="", erreur=str(x)[:600])
        log_erreur(f"SuperMonteur {rid} : montage v1 bloqué : {str(x)[:200]}")
        raise
    suite(D, ref)


def suite(D, ref=None):
    """Après « Monter le reel » sous le Derush Lab : plan.json, montage v1 (ou la référence), rush renommé.
    Lancé seul (`monter.py suite`) par le serveur si le monter.py qui attendait n'existe plus (Mac redémarré)."""
    e = lire(os.path.join(D, "etat.json"), {})
    rid, style, cases = e["id"], e.get("style", "Minimaliste"), e.get("cases", {})
    try:
        etat(D, statut="montage", etape="J'écris le plan : titre, sous-titres, musique…")
        plan = plan_auto(D, rid, style, cases, lire(os.path.join(D, "words.json"))["words"])
        ecrire(os.path.join(D, "plan.json"), plan)
        if ref is None:
            ref = {"erreur": preparer_ref(D, e)} if e.get("reference") else {}
        if ref:
            etat(D, etape="Je finis de regarder le montage à reprendre…")
            if ref.get("fil"): ref["fil"].join()
            if ref.get("erreur"):
                etat(D, reference=dict(e["reference"], erreur="Je n'ai pas pu lire la vidéo à reprendre (lien privé ou supprimé ?). "
                                                             "Ta v1 est montée dans ton style : dis-moi tes retours."))
        if not ref or ref.get("erreur"):
            monte(D)
    except Exception as x:
        etat(D, statut="erreur", etape="", erreur=str(x)[:600])
        log_erreur(f"SuperMonteur {rid} : montage v1 bloqué : {str(x)[:200]}")
        raise
    try:  # rush renommé « date titre - RUSH.MP4 » pour le retrouver ; jamais bloquant pour le reel
        import renommer_rush
        pass  # version clients : le rush garde son nom
    except Exception as x:
        log_erreur(f"SuperMonteur {rid} : rush pas renommé : {str(x)[:200]}")
    if ref and not ref.get("erreur") and not demander_images(D):
        pousser_ref(D)   # Claude écrit le plan au style de la référence et monte la v1 : UN seul rendu (avant : v1 puis v2)


def images_choisies(D):
    try:
        import images
        return images.consigne(D)
    except Exception:
        return ""


def monter_broll(D, e):
    """vidéo sans voix = B-roll + texte (styles/broll-texte.md, brolltexte.py). Pas de transcription ni de dérush :
    le plan entier, la musique, la DA ; Claude écrit le texte (repris de la référence, adapté à la cible) puis monte la v1."""
    rid, rush = e["id"], e["rush"]
    try:
        if not e.get("reference"):
            raise RuntimeError("vidéo sans voix : choisis Inspiration et colle le reel B-roll + texte à reprendre.")
        etat(D, etape="Je regarde le montage à reprendre…")
        err = preparer_ref(D, e)
        if err: raise RuntimeError("je n'ai pas pu lire la vidéo à reprendre (lien privé ou supprimé ?)")
        plan = {"famille": "broll-texte", "brolls": [{"src": rush, "from": 0, "dur": round(min(duree(rush), 12) - 0.05, 2)}],
                "style": "da", "music": musique_auto(D, rid),
                "_note": f"{datetime.date.today():%d/%m} SuperMonteur : B-roll + texte, Claude écrit \"text\" d'après ref/ (styles/broll-texte.md)"}
        dm = DA.pour_moteur()
        if dm:
            ecrire(os.path.join(D, "da-supermonteur.json"), dm)
            plan["da"] = os.path.join(D, "da-supermonteur.json")
        ecrire(os.path.join(D, "plan.json"), plan)
    except Exception as x:
        etat(D, statut="erreur", etape="", erreur=str(x)[:600])
        log_erreur(f"SuperMonteur {rid} : B-roll + texte bloqué : {str(x)[:200]}")
        raise
    t = ("Reprends ce B-roll + texte pour ma vidéo : même mise en page (ex. tableau titre + 2 colonnes, ou 2-3 lignes), "
                         "texte réécrit en français pour ma cible (styles/broll-texte.md, à ma voix, faits vrais seulement). "
                         "Écris \"text\" dans plan.json (et \"brolls\" = les images choisies plus bas, une par plan, s'il y en a ; rien d'autre), "
                         "puis monter.py remonter. Seule la police change : celle de ma DA.")
    if not demander_images(D, t):
        pousser_ref(D, texte=t)


def preparer_ref(D, e):
    """montage à reprendre (lien ou vidéo glissée à l'écran 0), pour CE reel seulement : la vidéo dans ref/, sa planche
    (1 image/s) et ses mesures (analyse_ref.py). Tourne en parallèle du dérush (n'écrit pas etat.json). Renvoie l'erreur ou None."""
    ref, R = e["reference"], os.path.join(D, "ref")
    os.makedirs(R, exist_ok=True)
    src = os.path.join(R, ref["fichier"] if ref.get("fichier") else "reference.mp4")
    try:
        if ref.get("lien") and not os.path.exists(src):
            run(D, [os.path.expanduser("~/.local/bin/yt-dlp"), "-q", "--no-warnings", "--no-playlist", "-f", "bv*+ba/b",
                    "--merge-output-format", "mp4", "-o", src, ref["lien"]], "ref.log")
        d = duree(src)
        n = min(48, max(1, int(d)))   # 1 image/s, 48 max : une planche que Claude lit d'un coup
        run(D, ["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", f"fps={n / d:.4f},scale=180:-2,tile=8x{-(-n // 8)}", "-frames:v", "1",
                os.path.join(R, "planche.jpg")], "ref-planche.log")
    except Exception as x:
        log_erreur(f"SuperMonteur {e['id']} : montage à reprendre illisible : {str(x)[:200]}")
        return str(x)[:300]
    try:
        run(D, ["python3", os.path.join(S, "analyse_ref.py"), src, R, "--lang", "auto"], "ref-analyse.log")
    except Exception as x:   # sans mesures, la planche suffit pour reprendre le montage
        log_erreur(f"SuperMonteur {e['id']} : analyse de la référence ratée : {str(x)[:200]}")
    return None


def demander_images(D, texte=None):
    """écran « Tes images pour ce reel » (images.py) : 3 de ses b-rolls proposés par plan de la référence, l’utilisateur clique,
    puis « Monter avec ces images » (serveur.py) appelle pousser_ref. False = rien à choisir (ou panne) : on monte direct."""
    e = lire(os.path.join(D, "etat.json"), {})
    try:
        import images
        if images.choisir(D, e, lambda t: etat(D, etape=t)):
            etat(D, statut="images", etape="", images_texte=texte)   # texte du retour automatique, gardé pour le clic « Monter »
            return True
    except Exception as x:
        log_erreur(f"SuperMonteur {e.get('id')} : écran des images sauté : {str(x)[:200]}")
    return False


def pousser_ref(D, texte=None):
    """Le 1er retour automatique (à 0:00) que l'ouvrier de serveur.py donne à Claude : plan.json au montage de la référence,
    police de la DA gardée, puis `monter.py remonter` = la v1. Aucune version avant : rien à regarder dans final.mp4."""
    e = lire(os.path.join(D, "etat.json"), {})
    ref = e["reference"]
    quoi = ref.get("lien") or f"la vidéo {ref['fichier']}"
    Rt = lire(os.path.join(D, "retours.json"), []) or []
    Rt.append({"id": max([x["id"] for x in Rt] or [0]) + 1, "t": 0, "statut": "a_faire", "version": e.get("version", 1), "reponse": "",
               "auto": "reference", "date": datetime.datetime.now().isoformat(timespec="seconds"),
               "texte": (texte or f"Reprends le montage de {quoi} pour cette vidéo, FIDÈLE à son concept et son style : mise en page, couleurs, "
                        "rythme, zooms, sous-titres, cartons, motion, transitions, musique, bruitages. Seule la police change : celle de ma DA. "
                        "(Aucune version montée encore : pars de plan.json et de ref/, pas de final.mp4.)") + images_choisies(D)})
    ecrire(os.path.join(D, "retours.json"), Rt)
    dem = {"reel": e["id"], "dossier": D, "version": e.get("version"), "date": datetime.datetime.now().isoformat(timespec="seconds"),
           "retours": [x for x in Rt if x["statut"] == "a_faire"],
           "a_faire": "Lire CLAUDE.md : reprendre le montage de ref/ (planche.jpg, *.analyse.json) dans plan.json, police de la DA gardée, "
                      "puis python3 monter.py remonter <dossier>, puis statut corrige + reponse dans retours.json"}
    ecrire(os.path.join(D, "demande.json"), dem)
    boite = [x for x in lire(os.path.join(APP, "a-corriger.json"), []) or [] if x.get("reel") != e["id"]] + [dem]
    ecrire(os.path.join(APP, "a-corriger.json"), boite)
    etat(D, statut="correction", etape="Claude copie le montage de ta référence et monte ton reel (~5 min)…")


def plan_auto(D, rid, style, cases, words):
    dur = duree(os.path.join(D, "clip.mp4"))
    if (lire(os.path.join(D, "etat.json"), {}) or {}).get("format") == "16:9":
        # 16:9 = dérush + sous-titres en bas (soustitres169.py) ; titre et animations non gérés en 16:9, musique si la case le dit
        plan = {"format": "16:9", "cam": "clip.mp4", "words": "words.json", "cases": cases, "style_supermonteur": style,
                "_note": f"{datetime.date.today():%d/%m} SuperMonteur 16:9 : dérush + sous-titres en bas (y 975). "
                         "Texte à l'écran à corriger = champ \"lignes\" (mot pour mot), voir soustitres169.py."}
        if cases.get("musique", True):
            plan["music"] = musique_auto(D, rid)
        return plan
    plan = {"cam": "clip.mp4", "words": "words.json", "zoom": False, "fixes": {}, "keywords": [], "sfx": [],
            "cases": cases, "style_supermonteur": style}
    if style == "Dynamique":   # (RUSH v1 cam fixe : « transforme en dynamique, ajoute des zoom/dézoom ») : zooms auto, rythme nerveux
        plan.update({"zoom": True, "zoomGap": [2.5, 4]})
    T = titre_auto(words) if cases.get("titre", True) else None
    if T:
        # Minimaliste : le titre reste toute la vidéo ; les autres : pendant le hook (SKILL : title 0-4 s)
        T.update({"start": 0, "end": 999 if style == "Minimaliste" else 4.0, "top": 250})
        plan["title"] = T
    if cases.get("musique", True):   # case musique décochée = voix seule
        sans = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".sans-musique.json")
        try:
            plan["music"] = musique_auto(D, rid)
            if os.path.exists(sans): os.remove(sans)
        except RuntimeError as x:  # pas encore de musiques : le reel est monté sans, un bandeau le dit
            if "pas de musique" not in str(x): raise
            ecrire(sans, {"texte": "Reel monté sans musique : mets tes musiques (mp3) dans Documents/Montage/MUSIQUE pour en avoir."})
    # signature finale (« … avec le cœur. [temps] l’utilisateur ») : son temps naturel est gardé (SKILL, Gardien pause_signature)
    P = phrases(words)
    if len(P) > 1:
        a, b = P[-1]
        if b - a <= 2 and words[a]["start"] - words[a - 1]["end"] <= 0.8 and dur - words[a]["start"] <= 3.0:
            plan["pause_signature"] = True
    # DA de SuperDA (da.json) traduite dans le format du moteur ; absente = DA du moteur (Brain da-montage.json)
    dm = DA.pour_moteur()
    if dm:
        ecrire(os.path.join(D, "da-supermonteur.json"), dm)
        plan["da"] = os.path.join(D, "da-supermonteur.json")
        if dm.get("subMax"): plan["subMax"] = dm["subMax"]
        if plan.get("title") and dm.get("titleTop"): plan["title"]["top"] = dm["titleTop"]   # hauteur du titre = SuperDA
    if dur < 58:
        plan["duree_min"] = 0     # rush trop court pour passer 60 s sans rallonge visible : on le dit, on ne bloque pas
        plan["_court"] = f"{dur:.1f} s : sous 1 min (pas de monétisation TikTok)"
    plan["_note"] = (f"{datetime.date.today():%d/%m} SuperMonteur v1 auto, style {style} : dernière prise gardée, titre = 1re phrase, "
                     "musique MUSIQUE. Claude enrichit (mots forts, cartons, animations) au tour des retours.")
    return plan


def redecoupe(D):
    """(studio, retouche « coupe le un, » marquée corrigée sans nouvelle version) : une retouche qui change drop.json
    (mots coupés, index de words.rush.json) refait le dérush avec le même cadre, puis serrer + règle des 60 s.
    Le plan.json (titre, musique, retouches d'avant) est gardé tel quel."""
    e = lire(os.path.join(D, "etat.json"), {})
    rush = e["rush"]
    vf = (lire(os.path.join(D, "cadre.json"), {}) or {}).get("vf") or "scale=1080:1920:flags=lanczos,fps=30"
    etat(D, statut="montage", etape="Je recoupe ta vidéo…")
    # (« mais », « vie. » coupés comme des pauses, pas par drop.json) : plages.json
    # ([[a, b], ...] secondes du RUSH, posées par Claude) = plages gardées à la main, elles remplacent le calcul des pauses.
    plages = ["--plages", "plages.json"] if os.path.exists(os.path.join(D, "plages.json")) else []
    avant = temps_des_mots(D, "drop.avant.json" if os.path.exists(os.path.join(D, "drop.avant.json")) else "drop.json")
    run(D, ["python3", os.path.join(S, "derush.py"), rush, "words.rush.json", "cut.mp4", "--drop", "drop.json", "--vf", vf] + plages, "derush.log")
    os.replace(os.path.join(D, "cut.mp4"), os.path.join(D, "clip.mp4"))
    shutil.copy2(os.path.join(D, "cut.words.json"), os.path.join(D, "words.json"))
    if not plages: run(D, ["python3", os.path.join(S, "serrer.py"), D], "serrer.out.log")   # plages posées à la main : serrer ne les re-rogne pas
    if e.get("format") != "16:9": rallonge_60(D, rush, vf)
    recaler_plan(D, avant, temps_des_mots(D))
    if os.path.exists(os.path.join(D, "drop.avant.json")): os.remove(os.path.join(D, "drop.avant.json"))


def temps_des_mots(D, drop="drop.json"):
    """{numéro du mot dans words.rush.json: (début, fin) dans le montage} : les mots gardés du rush sont, dans l'ordre, ceux de words.json."""
    rush = lire(os.path.join(D, "words.rush.json"), {}) or {}
    rush = rush.get("words", rush) if isinstance(rush, dict) else rush
    W = lire(os.path.join(D, "words.json"), {}) or {}
    W = W.get("words", W) if isinstance(W, dict) else W
    morts = {i for a, b in (lire(os.path.join(D, drop), []) or []) for i in range(a, b + 1)}
    gardes = [i for i in range(len(rush or [])) if i not in morts]
    return {i: (w["start"], w["end"]) for i, w in zip(gardes, W or [])} if len(gardes) == len(W or []) else {}


def recaler_plan(D, avant, apres):
    """(note « coupe ce euh » depuis le studio) : après une recoupe, les temps du plan (titre, B-rolls, bruitages, zones
    de musique…) suivent les mots : un B-roll posé sur « peu d'efforts » reste sur « peu d'efforts » même si 0,4 s a sauté avant."""
    pts = sorted({p for i in avant.keys() & apres.keys() for p in zip(avant[i], apres[i])})
    if len(pts) < 2: return
    import bisect
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    def f(t):
        if not isinstance(t, (int, float)) or t >= 900: return t   # 999 = jusqu'à la fin
        k = bisect.bisect_right(xs, t)
        if k == 0: return round(max(0.0, t + ys[0] - xs[0]), 3)
        if k == len(xs): return round(t + ys[-1] - xs[-1], 3)
        x0, x1, y0, y1 = xs[k - 1], xs[k], ys[k - 1], ys[k]
        return round(y0 + (t - x0) * ((y1 - y0) / (x1 - x0) if x1 > x0 else 0), 3)
    plan = lire(os.path.join(D, "plan.json"), {}) or {}
    def marche(o, cle=None):
        if isinstance(o, list): return [marche(x, cle) for x in o]
        if not isinstance(o, dict): return f(o) if cle == "at" else o
        return {k: (marche(v, k) if k in ("start", "end", "at") or isinstance(v, (dict, list)) else v)
                if k not in ("cases", "da", "_note", "words", "zoomGap") else v for k, v in o.items()}
    neuf = marche(plan)
    for k in ("music_zones", "silences"):   # ici « from » / « to » sont des temps du montage (ailleurs « from » = départ dans la source)
        if isinstance(neuf.get(k), list):
            neuf[k] = [dict(z, **{c: f(z[c]) for c in ("from", "to") if c in z}) if isinstance(z, dict) else z for z in neuf[k]]
    for o in [neuf.get("title")] + [x for k in ("brolls", "inserts", "numbers", "lists", "bigwords", "motions", "keywords") for x in (neuf.get(k) or [])]:
        if isinstance(o, dict):
            for c in ("start", "end"):
                if c in o: o[c] = f(o[c])
    if isinstance(neuf.get("music"), list):
        for s_ in neuf["music"]:
            for c in ("start", "end"):
                if c in s_: s_[c] = f(s_[c])
    if neuf != plan:
        ecrire(os.path.join(D, "plan.json"), neuf)
        print("plan recalé sur les mots après la recoupe", flush=True)


def garder_eveille():
    """(studio Super : retouche de 2 min qui en a pris 17, Mac endormi 940 s pendant le Gardien) : tant que ce
    processus travaille, le Mac ne s'endort pas tout seul (caffeinate -i ; -s sur secteur). Capot fermé sur batterie :
    macOS endort quand même, d'où la mesure de veille dans remonter()."""
    try:
        return subprocess.Popen(["caffeinate", "-i", "-s", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        return None


def remonter(D):
    e = lire(os.path.join(D, "etat.json"), {})
    cafe, t_mur, t_mono = garder_eveille(), time.time(), time.monotonic()   # monotonic ne compte pas le temps de veille (macOS)
    try:
        drop, clip = os.path.join(D, "drop.json"), os.path.join(D, "clip.mp4")
        if os.path.exists(drop) and os.path.exists(clip) and os.path.getmtime(drop) > os.path.getmtime(clip):
            redecoupe(D)
        etat(D, statut="montage", etape="Je remonte la version suivante…")
        monte(D)
        veille = (time.time() - t_mur) - (time.monotonic() - t_mono)
        etat(D, veille=(f"Le Mac s'est endormi {veille / 60:.0f} min pendant ce montage (capot fermé ?) : "
                        f"le travail lui-même a pris {(time.monotonic() - t_mono):.0f} s.") if veille > 60 else None)
    except Exception as x:
        veille = (time.time() - t_mur) - (time.monotonic() - t_mono)
        if veille > 60: x = RuntimeError(f"{x} (Mac endormi {veille / 60:.0f} min pendant le montage, capot fermé ?)")
        etat(D, statut="erreur", etape="", erreur=str(x)[:600])
        log_erreur(f"SuperMonteur {e.get('id')} : version {e.get('version', 0) + 1} bloquée : {str(x)[:200]}")
        raise
    finally:
        if cafe: cafe.terminate()


def texte(words, a, b):
    return " ".join(words[k]["text"].strip() for k in range(a, b + 1)).strip()


def log_erreur(t):
    reglages_apps.erreur(t)


if __name__ == "__main__":
    action, D = sys.argv[1], os.path.abspath(sys.argv[2])
    garder_eveille()   # tout montage (1er compris) empêche le Mac de s'endormir tant qu'il tourne (caffeinate -w)
    # durée réelle de chaque montage (départ, fin, secondes) dans _chrono.log : la durée annoncée est mesurée, jamais devinée
    _t0, _ok = time.time(), "ok"
    try:
        {"regarder": regarder, "monter": monter, "remonter": remonter, "suite": suite}[action](D)
    except BaseException:
        _ok = "erreur"; raise
    finally:
        try:
            with open(os.path.join(D, "_chrono.log"), "a") as _f:
                _f.write(f"{datetime.datetime.fromtimestamp(_t0):%Y-%m-%d %H:%M:%S} -> {datetime.datetime.now():%H:%M:%S} "
                         f"{action} {_ok} {time.time() - _t0:.0f} s\n")
        except Exception:
            pass
