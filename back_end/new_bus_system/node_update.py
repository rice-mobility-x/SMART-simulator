
import pandas as pd
import numpy as np
from scipy.spatial import cKDTree as KDTree
import pyproj

def update_node_types(nodes_fp, ordered_fp, updated_fp="updated_nodes.csv"):
    nodes = pd.read_csv(nodes_fp)
    ordered = pd.read_csv(ordered_fp)

    nodes.columns = nodes.columns.str.lower()
    ordered.columns = ordered.columns.str.lower()

    if "type" not in nodes.columns:
        nodes["type"] = "point"

    proj_utm16 = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)

    ordered["utm_x"], ordered["utm_y"] = proj_utm16(ordered["longitude"].values, ordered["latitude"].values)

    kdtree = KDTree(nodes[["x", "y"]].values)

    dist, idx = kdtree.query(ordered[["utm_x", "utm_y"]].values, k=1)
    nearest_node_indices = nodes.iloc[idx].index.unique()

    nodes.loc[:, "type"] = "point"
    nodes.loc[nearest_node_indices, "type"] = "bus_stop"

    # 
    nodes.to_csv(updated_fp, index=False)

    return updated_fp


if __name__ == "__main__":
    nodes_fp = "nodes.csv" 
    ordered_fp = "ordered_route.csv"  
    updated_fp = "updated_nodes.csv" 

    update_node_types(nodes_fp, ordered_fp, updated_fp)