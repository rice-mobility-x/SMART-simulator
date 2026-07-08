"""
Suppose a passenger starts from x, and he/she plans to go y
a SIMPLE travel plan might look like this:
x -> bus stop 1: the passenger walks from x to bus stop 1
bus stop 1 -> bus stop 2 (by bus route xxxxx): the passenger takes bus xxxxx, from bus stop 1 to bus stop 2
bus stop 2 -> y: the passenger walks from bus stop 2 to destination y
"""

# import rustworkx_shortest_path_astar as rustworkx_shortest_path
import rustworkx_shortest_path
import rustworkx
from back_end.utils import check_sp_validity
import random
import numpy as np
import networkx as nx
import math

random.seed(100866)
np.random.seed(100866)

all_bus_routes, all_bus_seq, all_bus_namings, all_bus_fleet_schedules = check_sp_validity.run()
print('there are %d valid bus routes' % len(all_bus_routes))

node_mapping = {}
reverse_mapping = {}

shp_G, rust_G = rustworkx_shortest_path.run()

def haversine(lat1, lon1, lat2, lon2, radius=6371):
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(math.sqrt(a))
    d = radius * c
    return d

def get_node_type(node_id):
    return shp_G.nodes[node_id].node_type

def get_random_point_node_id():
    while True:
        random_node = random.choice(shp_G.nodes)
        if random_node.node_type == 'point':
            return random_node.node_id


def get_nearest_node_id(center_node_id, type="bus_stop"):
    '''
    acutully, return k nearest nodes
    type: "bus_stop" or "point"
    '''
    nearest_group = shp_G.kdtree.query(np.array([shp_G.nodes[center_node_id].long, shp_G.nodes[center_node_id].lat]),
                                       k=len(shp_G.nodes), workers=-1)[
        1].tolist()
    top_k_nearest = []
    for nearest_node_id in nearest_group:
        if shp_G.nodes[nearest_node_id].node_type == type:  # NOTE: why not construct a subgraph with only bus stops?
            top_k_nearest.append(nearest_node_id)
        if len(top_k_nearest) > 10:
            break
    return top_k_nearest

from itertools import islice
def top_k_shortest_paths_bus(netG, source, target, K):

    k_sp = list(islice(nx.shortest_simple_paths(netG, source, target, weight="weight"), K))
    k_sp_dist = []
    k_sp_dist = [[] for _ in range(len(k_sp))]  # initialize a list of empty lists for each path
    for i in range(len(k_sp)):
        path = k_sp[i] 
        if len(path) >= 2:
            for j in range(0, len(path) - 1):
                # k_sp_dist[i].append(shp_G.nodes[path[j]].next_Nodes[path[j + 1]].edge_length)
                k_sp_dist[i].append(netG[path[j]][path[j+1]]['weight'])
        # k_sp[i].pop(0)

    return k_sp, k_sp_dist


def get_k_travel_plan(start_node_id, destination_node_id, transit_graph, K=1):
    sub_graph = transit_graph.copy()

    nearest_bus_stops_from_start = get_nearest_node_id(start_node_id, type="bus_stop")
    nearest_bus_stops_from_destination = get_nearest_node_id(destination_node_id, type="bus_stop")

    for start in nearest_bus_stops_from_start:
        [sub_graph.add_edge(start_node_id, str(start) + "-" + str(rid), weight=300) for rid in
         range(len(all_bus_routes))] 
    for end in nearest_bus_stops_from_destination:
        [sub_graph.add_edge(str(end) + "-" + str(rid), destination_node_id, weight=300) for rid in
         range(len(all_bus_routes))]

    # find the shortest path
    try:
        # why this place just use nx.shortest_path, not rustworkx_shortest_path?
        # could use rustworkx_shortest_path, and delete the add edges after done.
        k_sp, k_sp_dist = top_k_shortest_paths_bus(sub_graph, start_node_id, destination_node_id, K)
        # print(f"shortest path: {shortest_path}")
    except nx.NetworkXNoPath:
        print('no path found')
        return None
    return [parse_shortest_path(shortest_path) for shortest_path in k_sp], k_sp, k_sp_dist

def get_k_travel_plan_rustx(start_node_label, destination_node_label, transit_graph, transit_graph_rust,K=1):
    # print(f"the k is {K}")
    if K == 1:
        return get_travel_plan_rustx(start_node_label, destination_node_label, transit_graph_rust)
    else:
        return get_k_travel_plan(start_node_label, destination_node_label, transit_graph, K)
        
