import random
import numpy as np
import networkx as nx
from itertools import islice
from typing import Dict
import rustworkx

try:
    from utils.ut_funs import top_k_shortest_paths, haversine
except ModuleNotFoundError:
    from ut_funs import top_k_shortest_paths, haversine

import rustworkx as rx
import yaml

with open("conf/sim_config.yaml", "r", encoding="utf-8") as file:
    sim_conf = yaml.safe_load(file)
import pyproj

utm_longLat = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)

bus_eli_utility = {"fare_usd": 1e5,
                   "wait_min": 1e5,
                   "ivtt_min": 1e5,
                   "transfer_penalty_min": 1e5,
                   "number_of_transfer": 1e5,
                   'direct_distance': 1e5}


def get_nearest_node_id(shp_G, center_node_id, type="bus_stop"):
    '''
    acutully, return k nearest nodes
    type: "bus_stop" or "point"
    '''
    nearest_group = shp_G.kdtree.query(np.array([shp_G.nodes[center_node_id].long, shp_G.nodes[center_node_id].lat]),
                                       k=len(shp_G.nodes), workers=-1)[1].tolist()
    top_k_nearest = []
    for nearest_node_id in nearest_group:
        if shp_G.nodes[nearest_node_id].node_type == type:  # NOTE: why not construct a subgraph with only bus stops?
            top_k_nearest.append(nearest_node_id)
        if len(top_k_nearest) > sim_conf['number_of_near_bus_stop']:
            break
    return top_k_nearest


def top_k_shortest_paths_bus(netG, source, target, K):
    k_sp = list(islice(nx.shortest_simple_paths(netG, source, target, weight="weight"), K))
    k_sp_dist = [[] for _ in range(len(k_sp))]  # initialize a list of empty lists for each path
    for i in range(len(k_sp)):
        path = k_sp[i]
        if len(path) >= 2:
            for j in range(0, len(path) - 1):
                k_sp_dist[i].append(netG[path[j]][path[j + 1]]['weight'])

    return k_sp, k_sp_dist


def parse_shortest_path(shortest_path, all_bus_namings):
    '''
    (node_id, travel_mode, bus_route_id if applicable)
    travel_mode: "walk", "bus" or transfer
    '''
    try:
        travel_plan = [[shortest_path[0], "walk", None], [int(shortest_path[1].split("-")[0]), "walk", None]]

        for i in range(1, len(shortest_path) - 1):  # intermediate nodes
            if "-" in shortest_path[i]:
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


def get_k_travel_plan(shp_G, start_node_id, destination_node_id, transit_graph, all_bus_routes, all_bus_namings, K=1):
    sub_graph = transit_graph.copy()

    nearest_bus_stops_from_start = get_nearest_node_id(shp_G, start_node_id, type="bus_stop")
    nearest_bus_stops_from_destination = get_nearest_node_id(shp_G, destination_node_id, type="bus_stop")

    for start in nearest_bus_stops_from_start:
        [sub_graph.add_edge(start_node_id, str(start) + "-" + str(rid), weight=300) for rid in
         range(len(all_bus_routes))]
    for end in nearest_bus_stops_from_destination:
        [sub_graph.add_edge(str(end) + "-" + str(rid), destination_node_id, weight=300) for rid in
         range(len(all_bus_routes))]

    try:

        k_sp, k_sp_dist = top_k_shortest_paths_bus(sub_graph, start_node_id, destination_node_id, K)
    except nx.NetworkXNoPath:
        print('no path found')
        return None
    return [parse_shortest_path(shortest_path, all_bus_namings) for shortest_path in k_sp], k_sp, k_sp_dist


def get_k_travel_plan_rustx(shp_G, start_node_index, destination_node_index, transit_graph_rust, node_m,
                            r_node_m, all_bus_routes, all_bus_namings, K=1):
    if K == 1:
        return get_travel_plan_rustx(shp_G, start_node_index, destination_node_index, transit_graph_rust, node_m,
                                     r_node_m, all_bus_routes, all_bus_namings)
    else:
        raise SystemError('K != 1')


