"""Construit un graphe routier simplifié (voitures) à partir d'un extrait OpenStreetMap.
Usage: python3 -I build_graph.py <fichier.osm.pbf> <dossier_travail> <sortie.npz>

Routes gardées : autoroutes → rues résidentielles (+ bretelles) et bacs (route=ferry).
Les voies de service et chemins sont écartés : on s'y raccroche au point le plus
proche lors du calcul (voir compute_routes.py).
"""
import sys, re, time
from array import array
import numpy as np
import osmium

pbf, workdir, out = sys.argv[1:4]
t0 = time.time()

SPEED = {  # km/h par défaut, proches du profil voiture d'OSRM
    "motorway": 110, "motorway_link": 60, "trunk": 85, "trunk_link": 50,
    "primary": 70, "primary_link": 45, "secondary": 60, "secondary_link": 40,
    "tertiary": 50, "tertiary_link": 35, "unclassified": 40, "residential": 25, "living_street": 10,
}
FERRY_KMH, FERRY_WAIT_S = 25, 20 * 60
NOACCESS = {"no", "private"}

def maxspeed(tag):
    if not tag:
        return None
    m = re.match(r"\s*(\d+)", tag)
    if m:
        v = int(m.group(1))
        return v * 1.609 if "mph" in tag else v
    return {"FR:urban": 50, "FR:rural": 80, "FR:motorway": 130, "FR:walk": 10, "FR:zone30": 30}.get(tag.strip())

def duration_tag(tag):
    if not tag:
        return None
    p = tag.split(":")
    try:
        if len(p) == 2: return int(p[0]) * 3600 + int(p[1]) * 60
        if len(p) == 3: return int(p[0]) * 3600 + int(p[1]) * 60 + int(p[2])
        return float(tag) * 60
    except ValueError:
        return None

refs, lon, lat, cum, wstart = array("q"), array("d"), array("d"), array("f"), array("q")
R = 6371000.0
n_ways = 0

fp = (osmium.FileProcessor(pbf)
      .with_locations(f"sparse_file_array,{workdir}/nodes.idx")
      .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
      .with_filter(osmium.filter.TagFilter(("highway", "motorway"), ("highway", "motorway_link"), ("highway", "trunk"),
                                           ("highway", "trunk_link"), ("highway", "primary"), ("highway", "primary_link"),
                                           ("highway", "secondary"), ("highway", "secondary_link"), ("highway", "tertiary"),
                                           ("highway", "tertiary_link"), ("highway", "unclassified"), ("highway", "residential"),
                                           ("highway", "living_street"), ("route", "ferry"))))
for w in fp:
    tg = w.tags
    hw = tg.get("highway")
    ferry = tg.get("route") == "ferry"
    if not ferry and (tg.get("access") in NOACCESS or tg.get("motor_vehicle") in NOACCESS or tg.get("motorcar") in NOACCESS or tg.get("area") == "yes"):
        continue
    if ferry and tg.get("motor_vehicle") == "no" and tg.get("motorcar") == "no":
        pass  # bac piéton : on le garde, l'accès aux services compte aussi sans voiture
    try:
        xs = [(n.ref, n.lon, n.lat) for n in w.nodes]
    except osmium.InvalidLocationError:
        xs = [(n.ref, n.location.lon, n.location.lat) for n in w.nodes if n.location.valid()]
    if len(xs) < 2:
        continue
    a = np.array(xs)
    la, lo = np.radians(a[:, 2]), np.radians(a[:, 1])
    dl = np.sin((la[1:] - la[:-1]) / 2) ** 2 + np.cos(la[1:]) * np.cos(la[:-1]) * np.sin((lo[1:] - lo[:-1]) / 2) ** 2
    seg = 2 * R * np.arcsin(np.sqrt(dl))  # mètres
    total = seg.sum()
    if ferry:
        d = duration_tag(tg.get("duration"))
        secs = (d if d else total / (FERRY_KMH / 3.6)) + FERRY_WAIT_S
        t = np.concatenate([[0], np.cumsum(seg) / max(total, 1) * secs])
    else:
        v = SPEED[hw]
        ms = maxspeed(tg.get("maxspeed"))
        if ms:
            v = min(v, ms * 0.9) if hw.startswith(("motorway", "trunk")) else min(v, ms * 0.8)
        v = max(v, 5)
        t = np.concatenate([[0], np.cumsum(seg) / (v / 3.6)])
    wstart.append(len(refs))
    refs.extend(a[:, 0].astype(np.int64).tolist())
    lon.extend(a[:, 1].tolist()); lat.extend(a[:, 2].tolist())
    cum.extend(t.astype(np.float32).tolist())
    n_ways += 1
    if n_ways % 1000000 == 0:
        print(f"{n_ways} voies, {len(refs)} points, {time.time()-t0:.0f}s", file=sys.stderr, flush=True)

print(f"lecture terminée : {n_ways} voies, {len(refs)} points, {time.time()-t0:.0f}s", file=sys.stderr, flush=True)
refs = np.frombuffer(refs, dtype=np.int64)
lon = np.frombuffer(lon, dtype=np.float64); lat = np.frombuffer(lat, dtype=np.float64)
cum = np.frombuffer(cum, dtype=np.float32)
ws = np.frombuffer(wstart, dtype=np.int64)
we = np.append(ws[1:], len(refs)) - 1

uniq, inv, cnt = np.unique(refs, return_inverse=True, return_counts=True)
isnode = cnt[inv] >= 2
isnode[ws] = True; isnode[we] = True
P = np.flatnonzero(isnode)
wid = np.zeros(len(refs), dtype=np.int64); wid[ws[1:]] = 1; wid = np.cumsum(wid)
same = wid[P[:-1]] == wid[P[1:]]
a, b = P[:-1][same], P[1:][same]
w = (cum[b] - cum[a]).astype(np.float32)
u, v = inv[a], inv[b]
keep = u != v
u, v, w = u[keep], v[keep], w[keep]

# renuméroter uniquement les nœuds du graphe
used = np.unique(np.concatenate([u, v]))
remap = np.full(len(uniq), -1, dtype=np.int64); remap[used] = np.arange(len(used))
first = np.full(len(uniq), -1, dtype=np.int64); first[inv[::-1]] = np.arange(len(refs))[::-1]
nlon, nlat = lon[first[used]], lat[first[used]]
np.savez(out, u=remap[u].astype(np.int32), v=remap[v].astype(np.int32), w=w, lon=nlon.astype(np.float32), lat=nlat.astype(np.float32))
print(f"graphe : {len(used)} nœuds, {len(w)} arêtes, {time.time()-t0:.0f}s", file=sys.stderr)
