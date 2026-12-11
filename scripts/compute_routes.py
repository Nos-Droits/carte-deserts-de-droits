"""Temps de route vers l'équipement le plus proche, pour chaque commune et chaque service.
Usage: python3 -I compute_routes.py <graphe.npz> <BPE25.parquet> <data.json> [filtre_departement]

Un seul calcul de plus court chemin par service : une « super-source » est reliée à tous
les équipements du service, et Dijkstra donne d'un coup le temps vers le plus proche
pour chaque nœud du réseau. Communes et équipements se raccrochent au nœud routier
le plus proche (trajet d'approche compté à 30 km/h, distance × 1,3).
"""
import sys, json, time
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra, connected_components
from scipy.spatial import cKDTree

graph_path, bpe_path, data_path = sys.argv[1:4]
depfilter = sys.argv[4] if len(sys.argv) > 4 else None
t0 = time.time()
R = 6371000.0
APPROACH = 1.3 / (30 / 3.6)  # secondes par mètre à vol d'oiseau
MIN_COMPONENT = 30

g = np.load(graph_path)
u, v, w = g["u"].astype(np.int64), g["v"].astype(np.int64), g["w"].astype(np.float64)
w = np.maximum(w, 0.01)
n = len(g["lon"])

def xyz(lon, lat):
    lon = np.radians(lon); lat = np.radians(lat)
    return np.c_[np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]

K_SNAP = 4  # plusieurs points d'accroche : évite de ne se raccrocher qu'à une autoroute voisine

def snap(lon, lat):
    d, i = tree.query(xyz(lon, lat), k=K_SNAP)
    return okidx[i], 2 * R * np.arcsin(np.clip(d / 2, 0, 1)) * APPROACH

# Recoudre le réseau : un cul-de-sac (fin de bac, route coupée par une rue résidentielle
# non gardée) est relié au nœud le plus proche d'une autre composante, à moins de 1 km.
G = coo_matrix((w, (u, v)), shape=(n, n)).tocsr()
_, lab0 = connected_components(G, directed=False)
deg = np.bincount(np.r_[u, v], minlength=n)
ends = np.flatnonzero(deg == 1)
P_all = xyz(g["lon"].astype(np.float64), g["lat"].astype(np.float64))
tree_all = cKDTree(P_all)
dd, ii = tree_all.query(P_all[ends], k=12, distance_upper_bound=1000 / R)
bu, bv, bw = [], [], []
for e, drow, irow in zip(ends, dd, ii):
    for dist_, j in zip(drow, irow):
        if not np.isfinite(dist_):
            break
        if lab0[j] != lab0[e]:
            bu.append(e); bv.append(j); bw.append(dist_ * R * APPROACH + 0.01)
            break
u = np.r_[u, bu].astype(np.int64); v = np.r_[v, bv].astype(np.int64); w = np.r_[w, bw]
G = coo_matrix((w, (u, v)), shape=(n, n)).tocsr()
ncomp, lab = connected_components(G, directed=False)
print(f"liaisons ajoutées entre composantes : {len(bu)}", file=sys.stderr)
size = np.bincount(lab)
okidx = np.flatnonzero(size[lab] >= MIN_COMPONENT)
tree = cKDTree(xyz(g["lon"][okidx].astype(np.float64), g["lat"][okidx].astype(np.float64)))
print(f"graphe {n} nœuds, {len(w)} arêtes, {ncomp} composantes ; raccordables {len(okidx)} ; {time.time()-t0:.0f}s", file=sys.stderr, flush=True)

D = json.load(open(data_path))
c = D["communes"]
clon, clat = np.array(c["lon"]), np.array(c["lat"])
cnode, csnap = snap(clon, clat)
sel = np.ones(len(clon), bool) if not depfilter else np.array([x.startswith(depfilter) for x in c["dep"]])

SERV = {"ecole": (["C107", "C108", "C109"], True), "poste": (["A206", "A208"], False), "medecin": (["D265"], False),
        "fs": (["A128"], False), "gare": (["E107", "E108", "E109"], False), "urgences": (["D106"], False), "maternite": (["D107"], False)}
