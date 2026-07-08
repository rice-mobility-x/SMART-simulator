from typing import ClassVar
import csv
import os
import pyproj


class Graph:
    def __init__(self):
        # a graph is basic constructed by the group of nodes and edges
        self.nodes: ClassVar[list[ClassVar[Node]]] = []
        self.node_reverse_dict = {}  # key: (x,y) value: node_id
        self.box_x = 10 ** 32  # the most left-bottom coordinates in x, min(long)
        self.box_y = 10 ** 32  # the most left-bottom coordinates in y, min(lat)
        # 2024-02-15 new added
        self.kdtree = None

    def add_node(self, x, y, node_type):
        if (x, y) in self.node_reverse_dict:
            print('error: %f, %f already in the network' % (x, y))
            exit(1)

        insert_node_id = len(self.nodes)
        self.node_reverse_dict[(x, y)] = insert_node_id
        self.nodes.append(Node(node_id=insert_node_id, long=x, lat=y, node_type=node_type, next_Nodes={}))
        # update box_x and box_y
        if x < self.box_x:
            self.box_x = x
        if y < self.box_y:
            self.box_y = y


class Node:
    def __init__(self, node_id, long, lat, node_type, next_Nodes):
        self.node_id = node_id
        self.long = long
        self.lat = lat
        self.node_type = node_type
        # next nodes
        # a dict, key: next node id, value: corresponding Edge object reference
        # example :
        # float_edge_len = node_i.next_Nodes[next_node_id].edge_length
        self.next_Nodes: ClassVar[dict:ClassVar[int:Edge]] = next_Nodes


class Edge:
    def __init__(self, node1: Node, node2: Node, edge_length, unit_vector: tuple[float, float]):
        # a simple edge: node1 and node2 as two connected class<Node>
        self.node1 = node1
        self.node2 = node2
        # currently we regard length as weight
        self.edge_length = edge_length
        self.unit_vector = unit_vector


def generate_trajectories():
    shp_G = Graph()

    with open('../back_end/map_data/400k/nodes.csv', 'r') as file:
        rows = csv.DictReader(file)
        for row in rows:
            x = float(row['x'])
            y = float(row['y'])
            node_type = row['type']
            shp_G.add_node(x, y, node_type)
            # print(x, y, node_type)
    trajectories = []
    utm_longLat = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)

    for root, dirs, files in os.walk("../back_end/new_bus_system/cleaned", topdown=False):
        for name in files:
            traj = []
            full_path = os.path.join(root, name)
            if '/route_info' in full_path and full_path.endswith('.csv'):
                # print('check ' + full_path)
                with open(full_path, 'r') as file:
                    rows = csv.DictReader(file)
                    for row in rows:
                        f = shp_G.nodes[int(row['nodes_sequence'])].long
                        ff = shp_G.nodes[int(row['nodes_sequence'])].lat
                        longitude, latitude = utm_longLat(f, ff, inverse=True)
                        traj.append([latitude, longitude])
            trajectories.append(traj)
    return trajectories