def get_or_create_node(label, transit_graph, node_m, r_node_m):
    """from label to index"""
    if label not in node_m:
        new_index = transit_graph.add_node(label)
        node_m[label] = new_index
        r_node_m[new_index] = label
    return node_m[label]


def check_parse(travel_plan, shortest_path, shp_G, all_bus_routes, all_bus_namings):
    start = travel_plan[0][0]
    second = travel_plan[1][0]

    if shp_G.nodes[start].node_type == "bus_stop" and shp_G.nodes[second].node_type == "bus_stop":
        bus_route_idx = int(shortest_path[1].split("-")[1])
        try:
            start_idx = all_bus_routes[bus_route_idx].index(start)
            second_idx = all_bus_routes[bus_route_idx].index(second)
            travel_plan = [[i, "bus", all_bus_namings[bus_route_idx]] for i in
                           all_bus_routes[bus_route_idx][start_idx:second_idx + 1]] + travel_plan[2:]
        except ValueError:
            print('Check_Parse FUNCTION in choice_f_1')
            print(travel_plan)
            exit(1)

    last_second = travel_plan[-2][0]
    end = travel_plan[-1][0]

    if shp_G.nodes[last_second].node_type == "bus_stop" and shp_G.nodes[end].node_type == "bus_stop":
        bus_route_idx = int(shortest_path[-2].split("-")[1])

        try:
            last_second_idx = all_bus_routes[bus_route_idx].index(last_second)
            end_idx = all_bus_routes[bus_route_idx].index(end)

            travel_plan = travel_plan[:-2] + [[i, "bus", all_bus_namings[bus_route_idx]] for i in
                                              all_bus_routes[bus_route_idx][last_second_idx:end_idx + 1]]
        except ValueError:
            print('Check_Parse FUNCTION in choice_f_2')
            print(travel_plan)
            print(shortest_path)

            print("<><><><><><>" * 20)
            print(last_second)
            print(end)
            print(all_bus_routes[bus_route_idx])

            exit(1)

    return travel_plan


def get_travel_plan_rustx(shp_G, start_node_index, destination_node_index, transit_graph_rx, node_m, r_node_m,
                          all_bus_routes, all_bus_namings):
    transit_graph_rx = transit_graph_rx.copy()

    nearest_bus_stops_from_start = get_nearest_node_id(shp_G, start_node_index, type="bus_stop")
    nearest_bus_stops_from_destination = get_nearest_node_id(shp_G, destination_node_index, type="bus_stop")

    s_set_rx = []
    e_set_rx = []

    for r in range(len(all_bus_routes)):
        for n_s in nearest_bus_stops_from_start:
            if str(n_s) + '-' + str(r) in node_m:
                s_set_rx.append(node_m[str(n_s) + '-' + str(r)])

    for r in range(len(all_bus_routes)):
        for n_s in nearest_bus_stops_from_destination:
            if str(n_s) + '-' + str(r) in node_m:
                e_set_rx.append(node_m[str(n_s) + '-' + str(r)])

    if len(s_set_rx) == 0 or len(e_set_rx) == 0:  # graph error, we omit such bug;
        return None

    try:
        path, _, _, _ = shortest_path_between_sets(transit_graph_rx, s_set_rx, e_set_rx)
        if len(path) == 1:
            return None
    except rustworkx.NoPathFound:
        return None

    path_shp_g = [r_node_m[node_idx] for node_idx in path]
    path_shp_g = [start_node_index] + path_shp_g + [destination_node_index]

    travel_plan = parse_shortest_path(path_shp_g, all_bus_namings)

    return travel_plan


