"""
2024-02-16：
After several network communication issues, I decided to re-write the whole graph and shp_reader structures and functions
Since the shp_G won't change during the simulation (only rust_G changes), many unused functions are removed
Target:
0. strict build: even one single duplicate/missing line/edge/node will cause the program exist immediately
1. strict check: check everything before returning shp_G
2. keep important class properties unchanged
"""
import math
from typing import ClassVar


def dist_calculate(x1, y1, x2, y2):
    return ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** (1 / 2)


def edge_unit_vector(x1, y1, x2, y2):
    delta_x = x2 - x1
    delta_y = y2 - y1
    delta_len = math.sqrt(delta_x * delta_x + delta_y * delta_y)
    return delta_x / delta_len, delta_y / delta_len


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

    def add_edge(self, x1, y1, x2, y2, weight=None):
        if (x1, y1) not in self.node_reverse_dict:
            print('error when inserting edge (%s, %s)->(%s, %s): upstream Node (%s, %s) not exists' % (str(x1), str(y1),
                                                                                                       str(x2), str(y2),
                                                                                                       str(x1),
                                                                                                       str(y1)))
            exit(1)
        if (x2, y2) not in self.node_reverse_dict:
            print(
                'error when inserting edge (%s, %s)->(%s, %s): downstream Node (%s, %s) not exists' % (str(x1), str(y1),
                                                                                                       str(x2), str(y2),
                                                                                                       str(x2),
                                                                                                       str(y2)))
            exit(1)
        upstream_node = self.nodes[self.node_reverse_dict[(x1, y1)]]
        downstream_node = self.nodes[self.node_reverse_dict[(x2, y2)]]

        if downstream_node.node_id in upstream_node.next_Nodes.keys():
            print('error: this edge already exists: (%s, %s)->(%s, %s)' % (str(x1), str(y1), str(x2), str(y2)))
            exit(1)


        if weight is None:
            weight = dist_calculate(x1, y1, x2, y2)

        temp_edge = Edge(node1=upstream_node, node2=downstream_node, edge_length=weight,
                         unit_vector=edge_unit_vector(x1, y1, x2, y2))
        upstream_node.next_Nodes[downstream_node.node_id] = temp_edge
