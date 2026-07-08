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

def connect_sequence(seq, g: rx.PyDiGraph):

    if len(seq) < 2:             
        return seq

    new_seq = [seq[0]]
    for u, v in zip(seq, seq[1:]):
        if g.has_edge(u, v) or g.has_edge(v, u):
            new_seq.append(v)
            continue

        try:
            path_mapping = rx.digraph_dijkstra_shortest_paths(g, u, v, float)
            if len(path_mapping) > 0:
                sp = list(path_mapping[next(iter(path_mapping))])
            else:
                # # sp = [u]
                print(f"❌  {u}, {v} cannot be connected")
                exit(1)
            path = sp if sp[-1] == v else [u, v] 
            new_seq.extend(path[1:])
            print(f"✔️  {u} → {v} connected : {len(path)-2} inserted")
        except Exception as e:
            print(f"❌  {u}, {v} : {e}；")
            # new_seq.append(v)
            exit(1)

    
    return new_seq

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

    for (rid, direc), grp in s2r_map.groupby(["route_id", "direction"]):
        shape_ids = grp["shape_id"].unique()
        shp = shapes.loc[shapes["shape_id"].isin(shape_ids)].copy()
        shp.sort_values("shape_pt_sequence", inplace=True)

        shp["utm_x"], shp["utm_y"] = lonlat_to_utm(
            shp["shape_pt_lon"].values, shp["shape_pt_lat"].values
        )
        _, shp_idx = kdtree.query(shp[["utm_x", "utm_y"]].values, k=1)
        seq_ids = pd.Series(shp_idx).drop_duplicates().map(node_ids.__getitem__).tolist()
        seq_ids = connect_sequence(seq_ids, rust_G)
        
        stops = ordered[(ordered["route_id"] == rid) &
                        (ordered["direction"] == direc)].copy()

        stops["utm_x"], stops["utm_y"] = lonlat_to_utm(
            stops["longitude"].values, stops["latitude"].values
        )
        _, stop_idx = kdtree.query(stops[["utm_x", "utm_y"]].values, k=1)
        stop_nodes = node_ids[stop_idx]        

        missing = [n for n in stop_nodes if n not in seq_ids]

        for node_id in missing:
            cond = nodes["node_index"] == node_id
            if nodes.loc[cond, "type"].values[0] == "bus_stop":
                nodes.loc[cond, "type"] = "point"
                demoted_nodes.add(node_id)

        # seq_ids.extend(missing)

        # seen = set()
        # seq_ids = [x for x in seq_ids if not (x in seen or seen.add(x))]

        df = pd.DataFrame({
            "nodes_sequence": seq_ids,
            "nodes_timing" : np.round(np.cumsum(np.random.rand(len(seq_ids))), 2),
            "osmid": nodes.set_index("node_index").loc[seq_ids, "osmid"].values
        })

        df["osmid"].fillna(-1, inplace=True)

        fname = f"route_info_{rid}_{direc}.csv".replace("/", "_")
        df.to_csv(out_dir / fname, index=False)
        print(f"✔ {fname}，{len(df)} nodes， remove {len(missing)}")

    nodes.to_csv(updated_nodes_fp, index=False)
    print(f"✅ has downgrade {len(demoted_nodes)}  bus_stop to and save {updated_nodes_fp}")


if __name__ == "__main__":
    updated_nodes_fp = "updated_nodes.csv"
    shapes_fp = "shapes.csv"
    shape_map_fp = "shape_to_route_mapping.csv"
    ordered_fp = "ordered_route.csv"
    output_dir="routes"
    generate_routes(updated_nodes_fp, shapes_fp, shape_map_fp, ordered_fp, output_dir)