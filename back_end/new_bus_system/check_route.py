
import pyproj
import folium
import shp_reader  

bus_complete_sp = [36262, 36650, 36457, 36333]


type2color = {
    "bus_stop":     "red",
    "intersection": "blue",
    "point":        "green",
}

_transformer = pyproj.Transformer.from_crs(32616, 4326, always_xy=True)

def utm_to_latlon(easting: float, northing: float) -> tuple[float, float]:
    lon, lat = _transformer.transform(easting, northing)
    return lat, lon     

shp_G = shp_reader.run()
nodes = shp_G.nodes

start_node = nodes[bus_complete_sp[0]]
m = folium.Map(location=utm_to_latlon(start_node.long, start_node.lat), zoom_start=13)

poly_coords = [utm_to_latlon(nodes[nid].long, nodes[nid].lat) for nid in bus_complete_sp]
folium.PolyLine(poly_coords, color="black", weight=3, opacity=0.6).add_to(m)

for idx, nid in enumerate(bus_complete_sp):
    node = nodes[nid]
    color = type2color.get(node.node_type, "gray")

    folium.CircleMarker(
        location=utm_to_latlon(node.long, node.lat),
        radius=4,
        color=color,
        fill=True,
        fill_opacity=0.9,
        popup=f"{idx}: {nid} (type: {node.node_type})"
    ).add_to(m)

m.save("bus_route_with_labels.html")
print("✔ finished bus_route_with_labels.html")
