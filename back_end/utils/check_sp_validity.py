"""
currently it is used to read all available bus routes and filter those valid ones
"""
# import rustworkx_shortest_path_astar as rustworkx_shortest_path
import rustworkx_shortest_path
import csv
import os

shp_G = rustworkx_shortest_path.run()[0]

# return bus_routes_lst, bus_seq_lst, bus_naming_lst, bus_fleet_schedule_dict
# sp: shortest path and the route of a bus
# a list of sp, a list of arrving time sequence, a list of bus naming, a dict of bus fleet scheduling
def check_single_sp(sp):
    """
    check if a single routing plan is valid in shp_G
    valid means continuous and no cycle
    @param sp: shortest path
    @return:
    """
    node_set = set()
    try:
        for i in range(0, len(sp) - 1):
            if sp[i + 1] not in shp_G.nodes[sp[i]].next_Nodes.keys():
                print('err: not continuous')
                return False
            # else:
            #     print(shp_G.nodes[sp[i]].next_Nodes[sp[i + 1]].edge_length)
            # node_set.add(sp[i])
            if sp[i] not in node_set:
                node_set.add(sp[i])
            else:
                print('err: Node %d exists more than one time' % (sp[i]))
                return False
    except KeyError:
        print('err: node id not found')
    return True


bus_routes_lst = []  # a list of sp
bus_seq_lst = []  # a list of time sequence
bus_naming_lst = []  # a list of bus naming (currently we use file name)
bus_fleet_schedule_dict = {}  # a dict of bus fleet scheduling

for root, dirs, files in os.walk("./map_data/new_bus_system/cleaned", topdown=False):
    for name in files:
        full_path = os.path.join(root, name)
        if '/route_info' in full_path and full_path.endswith('.csv'):
            # print('check ' + full_path)
            with open(full_path, 'r') as file:
                sp = []
                time_seq = []
                rows = csv.DictReader(file)
                for row in rows:
                    sp.append(int(row['nodes_sequence']))
                    time_seq.append(float(row['nodes_timing']))
                if check_single_sp(sp):
                    bus_routes_lst.append(sp)
                    bus_seq_lst.append(time_seq)
                    bus_naming_lst.append(name.replace('.csv', ''))

with open('./map_data/new_bus_system/bus_schedule.csv', 'r') as file:
    rows = csv.DictReader(file)
    for row in rows:
        if row['schedule'] in bus_naming_lst:
            if row['schedule'] not in bus_fleet_schedule_dict.keys():
                bus_fleet_schedule_dict[row['schedule']] = []
            bus_fleet_schedule_dict[row['schedule']].append(int(row['timing']))

# print('done')

def run():
    print('done, %d bus routes' % (len(bus_routes_lst)))
    for naming in bus_naming_lst:
        if naming not in bus_fleet_schedule_dict.keys():
            print('error: bus %s not in bus fleet schedule' % naming)
            exit(1)
    return bus_routes_lst, bus_seq_lst, bus_naming_lst, bus_fleet_schedule_dict

run()
