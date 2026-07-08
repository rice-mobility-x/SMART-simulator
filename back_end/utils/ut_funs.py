from itertools import islice
import networkx as nx
import rustworkx as rx
import heapq
import math
import numpy as np
from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree
from pathlib import Path
import time
import json
import csv
import os
import random

R = 6371


def top_k_shortest_paths(netG, source, target, K, shp_G):
    k_sp = list(islice(nx.shortest_simple_paths(netG, source, target, weight="weight"), K))
    k_sp_dist = [[] for _ in range(len(k_sp))]  # initialize a list of empty lists for each path
    for i in range(len(k_sp)):
        path = k_sp[i]
        if len(path) >= 2:
            for j in range(0, len(path) - 1):
                k_sp_dist[i].append(shp_G.nodes[path[j]].next_Nodes[path[j + 1]].edge_length)
        k_sp[i].pop(0)

    return k_sp, k_sp_dist


def update_single_agent_next_tick_status(agent_i, shp_G):
    """
    ========check cross boundary case first============
    Cross-boundary acts like a strong road bumper
    whatever the speed is, one vehicle has only two choices:
    1. Stop at the FIRST bumper(status=2)
    2. original logic
    """

    if agent_i.__class__.__name__ == 'BusAgent':
        agent_i.vehicle_status = 2  # finish docking and drive again

    # this part code handling bus agent jump between treads if needed
    if agent_i.routing_queue_cross_process_node_id:
        if (agent_i.routing_queue_cross_process_node_id == agent_i.routing_arrived[-1]
                and agent_i.routing_queue_cross_process_node_id not in agent_i.routing_queue):
            # a special case: the vehicle is stopping by its cross-process-node (usually caused by spawning at cross-process-node)
            # U-turn;
            agent_i.routing_queue_cross_process_node_id = None  # waiting for next process's handle
            agent_i.status = 2
            # VERY IMPORTANT
            return

        else:
            routing_queue_cutting_index = agent_i.routing_queue.index(agent_i.routing_queue_cross_process_node_id)
            # print('agent %d have index %d'%(agent_i.agent_id, routing_queue_cutting_index))
            if agent_i.dist_compensation != 0:
                shadow_dist = agent_i.speed + agent_i.dist_compensation
            else:
                shadow_dist = agent_i.speed
            if shadow_dist >= sum(agent_i.routing_queue_dist[
                                      :routing_queue_cutting_index + 1]):  # this also applies to cutting index=-1's case
                # acutally finished the last mile in this process

                # compensate distance loss after transferring
                # should do it now; prevent routing_queue_dist being changed later (del xxxxx)
                agent_i.dist_compensation = shadow_dist - sum(
                    agent_i.routing_queue_dist[:routing_queue_cutting_index + 1])

                # if agent_i.agent_id==0 and agent_i.dist_compensation!=0:
                #     print('At %d, agent 0 compensation %f'%(model.runner.schedule.tick, agent_i.dist_compensation ))
                #     # exit(1)

                agent_i.node_id_mutex = agent_i.routing_queue_cross_process_node_id
                agent_i.edge_id_mutex = None
                agent_i.long = shp_G.nodes[agent_i.node_id_mutex].long - shp_G.box_x
                agent_i.lat = shp_G.nodes[agent_i.node_id_mutex].lat - shp_G.box_y
                # debug
                agent_i.routing_arrived += agent_i.routing_queue[:routing_queue_cutting_index + 1]
                del agent_i.routing_queue[:routing_queue_cutting_index + 1]
                del agent_i.routing_queue_dist[
                    :routing_queue_cutting_index + 1]
                agent_i.routing_queue_cross_process_node_id = None  # waiting for next process's handle
                agent_i.status = 2
                # print('sp_2')
                # print(f'need jump agent -2: {agent_i.agent_id},agent_status: {agent_i.status}')

                # VERY IMPORTANT
                return

    # start acutal moving to another process
    # =========Original coordinates moving code===========
    # step 1: use routing_queue_dist to determine node operation
    # step 2: check destination arrival status first
    # step 3: update long and lat depending on #step2 arrival check
    # step 4: update agent status if necessary
    # step 5: don't forget to update routing_queue_dist
    arrived = False
    # if agent_i.agent_id == 0 and agent_i.dist_compensation != 0:
    #     print('At %d, agent 0 compensation %f' % (model.runner.schedule.tick, agent_i.dist_compensation))
    #     exit(1)

    if agent_i.dist_compensation != 0:
        shadow_dist = agent_i.speed + agent_i.dist_compensation
        agent_i.dist_compensation = 0
    else:
        shadow_dist = agent_i.speed

    agent_i.acc_distance += shadow_dist

    if not agent_i.routing_queue_dist:
        arrived = True
    elif shadow_dist < agent_i.routing_queue_dist[0]:
        arrived = False
    elif shadow_dist >= sum(agent_i.routing_queue_dist):
        arrived = True

    if arrived:
        """
        The following code:
        once arrived, set status to 0 and clear all targets/movements
        """
        # first: update the location as destination
        agent_i.routing_arrived += agent_i.routing_queue
        agent_i.node_id_mutex = agent_i.destination
        agent_i.edge_id_mutex = None
        agent_i.long = shp_G.nodes[agent_i.node_id_mutex].long - shp_G.box_x
        agent_i.lat = shp_G.nodes[agent_i.node_id_mutex].lat - shp_G.box_y
        # Second: clear and wait for re-routing
        agent_i.routing_queue_dist = []
        agent_i.routing_queue = []
        agent_i.status = 0
        # Extra
        agent_i.routing_queue_cross_process_node_id = None

        for p in agent_i.loaded_human:
            p.location = agent_i.node_id_mutex

        if agent_i.__class__.__name__ == 'BusAgent':
            if len(agent_i.bus_stop_route) == 1:  # terminal station
                agent_i.vehicle_status = 0
            else:
                agent_i.vehicle_status = 1
    else:
        pop_index = 0
        while shadow_dist - agent_i.routing_queue_dist[pop_index] >= 0:
            shadow_dist -= agent_i.routing_queue_dist[pop_index]
            pop_index += 1
        # status: just cannot arrive
        if pop_index > 0:
            agent_i.routing_arrived.extend(agent_i.routing_queue[:pop_index])
            del agent_i.routing_queue_dist[:pop_index]
            del agent_i.routing_queue[:pop_index]
        agent_i.routing_queue_dist[0] -= shadow_dist  # NO LENGTH CHECK, JUST CONFIDENT IN MY **** CODE
        # From node self.routing_arrived[-1] to node [self.next_node]
        # distance to self.routing_arrived[-1]: shadow_dist
        start_node = shp_G.nodes[agent_i.routing_arrived[-1]]
        end_node = shp_G.nodes[agent_i.routing_queue[0]]
        # print("%s, start=%d, end=%d" %(str(self.routing_queue), start_node.node_id, end_node.node_id))
        if pop_index > 0:
            agent_i.long = start_node.long + shadow_dist * \
                           start_node.next_Nodes[end_node.node_id].unit_vector[
                               0] - shp_G.box_x
            agent_i.lat = start_node.lat + shadow_dist * start_node.next_Nodes[end_node.node_id].unit_vector[
                1] - shp_G.box_y
        else:
            agent_i.long = agent_i.long + shadow_dist * start_node.next_Nodes[end_node.node_id].unit_vector[
                0]  # does not need to minus box base coord
            agent_i.lat = agent_i.lat + shadow_dist * start_node.next_Nodes[end_node.node_id].unit_vector[
                1]  # does not need to minus box base coord

            agent_i.status = 1

    # NOTE: revisit
    if agent_i.status == 1 and not agent_i.routing_queue:
        agent_i.status = 0  # no routing queue, set status to 0


