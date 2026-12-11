"""Calcule, pour chaque commune, la distance au plus proche équipement de chaque service.
Usage: python3 -I compute.py <data_dir> <pkg_communes_json> <out_json>
"""
import sys, json
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.spatial import cKDTree

data_dir, communes_json, out_path = sys.argv[1:4]
R = 6371.0

SERVICES = [
    # key, label, codes, filtre, garder les noms
    ("ecole", "École publique", ["C107", "C108", "C109"], "public", False),
    ("poste", "Bureau ou agence postale", ["A206", "A208"], None, False),
    ("medecin", "Médecin généraliste", ["D265"], None, False),
    ("fs", "France services", ["A128"], None, True),
    ("gare", "Gare de voyageurs", ["E107", "E108", "E109"], None, True),
    ("urgences", "Urgences", ["D106"], None, True),
    ("maternite", "Maternité", ["D107"], None, True),
]

def xyz(lon, lat):
    lon = np.radians(lon); lat = np.radians(lat)
    return np.c_[np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]

def chord_to_km(c):
    return 2 * R * np.arcsin(np.clip(c / 2, 0, 1))

codes = sorted({c for s in SERVICES for c in s[2]} | {"A129"})
eq = pq.read_table(f"{data_dir}/BPE25.parquet",
                   columns=["TYPEQU", "DEPCOM", "LIBCOM", "NOMRS", "SECTEUR", "LONGITUDE", "LATITUDE"],
                   filters=[("TYPEQU", "in", codes)]).to_pandas()
eq = eq.dropna(subset=["LONGITUDE", "LATITUDE"])

# --- Communes (arrondissements pour Paris, Lyon, Marseille, comme la BPE) ---
com = pd.DataFrame(json.load(open(communes_json)))
com = com[(com.type == "arrondissement-municipal") |
          ((com.type == "commune-actuelle") & ~com.code.isin(["75056", "69123", "13055"]))]
com = com[~com.departement.isin(["976"])]  # Mayotte : équipements non géolocalisés dans la BPE
com = com[["code", "nom", "departement", "population"]].copy()
com["population"] = com["population"].fillna(0).astype(int)

# Point de référence : la mairie (chef-lieu), sinon la médiane des équipements de la commune
mairie = eq[eq.TYPEQU == "A129"].groupby("DEPCOM")[["LONGITUDE", "LATITUDE"]].first()
com = com.join(mairie, on="code")
missing = com.LONGITUDE.isna()
if missing.any():
    allc = pq.read_table(f"{data_dir}/BPE25.parquet", columns=["DEPCOM", "LONGITUDE", "LATITUDE"]).to_pandas()
    med = allc.dropna().groupby("DEPCOM")[["LONGITUDE", "LATITUDE"]].median()
    fill = com.loc[missing, ["code"]].join(med, on="code")
    com.loc[missing, ["LONGITUDE", "LATITUDE"]] = fill[["LONGITUDE", "LATITUDE"]].values
print("communes sans mairie géolocalisée :", int(missing.sum()),
      "| encore sans position :", int(com.LONGITUDE.isna().sum()), file=sys.stderr)
com = com.dropna(subset=["LONGITUDE"]).reset_index(drop=True)

P = xyz(com.LONGITUDE.values, com.LATITUDE.values)
out = {
    "meta": {"source": "Insee, Base permanente des équipements 2025 ; populations : découpage administratif Etalab",
             "n": len(com)},
    "services": [],
    "communes": {
        "code": com.code.tolist(),
        "nom": com.nom.tolist(),
        "dep": com.departement.tolist(),
        "pop": com.population.tolist(),
        "lon": np.round(com.LONGITUDE.values, 4).tolist(),
        "lat": np.round(com.LATITUDE.values, 4).tolist(),
    },
    "km": {}, "near": {}, "places": {},
}
for key, label, cds, filt, keep_names in SERVICES:
    s = eq[eq.TYPEQU.isin(cds)]
    if filt == "public":
        s = s[s.SECTEUR == "1"]
    s = s.reset_index(drop=True)
    d, i = cKDTree(xyz(s.LONGITUDE.values, s.LATITUDE.values)).query(P, k=1)
    km = chord_to_km(d)
    stats = (np.median(km), km.max())
    km = np.round(km, 1).astype(object)
    if key == "gare":  # pas de réseau ferré de voyageurs en Outre-mer
        km[com.departement.str.startswith("97").values] = None
    out["km"][key] = km.tolist()
    out["services"].append({"key": key, "label": label, "count": len(s)})
    if keep_names:
        out["near"][key] = i.tolist()
        out["places"][key] = [[(n or "").title()[:60], c.title()] for n, c in zip(s.NOMRS.fillna(""), s.LIBCOM.fillna(""))]
    print(f"{key:10s} {len(s):6d} équipements | médiane {stats[0]:.1f} km | max {stats[1]:.1f} km (avant exclusion)", file=sys.stderr)

with open(out_path, "w") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
