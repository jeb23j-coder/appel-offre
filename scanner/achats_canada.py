"""Volet Achats Canada : appels d'offres FÉDÉRAUX (AchatsCanada / CanadaBuys).

Source officielle : données ouvertes du gouvernement du Canada, fichier des avis d'appel d'offres
ouverts (mis à jour chaque jour). Licence du gouvernement ouvert – Canada : usage permis avec attribution.
https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv

On garde seulement :
- la construction (catégorie *CNST ou code UNSPSC 72 « construction et maintenance ») ;
- les avis livrés au Québec (Québec, Montréal, Gatineau / région de la capitale nationale) ;
- les avis pas encore fermés.

Résultat : data/achats_canada.json, lu par le site (onglet « 🍁 Achats Canada »).
"""
import csv
import io
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

URL = "https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv"
SORTIE = Path(__file__).resolve().parent.parent / "data" / "achats_canada.json"
LIEN_AVIS = "https://canadabuys.canada.ca/fr/occasions-de-marche/appels-d-offres/{}"

# Régions de livraison d'AchatsCanada qui touchent le Québec
REGIONS_QC = ("Québec", "Montréal", "Gatineau", "capitale nationale")

# Villes fréquentes dans les avis fédéraux → région administrative du Québec
VILLES = {
    "Montréal": ["montreal", "dorval", "pointe-claire", "sainte-anne-de-bellevue"],
    "Capitale-Nationale": ["ville de quebec", "quebec (quebec)", "quebec, qc", "valcartier", "sainte-foy", "beauport", "charlesbourg", "l'ancienne-lorette", "tadoussac", "charlevoix", "baie-saint-paul"],
    "Outaouais": ["gatineau", "hull", "aylmer", "maniwaki"],
    "Montérégie": ["chambly", "longueuil", "saint-jean-sur-richelieu", "saint-hubert", "sorel", "saint-hyacinthe", "granby", "valleyfield", "beauharnois", "farnham", "brossard", "lacolle", "coteau-du-lac"],
    "Laval": ["laval"],
    "Laurentides": ["mirabel", "saint-jerome", "mont-tremblant", "oka", "carillon"],
    "Lanaudière": ["joliette", "terrebonne", "repentigny"],
    "Mauricie": ["trois-rivieres", "shawinigan", "la tuque"],
    "Centre-du-Québec": ["drummondville", "victoriaville", "nicolet", "becancour"],
    "Estrie": ["sherbrooke", "magog", "coaticook", "stanstead", "lac-megantic"],
    "Chaudière-Appalaches": ["levis", "montmagny", "thetford", "saint-georges", "grosse-ile", "kinnear"],
    "Bas-Saint-Laurent": ["rimouski", "mont-joli", "matane", "riviere-du-loup", "trois-pistoles", "pointe-au-pere"],
    "Gaspésie–Îles-de-la-Madeleine": ["gaspe", "perce", "iles-de-la-madeleine", "chandler", "carleton", "forillon", "bonaventure", "grande-riviere"],
    "Côte-Nord": ["sept-iles", "baie-comeau", "natashquan", "kegaska", "havre-saint-pierre", "basse-cote-nord", "blanc-sablon", "port-cartier", "mingan", "les escoumins", "harrington harbour"],
    "Saguenay–Lac-Saint-Jean": ["saguenay", "chicoutimi", "bagotville", "jonquiere", "alma", "roberval", "la baie"],
    "Abitibi-Témiscamingue": ["rouyn", "val-d'or", "amos", "temiscamingue", "ville-marie", "la sarre"],
    "Nord-du-Québec": ["chibougamau", "kuujjuaq", "nunavik", "radisson", "chisasibi", "inukjuak"],
}


def sans_accents(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if unicodedata.category(c) != "Mn").lower()


def regions(ligne, texte):
    """Régions administratives du Québec devinées à partir des lieux nommés dans l'avis."""
    t = sans_accents(texte)
    trouvees = [r for r, villes in VILLES.items() if any(re.search(r"(?<![a-z])" + re.escape(v) + r"(?![a-z])", t) for v in villes)]
    livr = ligne["regionsOfDelivery-regionsLivraison-fra"]
    if not trouvees:
        if "Montréal" in livr:
            trouvees.append("Montréal")
        if "Gatineau" in livr or "capitale nationale" in livr:
            trouvees.append("Outaouais")
        if any(x == "Québec" for x in liste(livr)):  # la ville de Québec (pas la province)
            trouvees.append("Capitale-Nationale")
    return trouvees


def liste(v):
    return [x.strip().lstrip("*").strip() for x in (v or "").split("\n") if x.strip().lstrip("*").strip()]


def reparer(s):
    """Certains textes d'AchatsCanada ont les accents abîmés (« JoÃ«l ») : on les répare."""
    if s and ("Ã" in s or "â€" in s):
        try:
            return s.encode("cp1252").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return s
    return s