def shortest_path_rustG(dynamic_G, shp_G, start_node_id, end_node_id):
    """
     shortest path function using RuestworkX

    Parameters:
        start_node_id: integer start node id (shp_G)
        end_node:id: integer end node id (shp_G)

    Return:
        sp: shortest path, list of integer shp_G node ids (remove heading)
        routing_queue_dist, shortest path distance, list of float values of shortest path's link length
    """

    end_node_data = end_node_id

    def goal_fn(node_data):
        return bool(node_data == end_node_data)

    def edge_cost_fn(edge_data):
        return float(edge_data)

    def estimate_cost_fn(node_data):
        return 0

    node_indices = rx.digraph_astar_shortest_path(dynamic_G, start_node_id, goal_fn=goal_fn,
                                                  edge_cost_fn=edge_cost_fn,
                                                  estimate_cost_fn=estimate_cost_fn)
    sp = list(node_indices)
    # print(f"Shortest path from {start_node_id} to {end_node_id}: {sp}")
    routing_queue_dist = []
    if len(sp) >= 2:
        for i in range(0, len(sp) - 1):
            temp_dist = shp_G.nodes[sp[i]].next_Nodes[sp[i + 1]].edge_length
            routing_queue_dist.append(temp_dist)
    sp.pop(0)
    return sp, routing_queue_dist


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