def estimate_taxi_trip(distance_km: float):
    """
    Estimate taxi cost, wait time, and travel time in Birmingham, AL
    based on straight-line distance (km).
    """

    base_fare = 3.0  # (USD)
    per_km_rate = 1.3  # (USD)
    road_factor = 1.25
    avg_speed_kmh = 35.0  # km/h

    road_distance = distance_km * road_factor
    fare = base_fare + per_km_rate * road_distance

    wait_time = random.randint(5, 15)

    travel_time_hours = road_distance / avg_speed_kmh
    travel_time_min = travel_time_hours * 60

    return {
        "estimated_fare_usd": round(fare, 2),
        "estimated_wait_min": wait_time,
        "estimated_travel_min": round(travel_time_min, 1),
        'direct_distance': round(distance_km, 2)
    }


def estimate_bus_trip(
        distance_km: float,
        *,
        time_of_day: str = "offpeak",  # "peak" or "offpeak"
        zone: str = "urban",  # "urban"or "suburban"
        transfers: int = 0,
        params: Dict = None
) -> Dict[str, float]:
    if params is None:
        params = sim_conf
    else:
        merged = sim_conf.copy()
        merged.update(params)
        params = merged

    is_urban = (zone.lower() == "urban")
    is_peak = (time_of_day.lower() == "peak")

    headway = (
        params["headway_min_urban_peak"] if (is_urban and is_peak) else
        params["headway_min_urban_offpeak"] if is_urban else
        params["headway_min_suburban_peak"] if is_peak else
        params["headway_min_suburban_offpeak"]
    )

    avg_speed = params["avg_speed_kmh_urban"] if is_urban else params["avg_speed_kmh_suburban"]
    circuity = params["circuity_factor_urban"] if is_urban else params["circuity_factor_suburban"]
    dwell_per_km = params["dwell_penalty_min_per_km_urban"] if is_urban else params["dwell_penalty_min_per_km_suburban"]
    walk_min = params["walk_min_urban"] if is_urban else params["walk_min_suburban"]

    route_km = distance_km * circuity

    fare = params["base_fare_usd"] + transfers * params["transfer_fee_usd"]
    if params["fare_cap_usd"] is not None:
        fare = min(fare, params["fare_cap_usd"])

    wait_min = headway / 2.0

    ivtt_min = (route_km / max(avg_speed, 1e-6)) * 60.0

    dwell_extra_min = route_km * dwell_per_km

    transfer_penalty_min = transfers * params["transfer_penalty_min"]

    return {
        "fare_usd": round(fare, 2),
        "wait_min": round(wait_min, 1) + round(walk_min, 1),
        "ivtt_min": round(ivtt_min + dwell_extra_min, 1),
        "transfer_penalty_min": round(transfer_penalty_min, 1),
        "number_of_transfer": round(transfers, 1),
        'direct_distance': round(distance_km, 2)
    }


def attributes_estimator(human_agent, shp_G, stps_r, node_m, r_node_m, all_bus_routes, all_bus_namings):
    s_x = shp_G.nodes[human_agent.location].long + shp_G.box_x
    s_y = shp_G.nodes[human_agent.location].lat + shp_G.box_y
    e_x = shp_G.nodes[human_agent.destination].long + shp_G.box_x
    e_y = shp_G.nodes[human_agent.destination].lat + shp_G.box_y

    s_lng, s_lat = utm_longLat(s_x, s_y, inverse=True)
    e_lng, e_lat = utm_longLat(e_x, e_y, inverse=True)

    transit_transfer_count = 0
    fly_distance = haversine(s_lng, s_lat, e_lng, e_lat)
    taxi_f = estimate_taxi_trip(fly_distance)

    k_travel_plan = get_k_travel_plan_rustx(shp_G, human_agent.location,  # index not label
                                            human_agent.destination,
                                            stps_r, node_m, r_node_m, all_bus_routes, all_bus_namings)

    if k_travel_plan is None:
        bus_f = bus_eli_utility
    else:
        for j in range(0, len(k_travel_plan)):
            if k_travel_plan[j][1] == 'transfer':
                transit_transfer_count += 1

        if transit_transfer_count > sim_conf['max_transfer_num']:
            bus_f = bus_eli_utility
        else:
            bus_f = estimate_bus_trip(distance_km=fly_distance, transfers=transit_transfer_count)

    return taxi_f, bus_f, k_travel_plan


