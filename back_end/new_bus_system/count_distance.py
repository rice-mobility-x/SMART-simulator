import pandas as pd
import numpy as np
df = pd.read_csv("shapes.csv")

df = df.sort_values(by=["shape_id", "shape_pt_sequence"]).reset_index(drop=True)

grouped = df.groupby("shape_id")
dist_list = []

for shape_id, sub in grouped:
    sub = sub.sort_values("shape_pt_sequence").reset_index(drop=True)
    lat = np.deg2rad(sub["shape_pt_lat"].values)
    lon = np.deg2rad(sub["shape_pt_lon"].values)
    
    R = 6371000  
    dlat = lat[1:] - lat[:-1]
    dlon = lon[1:] - lon[:-1]
    a = np.sin(dlat/2)**2 + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(dlon/2)**2
    c = 2 * np.arcsin(np.sqrt(a))
    dists = R * c  
    
    avg_d = dists.mean() if len(dists) > 0 else np.nan
    dist_list.append({"shape_id": shape_id, "avg_point_distance": avg_d})

avg_dist_per_shape_hav = pd.DataFrame(dist_list)
print(avg_dist_per_shape_hav)