def champ(ligne, fra, eng=None):
    v = (ligne.get(fra) or "").strip()
    if not v and eng:
        v = (ligne.get(eng) or "").strip()
    return reparer(v)


def lire():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (Radar Chantier)"})
    with urllib.request.urlopen(req, timeout=120) as r:
        brut = r.read()
    lignes = list(csv.DictReader(io.StringIO(brut.decode("utf-8-sig"))))
    return [{k: reparer(v) for k, v in l.items()} for l in lignes]


def construction(ligne):
    if "*CNST" in ligne["procurementCategory-categorieApprovisionnement"]:
        return True
    return any(c.lstrip("*").startswith("72") for c in ligne["unspsc"].split("\n"))


def convertir(ligne):
    ref = ligne["referenceNumber-numeroReference"].strip()
    titre = champ(ligne, "title-titre-fra", "title-titre-eng")
    description = champ(ligne, "tenderDescription-descriptionAppelOffres-fra", "tenderDescription-descriptionAppelOffres-eng")
    description = re.sub(r"[ \t]+", " ", description).strip()
    organisme = champ(ligne, "contractingEntityName-nomEntitContractante-fra", "contractingEntityName-nomEntitContractante-eng")
    utilisateur = champ(ligne, "endUserEntitiesName-nomEntitesUtilisateurFinal-fra", "endUserEntitiesName-nomEntitesUtilisateurFinal-eng")
    adresse = champ(ligne, "endUserEntitiesAddress-adresseEntitesUtilisateurFinal-fra", "endUserEntitiesAddress-adresseEntitesUtilisateurFinal-eng")
    fermeture = ligne["tenderClosingDate-appelOffresDateCloture"].strip()[:16]
    lien = champ(ligne, "noticeURL-URLavis-fra", "noticeURL-URLavis-eng") or LIEN_AVIS.format(ref)
    contact = " · ".join(x for x in [ligne.get("contactInfoName-informationsContactNom", "").strip(),
                                     ligne.get("contactInfoEmail-informationsContactCourriel", "").strip(),
                                     ligne.get("contactInfoPhone-contactInfoTelephone", "").strip()] if x)
    return {
        "id": "ac-" + ref,
        "source": "Achats Canada",
        "numero": ligne["solicitationNumber-numeroSollicitation"].strip() or ref,
        "titre": titre,
        "organisme": organisme + (f" ({utilisateur})" if utilisateur and utilisateur != organisme else ""),
        "regions": regions(ligne, " ".join([titre, adresse, description[:1500]])),
        "typeAvis": champ(ligne, "noticeType-avisType-fra", "noticeType-avisType-eng"),
        "methode": champ(ligne, "procurementMethod-methodeApprovisionnement-fra", "procurementMethod-methodeApprovisionnement-eng"),
        "modification": ligne["amendmentNumber-numeroModification"].strip(),
        "cautionSoumission": "Voir les documents",
        "estimation": None,
        "fermeture": fermeture,
        "publie": ligne["publicationDate-datePublication"].strip()[:16],
        "debutPrevu": ligne["expectedContractStartDate-dateDebutContratPrevue"].strip()[:10] or None,
        "categorie": "Fédéral – construction",
        "unspsc": liste(ligne["unspscDescription-fra"] or ligne["unspscDescription-eng"]),
        "livraison": liste(ligne["regionsOfDelivery-regionsLivraison-fra"]),
        "contact": contact,
        "description": description[:6000],
        "lien": lien,
    }


def main():
    lignes = lire()
    maintenant = datetime.now(timezone(timedelta(hours=-5))).strftime("%Y-%m-%dT%H:%M")
    gardes = {}
    for l in lignes:
        if not construction(l):
            continue
        if not any(k in l["regionsOfDelivery-regionsLivraison-fra"] for k in REGIONS_QC):
            continue
        a = convertir(l)
        if a["fermeture"] and a["fermeture"] < maintenant:
            continue
        # Un même avis peut avoir plusieurs modifications : on garde la plus récente
        ancien = gardes.get(a["id"])
        if not ancien or (a["modification"] or "") >= (ancien["modification"] or ""):
            gardes[a["id"]] = a
    avis = sorted(gardes.values(), key=lambda a: a["fermeture"] or "9999")
    sortie = {
        "meta": {
            "date": maintenant,
            "source": "AchatsCanada (CanadaBuys), données ouvertes du gouvernement du Canada",
            "licence": "Licence du gouvernement ouvert – Canada",
            "url": URL,
            "lus": len(lignes),
        },
        "avis": avis,
    }
    SORTIE.write_text(json.dumps(sortie, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(lignes)} avis fédéraux lus, {len(avis)} de construction au Québec gardés")


if __name__ == "__main__":
    sys.exit(main())
