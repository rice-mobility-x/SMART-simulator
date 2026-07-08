import shp_reader
import networkx as nx
import random
import math


def run():
    # read the shapefile into the networkx graph
    # ensure that each edge is added twice, as the directed graph
    shp_G = shp_reader.run()
    nx_G = nx.Graph()
    for node_i in shp_G.nodes:
        sum_edge=0
        for neighbor_node_id in node_i.next_Nodes.keys():
            sum_edge += node_i.next_Nodes[neighbor_node_id].edge_length
            nx_G.add_edge(node_i.node_id, neighbor_node_id)

        # print(int(math.ceil(sum_edge / len(node_i.next_Nodes.keys()))))
        nx_G.nodes[node_i.node_id]['node_weight'] = 1

    nx_G.graph['node_weight_attr'] = ['node_weight']
    return shp_G, nx_G


if __name__ == '__main__':
    run('map_data/mini_shapefile/mini_shp_mini/edges.shp', 'map_data/mini_shapefile/mini_shp_mini/nodes.shp')
    run('map_data/mini_shapefile/mini_shp/edges.shp', 'map_data/mini_shapefile/mini_shp/nodes.shp')