def get_or_create_node(label, transit_graph, node_m, r_node_m):
    """from label to index"""
    if label not in node_m:
        new_index = transit_graph.add_node(label)
        node_m[label] = new_index
        r_node_m[new_index] = label
    return node_m[label]


def set_up_transit_graph(all_bus_routes, all_bus_seq):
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


def set_up_transit_graph_rustx(shp_G, all_bus_routes, all_bus_seq, node_m, r_node_m):
    transit_graph = rx.PyDiGraph()
    all_bus_stop_routes = []
    for route in all_bus_routes:
        bus_stop_route = []
        for stop in route:
            if get_node_type(stop, shp_G) == "bus_stop":
                bus_stop_route.append(stop)

        all_bus_stop_routes.append(bus_stop_route)

    # print(all_bus_stop_routes)
    transfer_nodes = get_transfer_nodes(all_bus_stop_routes)

    print('there are %d transfer nodes' % len(transfer_nodes))

    for rid, route in enumerate(all_bus_stop_routes):
        for i in range(len(route) - 1):
            label_u = f"{route[i]}-{rid}"
            label_v = f"{route[i + 1]}-{rid}"

            u_idx = get_or_create_node(label_u, transit_graph, node_m, r_node_m)
            v_idx = get_or_create_node(label_v, transit_graph, node_m, r_node_m)

            weight_val = max(all_bus_seq[rid][i + 1] - all_bus_seq[rid][i], 1)

            transit_graph.add_edge(u_idx, v_idx, weight_val)
            # transit_graph.add_edge(v_idx, u_idx, weight_val)

            if route[i] in transfer_nodes:
                transfer_label = str(route[i])
                transfer_idx = get_or_create_node(transfer_label, transit_graph, node_m, r_node_m)

                transit_graph.add_edge(transfer_idx, u_idx, 1)
                transit_graph.add_edge(u_idx, transfer_idx, 1)

    return transit_graph


def get_node_type(node_id, shp_G):
    return shp_G.nodes[node_id].node_type


def haversine(lon1, lat1, lon2, lat2):
    # convert decimal degrees to radians
    lon1, lat1, lon2, lat2 = map(math.radians, [lon1, lat1, lon2, lat2])

    # haversine formula
    dlon = lon2 - lon1
    dlat = lat2 - lat1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(math.sqrt(a))

    # Earth radius in kilometers (use 3956 for miles)

    return c * R


def dijkstra_path(graph, source, target):
    """
    Get the shortest path from source to target in rustworkx.
    Returns a list of nodes representing the path. If no path exists, returns None.
    """

    paths_dict = rx.dijkstra_shortest_paths(graph, source, weight_fn=lambda e: e)
    if target in paths_dict:
        return paths_dict[target]
    return None