def get_travel_plan(start_node_id, destination_node_id, transit_graph):
    """
    @shuocheng guo

    @param start_node_id: integer, shp_G node id as start node
    @param destination_node_id: integer, shp_G node id as destination node
    @return: you can use any format you want, so long as it contains such info: from node x to node y, you should walk/take bus (if take bus, please include which bus to take)
    """
    sub_graph = transit_graph.copy()

    # add edges to sub_graph
    # get nearest 10 bus stop to start_node_id
    nearest_bus_stops_from_start = get_nearest_node_id(start_node_id, type="bus_stop")
    nearest_bus_stops_from_destination = get_nearest_node_id(destination_node_id, type="bus_stop")

    # add edges to sub_graph
    # add edges like this: (start_node_id, bus_stop_id-all_route_id)
    # why route_id for all_bus_routes. I think just need to add the route_id which bus_stop is belong to.
    # I understand, maybe he just want to simplify the code.
    for start in nearest_bus_stops_from_start:
        [sub_graph.add_edge(start_node_id, str(start) + "-" + str(rid), weight=300) for rid in
         range(len(all_bus_routes))]  # NOTE: hard code right now: 10 min walking time
    for end in nearest_bus_stops_from_destination:
        [sub_graph.add_edge(str(end) + "-" + str(rid), destination_node_id, weight=300) for rid in
         range(len(all_bus_routes))]

    # find the shortest path
    try:
        # why this place just use nx.shortest_path, not rustworkx_shortest_path?
        # could use rustworkx_shortest_path, and delete the add edges after done.
        shortest_path = nx.shortest_path(sub_graph, start_node_id, destination_node_id, weight='weight')
        # print(f"shortest path: {shortest_path}")
    except nx.NetworkXNoPath:
        print('no path found')
        return None
    return parse_shortest_path(shortest_path)

def get_travel_plan_rustx(start_node_label, destination_node_label, transit_graph):


    transit_graph = transit_graph.copy()
    old_num = len(node_mapping)
    # add edges to sub_graph
    # get nearest 10 bus stop to start_node_id
    start_idx = get_or_create_node(start_node_label, transit_graph)
    end_idx = get_or_create_node(destination_node_label, transit_graph)

    # start_idx = node_mapping[start_node_label]
    # end_idx = node_mapping[destination_node_label]
    nearest_bus_stops_from_start = get_nearest_node_id(start_node_label, type="bus_stop")
    nearest_bus_stops_from_destination = get_nearest_node_id(destination_node_label, type="bus_stop")

    # add edges to sub_graph
    # add edges like this: (start_node_id, bus_stop_id-all_route_id)
    # why route_id for all_bus_routes. I think just need to add the route_id which bus_stop is belong to.
    # I understand, maybe he just want to simplify the code.
    for start_label in nearest_bus_stops_from_start:
        for rid in range(len(all_bus_routes)):
            transit_graph.add_edge(start_idx, get_or_create_node(str(start_label) + "-" + str(rid), transit_graph), 300)
         # NOTE: hard code right now: 10 min walking time
    for end_label in nearest_bus_stops_from_destination:
        for rid in range(len(all_bus_routes)):
            transit_graph.add_edge(get_or_create_node(str(end_label) + "-" + str(rid), transit_graph), end_idx, 300)

    # print(len(transit_graph.nodes()))
    # print(len(transit_graph.edges()))
    
    end_node_data = destination_node_label
    def goal_fn(node_data):
        return bool(node_data == end_node_data)

    def edge_cost_fn(edge_data):
        return float(edge_data)

    def estimate_cost_fn(node_data):
        return 0
    
    # find the shortest path
    try:
        # why this place just use nx.shortest_path, not rustworkx_shortest_path?
        # could use rustworkx_shortest_path, and delete the add edges after done.
        
        node_indices = rustworkx.digraph_astar_shortest_path(transit_graph, start_idx,
            goal_fn=goal_fn,
            edge_cost_fn=edge_cost_fn,
            estimate_cost_fn=estimate_cost_fn)

        shortest_path = list(node_indices)
        shortest_path = [reverse_mapping[node_idx] for node_idx in shortest_path]
        
        new_add_num = len(node_mapping) - old_num
        for key in list(node_mapping.keys())[-new_add_num:]:
            node_mapping.pop(key)
        for key in list(reverse_mapping.keys())[-new_add_num:]:
            reverse_mapping.pop(key)
        

    except Exception as e:
        # print('no path found', e)
        new_add_num = len(node_mapping) - old_num
        for key in list(node_mapping.keys())[-new_add_num:]:
            node_mapping.pop(key)
        for key in list(reverse_mapping.keys())[-new_add_num:]:
            reverse_mapping.pop(key)
        return None
    
    return check_parse(parse_shortest_path(shortest_path), shortest_path)

