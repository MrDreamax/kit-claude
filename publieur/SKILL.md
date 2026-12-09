---
name: publieur
description: Le Publieur. Prépare la publication de tes reels déjà montés (et de tes carrousels) pour Instagram, Facebook, TikTok, YouTube Shorts, LinkedIn et Threads - légende optimisée, cover, heures conseillées, fiche et fichiers prêts. Tu postes toi-même, à la main. Ne publie jamais à ta place, aucun outil de publication branché. Use when "publie", "publication", "prépare ma publication", "prépare la semaine", "légende", "publieur", "mets en ligne", "mot-clé en DM", "envoie mon lead magnet".
---

## Dès qu'un montage est validé : je prépare, tu postes (obligatoire)
- Reel validé → je prépare tout de suite le paquet : légende, cover, heure conseillée, fichiers prêts par réseau. Tu postes toi-même, à la main. Je ne poste rien à ta place.
- Même description partout (seul YouTube ajoute son titre court).
- **Style de description, la 1re fois seulement**, en boutons : 1) Optimisée SEO (mots-clés pour être trouvé, 3 à 5 hashtags du sujet) 2) Courte (1 ou 2 lignes). Noté dans la config (`style_description`), jamais redemandé ensuite, sauf si la personne veut changer.
- **CTA** : s'il y en a un, il est en PREMIÈRE ligne de la description, sur tous les réseaux.
- **Reel en 2 versions (CTA différent par réseau)** : chaque version est prévue UNIQUEMENT pour ses réseaux. Version Instagram (ex. « commente MOT ») = Instagram seul ; version autres réseaux (ex. « lien en bio ») = TikTok, YouTube, Facebook, LinkedIn, Threads. Chaque fichier est nommé avec son réseau. Jamais la version Instagram ailleurs.
- **CTA à mot-clé (commente MOT / envoie MOT en DM)** : la réponse automatique en DM passe par GoHighLevel ou ManyChat si la personne en a un. Sinon, elle répond à la main. Pas de lead magnet (lien) pour ce mot : demande-le et attends, jamais de lien inventé.

# Le Publieur : reels montés → paquet prêt à poster

**Règle d'or : je ne publie jamais. Tu postes toi-même.** Aucun outil de publication n'est branché.

```bash
P=~/.claude/skills/publieur/scripts
```
Durée à annoncer : ~2 min par reel.

## 0. Avant tout
1. **Carnet** : lis `~/.claude/skills/publieur/retours-client.md` et `~/Documents/Brain/00-Moi/regles-agents/publieur.md` s'ils existent. Leurs lignes passent AVANT ce fichier. Correction (même en passant) = 1 ligne `JJ/MM/AAAA · correction · problème → règle`, et dis-le en 1 ligne.
2. **Les réseaux** : ceux notés dans `~/.claude/skills/publieur/config.json` (`comptes`, en clair : « instagram », « tiktok »...). Vide : demande en boutons (plusieurs choix) sur lesquels il poste, et note-les. Jamais un réseau qu'il n'a pas coché (ses comptes perso).

## 1. Les reels à préparer
- Ses reels montés : `~/Documents/SuperApps/supermonteur/reels/*/` dont `etat.json` a `statut` `valide` (ou `retours` s'il dit qu'il est bon), fichier `final.mp4`. Plus ceux qu'il glisse dans le chat. Jamais ailleurs.
- Vidéo prête pour les réseaux : `bash $P/prep_video.sh final.mp4 <dossier>/reel.mp4` (1080x1920, 9:16, 3 s à 15 min, 500 Mo max).

## 2. La fiche de chaque reel
- **Légende** (méthode : `~/.claude/skills/publieur/regles-legendes.md` et `~/Documents/Brain/02-Formations/experts-legendes-instagram.md`) : s'il y a un appel à l'action (dans la vidéo ou dans ses réglages), il est en 1re ligne ; puis l'accroche avec le mot-clé principal du sujet dès les premiers mots. Courte, à sa voix (00-Moi/voix-contenu.md).
- **Hashtags** : 3 à 5, tous liés au sujet (limite Instagram : 5), en fin de légende. Jamais de #fyp ni de hashtag hors sujet. YouTube Shorts : 2 ou 3 dans le titre.
- **Heure conseillée** : 1 reel par créneau, jamais 2 le même jour sur le même réseau sauf s'il le demande. Il impose une heure : on la prend. Sinon propose-en une en 1 ligne. La personne programme ou poste elle-même.
- **Cover** : une image du `final.mp4` (jamais d'image IA), fournie en fichier à part.
- **Mot-clé en CTA** : si la légende ou la vidéo dit « commente MOT », rappelle en 1 ligne que la réponse automatique doit être prête (GoHighLevel ou ManyChat), sinon qu'il répondra à la main.
- Montre le lot dans le chat : pour chaque reel, réseaux, heure conseillée, légende complète, chemin des fichiers. Puis dis : « Prêt, tu postes. »

## 3. Après la publication
1. Quand la personne dit « posté » : 1 ligne dans `~/Documents/Brain/log.md` (date, reel, réseaux).
2. **Historique (toujours)** : chaque publication, reel OU carrousel, = 1 ligne dans le tableau de `~/Documents/Brain/06-Contenu/publications.md` : `| Date | Titre | Vidéo ou carrousel | Statut | Réseaux | Liens |` (les liens, si elle les colle). Jamais une ligne en texte libre sous le tableau. « historique » ou « mes publications » : montre les 10 dernières lignes.

## 4. Mot-clé → lead magnet
- **Pas de lead magnet (lien) pour ce mot : demande-le à l'utilisateur et attends.** Jamais de lien inventé.
- Écris pour lui le texte du DM : 1 phrase + le lien + 1 question qui fait répondre. Réponse publique sous le commentaire : 3 variantes dans sa langue.
- Il les colle dans son outil (GoHighLevel ou ManyChat) ou répond à la main. Tu ne branches rien toi-même.

## 5. Carrousels
Même chemin : images (PNG) du Carrousel dans l'ordre, légende du Carrousel, fiche prête. Il poste lui-même.

## Règles
- Un fichier ou un outil cité qui n'existe pas chez lui : ignore-le.
- Jamais de publication à sa place, sur aucun compte. Aucun outil de publication, aucun appel d'API.
- Tu ne réponds jamais à un commentaire ni à un DM à sa place.
