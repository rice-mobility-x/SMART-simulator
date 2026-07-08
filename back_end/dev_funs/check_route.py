import matplotlib.pyplot as plt
from collections import defaultdict
import shp_reader   
import numpy as np

shp_G = shp_reader.run()          
nodes  = shp_G.nodes             

input_path = "../map_data/new_bus_system/new_routes"
output_path = "../new_bus_system/bus_route_with_neighbors_conditional"
# get csv files in the directory
import os
import csv
for root, dirs, files in os.walk(input_path, topdown=False):
    for name in files:
        full_path = os.path.join(root, name)
        if '/route_info' in full_path and full_path.endswith('.csv'):
            print('check ' + full_path)
            with open(full_path, 'r') as file:
                bus_complete_sp = []
                rows = csv.DictReader(file)
                for row in rows:
                    bus_complete_sp.append(int(row['nodes_sequence']))


                # bus_complete_sp =
                route_set = set(bus_complete_sp)

                consec_pairs = set()
                for i in range(len(bus_complete_sp) - 1):
                    a = bus_complete_sp[i]
                    b = bus_complete_sp[i + 1]
                    consec_pairs.add((a, b))
                    consec_pairs.add((b, a))


                type2color    = {"bus_stop": "red", "intersection": "blue", "point": "green"}
                default_color = "gray"

                neighbor_color = "yellow"

                route_label_color    = "black"
                neighbor_label_color = "blue"

                route_xs, route_ys, route_node_colors, route_labels = [], [], [], []
                for idx, nid in enumerate(bus_complete_sp):
                    node = nodes[nid]
                    x, y = node.long, node.lat
                    route_xs.append(x)
                    route_ys.append(y)

                    c = type2color.get(node.node_type, default_color)
                    route_node_colors.append(c)

                    route_labels.append(f"{idx}: {nid}")

                neighbor_seen   = set()
                neighbor_xs     = []
                neighbor_ys     = []
                neighbor_labels = []

                edge_segments = []

                for nid in bus_complete_sp:
                    node = nodes[nid]
                    x0, y0 = node.long, node.lat

                    for nbr_id in node.next_Nodes.keys():
                        nbr = nodes[nbr_id]
                        x1, y1 = nbr.long, nbr.lat

                        if (nid, nbr_id) in consec_pairs:
                            line_color = "black"
                        else:
                            line_color = neighbor_color

                        edge_segments.append((x0, y0, x1, y1, line_color))

                        if (nbr_id not in route_set) and (nbr_id not in neighbor_seen):
                            neighbor_seen.add(nbr_id)
                            neighbor_xs.append(x1)
                            neighbor_ys.append(y1)
                            neighbor_labels.append(f"{nbr_id}") 

                plt.figure(figsize=(12, 12))

                for x0, y0, x1, y1, col in edge_segments:
                    plt.plot([x0, x1], [y0, y1], color=col, lw=1.0, alpha=0.7, zorder=1)

                plt.scatter(neighbor_xs, neighbor_ys,
                            c=neighbor_color,
                            s=20,
                            zorder=2)

                plt.scatter(route_xs, route_ys,
                            c=route_node_colors,
                            s=30,
                            edgecolors="black",
                            linewidths=0.5,
                            zorder=3)


                for x, y, lbl in zip(neighbor_xs, neighbor_ys, neighbor_labels):
                    plt.text(x, y, lbl,
                            fontsize=5,
                            color=neighbor_label_color,
                            alpha=0.8,
                            zorder=4)

                for x, y, lbl in zip(route_xs, route_ys, route_labels):
                    plt.text(x, y, lbl,
                            fontsize=6,
                            color=route_label_color,
                            alpha=0.8,
                            zorder=5)

                plt.gca().set_aspect("equal", adjustable="box")
                plt.axis("off")
                plt.title("Bus Route with Neighbor Connections", fontsize=14)
                plt.tight_layout()
                plt.savefig(f"{output_path}/{name}.png", dpi=300)
                plt.close()

                print("bus_route_with_neighbors_conditional.png")