def get_or_create_node(label, transit_graph):
    """from label to index"""
    if label not in node_mapping:
        new_index = transit_graph.add_node(label)  
        node_mapping[label] = new_index
        reverse_mapping[new_index] = label
    return node_mapping[label]


def is_sublist_slice(sublist, full_list):
    n = len(sublist)
    for i in range(len(full_list) - n + 1):
        if full_list[i:i+n] == sublist:
            return True
    return False

def check_parse(travel_plan, shortest_path):
    start = travel_plan[0][0]
    second = travel_plan[1][0]
    if shp_G.nodes[start].node_type == "bus_stop" and shp_G.nodes[second].node_type == "bus_stop":
        bus_route_idx = int(shortest_path[1].split("-")[1])
        try:
            start_idx = all_bus_routes[bus_route_idx].index(start)
            second_idx = all_bus_routes[bus_route_idx].index(second)
            travel_plan = [[i, "bus", all_bus_namings[bus_route_idx]] for i in all_bus_routes[bus_route_idx][start_idx:second_idx+1]] + travel_plan[2:]
        except ValueError:
            pass

    last_second = travel_plan[-2][0]
    end = travel_plan[-1][0]
    if shp_G.nodes[last_second].node_type == "bus_stop" and shp_G.nodes[end].node_type == "bus_stop":
        bus_route_idx = int(shortest_path[-2].split("-")[1])
        try:
            last_second_idx = all_bus_routes[bus_route_idx].index(last_second)
            end_idx = all_bus_routes[bus_route_idx].index(end)
            travel_plan = travel_plan[:-2] + [[i, "bus", all_bus_namings[bus_route_idx]] for i in all_bus_routes[bus_route_idx][last_second_idx:end_idx+1]]
        except ValueError:
            pass
    return travel_plan

def parse_shortest_path(shortest_path):
    '''
    (node_id, travel_mode, bus_route_id if applicable)
    travel_mode: "walk", "bus" or transfer
    '''
    try:
        travel_plan = []
        travel_plan.append([shortest_path[0], "walk", None])
        travel_plan.append([int(shortest_path[1].split("-")[0]), "walk", None])
        
        for i in range(1, len(shortest_path) - 1):  # intermediate nodes
            if "-" in shortest_path[i]:
                # Note:
                # jiayi: I modify the integer bus index to formal name
                bus_route_index = int(shortest_path[i].split("-")[1])
                travel_plan.append([int(shortest_path[i].split("-")[0]), "bus", all_bus_namings[bus_route_index]])
            else:
                travel_plan.append([int(shortest_path[i]), "transfer", None])

        travel_plan.append([int(shortest_path[-2].split("-")[0]), "walk", None])
        travel_plan.append([shortest_path[-1], "walk", None])  # final node
    except IndexError:
        print('debug: %s' % (str(shortest_path)))
        exit(1)
    return travel_plan

def parse_taxi_sp( shortest_path):
    travel_plan = []
    
    for i in range(len(shortest_path)):  
        travel_plan.append([int(shortest_path[i]), "taxi", None]) 


    return travel_plan

def set_up_transit_graph():
    # transit graph meaning all nodes are bus stops
    transit_graph = nx.DiGraph()
    # will add two types of edges: 
    # why two types of edges?
    # (all: stop_id-route_id, next_stop_id-route_id) and 
    # (transfer: stop_id, stop_id-route_id)
    # so will have two types of nodes: stop_id and stop_id-route_id

    
    ## get transfer nodes, then add the transfer edges: node to transfer node, transfer node to node
    transfer_nodes = get_transfer_nodes(all_bus_routes)
    print('there are %d transfer nodes' % len(transfer_nodes))

    for rid, route in enumerate(all_bus_routes):
        for i in range(len(route) - 1):
            # bidirectional edges
            # but why the weight is computed through node index?
            transit_graph.add_edge(str(route[i]) + "-" + str(rid), str(route[i + 1]) + "-" + str(rid),
                                   weight=max(all_bus_seq[rid][i + 1] - all_bus_seq[rid][i], 1))
            transit_graph.add_edge(str(route[i + 1]) + "-" + str(rid), str(route[i]) + "-" + str(rid),
                                   weight=max(all_bus_seq[rid][i + 1] - all_bus_seq[rid][i], 1))

            if route[i] in transfer_nodes:
                transit_graph.add_edge(str(route[i]), str(route[i]) + "-" + str(rid),
                                       weight=1)  # if 0, will get trapped.
                transit_graph.add_edge(str(route[i]) + "-" + str(rid), str(route[i]),
                                       weight=1)  # if 0, will get trapped.

    return transit_graph

