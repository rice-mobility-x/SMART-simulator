import networkx as nx
import shp_reader
from repast4py import network as repast4network
import re
import sys
import shutil

# read the shapefile into the networkx graph
# ensure that each edge is added twice, as the directed graph
shp_G = shp_reader.run()
nx_G = nx.Graph()
for node in shp_G.nodes:
    for neighbor_node_id in node.next_Nodes.keys():
        nx_G.add_edge(str(node.node_id), str(neighbor_node_id),
                      biased_weight=node.next_Nodes[neighbor_node_id].edge_length)

rank_num = int(sys.argv[1])
undirected_f = './400k_random_rank%d_undirect.txt' % rank_num
middle_f = './400k_random_rank%d_metis_untyped.txt' % rank_num
final_f = './map_data/400k_random_rank%d_metis.txt' % rank_num

repast4network.write_network(nx_G, "size_400k", undirected_f, rank_num, partition_method='metis')

another_half_directed_edge_lines = []

original_lines = []
with open(undirected_f, 'r') as f:
    lines = f.readlines()
    for line in lines:
        if 'biased_weight' in line:
            res = line.split(maxsplit=2)
            temp = res[1] + " " + res[0] + " " + res[2]
            another_half_directed_edge_lines.append(temp)
    f.close()

shutil.copyfile(undirected_f, middle_f)
with open(middle_f, 'a') as f:
    for item in another_half_directed_edge_lines:
        f.write(item)
    f.close()

bus_stop_counter = 0
for node in shp_G.nodes:
    if node.node_type == 'bus_stop':
        bus_stop_counter += 1

print('there are %d bus stops in shp_G' % bus_stop_counter)

bus_stop_counter = 0
with open(middle_f, 'r') as f:
    lines = f.readlines()
    for i in range(0, len(lines)):
        line = lines[i]
        if re.findall("^\d+\s\d+\s\d+$", line).__len__() > 0:
            # pattern line like 117855 0 0
            node_id = int(line.split(' ')[0])
            if shp_G.nodes[node_id].node_type == 'bus_stop':
                # we only need to modify bus stops
                new_line = line.split(' ')[0] + ' 1 ' + line.split(' ')[-1]
                bus_stop_counter += 1
            else:
                new_line = line
        else:
            new_line = line
        lines[i] = new_line
    with open(final_f, 'w') as file:
        file.writelines(lines)

print('there are %d bus stops in repast4py-network' % bus_stop_counter)
