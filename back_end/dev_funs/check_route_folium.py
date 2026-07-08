import os, csv, folium, pyproj
from collections import defaultdict
import shp_reader                    

shp_G = shp_reader.run()
nodes  = shp_G.nodes                  # index == node_id

# 32616 = EPSG:32616  (WGS‑84 / UTM zone 16N)
utm2wgs = pyproj.Transformer.from_crs(32616, 4326, always_xy=True).transform

type2color    = {"bus_stop": "red", "intersection": "blue", "point": "green"}
default_color = "gray"
neighbor_color = "yellow"              
edge_width = 2

input_path  = "../map_data/new_bus_system/new_routes"
output_path = "../new_bus_system/bus_route_with_neighbors_conditional"
os.makedirs(output_path, exist_ok=True)

def add_text_marker(map_obj, lat, lon, text, color="black"):
    folium.map.Marker(
        location=(lat, lon),
        icon=folium.DivIcon(
            html=f"""
            <div style="
                font-size:0.8vw;
                color:{color};
                text-shadow: 0px 0px 1px white;
                white-space: nowrap;">
                {text}
            </div>
            """
        )
    ).add_to(map_obj)


for root, _, files in os.walk(input_path, topdown=False):
    for fname in files:
        full_path = os.path.join(root, fname)
        if "route_info_14_Direction: Columbiana Rd And Greensprings" in full_path:
            if "/route_info" not in full_path or not full_path.endswith(".csv"):
                continue

            bus_complete_sp = []
            with open(full_path, newline="") as f:
                for row in csv.DictReader(f):
                    bus_complete_sp.append(int(row["nodes_sequence"]))

            route_set = set(bus_complete_sp)

            consec_pairs = {(a, b) for a, b in zip(bus_complete_sp, bus_complete_sp[1:])}
            consec_pairs |= {(b, a) for (a, b) in consec_pairs}

            first_node = nodes[bus_complete_sp[0]]
            lon0, lat0 = utm2wgs(first_node.long, first_node.lat)
            m = folium.Map(location=[lat0, lon0], zoom_start=14, tiles="CartoDB positron")

            neighbor_seen = set()         
            for nid in bus_complete_sp:
                n0 = nodes[nid]
                x0, y0 = n0.long, n0.lat
                lon0, lat0 = utm2wgs(x0, y0)

                for nbr_id in n0.next_Nodes.keys():
                    n1 = nodes[nbr_id]
                    lon1, lat1 = utm2wgs(n1.long, n1.lat)

                    color = "black" if (nid, nbr_id) in consec_pairs else neighbor_color
                    folium.PolyLine(
                        locations=[(lat0, lon0), (lat1, lon1)],
                        color=color,
                        weight=edge_width,
                        opacity=0.7,
                    ).add_to(m)

                    if nbr_id not in route_set and nbr_id not in neighbor_seen:
                        neighbor_seen.add(nbr_id)
                        folium.CircleMarker(
                            location=(lat1, lon1),
                            radius=4,
                            color="black",
                            weight=0.5,
                            fill=True,
                            fill_color=neighbor_color,
                            fill_opacity=1,
                            tooltip=f"{nbr_id}",         
                        ).add_to(m)

            for idx, nid in enumerate(bus_complete_sp):
                n = nodes[nid]
                lon, lat = utm2wgs(n.long, n.lat)
                fill_c = type2color.get(n.node_type, default_color)

                folium.CircleMarker(
                    location=(lat, lon),
                    radius=5,
                    color="black",
                    weight=0.6,
                    fill=True,
                    fill_color=fill_c,
                    fill_opacity=1,
                    tooltip=f"{idx}: {nid}",             
                ).add_to(m)
                add_text_marker(
                    m, lat, lon, f"{idx}: {nid}", color="black"
                )

            html_name = os.path.splitext(fname)[0] + ".html"
            out_file  = os.path.join(output_path, html_name)
            m.save(out_file)
            print(f"{out_file}")