def path_cost(graph, path):
    """
    Given a node path, calculate its total weight in the graph.
    Assumption: path is a connected and valid path.
    """
    total = 0.0
    for i in range(len(path) - 1):
        edge_ids = graph.get_edge_data(path[i], path[i + 1])
        if edge_ids:
            total += graph.get_edge_data(path[i], path[i + 1])
        else:
            return math.inf
    return total


def yen_k_shortest_paths(graph, source, target, K):
    P1 = dijkstra_path(graph, source, target)
    if P1 is None:
        return []

        # A is to save, B is to store candidates with heap
    A = [P1]
    B = []

    for k in range(1, K):
        # shortest_path of last time
        last_path = A[-1]

        for i in range(len(last_path) - 1):
            # get spur node
            spur_node = last_path[i]
            # root_path: s -> spur_node
            root_path = last_path[:i + 1]

            graph_copy = graph.copy()

            # disable some edges in root_path
            for p in A:
                if len(p) > i and p[:i + 1] == root_path:
                    edge_to_remove = (p[i], p[i + 1])

                    if graph_copy.has_edge(edge_to_remove[0], edge_to_remove[1]):
                        graph_copy.remove_edge(edge_to_remove[0], edge_to_remove[1])
                        # find shortest path of spur_node -> target
            spur_path = dijkstra_path(graph_copy, spur_node, target)

            if spur_path is not None:
                full_path = root_path + spur_path[1:]
                cost = path_cost(graph_copy, full_path)
                heapq.heappush(B, (cost, full_path))

        if not B:
            break

        # get the shortest candidate path from heap
        _, best_candidate = heapq.heappop(B)
        A.append(best_candidate)

    return A


def node_agent_finder(node_agent_mapping, node_id_numeric):
    node_agent = None
    try:
        node_agent = node_agent_mapping[node_id_numeric]
    except KeyError:
        pass
    return node_agent


def build_polygons(zones):
    polys, meta = [], {}
    for z in zones:
        coords = [(p['lon'], p['lat']) for p in z['points']]
        poly = Polygon(coords)
        polys.append(poly)
        meta[id(poly)] = z
    return polys, meta


class PointInPolygonIndex:
    def __init__(self, zones):
        self.polys, self.meta = build_polygons(zones)
        self.index = STRtree(self.polys)

    def query_points(self, pts, include_boundary=True):
        res = []
        for lat, lon in pts:
            pt = Point(lon, lat)
            idxs = self.index.query(pt)
            hits = []
            for i in idxs:
                poly = self.polys[i]
                if include_boundary:
                    if poly.covers(pt):
                        hits.append(self.meta[id(poly)])
                else:
                    if poly.contains(pt):
                        hits.append(self.meta[id(poly)])
            res.append(hits)
        return res


def eval_EF(A, B, C, D, cross):
    n = len(A)
    if not (len(B) == len(C) == len(D) == n):
        raise ValueError

    E, F = [0] * n, [0] * n

    for i in range(n):
        a, b, c, d = A[i], B[i], C[i], D[i]

        # ---- E ----
        if (a == -1) or (b == -1):
            E[i] = 0
        else:
            if not cross:
                E[i] = 1 if (c != -1 and d != -1 and a == c and b == d) else 0
            else:
                E[i] = 1 if (c != -1 and d != -1) else 0

        # ---- F ----
        if (a == -1) or (b == -1):
            F[i] = 0
        else:
            if not cross:
                F[i] = 1 if (a == b) else 0
            else:
                F[i] = 1

    return np.array(E), np.array(F)


