import pandas as pd
import numpy as np
from pathlib import Path
from scipy.spatial import cKDTree as KDTree
import pyproj
import rustworkx as rx
import rustworkx_shortest_path         

def build_kdtree(nodes_df):
    return KDTree(nodes_df[["x", "y"]].values)

def latlon_to_node_idxs(ordered_df, kdtree, nodes_df, proj):
    utm_x, utm_y = proj(ordered_df["longitude"].values,
                        ordered_df["latitude"].values)
    dist, idx = kdtree.query(np.column_stack([utm_x, utm_y]), k=1)
    ordered_df["node_index"] = nodes_df.iloc[idx]["node_index"].values
    return ordered_df

def shortest_path_nodes(rust_G, u, v):
    try:
        path_map = rx.digraph_dijkstra_shortest_paths(rust_G, u, v, float)
        if len(path_map) > 0:
            path = list(path_map[next(iter(path_map))])
        else:
            path = []    
        # if len(path) >= 2:
        #     return path
    except RuntimeError:
        print(RuntimeError)
        exit(1)
    return path

def build_route_sequence(stop_nodes, rust_G):
    seq = [stop_nodes[0]]
    for u, v in zip(stop_nodes, stop_nodes[1:]):
        path = shortest_path_nodes(rust_G, u, v)
        seq.extend(path[1:])
    return seq

def generate_all_routes(nodes_fp, ordered_fp,
                        out_dir="route_outputs", timing_interval=900):
    nodes   = pd.read_csv(nodes_fp).rename(columns=str.lower)
    ordered = pd.read_csv(ordered_fp).rename(columns=str.lower)


    proj_utm16 = pyproj.Proj(proj="utm", zone=16, ellps="WGS84",
                             preserve_units=True)
    kdtree = build_kdtree(nodes)
    ordered = latlon_to_node_idxs(ordered, kdtree, nodes, proj_utm16)

    nodes["type"] = "point"
    bus_stop_nodes = ordered["node_index"].unique().tolist()
    nodes.loc[nodes["node_index"].isin(bus_stop_nodes), "type"] = "bus_stop"
    nodes.to_csv("updated_nodes_with_type.csv", index=False)

    shp_G, rust_G = rustworkx_shortest_path.run()

    out_dir = Path(out_dir)
    out_dir.mkdir(exist_ok=True, parents=True)

    group_cols = ["route_id", "direction"]
    for (rid, direc), grp in ordered.groupby(group_cols):
        stop_nodes = grp["node_index"].tolist()
        route_seq = build_route_sequence(stop_nodes, rust_G)

        nodes_timing = np.arange(len(route_seq))*timing_interval

        df = pd.DataFrame({
            "nodes_sequence": route_seq,
            "nodes_timing": nodes_timing,
            "osmid": nodes.set_index("node_index").loc[route_seq, "osmid"].fillna(-1).values
        })

        fname = f"route_info_{rid}_{direc}.csv".replace("/", "_")
        df.to_csv(out_dir / fname, index=False)
        print(f"✔ {fname} finshed， in total{len(route_seq)} ")

if __name__ == "__main__":
    generate_all_routes("updated_nodes.csv", "ordered_route.csv",
                        out_dir="route_outputs", timing_interval=10)
