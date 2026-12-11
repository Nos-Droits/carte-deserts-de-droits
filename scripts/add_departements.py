"""Ajoute les noms des départements au fichier de données de la carte.
Usage: python3 add_departements.py <departements.json> <data.json>
"""
import sys, json

deps_path, data_path = sys.argv[1:3]
d = json.load(open(data_path))
d["deps"] = {x["code"]: x["nom"] for x in json.load(open(deps_path))}
json.dump(d, open(data_path, "w"), ensure_ascii=False, separators=(",", ":"))
