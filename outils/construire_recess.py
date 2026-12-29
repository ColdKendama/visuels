"""Construit la galerie RECESS : annonces.json, les images et les vidéos.

Deux onglets, sans aucun chiffre : « Annonces live » (ce qui diffuse) et « Sessions »
(la campagne des séances du jour, par jour de la semaine).

Entrées, dans un dossier de travail (par défaut ~/.cache/visuels/recess/), toutes tirées
du compte act_4112766252339496 par Markifact, connexion Meta 63ab1d5f (voir le README) :

    ads.json          meta_ads_list_ads, statuts ACTIVE / IN_PROCESS / PENDING_REVIEW /
                      WITH_ISSUES, response_format raw
    medias.json       meta_ads_list_media, ALL, limit 500
    livraison.json    meta_ads_get_graph_data, insights level=ad des 3 derniers jours
    complements*.json meta_ads_get_graph_data en lot : « <video_id>?fields=source,length,title »,
                      « <creative_id>?fields=thumbnail_url,image_url,... » et « adimages?hashes=[...] »

    python3 -I outils/construire_recess.py [--dossier DOSSIER] [--date AAAA-MM-JJ]

Sans complément, le script dit quoi tirer (code 2). Une vidéo déjà dans recess/videos/
n'a plus besoin de sa source.

Ce qui est « live » : l'annonce est active et son ensemble n'est pas terminé. Les boosts de
RECESS sans date de fin ne comptent que s'ils ont diffusé dans les 3 derniers jours.

Les vidéos : Meta copie chaque vidéo côté Page et ne rend pas le fichier de la copie (pas
de jeton de Page pour RECESS). On joue donc l'original de la médiathèque, retrouvé par
son nom (table ALIAS pour les exceptions). Sans original, la carte montre l'image seule.

Le dépôt est public : ni nom d'ensemble, ni budget, ni chiffre dans annonces.json.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent / "recess"
IMAGES, MINIS, VIDEOS = RACINE / "images", RACINE / "images" / "min", RACINE / "videos"
CACHE = Path.home() / ".cache" / "visuels" / "recess"
ADRESSE = "https://coldkendama.github.io/visuels/recess/"
COMPTE = "act_4112766252339496"

JOURS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
SECTIONS = ["Nouveaux clients", "Clients et cadeaux", "Angles en test", "Publications boostées par RECESS"]
# concept de l'annonce -> morceau du nom de la vidéo d'origine, quand ils diffèrent
ALIAS = {"idee-date-isaak-fetes": "idee-date-isaak", "offrez-sante-reel01": "offrez-sante20-reel01",
         "offrez-sante-reel02": "offrez-sante20-reel02", "sauna-yoga": "sauna-yoga_1mois149"}


def slug(texte):
    return re.sub(r"[^a-z0-9]+", "-", texte.lower()).strip("-")


def sips(source, cible, *options):
    subprocess.run(["sips", "-s", "format", "jpeg", *options, str(source), "--out", str(cible)],
                   check=True, capture_output=True)


def telecharger(url, cible):
    requete = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(requete, timeout=120) as r:
        cible.write_bytes(r.read())


def preparer_image(cle, url=None, fichier_local=None):
    """JPEG de 1350 px au plus et miniature de 540 px, téléchargés une seule fois."""
    nom = slug(cle) + ".jpg"
    image, mini = IMAGES / nom, MINIS / nom
    if not image.exists():
        with tempfile.TemporaryDirectory() as tmp:
            brut = Path(fichier_local) if fichier_local else Path(tmp) / "brut"
            if not fichier_local:
                telecharger(url, brut)
            sips(brut, image, "-s", "formatOptions", "85", "-Z", "1350")
    if not mini.exists() or mini.stat().st_mtime < image.stat().st_mtime:
        sips(image, mini, "-s", "formatOptions", "80", "--resampleWidth", "540")
    return f"images/{nom}", f"images/min/{nom}"


def preparer_video(video_id, url, duree):
    """MP4 avec l'index en tête, et une image tirée de la vidéo pour l'affiche."""
    cible = VIDEOS / f"{video_id}.mp4"
    if not cible.exists():
        with tempfile.TemporaryDirectory() as tmp:
            brut = Path(tmp) / "brut.mp4"
            telecharger(url, brut)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(brut), "-c", "copy",
                            "-movflags", "+faststart", str(cible)], check=True)
    affiche = IMAGES / f"v-{video_id}.jpg"
    if not affiche.exists():
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "affiche.png"
            instant = max(0.5, min(float(duree or 2) * 0.6, float(duree or 2) - 0.3))
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{instant:.2f}", "-i", str(cible),
                            "-frames:v", "1", str(png)], check=True)
            preparer_image(f"v-{video_id}", fichier_local=png)
    image, mini = preparer_image(f"v-{video_id}")
    return f"videos/{cible.name}", image, mini


def charger(dossier):
    ads = json.loads((dossier / "ads.json").read_text())
    medias = json.loads((dossier / "medias.json").read_text())
    livraison = json.loads((dossier / "livraison.json").read_text())
    diffusion = {r["ad_id"]: int(r["impressions"]) for r in livraison.get("data", [])}
    images = {m["image_hash"]: m for m in medias if m["media_type"] == "IMAGE"}
    originaux = [m for m in medias if m["media_type"] == "VIDEO"]
    sources, creatifs = {}, {}
    for fichier in sorted(dossier.glob("complements*.json")):
        for r in json.loads(fichier.read_text()).get("results", []):
            rep = r.get("response") or {}
            if r.get("status") != "success":
                continue
            if "adimages" in r["path"]:
                for i in rep.get("data", []):
                    images[i["hash"]] = {"image_hash": i["hash"], "url": i["url"], "width": i.get("width"),
                                         "height": i.get("height"), "name": i.get("name")}
            elif rep.get("source"):
                sources[str(rep["id"])] = rep
            elif "thumbnail_url" in r["path"]:
                creatifs[str(rep["id"])] = rep
    return ads, diffusion, images, originaux, sources, creatifs


def en_ligne(a, diffusion, maintenant):
    fin = a["adset"].get("end_time") or a["campaign"].get("stop_time") or ""
    if fin and fin < maintenant:
        return False
    if a["effective_status"] not in ("ACTIVE", "IN_PROCESS", "PENDING_REVIEW"):
        return False
    de_cardigan = a["campaign"]["name"].startswith("CARDIGAN")
    return de_cardigan or bool(fin) or diffusion.get(a["id"], 0) > 0


def onglet_section(a):
    campagne, ensemble = a["campaign"]["name"], a["adset"]["name"]
    if "_Sessions_" in campagne:
        jour = next((j for j in JOURS if ensemble.endswith(j)), "Autres")
        return "sessions", jour
    if not campagne.startswith("CARDIGAN"):
        return "live", SECTIONS[3]
    if "Test-angles" in campagne:
        return "live", SECTIONS[2]
    if "Clients" in ensemble or "Boost" in campagne:
        return "live", SECTIONS[1]
    return "live", SECTIONS[0]


def langue(a):
    m = re.search(r"_(fr|en)(?:_|$)", a["name"].lower())
    return m.group(1).upper() if m else ""


def concept(nom):
    morceaux = nom.split("_")
    if morceaux[0] == "sessions":
        return "_".join(morceaux[1:-4]) if len(morceaux) > 5 else morceaux[1]
    return morceaux[1] if len(morceaux) > 1 else nom


def original(a, originaux):
    """La vidéo de la médiathèque qui porte le nom de l'annonce : 4:5 d'abord, puis la langue."""
    nom = a["name"].lower()
    if nom.startswith("sessions_"):
        cible = "recess_sessions_" + concept(a["name"]).lower() + "_"
    else:
        c = concept(a["name"]).lower()
        cible = ALIAS.get(c, c)
    lg = langue(a).lower()
    candidats = [v for v in originaux if cible in (v["name"] or "").lower()]
    if not candidats:
        return None

    def rang(v):
        n = v["name"].lower()
        return ("4x5" not in n, bool(lg) and f"_{lg}_" not in n and f"_{lg}." not in n, v["created_time"])
    return min(candidats, key=rang)


def textes(a):
    c = a["creative"]
    af = c.get("asset_feed_spec") or {}
    donnees = (c.get("object_story_spec") or {}).get("video_data") or {}
    corps = [t["text"] for t in af.get("bodies") or []] or [donnees.get("message") or c.get("body") or ""]
    titres = [t["text"] for t in af.get("titles") or []] or [donnees.get("title") or ""]
    descriptions = [t["text"] for t in af.get("descriptions") or []] or [donnees.get("link_description") or ""]
    return corps[0].strip(), titres[0].strip(), descriptions[0].strip()


def visuel(a, images, originaux, sources, creatifs, manques):
    """(format, clé du visuel, image, mini, vidéo ou None, durée ou None)."""
    c = a["creative"]
    af = c.get("asset_feed_spec") or {}
    donnees = (c.get("object_story_spec") or {}).get("video_data") or {}
    if af.get("videos") or donnees.get("video_id"):
        # La vidéo de l'annonce elle-même, quand elle est dans la médiathèque (téléversée par
        # meta_ads_upload_media, sans copie côté Page) ; sinon l'original retrouvé par son nom.
        siennes = {str(x.get("video_id")) for x in af.get("videos") or []} | {str(donnees.get("video_id") or "")}
        directes = [o for o in originaux if str(o["video_id"]) in siennes]
        v = min(directes, key=lambda o: "4x5" not in (o["name"] or "").lower()) if directes else original(a, originaux)
        if v:
            vid = str(v["video_id"])
            if (VIDEOS / f"{vid}.mp4").exists() or vid in sources:
                url = sources.get(vid, {}).get("source")
                video, image, mini = preparer_video(vid, url, v.get("duration_seconds"))
                return "Vidéo", vid, image, mini, video, round(float(v.get("duration_seconds") or 0))
            manques["videos"].add(vid)
        vignette = next((x.get("thumbnail_url") for x in af.get("videos") or [] if x.get("thumbnail_url")), None)
        if vignette:
            cle = "t-" + str((af.get("videos") or [{}])[-1].get("video_id") or c["id"])
            image, mini = preparer_image(cle, vignette)
            return "Vidéo", cle, image, mini, None, None
        return None
    hashes = [(i["hash"], (i.get("adlabels") or [{}])[0].get("name", "")) for i in af.get("images") or []]
    if hashes:
        connus = [(h, n) for h, n in hashes if h in images]
        for h, _ in hashes:
            if h not in images:
                manques["images"].add(h)
        if not connus:
            return None
        # le 4:5 (étiquette « all ») d'abord, sinon l'image la moins haute
        h = min(connus, key=lambda x: (x[1] == "story",
                                       float(images[x[0]].get("height") or 0) / float(images[x[0]].get("width") or 1)))[0]
        image, mini = preparer_image(h, images[h]["url"])
        return "Image", h, image, mini, None, None
    comp = creatifs.get(str(c["id"]))
    cle = "c-" + str(c["id"])
    if comp and (comp.get("thumbnail_url") or comp.get("image_url")):
        image, mini = preparer_image(cle, comp.get("image_url") or comp["thumbnail_url"])
        return ("Vidéo" if comp.get("object_type") == "VIDEO" else "Image"), cle, image, mini, None, None
    if (IMAGES / f"{slug(cle)}.jpg").exists():
        image, mini = preparer_image(cle)
        return "Image", cle, image, mini, None, None
    manques["creatifs"].add(str(c["id"]))
    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dossier", type=Path, default=CACHE)
    p.add_argument("--date", default=date.today().isoformat())
    args = p.parse_args()
    for d in (IMAGES, MINIS, VIDEOS):
        d.mkdir(parents=True, exist_ok=True)

    ads, diffusion, images, originaux, sources, creatifs = charger(args.dossier)
    maintenant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
    actives = [a for a in ads if en_ligne(a, diffusion, maintenant)]
    manques = {"videos": set(), "images": set(), "creatifs": set()}
    cartes = {}
    for a in sorted(actives, key=lambda a: a["created_time"]):
        onglet, section = onglet_section(a)
        v = visuel(a, images, originaux, sources, creatifs, manques)
        if not v:
            continue
        fmt, cle, image, mini, video, duree = v
        corps, titre, description = textes(a)
        lg = langue(a)
        identite = (onglet, section, cle, corps, lg)
        if identite in cartes:
            cartes[identite]["copies"] += 1
            continue
        comp = creatifs.get(str(a["creative"]["id"])) or {}
        e = {"id": a["id"], "onglet": onglet, "section": section, "format": fmt, "langue": lg,
             "titre": titre, "texte": corps, "description": description, "depuis": a["created_time"][:10],
             "image": image, "mini": mini, "lien": a.get("preview_shareable_link") or "", "copies": 1}
        if video:
            e["video"], e["duree"] = video, duree
        if comp.get("instagram_permalink_url") and section == SECTIONS[3]:
            e["instagram"] = comp["instagram_permalink_url"]
        if a["effective_status"] != "ACTIVE":
            e["revision"] = True
        cartes[identite] = e

    if any(manques.values()):
        print("À tirer par meta_ads_get_graph_data (en lot, sans page_id), puis relancer :")
        for vid in sorted(manques["videos"]):
            print(f"  {vid}?fields=source,length,title")
        for cid in sorted(manques["creatifs"]):
            print(f"  {cid}?fields=thumbnail_url,image_url,video_id,object_type,instagram_permalink_url"
                  "&thumbnail_width=1080&thumbnail_height=1350")
        if manques["images"]:
            liste = ",".join(f'"{h}"' for h in sorted(manques["images"]))
            print(f"  {COMPTE}/adimages?hashes=[{liste}]&fields=hash,url,width,height,name")
        sys.exit(2)

    ordre_section = {s: i for i, s in enumerate(SECTIONS + JOURS + ["Autres"])}
    liste = sorted(cartes.values(), key=lambda e: (e["onglet"], ordre_section.get(e["section"], 99),
                                                   e["langue"] != "FR", e["depuis"], e["id"]))
    (RACINE / "annonces.json").write_text(json.dumps(
        {"date": args.date, "sections": SECTIONS, "jours": JOURS, "annonces": liste},
        ensure_ascii=False, indent=1))

    # ménage : les fichiers qu'aucune carte ne montre plus
    gardes = {e["image"] for e in liste} | {e["mini"] for e in liste} | {e.get("video") for e in liste}
    for f in [*IMAGES.glob("*.jpg"), *MINIS.glob("*.jpg"), *VIDEOS.glob("*.mp4")]:
        if str(f.relative_to(RACINE)) not in gardes:
            f.unlink()

    par = {}
    for e in liste:
        par.setdefault((e["onglet"], e["section"]), []).append(e)
    print(f"{len(actives)} annonces en ligne, {len(liste)} cartes")
    for (onglet, section), l in par.items():
        print(f"  {onglet:9} {section:34} {len(l):2} cartes, {sum(1 for e in l if e.get('video'))} vidéos jouables")
    sans = [e["id"] for e in liste if e["format"] == "Vidéo" and not e.get("video")]
    if sans:
        print(f"  vidéos sans fichier (image seule) : {len(sans)}")
    print(ADRESSE)


if __name__ == "__main__":
    main()