eq = pq.read_table(bpe_path, columns=["TYPEQU", "SECTEUR", "LONGITUDE", "LATITUDE"],
                   filters=[("TYPEQU", "in", sorted({x for s in SERV.values() for x in s[0]}))]).to_pandas().dropna(subset=["LONGITUDE"])

D.setdefault("min", {}); D.setdefault("est", {})
for key, (codes, public) in SERV.items():
    s = eq[eq.TYPEQU.isin(codes)]
    if public:
        s = s[s.SECTEUR == "1"]
    fnode, fsnap = snap(s.LONGITUDE.values, s.LATITUDE.values)
    # super-source S = n, reliée à chaque équipement par son temps d'approche
    fs_ = pd.Series(fsnap.ravel())
    fn_ = fnode.ravel()
    fac_of = np.repeat(np.arange(len(s)), K_SNAP)
    best = fs_.groupby(fn_).min()
    best_fac = pd.Series(fac_of[fs_.groupby(fn_).idxmin().values], index=best.index)  # équipement retenu pour chaque nœud raccordé
    GS = coo_matrix((np.r_[w, best.values + 0.01], (np.r_[u, np.full(len(best), n)], np.r_[v, best.index.values])), shape=(n + 1, n + 1)).tocsr()
    dist, pred = dijkstra(GS, directed=False, indices=n, return_predecessors=True)
    if key in D.get("near", {}):  # remonter le chemin jusqu'à l'équipement atteint
        cur = cnode1.copy(); live = np.isfinite(dist[cur])
        while live.any():
            p = pred[cur[live]]
            stop = p == n
            idx = np.flatnonzero(live)
            live[idx[stop | (p < 0)]] = False
            cur[idx[~stop & (p >= 0)]] = p[~stop & (p >= 0)]
        near = D["near"][key]
        for i in np.flatnonzero(np.isfinite(dist[cnode1]) & sel):
            near[i] = int(best_fac[cur[i]])
    cand = dist[cnode] + csnap
    jbest = np.argmin(cand, axis=1)
    tsec = cand[np.arange(len(cand)), jbest]
    cnode1 = cnode[np.arange(len(cand)), jbest]
    direct = np.array([k if k is not None else np.inf for k in D["km"][key]]) * 1000 * APPROACH
    short = direct <= 3000 * APPROACH  # équipement à moins de 3 km : on garde le trajet direct s'il est plus court
    tsec = np.where(short, np.minimum(tsec, direct), tsec)
    old_km = D["km"][key]
    mins, est = [], []
    for i in range(len(clon)):
        if old_km[i] is None:
            mins.append(None); continue
        if not np.isfinite(tsec[i]):  # pas de liaison routière connue (île sans bac, intérieur de la Guyane…)
            r = old_km[i] * 1.3
            m = r / 40 * 60 if r <= 5 else 7.5 + (r - 5) / 70 * 60
            mins.append(round(m)); est.append(i)
        else:
            mins.append(round(tsec[i] / 60))
    if depfilter and key in D["min"]:  # mise à jour partielle
        prev = D["min"][key]
        mins = [m if sel[i] else prev[i] for i, m in enumerate(mins)]
        est = sorted(set(j for j in D["est"].get(key, []) if not sel[j]) | set(j for j in est if sel[j]))
    D["min"][key] = mins
    D["est"][key] = est
    ok = np.array([m for i, m in enumerate(mins) if m is not None and sel[i]])
    if len(ok) == 0:
        continue
    print(f"{key:10s} médiane {np.median(ok):.0f} min, max {ok.max()} min, estimées {sum(1 for j in est if sel[j])} ; {time.time()-t0:.0f}s", file=sys.stderr, flush=True)

D["meta"]["routing"] = "Temps de route calculés sur le réseau OpenStreetMap (contributeurs OSM, ODbL)"
json.dump(D, open(data_path, "w"), ensure_ascii=False, separators=(",", ":"))
