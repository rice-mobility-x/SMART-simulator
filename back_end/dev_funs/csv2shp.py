import pandas as pd
import geopandas as gpd
from shapely.geometry import Point, LineString
from pyproj import Proj

utm_proj = Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)

def utm_to_latlon(x, y):
    lon, lat = utm_proj(x, y, inverse=True)
    return lon, lat

nodes_df = pd.read_csv("../map_data/400k/nodes.csv")

nodes_df = nodes_df.drop(columns=["osmid"])  

nodes_df[['longitude', 'latitude']] = nodes_df.apply(lambda row: utm_to_latlon(row['x'], row['y']), axis=1, result_type="expand")

nodes_df = nodes_df.drop(columns=["x", "y", "node_index"])
# nodes_gdf = gpd.GeoDataFrame(
#     nodes_df,
#     geometry=[Point(xy) for xy in zip(nodes_df.longitude, nodes_df.latitude)],
#     crs="EPSG:4326"
# )

edges_df = pd.read_csv("../map_data/400k/edges.csv")

edges_df[['lon1', 'lat1']] = edges_df.apply(lambda row: utm_to_latlon(row['x1'], row['y1']), axis=1, result_type="expand")
edges_df[['lon2', 'lat2']] = edges_df.apply(lambda row: utm_to_latlon(row['x2'], row['y2']), axis=1, result_type="expand")
edges_df = edges_df.drop(columns=["x1", "y1", "x2", "y2"])

# save nodes_df and edges_df to csv
nodes_df.to_csv("nodes_ll.csv", index=False)
edges_df.to_csv("edges_ll.csv", index=False)

# edges_gdf = gpd.GeoDataFrame(
#     edges_df,
#     geometry=[LineString([(row['lon1'], row['lat1']), (row['lon2'], row['lat2'])]) for _, row in edges_df.iterrows()],
#     crs="EPSG:4326"
# )

# nodes_gdf.to_file("nodes.shp", driver="ESRI Shapefile")
# edges_gdf.to_file("edges.shp", driver="ESRI Shapefile")


# import geopandas as gpd
# # import ace_tools as tools

# nodes_gdf = gpd.read_file("nodes.shp")
# edges_gdf = gpd.read_file("edges.shp")

# print(1)
# tools.display_dataframe_to_user(name="Nodes Shapefile Data", dataframe=nodes_gdf)
# tools.display_dataframe_to_user(name="Edges Shapefile Data", dataframe=edges_gdf)