def set_up_transit_graph_rustx():

    transit_graph = rustworkx.PyDiGraph()
    # here all_bus_routes are fully nodes: with points and bus_stops
    # we need to bus_stop only nodes,

    all_bus_stop_routes = []
    for route in all_bus_routes:
        bus_stop_route = []
        for stop in route:
            if get_node_type(stop) == "bus_stop":
                bus_stop_route.append(stop)
        all_bus_stop_routes.append(bus_stop_route)

    transfer_nodes = get_transfer_nodes(all_bus_stop_routes)

    print('there are %d transfer nodes' % len(transfer_nodes))


    for rid, route in enumerate(all_bus_stop_routes):
        for i in range(len(route) - 1):
            label_u = f"{route[i]}-{rid}"
            label_v = f"{route[i+1]}-{rid}"

            u_idx = get_or_create_node(label_u, transit_graph)
            v_idx = get_or_create_node(label_v, transit_graph)

            weight_val = max(all_bus_seq[rid][i + 1] - all_bus_seq[rid][i], 1)

            transit_graph.add_edge(u_idx, v_idx, weight_val)
            # transit_graph.add_edge(v_idx, u_idx, weight_val)

            if route[i] in transfer_nodes:
                transfer_label = str(route[i])
                transfer_idx = get_or_create_node(transfer_label, transit_graph)

                transit_graph.add_edge(transfer_idx, u_idx, 1)
                transit_graph.add_edge(u_idx, transfer_idx, 1)

    return transit_graph

def get_transfer_nodes(list_of_lists):
    # get transfer nodes which are shared by more than one bus route (or one bus route could passby twice theoretically)
    from collections import Counter

    # Extend the list of lists to a single list
    long_list = [item for sublist in list_of_lists for item in sublist]

    # Count occurrences of each element
    element_counts = Counter(long_list)

    # Get elements that occur more than once
    transfer_nodes = [element for element, count in element_counts.items() if count > 1]

    return transfer_nodes


def run(random_start_bus_stop_id, random_end_bus_stop_id, transit_graph):
    # similar to main(), but used for external usage
    # transit_graph = set_up_transit_graph()

    start_node_id = get_nearest_node_id(random_start_bus_stop_id, type="point")[0]
    end_node_id = get_nearest_node_id(random_end_bus_stop_id, type="point")[0]
    print('A passenger wants to go from node %d to node %d' % (start_node_id, end_node_id))
    # travel_plan_1 = get_travel_plan(start_node_id, end_node_id, transit_graph)
    travel_plan_1 = get_travel_plan_rustx(start_node_id, end_node_id, transit_graph)

    return travel_plan_1




if __name__ == '__main__':
    import time
    from tqdm import tqdm
    transit_graph = set_up_transit_graph()

    simple_travel_plan_subnetwork_rust = set_up_transit_graph_rustx()

    start = time.time()
    NUM_PASSESNGERS = 100
    # Extend the list of lists to a single list
    long_list = [item for sublist in all_bus_routes for item in sublist]
    # start = time.time()
    # shortest_paths = dict(nx.all_pairs_dijkstra_path(transit_graph))
    # end = time.time()
    # # print(shortest_paths)
    # print("Time: ", end - start)
    for _ in tqdm(range(NUM_PASSESNGERS)):
        random_start_id, random_end_id = np.random.choice(long_list, size=2, replace=False)
        # print('random_start_id:', random_start_id, 'random_end_id:', random_end_id)
        start_node_id = get_nearest_node_id(random_start_id, type="bus_stop")[0]
        end_node_id = get_nearest_node_id(random_end_id, type="bus_stop")[0]
        start_node_id, end_node_id = 53496, 563
        # print('A passenger wants to go from node %d to node %d' % (start_node_id, end_node_id))
        # travel_plan_1 = get_travel_plan(start_node_id, end_node_id, transit_graph)
        travel_plan = get_travel_plan_rustx(start_node_id, end_node_id, simple_travel_plan_subnetwork_rust)
        k_travel_plan = get_k_travel_plan_rustx(start_node_id, end_node_id, transit_graph, simple_travel_plan_subnetwork_rust, K=1)
        # print(travel_plan_1)
    
    end = time.time()
    print("Time: ", end - start)