def _default_weight_fn(edge_data):
    if isinstance(edge_data, (int, float)):
        return float(edge_data)
    if isinstance(edge_data, dict) and "weight" in edge_data:
        return float(edge_data["weight"])
    return 1.0


def shortest_path_between_sets(
        G: rx.PyDiGraph,
        sources,
        targets,
        weight_fn=None):
    if not sources or not targets:
        raise ValueError("sources / targets can not be empty")

    try:
        aug = G.copy()
    except AttributeError:
        aug = rx.PyDiGraph()
        for n in G.node_indices():
            aug.add_node(G[n])
        for u, v, data in G.weighted_edge_list():
            aug.add_edge(u, v, data)

    wfn = weight_fn or _default_weight_fn

    SUPER_SRC = object()
    SUPER_TGT = object()
    super_src = aug.add_node(SUPER_SRC)
    super_tgt = aug.add_node(SUPER_TGT)

    for s in sources:
        aug.add_edge(super_src, s, 0.0)

    for t in targets:
        aug.add_edge(t, super_tgt, 0.0)

    def goal_fn(node_data):
        return node_data is SUPER_TGT

    def edge_cost_fn(edge_data):
        return float(wfn(edge_data))

    def estimate_cost_fn(node_data):
        return 0.0

    path = rx.digraph_astar_shortest_path(
        aug,
        super_src,
        goal_fn=goal_fn,
        edge_cost_fn=edge_cost_fn,
        estimate_cost_fn=estimate_cost_fn
    )

    if path is None:
        return None, float("inf"), None, None

    core_path = [u for u in path if u not in (super_src, super_tgt)]
    if not core_path:
        return None, 0.0, None, None

    src_used = core_path[0]
    tgt_used = core_path[-1]

    total_cost = 0.0
    for i in range(len(core_path) - 1):
        u, v = core_path[i], core_path[i + 1]
        edges = aug.get_edge_data(u, v)
        if edges is None:
            return None, float("inf"), None, None
        e_data = edges[0] if isinstance(edges, list) else edges
        total_cost += wfn(e_data)

    return core_path, total_cost, src_used, tgt_used


def attributes_estimator_valid(h_l, h_d, shp_G, stps_r, node_m, r_node_m, all_bus_routes, all_bus_namings, human_type):
    s_x = shp_G.nodes[h_l].long
    s_y = shp_G.nodes[h_l].lat
    e_x = shp_G.nodes[h_d].long
    e_y = shp_G.nodes[h_d].lat

    s_lng, s_lat = utm_longLat(s_x, s_y, inverse=True)
    e_lng, e_lat = utm_longLat(e_x, e_y, inverse=True)

    transit_transfer_count = 0
    fly_distance = haversine(s_lng, s_lat, e_lng, e_lat)
    taxi_f = estimate_taxi_trip(fly_distance)

    if human_type == 0:
        k_travel_plan = get_k_travel_plan_rustx(shp_G, h_l, h_d,
                                                stps_r, node_m, r_node_m, all_bus_routes, all_bus_namings)
    else:
        k_travel_plan = None

    if k_travel_plan is None:
        bus_f = bus_eli_utility
    else:
        for j in range(0, len(k_travel_plan)):
            if k_travel_plan[j][1] == 'transfer':
                transit_transfer_count += 1

        if transit_transfer_count > sim_conf['max_transfer_num']:
            bus_f = bus_eli_utility
        else:
            bus_f = estimate_bus_trip(distance_km=fly_distance, transfers=transit_transfer_count)

    return taxi_f, bus_f, k_travel_plan