class ETAEstimator:
    def __init__(self, half_life: float = 15.0, stall_threshold: float = 10.0):
        self.half_life = half_life
        self.stall_threshold = stall_threshold
        self._last_t = None
        self._last_p = None
        self._ema_rate = None
        self._last_progress_time = None

    def update_with_progress(self, progress: float, now: float | None = None) -> dict:
        now = time.perf_counter() if now is None else now
        progress = max(0.0, min(1.0, float(progress)))

        if self._last_t is None:
            self._last_t = now
            self._last_p = progress
            self._last_progress_time = now if progress > 0 else None
            return {"eta": None, "rate": None, "conf": 0.0}

        dt = max(1e-9, now - self._last_t)
        dp = progress - self._last_p
        inst_rate = dp / dt

        if dp > 0:
            self._last_progress_time = now
        alpha = 1.0 - math.pow(2.0, -dt / max(1e-6, self.half_life))

        if self._ema_rate is None:
            self._ema_rate = inst_rate
        else:
            self._ema_rate = alpha * inst_rate + (1.0 - alpha) * self._ema_rate

        stalled = (
                self._last_progress_time is not None
                and (now - self._last_progress_time) > self.stall_threshold
        )

        observed = now - (self._last_progress_time or self._last_t)
        conf = max(0.0, min(1.0, (observed / (self.half_life * 2)) * (0.3 + 0.7 * progress)))
        if stalled:
            conf *= 0.4

        remaining = 1.0 - progress
        eps = 1e-9
        rate = self._ema_rate if self._ema_rate is not None else 0.0
        eta = None
        if rate > eps and remaining > 0:
            eta = remaining / rate
            if eta < 0 or not math.isfinite(eta):
                eta = None

        self._last_t = now
        self._last_p = progress

        return {"eta": None if stalled else eta, "rate": rate, "conf": conf}

    def update_with_step(self, step_idx: int, total_steps: int, now: float | None = None) -> dict:
        step_idx = max(0, min(step_idx, total_steps))
        total_steps = max(1, total_steps)
        progress = step_idx / total_steps
        return self.update_with_progress(progress, now=now)


def save_progress(progress_file, run_id, progress, eta, start_ts):
    now = time.time()
    data = {"run_id": run_id, "status": "running", "progress": int(progress * 100),
            "eta_seconds": None if eta is None else np.around(float(eta), 2), "started_at": start_ts,
            "updated_at": now, }
    p = Path(progress_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def generate_trajectories(shp_G, utm_lonlat):
    trajectories = []
    for root, dirs, files in os.walk("./new_bus_system/cleaned", topdown=False):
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
                        longitude, latitude = utm_lonlat(f, ff, inverse=True)
                        traj.append([latitude, longitude])
            trajectories.append(traj)
    return trajectories


def quick_distance(shp_G, a, b, utm_longLat, just_location=False):
    s_x = shp_G.nodes[a].long
    s_y = shp_G.nodes[a].lat
    e_x = shp_G.nodes[b].long
    e_y = shp_G.nodes[b].lat

    s_lng, s_lat = utm_longLat(s_x, s_y, inverse=True)
    e_lng, e_lat = utm_longLat(e_x, e_y, inverse=True)
    if just_location:
        return s_lng, s_lat, e_lng, e_lat
    return haversine(s_lng, s_lat, e_lng, e_lat)


def get_shp_g_region_center(shp_G,utm_longLat, region_config):
    f_c = []
    for f_idx, f_i in enumerate(region_config):
        f_n = len(f_i['points'])
        f_c.append([0, 0])

        for p in f_i['points']:
            f_c[f_idx][0] += p['lon']
            f_c[f_idx][1] += p['lat']

        f_c[f_idx][0] /= f_n
        f_c[f_idx][1] /= f_n

    f_c_utm = []
    for f_c_s in f_c:
        utm_x, utm_y = utm_longLat(f_c_s[0], f_c_s[1])
        f_c_utm.append([utm_x, utm_y])

    return shp_G.kdtree.query(f_c_utm)[1]


def stochastic_round(x: float) -> int:

    floor_val = math.floor(x)
    prob = x - floor_val
    if random.random() < prob:
        return floor_val + 1
    else:
        return floor_val