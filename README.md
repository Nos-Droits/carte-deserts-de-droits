# Carte des déserts de droits

Combien de temps faut-il, depuis chaque commune de France, pour rejoindre l'école publique, la poste, le médecin généraliste, l'espace France services, la gare, les urgences ou la maternité les plus proches ?

Cette carte interactive répond commune par commune, pour les 34 898 communes de métropole, de Guadeloupe, de Martinique, de Guyane et de La Réunion. On choisit un service et un seuil (15 min, 30 min…) et on voit combien d'habitants restent au-delà, quels départements sont les plus touchés et la fiche détaillée de chaque commune.

C'est un outil citoyen, non lucratif, au code et aux données ouverts.

**Voir la carte : https://nos-droits.github.io/carte-deserts-de-droits/**

Le site est publié depuis la branche `gh-pages`, qui contient une copie du dossier `site/`. Après un nouveau calcul, recopiez `site/index.html` et `site/data.json` dans cette branche.

## Comment c'est calculé

1. **Équipements** : la [Base permanente des équipements 2025](https://www.insee.fr/fr/statistiques/8217525) de l'Insee (géolocalisée).
2. **Communes et populations** : le [découpage administratif](https://www.npmjs.com/package/@etalab/decoupage-administratif) d'Etalab. Le point de départ de chaque commune est sa mairie.
3. **Réseau routier** : l'extrait France d'[OpenStreetMap](https://www.openstreetmap.org) (des autoroutes aux rues résidentielles, bretelles et bacs compris), avec une vitesse par type de route, plafonnée par les limitations indiquées dans OSM.
4. **Temps d'accès** : un seul calcul de plus court chemin (Dijkstra) par service. Une « super-source » est reliée à tous les équipements du service, ce qui donne d'un coup, pour chaque point du réseau, le temps vers l'équipement le plus proche. Communes et équipements se raccrochent aux quatre points du réseau les plus proches (approche comptée à 30 km/h), ce qui évite de ne se raccrocher qu'à une autoroute voisine. Les culs-de-sac du réseau sont recousus au réseau voisin à moins de 1 km, et un équipement situé à moins de 3 km reste accessible en trajet direct si c'est plus court.

### Limites

- Temps sans embouteillages ni feux : ils sont plutôt optimistes, surtout en ville.
- Les bacs comptent 20 minutes d'attente par traversée, quelle que soit leur fréquence réelle.
- Les gares comptent sans tenir compte de la fréquence des trains ; il n'y a pas de réseau ferré de voyageurs en Outre-mer.
- La catégorie « urgences » de l'Insee regroupe services d'urgences et antennes SAMU-SMUR.
- Quand aucune liaison routière n'existe dans OSM (île sans bac, intérieur de la Guyane), le temps est une estimation à vol d'oiseau, signalée comme telle sur la carte.
- Mayotte n'est pas couverte : ses équipements ne sont pas géolocalisés dans la BPE.
- Les écoles sont les écoles publiques (maternelles, primaires, élémentaires) ; la poste regroupe bureaux et agences postales, sans les relais commerçants.

## Refaire le calcul

Prérequis : Python 3.11+, environ 8 Go de RAM et 30 Go de disque libre (l'index temporaire des nœuds OSM pèse une dizaine de Go).

```bash
pip install pandas pyarrow scipy osmium

# 1. Données
mkdir -p data osm
curl -L -o data/BPE25.parquet https://www.insee.fr/fr/statistiques/fichier/8217525/BPE25.parquet
npm pack @etalab/decoupage-administratif && tar -xzf etalab-decoupage-administratif-*.tgz
curl -L -o osm/FR.osm.pbf https://osm.download.movisda.io/admin/FR-latest.osm.pbf

# 2. Communes, distances à vol d'oiseau et équipements les plus proches
python3 scripts/compute.py data package/data/communes.json site/data.json
python3 scripts/add_departements.py package/data/departements.json site/data.json

# 3. Graphe routier (30 à 60 min pour la France) puis temps de route (moins d'une minute)
python3 scripts/build_graph.py osm/FR.osm.pbf osm osm/graph.npz
python3 scripts/compute_routes.py osm/graph.npz data/BPE25.parquet site/data.json
```

Puis servez le dossier `site/` avec n'importe quel serveur statique (`python3 -m http.server -d site`).

## Contribuer

Idées bienvenues : ajouter un service (pharmacie, collège, PMI…), tenir compte des transports en commun, comparer avec les années précédentes, signaler une commune dont le temps paraît faux.

## Licences

- Code : MIT (voir `LICENSE`).
- Données dérivées (`site/data.json`) : les temps de route sont calculés à partir d'OpenStreetMap, © contributeurs OpenStreetMap, sous licence [ODbL](https://opendatacommons.org/licenses/odbl/). Les données de l'Insee et d'Etalab sont sous Licence Ouverte 2.0.
