import numpy as np
import pandas as pd
import pyproj
from sklearn.neighbors import BallTree

# 读取节点数据
nodes = pd.read_csv('../map_data/new_bus_system/nodes.csv')
utm_longLat = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)
lngs, lats = utm_longLat(nodes['x'], nodes['y'], inverse=True)

# 预构建BallTree
nodes_latlng_rad = np.radians(np.c_[lats, lngs])
tree = BallTree(nodes_latlng_rad, metric='haversine')

EARTH_RADIUS_M = 6371000.0


def process_single_chunk(chunk, tree):
    """处理单个数据块"""

    def query_nearest(lat_col, lng_col):
        lat = chunk[lat_col].to_numpy(float)
        lng = chunk[lng_col].to_numpy(float)
        mask = ~np.isnan(lat) & ~np.isnan(lng)

        q_rad = np.radians(np.c_[lat[mask], lng[mask]])
        dist_rad, idx = tree.query(q_rad, k=1)

        full_idx = np.full(len(lat), -1, dtype=int)
        full_idx[mask] = idx.ravel()
        return full_idx

    chunk['idx.or'] = query_nearest('lat.or', 'lon.or')
    chunk['idx.de'] = query_nearest('lat.de', 'lon.de')

    return chunk[['idx.or', 'idx.de', 'trip_seq.or']]


# 分块处理大文件
print("开始处理大文件...")
chunks = []
for i, chunk in enumerate(pd.read_csv(
        '../SMART/Synthetic_trip_table_with_transit_updated1.csv',
        usecols=['trip_seq.or', 'lon.or', 'lat.or', 'lon.de', 'lat.de'],
        chunksize=50000
)):
    processed = process_single_chunk(chunk, tree)
    chunks.append(processed)
    if (i + 1) % 10 == 0:
        print(f"已处理 {(i + 1) * 50000} 行...")

ff_data = pd.concat(chunks, ignore_index=True)

# 计算众数
mode_map = (
    ff_data.groupby(['idx.or', 'idx.de'], sort=False)['trip_seq.or']
    .agg(lambda s: s.value_counts().index[0])
    .reset_index()
)

# 合并数据
original_data = pd.read_csv('/home/zz123/Dev/repast-sim/new_network_based/SMART/sorted_trips_nodes_update.csv')
df2_merged = original_data.merge(mode_map, on=['idx.or', 'idx.de'], how='left')
n_missing = df2_merged['trip_seq.or'].isna().sum()
df2_final = df2_merged.dropna(subset=['trip_seq.or'])

print(f'从表2中删除的行数: {n_missing}')
df2_final.to_csv('./add_trip_purpose.csv', index=False)