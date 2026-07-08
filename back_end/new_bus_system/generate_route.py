# Xinyuan's Method
import pyproj
from scipy.spatial import cKDTree as KDTree
import pandas as pd, numpy as np
from pathlib import Path
import sys
sys.path.append("/home/zz123/Dev/repast_sim_new/new_network_based") 
import rustworkx_shortest_path
import rustworkx as rx

shp_G, rust_G = rustworkx_shortest_path.run()


proj_utm16 = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)

def lonlat_to_utm(lon, lat):
    return proj_utm16(lon, lat)
import math
import rustworkx as rx

def build_route(seq_ids, stop_nodes, nodes_df, g: rx.PyDiGraph,
                sample_dist=100):


    def dist(u, v):
        dx = nodes_df.loc[nodes_df.node_index == u, "x"].values[0] - \
             nodes_df.loc[nodes_df.node_index == v, "x"].values[0]
        dy = nodes_df.loc[nodes_df.node_index == u, "y"].values[0] - \
             nodes_df.loc[nodes_df.node_index == v, "y"].values[0]
        return math.hypot(dx, dy)

    stop_set = set(stop_nodes)
    seq_no_stops = [n for n in seq_ids if n not in stop_set]

    sampled = [seq_no_stops[0]]
    accum = 0.0
    for u, v in zip(seq_no_stops, seq_no_stops[1:]):
        accum += dist(u, v)
        if accum >= sample_dist:
            sampled.append(v)
            accum = 0.0
    if sampled[-1] != seq_no_stops[-1]:
        sampled.append(seq_no_stops[-1])

    sampled_set = set(sampled)

    base_seq = [n for n in seq_ids if (n in stop_set) or (n in sampled_set)]

    route_seq = []
    for u, v in zip(base_seq, base_seq[1:]):
        route_seq.append(u)

        if g.has_edge(u, v) or g.has_edge(v, u):
            continue

        try:
            path_map = rx.digraph_dijkstra_shortest_paths(g, u, v, float)
            path = list(path_map[next(iter(path_map))])
            if len(path) > 1:
                route_seq.extend(path[1:-1])
        except RuntimeError:
            pass

    route_seq.append(base_seq[-1])
    final_seq = [route_seq[0]]
    for nid in route_seq[1:]:
        if nid != final_seq[-1]:
            final_seq.append(nid)

    return final_seq


def generate_routes(updated_nodes_fp, shapes_fp, shape_map_fp,
                    ordered_fp, output_dir="routes"):
    nodes   = pd.read_csv(updated_nodes_fp).rename(columns=str.lower)
    shapes  = pd.read_csv(shapes_fp).rename(columns=str.lower)
    s2r_map = pd.read_csv(shape_map_fp).rename(columns=str.lower)
    ordered = pd.read_csv(ordered_fp).rename(columns=str.lower)

    kdtree     = KDTree(nodes[["x", "y"]].values)
    node_ids   = nodes["node_index"].values
    node_osmid = nodes["osmid"].values
    demoted_nodes = set()

    out_dir = Path(output_dir); out_dir.mkdir(parents=True, exist_ok=True)

    total_missing = 0

    for (rid, direc), grp in s2r_map.groupby(["route_id", "direction"]):
        shape_ids = grp["shape_id"].unique()
        shp = shapes.loc[shapes["shape_id"].isin(shape_ids)].copy()
        shp.sort_values("shape_pt_sequence", inplace=True)

        shp["utm_x"], shp["utm_y"] = lonlat_to_utm(
            shp["shape_pt_lon"].values, shp["shape_pt_lat"].values
        )
        _, shp_idx = kdtree.query(shp[["utm_x", "utm_y"]].values, k=1)
        seq_ids = pd.Series(shp_idx).drop_duplicates().map(node_ids.__getitem__).tolist()
        # seq_ids = connect_sequence(seq_ids, rust_G)
        
        stops = ordered[(ordered["route_id"] == rid) &
                        (ordered["direction"] == direc)].copy()

        stops["utm_x"], stops["utm_y"] = lonlat_to_utm(
            stops["longitude"].values, stops["latitude"].values
        )
        _, stop_idx = kdtree.query(stops[["utm_x", "utm_y"]].values, k=1)
        stop_nodes = node_ids[stop_idx]        

        real_stop_nodes = [n for n in stop_nodes if n in seq_ids]
        missing = [n for n in stop_nodes if n not in seq_ids]
        print(f"Missing nodes for route {rid}, direction {direc}: {len(missing)}")
        total_missing += len(missing)


        route_seq = build_route(seq_ids, real_stop_nodes, nodes, rust_G, sample_dist=100)

        # pd.Series(route_seq, name="node_id").to_csv(
        #     out_dir / f"route_info_{rid}_{direc}.csv", index=False
        # )

        df = pd.DataFrame({
            "nodes_sequence": route_seq,
            "nodes_timing" : np.round(np.cumsum(np.random.rand(len(route_seq))), 2),
            "osmid": nodes.set_index("node_index").loc[route_seq, "osmid"].values
        })

        df["osmid"].fillna(-1, inplace=True)

        fname = f"route_info_{rid}_{direc}.csv".replace("/", "_")
        df.to_csv(out_dir / fname, index=False)
    print(f"Total missing nodes: {total_missing}")





if __name__ == "__main__":
    updated_nodes_fp = "nodes1.csv"
    shapes_fp = "shapes.csv"
    shape_map_fp = "shape_to_route_mapping.csv"
    ordered_fp = "ordered_route.csv"
    output_dir="new_routes"
    generate_routes(updated_nodes_fp, shapes_fp, shape_map_fp, ordered_fp, output_dir)