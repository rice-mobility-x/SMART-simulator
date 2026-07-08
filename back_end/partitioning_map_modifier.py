
import re
import sys

process_num=int(sys.argv[1])

def check_line_format(input):
    return re.match(r'^\d+\s+\d+\s+\d+$', input.strip())


map_partition = {}
# key: node id; value: new zone/process ID

part_file = open('./node_load-metis_011.txt.part.%d'%process_num, 'r')
line_number = 1  # line number - 1 = original node ID
for line in part_file:
    map_partition[line_number - 1] = int(line)
    line_number += 1
part_file.close()

original_map_f = open('./map_data/400k_random_rank%d_metis.txt'%(process_num), 'r')
new_map_f = open('./map_data/400k_random_rank%d_metis_new.txt'%(process_num), 'w')
for line in original_map_f:
    if check_line_format(line):
        node_id = int(line.strip().split(' ')[0])
        node_type = int(line.strip().split(' ')[1])
        new_line = str(node_id) + ' ' + str(node_type) + ' ' + str(map_partition[node_id]) + '\n'
    else:
        new_line = line.strip() + '\n'
    new_map_f.write(new_line)

original_map_f.close()
new_map_f.close()