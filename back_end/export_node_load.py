import pickle
import rustworkx_shortest_path
import os

shp_G, rust_G = rustworkx_shortest_path.run()

# read pickle file at first
pickle_dict = './temp_data'
global_node_load_dict = {}
if os.path.exists(pickle_dict) and os.path.isdir(pickle_dict):
    files = os.listdir(pickle_dict)
    pickle_files = [file for file in files if file.startswith('node_load_zone')]
    for file_name in pickle_files:
        file_path = os.path.join(pickle_dict, file_name)
        print('read %s' % (file_path))
        with open(file_path, 'rb') as f:
            loaded_dict = pickle.load(f)
            for node_id in loaded_dict.keys():
                if node_id not in global_node_load_dict.keys():
                    global_node_load_dict[node_id] = 0
                global_node_load_dict[node_id] += loaded_dict[node_id]
else:
    print('no node_load dict')
    exit(1)

sum_node_weight = 0
for key in global_node_load_dict.keys():
    sum_node_weight += global_node_load_dict[key]
print('sum of node weight, should be 10000: %d' % sum_node_weight)

"""
min index: 0
"""
# min_index=10
# for node in shp_G.nodes:
#     if node.node_id<min_index:
#         min_index=node.node_id
#
# print('min index: %d'%(min_index))

metis_graph_line_writer = {}
# key: starting from 0, AUTO INCREMENT like primary key
# value: the string to write for this line


new_edge_counter = 0
for node_i in shp_G.nodes:
    line = ""
    if node_i.node_id in global_node_load_dict:
        node_weight = global_node_load_dict[node_i.node_id] * 10000
    else:
        node_weight = 1
    for next_node_id in node_i.next_Nodes.keys():
        new_edge_counter += 1
        # edge weight = 1 all the time, whatever the value node_weight is
        line = line + " " + str(next_node_id + 1) + " " + str(1)
    # the only difference between 001 and 011 is the leading node weight for each line (each line = each node)
    metis_graph_line_writer[node_i.node_id + 1] = str(int(node_weight)) + " " + line.strip()

metis_graph_line_writer[0] = "%d %d 011" % (len(shp_G.nodes), new_edge_counter / 2)

print('shp_G has %d nodes and %d edges' % (len(shp_G.nodes), new_edge_counter / 2))
print('metis_graph_line_writer: %d' % (len(metis_graph_line_writer.keys())))
line_index = 0
with open('node_load-metis_011.txt', 'w') as the_file:
    while line_index < len(metis_graph_line_writer.keys()):
        the_file.write(metis_graph_line_writer[line_index].strip() + "\n")
        line_index += 1
    the_file.close()
import os

print('------wc -l for metis------')
os.system('wc -l node_load-metis_011.txt')