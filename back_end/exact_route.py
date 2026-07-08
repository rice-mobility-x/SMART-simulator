import heapq
import pickle
from itertools import groupby

import numpy as np
import pandas as pd
from shapely.geometry import LineString
from pyproj import Transformer
from tqdm import tqdm

input_dir = "/home/zz123/Dev/crawler/data/"
SHAPES_CSV = input_dir + "shapes.csv"
MAPPING_CSV = input_dir + "shape_to_route_mapping.csv"
OUT_PKL = "shape_node_paths.pkl"

CRS_WGS84 = "EPSG:4326"
CRS_NET = "EPSG:32616"  # UTM 16N
DENSIFY_STEP = 10  # m
MAX_SNAP_DIST = 50

from shp_reader import run as build_shp_G

shp_G = build_shp_G()

nodes = shp_G.nodes
kdtree = shp_G.kdtree  # cKDTree
tf_to_net = Transformer.from_crs(CRS_WGS84, CRS_NET, always_xy=True)


def neighbors(nid):
    return set(nodes[nid].next_Nodes.keys())


def dijkstra_path(start, goal):
    if start == goal:
        return [start]
    dist = {start: 0.0}
    prev = {}
    pq = [(0.0, start)]
    while pq:
        d_u, u = heapq.heappop(pq)
        if u == goal:
            break
        if d_u > dist[u]:
            continue
        for v in neighbors(u):
            w_uv = np.hypot(nodes[u].long - nodes[v].long,
                            nodes[u].lat - nodes[v].lat)
            alt = d_u + w_uv
            if alt < dist.get(v, 1e20):
                dist[v] = alt
                prev[v] = u
                heapq.heappush(pq, (alt, v))
    if goal not in dist:
        return None
    path = [goal]
    while path[-1] != start:
        path.append(prev[path[-1]])
    path.reverse()
    return path


def densify(line_utm, step=DENSIFY_STEP):
    n_pts = max(int(np.ceil(line_utm.length / step)), 2)
    return [line_utm.interpolate(d) for d in np.linspace(0, line_utm.length, n_pts)]


def snap_points(pts):
    xy = np.array([[p.x, p.y] for p in pts])
    dist, idx = kdtree.query(xy, k=1)
    ok = dist <= MAX_SNAP_DIST
    snapped = idx[ok]  # kd-tree index is node_id
    return [n for n, _ in groupby(snapped)]


def simplify_path(path):
    """degree = 2 and no loops"""
    # no loop
    idx, stack = {}, []
    for n in path:
        if n in idx:
            cut = idx[n] + 1
            for rm in stack[cut:]:
                idx.pop(rm, None)
            stack = stack[:cut]
        else:
            idx[n] = len(stack)
            stack.append(n)

    # ensure continuity
    i = 0
    while i < len(stack) - 1:
        u, v = stack[i], stack[i + 1]
        if v not in neighbors(u):
            seg = dijkstra_path(u, v)
            if seg is None:
                stack.pop(i + 1)  # delete if no path
                continue
            stack[i: i + 2] = seg
            return simplify_path(stack)  # may introduce new loops, recurse
        i += 1

    # degree check
    while True:
        deg = {n: 0 for n in stack}
        for a, b in zip(stack[:-1], stack[1:]):
            deg[a] += 1
            deg[b] += 1
        drop = [n for n in stack[1:-1] if deg[n] != 2]
        if not drop:
            break
        stack = [n for n in stack if n not in drop]
    return stack if len(stack) >= 2 else []


def line_to_node_path(lon, lat):
    x, y = tf_to_net.transform(lon, lat)
    line_utm = LineString(np.column_stack([x, y]))
    pts_dense = densify(line_utm)
    snapped = snap_points(pts_dense)
    if len(snapped) < 2:
        return []
    # sew segments
    raw = []
    for u, v in zip(snapped[:-1], snapped[1:]):
        seg = dijkstra_path(u, v)
        if seg is None:
            return []
        raw.extend(seg[:-1])
    raw.append(snapped[-1])
    return simplify_path(raw)


need_shape_ids = (
    pd.read_csv(MAPPING_CSV, usecols=["shape_id"])
    .drop_duplicates()["shape_id"].astype(str).tolist()
)
shapes = (
    pd.read_csv(SHAPES_CSV,
                usecols=["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"])
    .astype({"shape_id": str})
    .query("shape_id in @need_shape_ids")
    .sort_values(["shape_id", "shape_pt_sequence"])
)

shape_node_paths = {}
for shape_id, grp in tqdm(shapes.groupby("shape_id"), total=len(need_shape_ids),
                          desc="matching"):
    lon = grp["shape_pt_lon"].values
    lat = grp["shape_pt_lat"].values
    node_path = line_to_node_path(lon, lat)
    if node_path:
        shape_node_paths[shape_id] = node_path
    else:
        print(f"[SKIP] {shape_id}")

print(f"\nfinish {len(shape_node_paths)} / {len(need_shape_ids)}")

with open(OUT_PKL, "wb") as f:
    pickle.dump(shape_node_paths, f)
print(f"written to {OUT_PKL}")
