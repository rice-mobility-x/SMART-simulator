import json
import os.path
import random
from itertools import accumulate
import networkx as nx
import pyproj
import rustworkx
from mpi4py import MPI
from repast4py import context as ctx
from repast4py import core, schedule, logging, parameters
from repast4py.network import read_network

import VehicleAgent
from humanAgent import TripDemand, HumanAgent
import my_kd_tree
import rustworkx_shortest_path

from utils.discrete_choice_calibrated import LogitModel, assign_segments
from collections import defaultdict
import yaml
import pickle

import numpy as np
import time

from utils.ut_funs import update_single_agent_next_tick_status, shortest_path_rustG
from utils.ut_funs import node_agent_finder
from utils.dispatch_f import random_dispatch, fifo_schedule, dispatcher
from utils.choice_f import attributes_estimator
from utils import check_sp_validity
from utils.ut_funs import set_up_transit_graph, set_up_transit_graph_rustx
from utils.ut_funs import PointInPolygonIndex, eval_EF
from utils.ut_funs import ETAEstimator, save_progress
from utils.ut_funs import quick_distance, stochastic_round
from utils.ut_funs import get_shp_g_region_center


class NodeAgent(core.Agent):
    def __init__(self, nid: int, agent_type: int, rank: int):
        """
        Repast4py built-in and default function
        """
        super().__init__(nid, agent_type, rank)

    def save(self):
        """Saves the state of this agent as tuple.
        A non-ghost agent will save its state using this
        method, and any ghost agents of this agent will
        be updated with that data (self.received_rumor).
        Returns:
            The agent's state
        """
        if model:
            popped_agent_dict = {}
            if self.uid[0] in list(model.node_load_vehicle_dict.keys()):
                popped_agent_info_lst = model.node_load_vehicle_dict[self.uid[0]]
                for info in popped_agent_info_lst:
                    # build "transferring" dict
                    agent_id = info[0]
                    target_rank = info[1]
                    popped_agent_dict[agent_id] = (agent_group[agent_id], target_rank)
                    payload = popped_agent_dict
                return self.uid, payload
            else:
                return self.uid, None

        return self.uid, None

    def update(self, payload):
        """Updates the state of this agent when it is a ghost
        agent on some rank other than its local one.
        Args:
            data: the new agent state (received_rumor)
        """
        if model and payload:
            popped_agent_dict = payload
            for agent_id in popped_agent_dict.keys():
                info = popped_agent_dict[agent_id]
                target_rank = info[1]
                if target_rank == model.rank:
                    agent_group[agent_id] = info[0]
                    agent_i = agent_group[agent_id]
                    agent_i.belonging_rank = model.rank
                    agent_i.status = 1
                    # re-assign the cross boundary check
                    agent_i.routing_queue_cross_process_node_id = model.cross_node_generator(
                        agent_i.routing_queue, agent_i.node_id_mutex, agent_i.belonging_rank, True)


def create_node_agent(nid, agent_type, rank, **kwargs):
    """
    Repast4py built-in and default function
    create a Node Agent
    """
    return NodeAgent(nid, agent_type, rank)


def restore_agent(agent_data):
    """
    Repast4py built-in and default function
    restore a Node Agent
    """
    uid = agent_data[0]
    return NodeAgent(uid[0], uid[1], uid[2])


class Model:

    def __init__(self, comm, params):
        self.runner = schedule.init_schedule_runner(comm)
        self.runner.schedule_repeating_event(1, 1, self.step)
        self.runner.schedule_stop(int(config['stop.at']))
        self.runner.schedule_end_event(self.at_end)

        self.rank = comm.Get_rank()
        self.comm = comm

        fpath = params['network_file']

        group = comm.Get_group()
        local_group = group.Incl([i for i in range(PROCESS_NUM)])
        comm_local = comm.Create_group(local_group)

        if self.rank < PROCESS_NUM:
            self.context = ctx.SharedContext(comm_local)
            read_network(fpath, self.context, create_node_agent, restore_agent)
            self.net = self.context.get_projection('size_400k')

        print("Process %d initialized" % self.rank)

        if self.rank == PROCESS_NUM:
            self._init_central(comm, params)
        else:
            self._init_local(comm, params)

    def _init_logger(self, comm, params):
        self.trip_logger = logging.TabularLogger(comm, params['trip_log_file'],
                                                 ['tick', 'o_lng', 'o_lat', 'd_lng', 'd_lat', 'total_travel_time',
                                                  'user_type', 'trip_type', 'modal', 'zone', 'response_time',
                                                  'pickup_time', 'expired'])

        self.vehicle_logger = logging.TabularLogger(comm, params['vehicle_log_file'],
                                                    ['tick', 'vehicle_id', 'loading', 'total_served_passenger',
                                                     'acc_distance', 'logging_file_name', 'vehicle_zone',
                                                     'node_id_mutex', 'future_node', 'node_actions'])

    def _init_central(self, comm, params):

        self.dynamic_rust_g = rust_G

        self.node2rank = {}

        with open(params["network_file"]) as f:
            next(f)
            for ln in f:
                if ln.startswith("EDGES"): break
                nid, _, r = map(int, ln.split())
                self.node2rank[nid] = r

        self.edge_index_map = {
            (u, v): idx for idx, (u, v) in enumerate(self.dynamic_rust_g.edge_list())
        }

        self.weights_vec = np.array(
            [self.dynamic_rust_g.get_edge_data_by_index(i)
             for i in range(self.dynamic_rust_g.num_edges())],
            dtype=np.float64)

        # {(u, v): idx}
        self.comm.bcast(self.edge_index_map, root=PROCESS_NUM)
        # [weight] by index
        self.comm.bcast(self.weights_vec, root=PROCESS_NUM)

        # first gather in init: {rank: [edge_idx]}
        gathered_lists = self.comm.gather(None, root=PROCESS_NUM)
        self.edge_idx_per_rank = {rank: lst or [] for rank, lst in enumerate(gathered_lists)}

        # second gather in init: [{idx, delta}] by rank
        gathered = self.comm.gather(None, root=PROCESS_NUM)
        for edge_dict in gathered:
            if not edge_dict:
                continue
            for idx, delta in edge_dict.items():
                self.weights_vec[idx] = delta

        self.comm.bcast(self.weights_vec, root=PROCESS_NUM)

        self._init_logger(comm, params)

        # just log some random value
        self.vehicle_logger.write()

        # writing_process
        if config['from_front']:
            self.eta = ETAEstimator(eta_1, eta_2)
            self.start_t = time.time()

    def _init_local(self, comm, params):
        """
        Repast4py built-in and default function
        the process's main entrance, after assigned with process context and runner env
        we also use this function to:
        1. init running environment
        2. init Node Agent environment
        3. init vehicle objects
        """
        global all_bus_routes, all_bus_schedules, all_bus_namings, all_bus_fleet_schedules, long_bus_stop_list

        # get from central
        global_edge_index = self.comm.bcast(None, root=PROCESS_NUM)
        global_weights_vec = self.comm.bcast(None, root=PROCESS_NUM)
        self.weights_vec = global_weights_vec

        self.edge_index_map = global_edge_index
        self.local_edge_idx_list = []
        self.humans_out = []

        with open(f"./SMART/spawn_sched_rank{self.rank}.pkl", "rb") as f:
            raw = pickle.load(f)

        self.trip_schedule: defaultdict[int, list] = defaultdict(list)

        self.spawn_ticks = sorted(raw)  # [t0, t1, …]
        self.spawn_payload = [raw[t] for t in self.spawn_ticks]

        self.walking_buffer = defaultdict(list)
        self.node2rank = {}
        self.new_bus_num = 0

        with open(params["network_file"]) as f:
            next(f)
            for ln in f:
                if ln.startswith("EDGES"): break
                nid, _, r = map(int, ln.split())
                self.node2rank[nid] = r

        self.pending_bus_schedule = {}
        for route, times in all_bus_fleet_schedules.items():
            if self.node2rank[all_valid_bus_routes_dict[route][0]] == self.rank:
                self.pending_bus_schedule[route] = list(times)

        local_edges = []

        for (u, v) in self.net.graph.edges:
            idx_global = global_edge_index[(u.uid[0], v.uid[0])]
            w = global_weights_vec[idx_global]
            local_edges.append((u.uid[0], v.uid[0], w))
        self.uid2node = {}
        self.dynamic_rust_g = rust_G
        self.local_rust_g = rustworkx.PyDiGraph()
        for n in {e[0] for e in local_edges}.union({e[1] for e in local_edges}):
            idx = self.local_rust_g.add_node(n)
            self.uid2node[n] = idx
        self.local2global = {}

        for (u, v, w) in local_edges:
            idx_local = self.local_rust_g.add_edge(self.uid2node[u], self.uid2node[v], w)
            idx_global = global_edge_index[(u, v)]
            self.local2global[idx_local] = idx_global
            self.local_edge_idx_list.append(idx_global)

        # send a list containing all edge(global index) in this rank
        self.comm.gather(self.local_edge_idx_list, root=PROCESS_NUM)

        filtered_zone_shp_G_node_id_lst = []  # only captures this zone's EXCLUSIVE node id (NOT GHOST AGENT)
        self.zone_nodes_attached_human_map = {}  # key: this zone's EXCLUSIVE node value: [<humanAgent obj>]

        connect_others_statistics = [0 for _ in range(MAX_THREADS)]  #
        connect_others_statistics[self.rank] = -1
        weight_sum = 0

        self.accum_link_loading = {}

        self.local_kd_tree = my_kd_tree.MyKdTree(strict_naming=False)

        # type 1: bus stop
        for node in list(self.net.graph.nodes):

            if node.uid[2] == self.rank:
                filtered_zone_shp_G_node_id_lst.append(node.uid[0])

            node_agent_mapping[node.uid[0]] = node

            if node.uid[2] != self.rank:
                connect_others_statistics[node.uid[2]] += 1
            shp_node = shp_G.nodes[node.uid[0]]

            for next_node_id in shp_node.next_Nodes.keys():
                float_edge_len = shp_node.next_Nodes[next_node_id].edge_length
                weight_sum += float_edge_len

            # build a local kd-tree as well
            self.local_kd_tree.add_point(shp_G.nodes[node.uid[0]].long, shp_G.nodes[node.uid[0]].lat, node.uid[0])

        # the total weighted sum of the partition (rank / thread)
        # Note: be careful when deciding sum(connect_others_statistics) +1 or -1

        self.ghost_edge_dict = {}  # storing DIRECTED ghost; may connect to ghost to local, or local to ghost

        for edge in list(self.net.graph.edges):
            if edge[0].uid[2] != self.rank or edge[1].uid[2] != self.rank:
                if edge[0] not in self.ghost_edge_dict.keys():
                    self.ghost_edge_dict[edge[0].uid[0]] = [edge[1].uid[0]]
                else:
                    self.ghost_edge_dict[edge[0].uid[0]].append(edge[1].uid[0])

        self.node_load_vehicle_dict = {}

        self.spawn_feeder()

        self.adjust_dynamic_speed()
        self.update_local_graph()

        start = time.time()
        # Spawn Human
        self.spawn_human_agents(0)

        self.make_decision()

        # Spawn Bus
        self.spawn_bus_agents(0)

        count_bus, count_vehicle = 0, 0
        for agent_id in agent_group:
            agent = agent_group[agent_id]

            if agent.__class__.__name__ == 'VehicleAgent':
                count_vehicle += 1
            else:
                count_bus += 1

        # update taxi destination
        self._init_feeder_dispatch()

        end = time.time()
        with open("time_log_rank20.txt", 'a') as f:
            f.write(f"Process {self.rank} init time: {end - start}.\n")

        self._init_logger(comm, params)

        self.logging_coordinates()

    def at_end(self):
        if self.rank == PROCESS_NUM:
            self.at_end_central()
        else:
            self.at_end_local()

    def spawn_feeder(self):

        global operating_ratio, DEFAULT_LOAD

        label = None

        if operating_ratio is not None:
            operating_ratio_i = [stochastic_round(n) for n in operating_ratio]
            thresholds = list(accumulate(operating_ratio_i))
            DEFAULT_LOAD = int(sum(operating_ratio_i))
            label = 1

        for i in range(DEFAULT_LOAD):

            if operating_zone is not None:
                if label < len(operating_ratio_i):
                    while i >= thresholds[label - 1] - 1:
                        if label < len(operating_ratio_i):
                            label += 1

            while True:
                start_node_agent = random.choice(list(self.net.graph.nodes))
                if start_node_agent.uid[2] == self.rank:
                    break

            node_id_mutex = start_node_agent.uid[0]
            edge_id_mutex = None
            speed = float(car_speed) * 0.44704  # from mph to m/s

            long = shp_G.nodes[node_id_mutex].long
            lat = shp_G.nodes[node_id_mutex].lat

            end_node_id = self.node_find_nearest_bus_stop_node(
                node_id_mutex)  # find nearest bus stop; this function guarantees to find one

            if end_node_id == node_id_mutex:
                print('err: nearest bus stop is itself')
                exit(1)

            destination = end_node_id
            sp, sp_dist = shortest_path_rustG(self.dynamic_rust_g, shp_G, node_id_mutex, end_node_id)

            control_agent_id = i + DEFAULT_LOAD * self.rank  # to get a unique number;

            # bus change the start rank
            if self.rank != self.node2rank[node_id_mutex]:
                continue

            agent_group[control_agent_id] = VehicleAgent.VehicleAgent()
            vehicle_init_state = 1
            agent_group[control_agent_id].assign_attributes(control_agent_id, node_id_mutex, edge_id_mutex, long, lat,
                                                            speed, destination, vehicle_init_state, sp, sp_dist,
                                                            self.cross_node_generator(sp, node_id_mutex,
                                                                                      self.rank, False),
                                                            self.rank, capacity=feeder_capacity, loading=1,
                                                            vehicle_status=0, zone_label=label)

        print('process: %d, len(agent_group): %d, ' % (self.rank, len(agent_group)))

    def update_local_graph(self):
        update_dict = {}

        for (u, v), load in self.edge_loading.items():
            # 2 points both on this rank
            if u not in self.uid2node or v not in self.uid2node:
                continue
                # the egde is in this rank
            local_inds = list(
                self.local_rust_g.edge_indices_from_endpoints(self.uid2node[u], self.uid2node[v]))
            if not local_inds:
                continue  # might be a ghost edge

            idx_global = self.local2global[local_inds[0]]
            update_dict[idx_global] = self.speed_loading[(u, v)] / load

        self.comm.gather(update_dict, root=PROCESS_NUM)
        self.weights_vec = self.comm.bcast(None, root=PROCESS_NUM)

        for idx, w in enumerate(self.weights_vec):
            self.dynamic_rust_g.update_edge_by_index(idx, w)

    def at_end_central(self):
        # with open("central_log.txt", 'a') as f:
        #     f.write(f"Central process {self.rank} finished.\n")

        self.trip_logger.close()
        self.vehicle_logger.close()

    def at_end_local(self):
        """
        Once the running process reaches the end tick, this function will be called
        2. save something (e.g. vehicle status)
        """
        # pass
        count_bus, count_vehicle = 0, 0
        for agent in agent_group.values():
            if agent.__class__.__name__ == 'VehicleAgent':
                count_vehicle += 1
            else:
                count_bus += 1

        self.trip_logger.close()
        self.vehicle_logger.close()

        # log
        # export ending node's weight
        load_dict = {}  # key: node_id; value: loading (1 vehicle = 1 loading)
        for vehicle_id in agent_group.keys():
            load_node_id = agent_group[vehicle_id].routing_arrived[-1]
            if load_node_id not in load_dict:
                load_dict[load_node_id] = 0
            load_dict[load_node_id] += 1

        with open('temp_data/node_load_zone_%d.pkl' % self.rank, 'wb') as s_f:
            pickle.dump(load_dict, s_f)
            s_f.close()

        with open('temp_data/zone_%d_vehicles.pkl' % self.rank, 'wb') as s_f:
            pickle.dump(agent_group, s_f)
            s_f.close()

        with open('temp_data/zone_%d_node_bind_human.pkl' % self.rank, 'wb') as s_f:
            # dump humans RELATED TO NODE
            # humans RELATED TO VEHICLES/BUSES are dumped with vehicle agent_group
            pickle.dump(self.zone_nodes_attached_human_map, s_f)
            s_f.close()

        # export link loading
        with open('temp_data/zone_%d_accumulate_link_load.pkl' % self.rank, 'wb') as s_file:
            pickle.dump(self.accum_link_loading, s_file)

    def spawn_human_agents(self, tick):

        while self.spawn_ticks and self.spawn_ticks[0] <= tick:

            rows_list = self.spawn_payload.pop(0)
            self.spawn_ticks.pop(0)

            # rows: all trips for this UID
            for rows in rows_list:
                uid = rows[0]["UID"]

                trips = [TripDemand(int(r["idx.or"]),
                                    int(r["idx.de"]),
                                    int(r["start_tick"]),
                                    str(r['trip_seq.or'])) for r in rows]

                h = HumanAgent(
                    human_id=uid,
                    human_name=str(uid),
                    human_type=assign_segments(1)[0],
                    location=trips[0].origin,
                    destination=trips[0].destination,
                    trips=trips,
                    state=1)  # we create human agent when they need to travel, so they make choice immediately

                node = trips[0].origin
                trips[0].actual_start = tick

                self.zone_nodes_attached_human_map.setdefault(node, []).append(h)

    def spawn_bus_agents(self, tick):
        global agent_group

        for bus_naming, queue in self.pending_bus_schedule.items():
            while queue and queue[0] == tick:
                self.new_bus_num += 1

                # spawn a bus agent
                queue.pop(0)

                valid_bus_route = all_bus_routes[all_bus_namings.index(bus_naming)]

                bus_complete_sp = valid_bus_route.copy()
                node_id_mutex = bus_complete_sp[0]
                edge_id_mutex = None

                bus_complete_sp_dist = []
                if len(bus_complete_sp) >= 2:
                    for j in range(0, len(bus_complete_sp) - 1):
                        temp_dist = shp_G.nodes[bus_complete_sp[j]].next_Nodes[
                            bus_complete_sp[j + 1]].edge_length
                        bus_complete_sp_dist.append(temp_dist)

                bus_complete_sp.pop(0)

                bus_stop_route = []
                # original bus route has bus station and network nodes
                for bus_complete_sp_i in bus_complete_sp:
                    if shp_G.nodes[bus_complete_sp_i].node_type == 'bus_stop':
                        bus_stop_route.append(bus_complete_sp_i)

                # ... and make sure end station is included, even it is not a bus stop
                # do not need to handle start station
                if bus_stop_route[-1] != bus_complete_sp[-1]:
                    bus_stop_route.append(bus_complete_sp[-1])

                next_destination = bus_stop_route[0]
                bus_stop_index = bus_complete_sp.index(next_destination)
                sp = bus_complete_sp[:bus_stop_index + 1]
                sp_dist = bus_complete_sp_dist[:bus_stop_index + 1]

                # since the start_node changes, the long/lat need to change as well
                # actually we need to change speed in the future
                long = shp_G.nodes[node_id_mutex].long
                lat = shp_G.nodes[node_id_mutex].lat

                speed = float(transit_speed) * 0.44704  # from mph to m/s

                control_agent_id = self.new_bus_num + self.rank * total_bus_num + DEFAULT_LOAD * PROCESS_NUM

                agent_group[control_agent_id] = VehicleAgent.VehicleAgent()

                vehicle_init_state = 1

                agent_group[control_agent_id].assign_attributes(control_agent_id, node_id_mutex, edge_id_mutex, long,
                                                                lat,
                                                                speed,
                                                                next_destination, vehicle_init_state, sp, sp_dist,
                                                                self.cross_node_generator(sp, node_id_mutex,
                                                                                          self.rank, False),
                                                                self.rank, capacity=feeder_capacity, loading=1,
                                                                vehicle_status=0)

                agent_group[control_agent_id] = VehicleAgent.BusAgent(agent_group[control_agent_id],
                                                                      capacity=transit_capacity,
                                                                      loading=1, start_station=node_id_mutex,
                                                                      end_station=bus_complete_sp[-1],
                                                                      direction=1,
                                                                      bus_complete_sp=valid_bus_route.copy(),
                                                                      bus_complete_sp_dist=bus_complete_sp_dist,
                                                                      bus_stop_route=bus_stop_route,
                                                                      bus_stop_route_schedule=None,
                                                                      bus_route_naming=bus_naming,
                                                                      bus_fleet_timing=tick)

                agent_group[control_agent_id].vehicle_status = 2

    def start_scheduled_trips(self, tick):

        for h in self.trip_schedule.pop(tick, []):

            if h.curr_trip:
                trip = h.curr_trip
                trip.delay = max(0, tick - trip.sched_start)
                trip.actual_start = tick
                h.state = 1
                h.destination = trip.destination
                h.mode = h.path = h.bus_travel_plan = h.trip_spd = None
                h.have_take_F = None

                self.zone_nodes_attached_human_map.setdefault(h.location, []).append(h)

            else:
                # print(vars(h), 'ticks: ', tick)
                # raise SystemError("Why does finished passenger still being in the schedule?")
                print(vars(h), "omit")

    def finish_current_trip(self, h, tick, dest_rank):

        if h.state == 6:
            return None

        h.state = 0
        h.curr_trip.actual_end = tick
        h.advance_trip()
        h.boarding_time = None
        h.origin_x = None
        h.origin_y = None
        h.assigned_vehicle = None

        if h.curr_trip is not None:
            if dest_rank == self.rank:
                self.trip_schedule.setdefault(
                    max(h.curr_trip.sched_start, self.runner.schedule.tick + 1), []).append(h)
            else:
                self.humans_out.append([h.to_dict(), h.location, dest_rank])
        else:
            h.state = 6

        return None

    def process_arriving_walkers(self, tick):
        arrivals = self.walking_buffer.pop(tick, [])

        if arrivals:
            for h, dest_node, dest_rank in arrivals:
                h.location = dest_node
                if h.mode in ['PC', 'W']:
                    self.finish_current_trip(h, tick, dest_rank)

                elif h.mode == 'FT':
                    if h.have_take_FT:
                        self.finish_current_trip(h, tick, dest_rank)
                    else:
                        h.state = 3
                        if dest_rank == self.rank:
                            self.zone_nodes_attached_human_map.setdefault(dest_node, []).append(h)
                        else:
                            self.humans_out.append([h.to_dict(), dest_node, dest_rank])
                else:
                    print(vars(h))
                    raise SystemError('Why does DRT served passenger appear in this buffer?')

        if tick % walking_op_frq == 0 and tick != 0:
            # this cross-threads operator is hard coded in step central()
            # hard coded means we need call three gather operators in fixed order and fixed frequency
            # we have two types of passenger will cross threads:
            # state - 0: finish the previous trip, and we need put the passenger schedule trip in this thread
            # state - 3: passenger is waiting the FT at the bus stop located in this thread
            self.human_cross_aux_function()

    def human_cross_aux_function(self):
        self.comm.gather(self.humans_out, root=PROCESS_NUM)
        self.humans_out = []
        msg = self.comm.scatter(None, root=PROCESS_NUM)

        if msg is None:
            print(f"msg is None at rank {self.rank}")
        else:
            for hum_dict, dest_node in msg:
                h = HumanAgent.from_dict(hum_dict)
                if h.state == 0:
                    self.trip_schedule.setdefault(max(h.curr_trip.sched_start, self.runner.schedule.tick + 1),
                                                  []).append(h)
                elif h.state == 3:
                    self.zone_nodes_attached_human_map.setdefault(dest_node, []).append(h)
                else:
                    raise SystemError('Wrong logic!')

    def node_find_nearest_bus_stop_node(self, start_node_id):
        """
        Find the nearest bus stop and return bus stop's node it
        Will first try current zone using self.network
        If not found, then search the whole map
        Note:
        1. CANNOT find current node as nearest bus stop
        @return: bus stop node id
        """
        argmin_node_id = None
        # try to search in local kd-tree first
        # start_t = time.time()
        for kdtree_query in self.local_kd_tree.find_nearest(shp_G.nodes[start_node_id].long,
                                                            shp_G.nodes[start_node_id].lat):
            # based on format: ((x,y), name, kdtree-index, distance)
            # e.g.
            # ((6.0, 6.0), 'point (5,5)', 3, 0.7071067811865476)
            # so retrive ketree_query[1] -> name: in this case, name is the shp_G node id (NOT kdtree_index)
            candidate_node_id = kdtree_query[1]
            if shp_G.nodes[candidate_node_id].node_type == 'bus_stop' and candidate_node_id != start_node_id:
                argmin_node_id = candidate_node_id
                # print('it took %f seconds to find nearest bus stop in local zone' % (time.time() - start_t))
                break

        if not argmin_node_id:
            # start_t = time.time()
            # we cannot find local zone's neartest bus stop
            # use shp_G's kd-tree
            nearest_group = \
                shp_G.kdtree.query(np.array([shp_G.nodes[start_node_id].long, shp_G.nodes[start_node_id].lat]),
                                   k=len(shp_G.nodes), workers=-1)[1].tolist()

            for nearest_node_id in nearest_group:
                if shp_G.nodes[nearest_node_id].node_type == 'bus_stop' and nearest_node_id != start_node_id:
                    argmin_node_id = nearest_node_id
                    # print('it took %f seconds to find nearest bus stop in global map' % (time.time() - start_t))
                    break
        return argmin_node_id

    def _init_feeder_dispatch(self):

        for agent_id in agent_group:
            agent_i = agent_group[agent_id]
            if agent_i.__class__.__name__ == 'VehicleAgent':
                agent_i, last_node = random_dispatch(self.dynamic_rust_g, shp_G, agent_i, region_center,
                                                     cross_region_service, at_destination=True)

                agent_i.routing_queue_cross_process_node_id = self.cross_node_generator(
                    agent_i.routing_queue,
                    last_node,
                    agent_i.belonging_rank,
                    False
                )

    def cross_node_generator(self, sp, curr_node, agent_belonging_rank, jump_first):
        """
        routing_queue_cross_process_index
        example:
        routing_queue: [10, 20, 100, 150, 200, 300, 400]
        Zone 1: 10, 20
        Zone 2: 100, 150
        Zone 3: 200, 300, 400
        Then routing_queue_cross_process_node_id should be [20, 150]
        ===== currently, routing_queue_cross_process_node_id's maximum load is 1 ======
        ===== ...Because we cannot get other processes' NodeAgent's property =====
        """
        # return the last node id belong to current process
        if agent_belonging_rank != self.rank:
            print('agent_belonging_rank!=self.rank')
            exit(1)
        # the function of jump_first:
        # assuming a vehicle just transferred to another process, but it's still stopping at last process's node with node_id_mutex
        # jump_first prevents this function returning the same node id endlessly (in this case the vehicle will never move again)
        # jump_first=True in update() function
        # jump_first=False in init() and step() rerouting
        if not jump_first:
            sp_extend = [curr_node] + sp
        else:
            sp_extend = sp
        for index in range(1, len(sp_extend)):
            next_node_agent = node_agent_finder(node_agent_mapping, sp_extend[index])
            # if next_node_agent is None:
            #     print(f"len(sp_extend)={len(sp_extend)}, index={index}, sp_extend={sp_extend}, agent_belonging_rank={agent_belonging_rank}, next_node_agent={next_node_agent}")
            #     print(f"len of sp {len(sp)}, sp is {sp}")
            if next_node_agent is None:
                return sp_extend[index - 1]
            # if agent_belonging_rank != next_node_agent.uid[2]:

            if agent_belonging_rank != self.node2rank[next_node_agent.uid[0]]:
                return sp_extend[index - 1]

        return None

    def logging_coordinates(self):
        """
        repast4py's built-in function of logging coordinates
        save coordinates and other attributes in csv file
        we can decide the filter of logged vehicles here
        """
        tick = int(self.runner.schedule.tick)

        for agent_id in agent_group.keys():
            agent_i = agent_group[agent_id]
            if (agent_i.__class__.__name__ == 'BusAgent' and agent_i.status != - 1) or agent_id in logging_id:
                if agent_i.__class__.__name__ == 'BusAgent':
                    geojson_filename = '%s_%d' % (
                        agent_i.bus_route_naming, agent_i.bus_fleet_timing)

                    v_z = -1
                else:
                    geojson_filename = 'Vehicle_%d' % agent_id
                    v_z = agent_i.zone_label

                self.vehicle_logger.log_row(tick, agent_i.agent_id,
                                            agent_i.loading + len(agent_i.loaded_human_ids),
                                            agent_i.total_served_passenger,
                                            agent_i.acc_distance, geojson_filename, v_z, agent_i.node_id_mutex,
                                            agent_i.future_nodes, agent_i.nodes_actions)

    def dispatch_order(self, vehicle_agent, dest, at_destination=False):

        last_node = vehicle_agent.routing_arrived[-1]
        start_node = vehicle_agent.routing_queue[0] if not at_destination else None

        need_update = False

        if vehicle_agent.destination != dest:
            # we need to update the destination
            vehicle_agent.destination = dest
            need_update = True

        if at_destination:
            sp, sp_dist = shortest_path_rustG(self.dynamic_rust_g, shp_G, last_node, vehicle_agent.destination)
        else:
            if need_update:
                rest_dis_to_start_node = vehicle_agent.routing_queue_dist[0]
                sp, sp_dist = shortest_path_rustG(self.dynamic_rust_g, shp_G, start_node, vehicle_agent.destination)
                sp = [start_node] + sp
                sp_dist = [rest_dis_to_start_node] + sp_dist

                vehicle_agent.routing_queue = sp
                vehicle_agent.routing_queue_dist = sp_dist

        vehicle_agent.vehicle_status = 2  # be careful with the vehicle state
        vehicle_agent.routing_queue_cross_process_node_id = self.cross_node_generator(
            vehicle_agent.routing_queue,
            last_node,
            vehicle_agent.belonging_rank,
            False)

    def bus_init_counting(self, vehicle_agent):
        if int(self.runner.schedule.tick - 1) == vehicle_agent.bus_fleet_timing:
            print('At %d, bus %s is scheduling to move: status -1 changed to 1' % (
                int(self.runner.schedule.tick), vehicle_agent.bus_route_naming))
            vehicle_agent.status = 1
            vehicle_agent.vehicle_status = 2

    def make_decision(self):

        not_decision_human_agents = []
        human_type_vec = []
        taxi_choices_matrix = []
        bus_choices_matrix = []

        s_nodes = []
        e_nodes = []
        sb_nodes = []
        eb_nodes = []

        belong_zone = []

        bus_travel_plans = []  # to store bus travel plans for each human

        del_agents = []

        for node_f, agents in self.zone_nodes_attached_human_map.items():
            for human_i in agents:
                if human_i.state == 1:
                    # we need calculate these modal utility:
                    # 1. Private car, if the user has the private car;
                    # 2. Fixed Transit, FT
                    # 3. DRT System
                    #  - 3.1 Door 2 Door
                    #  - 3.2 Integrated with FT
                    # 4. Walk
                    # we have a calibrated discrete model, so we only need bus and taxi attributes

                    not_decision_human_agents.append(human_i)
                    human_type_vec.append(human_i.human_type)

                    taxi_a, bus_a, bus_t = attributes_estimator(human_i, shp_G, simple_travel_plan_subnetwork_rust,
                                                                node_mapping, reverse_mapping, all_bus_routes,
                                                                all_bus_namings)

                    bus_travel_plans.append(bus_t)

                    taxi_choices_matrix.append([[taxi_a['direct_distance'], taxi_a['estimated_fare_usd'],
                                                 taxi_a['estimated_travel_min'], taxi_a['estimated_wait_min']]])

                    bus_choices_matrix.append(
                        [[bus_a['direct_distance'], bus_a['transfer_penalty_min'], bus_a['fare_usd'], bus_a['ivtt_min'],
                          bus_a['wait_min'], bus_a['number_of_transfer']]])

                    if operating_zone is not None:
                        s_lon, s_lat = self.get_lon_lat(human_i.location)
                        e_lon, e_lat = self.get_lon_lat(human_i.destination)

                        if bus_t is not None:
                            sb_lon, sb_lat = self.get_lon_lat(bus_t[1][0])
                            eb_lon, eb_lat = self.get_lon_lat(bus_t[-2][0])
                        else:
                            sb_lon = sb_lat = eb_lon = eb_lat = 0

                        s_nodes.append((s_lat, s_lon))
                        e_nodes.append((e_lat, e_lon))
                        sb_nodes.append((sb_lat, sb_lon))
                        eb_nodes.append((eb_lat, eb_lon))

                    else:
                        s_nodes.append(0)

                if human_i.state == 6:
                    del_agents.append((node_f, human_i))

        for node_f, del_human in del_agents:
            self.zone_nodes_attached_human_map[node_f].remove(del_human)

        if operating_zone is not None:
            s_hits = [z[0]['id'] if len(z) > 0 else -1 for z in operating_zone.query_points(s_nodes)]
            e_hits = [z[0]['id'] if len(z) > 0 else -1 for z in operating_zone.query_points(e_nodes)]
            sb_hits = [z[0]['id'] if len(z) > 0 else -1 for z in operating_zone.query_points(sb_nodes)]
            eb_hits = [z[0]['id'] if len(z) > 0 else -1 for z in operating_zone.query_points(eb_nodes)]

            ft_allow, d2d_allow = eval_EF(s_hits, e_hits, sb_hits, eb_hits, cross=cross_region_service)
            belong_zone.extend(s_hits)

        else:
            ft_allow, d2d_allow = None, None
            belong_zone.extend([-1] * len(s_nodes))

        if len(not_decision_human_agents) == 0:
            return None

        utilities = logit_model.compute_utility(np.array(taxi_choices_matrix),
                                                np.array(bus_choices_matrix),
                                                logit_model.param_matrix,
                                                np.array(human_type_vec),
                                                microtransit_availability='both')

        chosen_indices = logit_model.sample_from_utilities(utilities, ft_allow, d2d_allow, dispatcher_method,
                                                           choice_multi)

        for idx, human_i in enumerate(not_decision_human_agents):
            chosen_index = chosen_indices[idx]

            human_i.trips[human_i.curr_idx].trip_zone = belong_zone[idx] if belong_zone[idx] == -1 else int(
                belong_zone[idx].split('-')[1])  # 'poly-1'

            # Only DRT service needs to consider waiting time
            match chosen_index:
                case 0:  # private car
                    human_i.mode = 'PC'
                    human_i.trip_spd = car_speed

                case 1:  # FT
                    human_i.mode = 'FT'
                    human_i.trip_spd = walk_speed
                    human_i.bus_travel_plan = bus_travel_plans[idx]
                    human_i.have_take_FT = False

                case 2:  # DRT (D2D)
                    human_i.mode = 'DRT'
                    human_i.waiting_since_tick = self.runner.schedule.tick

                case 3:  # DRT + FT (transfer)
                    human_i.mode = 'DRT_FT'
                    human_i.waiting_since_tick = self.runner.schedule.tick
                    human_i.bus_travel_plan = bus_travel_plans[idx]
                    human_i.have_take_FT = False

                case 4:  # Walk
                    human_i.mode = 'W'
                    human_i.trip_spd = walk_speed
                case _:
                    raise SystemError('Not such modal')

            human_i.state = 2

        return None

    def human_step_update(self, tick):

        tick = int(tick)
        expired = []
        fin_eli = []

        for node, humans in list(self.zone_nodes_attached_human_map.items()):

            if node not in node_agent_mapping:  # avoid update ghost nodes
                continue

            for i, h in enumerate(humans):
                if h.state == 2:
                    # PRIVATE CAR / WALK / FT, these modals don't rely on DRT
                    if h.mode in ['PC', 'FT', 'W']:

                        if h.mode in ['PC', 'W']:
                            dist = quick_distance(shp_G, h.location, h.destination, utm_longLat)
                            n_des = h.destination
                        else:
                            if not h.have_take_FT:
                                n_des = h.bus_travel_plan[1][0]
                            else:
                                n_des = h.destination
                            dist = quick_distance(shp_G, h.location, n_des, utm_longLat)  # KM unit

                        t_arrive = self.runner.schedule.tick + np.ceil(
                            (dist * 3600) / (h.trip_spd * 1.609344) * 1.2) + 1

                        self.walking_buffer[t_arrive].append((h, n_des, self.node2rank[n_des]))

                        if h.mode in ['PC', 'W'] or (h.mode == 'FT' and h.have_take_FT):
                            o_lng, o_lat, d_lng, d_lat = quick_distance(shp_G, h.location, h.destination, utm_longLat,
                                                                        just_location=True)

                            self.trip_logger.log_row(tick, o_lng, o_lat, d_lng, d_lat,
                                                     t_arrive - h.trips[h.curr_idx].actual_start,
                                                     h.human_type, h.trips[h.curr_idx].trip_type, h.mode,
                                                     h.trips[h.curr_idx].trip_zone, 0, 0, 0)

                        self.zone_nodes_attached_human_map[node].remove(h)

                    else:  # need DRT to pickup passenger
                        if h.waiting_since_tick is None:
                            raise SystemError('Why DRT served passengers have not waiting time? ')

                        if h.mode == 'DRT_FT':
                            # very special case, the first leg distance is zero.
                            if not h.have_take_FT:
                                n_des = h.bus_travel_plan[1][0]
                            else:
                                n_des = h.destination

                            if h.location == n_des:
                                if h.have_take_FT:
                                    self._internal_finish_human(h, tick, ind=True)
                                else:
                                    h.state = 3  # directly waiting for FT
                                    h.waiting_since_tick = None
                                    continue

                        elif h.mode == 'DRT':
                            if h.location == h.destination:
                                self._internal_finish_human(h, tick, ind=True)
                                h.waiting_since_tick = None
                                continue

                        wait = tick - h.waiting_since_tick
                        if wait >= maximum_waiting_time:
                            expired.append((node, h))

                if h.state == 6:
                    fin_eli.append((node, h))

        for node, h in expired:

            o_idx = h.trips[h.curr_idx].origin
            d_idx = h.trips[h.curr_idx].destination

            o_lng, o_lat, d_lng, d_lat = quick_distance(shp_G, o_idx, d_idx, utm_longLat, just_location=True)

            if h.mode == 'DRT_FT' and h.have_take_FT:

                if h.trips[h.curr_idx].response_tick is None:
                    h.trips[h.curr_idx].response_tick = h.trips[h.curr_idx].actual_start
                    h.trips[h.curr_idx].pickup_tick = h.trips[h.curr_idx].actual_start

                self.trip_logger.log_row(tick, o_lng, o_lat, d_lng, d_lat, tick - h.trips[h.curr_idx].actual_start,
                                         h.human_type, h.trips[h.curr_idx].trip_type, h.mode,
                                         h.trips[h.curr_idx].trip_zone,
                                         h.trips[h.curr_idx].response_time,
                                         h.trips[h.curr_idx].pickup_time, 0)
            else:
                self.trip_logger.log_row(tick, o_lng, o_lat, d_lng, d_lat, -1, h.human_type,
                                         h.trips[h.curr_idx].trip_type, h.mode, h.trips[h.curr_idx].trip_zone,
                                         -1, -1, 1)

            self.zone_nodes_attached_human_map[node].remove(h)

        # eliminate the passenger who has finished all trips
        for node, h in fin_eli:
            self.zone_nodes_attached_human_map[node].remove(h)

    def step(self):

        if self.rank == 0 and self.runner.schedule.tick % 60 == 0:
            print('step %d, process: %d' % (self.runner.schedule.tick, self.rank))

        if self.rank == PROCESS_NUM:
            self.step_central()
        else:
            self.step_local()

    def step_central(self):

        if self.runner.schedule.tick % walking_op_frq == 0 and self.runner.schedule.tick != 0:
            gathered = self.comm.gather(None, root=PROCESS_NUM)
            hum_in_by_rank = {r: [] for r in range(PROCESS_NUM)}
            for rank_payload in gathered[:PROCESS_NUM]:
                if not rank_payload:
                    continue
                for hum_dict, dest_node, dest_rank in rank_payload:
                    hum_in_by_rank[dest_rank].append((hum_dict, dest_node))
            scatter_payload = [hum_in_by_rank.get(r, []) for r in range(self.comm.Get_size())]
            self.comm.scatter(scatter_payload, root=PROCESS_NUM)

        if self.runner.schedule.tick % drt_dispatch_op_frq == 0 and self.runner.schedule.tick != 0:

            # payload from each rank to do dispatch
            gathered = self.comm.gather(None, root=PROCESS_NUM)

            req_orig, req_dest = [], []
            trip_zones = []
            vehicle_future_nodes = []
            vehicle_onboarding_counts = []
            vehicle_future_actions = []
            vehicle_onboarding_trip_distance = []
            v_zs = []

            h_trip = {}
            veh_locs = []
            req_map = []  # r_idx -> (human_id, human_rank, loc_node)
            veh_map = []  # v_idx -> (vehicle_id, vehicle_rank)

            for rank_payload in gathered[:PROCESS_NUM]:
                if not rank_payload:
                    continue
                # Requests
                for hid, loc_node, dst_node, trip_zone, h_rank in rank_payload['reqs']:
                    req_map.append((hid, h_rank, loc_node))
                    trip_zones.append(trip_zone)
                    # use long lat
                    req_orig.append(loc_node)
                    req_dest.append(dst_node)
                    h_trip[hid] = (loc_node, dst_node)

                # Vehicles
                for vid, node_id, v_c, v_fn, v_na, v_ot, v_td, v_z, v_rank in rank_payload['vehs']:
                    veh_map.append((vid, v_rank))

                    veh_locs.append(node_id)
                    vehicle_future_nodes.append(v_fn)
                    vehicle_future_actions.append(v_na)
                    vehicle_onboarding_counts.append(v_ot)
                    vehicle_onboarding_trip_distance.append(v_td)
                    v_zs.append(v_z)

            if not req_map or not veh_map:
                scatter_payload = [None for _ in range(self.comm.Get_size())]
                self.comm.scatter(scatter_payload, root=PROCESS_NUM)
            else:

                matches = dispatcher(shp_G, req_orig, req_dest, veh_locs,
                                     vehicle_future_nodes, vehicle_future_actions, vehicle_onboarding_counts,
                                     vehicle_onboarding_trip_distance, trip_zones, v_zs, self.runner.schedule.tick,
                                     car_spd=car_speed, max_duration=max_detour, max_pickup_time=max_pickup_time,
                                     cross_region_service=cross_region_service, pickup_threshold=pickup_threshold)

                assign_vehicle = {r: [] for r in range(PROCESS_NUM)}
                assign_human = {r: [] for r in range(PROCESS_NUM)}

                for r_idx, v_idx in matches:
                    hid, h_rank, pickup = req_map[r_idx]
                    vid, v_rank = veh_map[v_idx]
                    assign_vehicle[v_rank].append((vid, hid, pickup, h_trip[hid], self.node2rank[pickup]))
                    assign_human[h_rank].append((hid, vid))

                scatter_payload = [
                    {'veh': assign_vehicle.get(r, []),
                     'hum': assign_human.get(r, [])}
                    for r in range(self.comm.Get_size())]
                self.comm.scatter(scatter_payload, root=PROCESS_NUM)

        if self.runner.schedule.tick % dynamic_graph_frq == 0 and self.runner.schedule.tick != 0:
            # update global dynamic graph
            gathered = self.comm.gather(None, root=PROCESS_NUM)
            for edge_dict in gathered:
                if not edge_dict:
                    continue
                for idx, delta in edge_dict.items():
                    # print(f"key is {idx}, value is {delta}")
                    # new_w = self.dynamic_rust_g.get_edge_data_by_index(idx) + delta
                    # self.dynamic_rust_g.update_edge_by_index(idx, new_w)
                    self.weights_vec[idx] = delta

            self.comm.bcast(self.weights_vec, root=PROCESS_NUM)

        self.trip_logger.write()
        self.vehicle_logger.write()

        if config['from_front']:
            res_t = self.eta.update_with_step(self.runner.schedule.tick, int(config['stop.at']))
            progress = self.runner.schedule.tick / int(config['stop.at'])
            progress_loc = os.path.join(config['runner_path'], 'progress.json')
            save_progress(progress_loc, config['run_id'], progress, res_t['eta'], self.start_t)

    def _internal_finish_human(self, h, t, ind=False):

        t = int(t)

        h.curr_trip.actual_end = t

        o_idx = h.trips[h.curr_idx].origin
        d_idx = h.trips[h.curr_idx].destination

        o_lng, o_lat, d_lng, d_lat = quick_distance(shp_G, o_idx, d_idx, utm_longLat, just_location=True)

        if not ind:
            self.trip_logger.log_row(t, o_lng, o_lat, d_lng, d_lat, t - h.trips[h.curr_idx].actual_start,
                                     h.human_type, h.trips[h.curr_idx].trip_type, h.mode, h.trips[h.curr_idx].trip_zone,
                                     h.trips[h.curr_idx].response_time,
                                     h.trips[h.curr_idx].pickup_time, 0)

        h.advance_trip()
        if h.curr_trip:
            h.state = 0
            self.trip_schedule.setdefault(max(h.curr_trip.sched_start, t + 1), []).append(h)
        else:
            h.state = 6

    def feeder_arrival_logic(self, vehicle_agent, tick):
        # drop-off passenger
        # since this is fifo policy
        p_agent = vehicle_agent.loaded_human.pop(0)  # be careful with carpooling!
        p_agent.location = vehicle_agent.node_id_mutex

        # drop off logic
        if p_agent.curr_trip is None:
            raise SystemError("Drop off a passenger who has not travel plan")

        if p_agent.mode == "DRT":
            if vehicle_agent.routing_arrived[-1] == p_agent.curr_trip.destination:
                self._internal_finish_human(p_agent, tick)
            else:
                raise SystemError('Drop off a wrong passenger!')

        elif p_agent.mode == "DRT_FT":
            if p_agent.have_take_FT:
                if vehicle_agent.routing_arrived[-1] == p_agent.curr_trip.destination:
                    self._internal_finish_human(p_agent, tick)
                else:
                    raise SystemError('Drop off a wrong passenger!')
            else:
                if vehicle_agent.routing_arrived[-1] == p_agent.bus_travel_plan[1][0]:
                    if vehicle_agent.node_id_mutex not in self.zone_nodes_attached_human_map.keys():
                        self.zone_nodes_attached_human_map[vehicle_agent.node_id_mutex] = []
                    self.zone_nodes_attached_human_map[vehicle_agent.node_id_mutex].append(p_agent)
                    p_agent.state = 3
                else:
                    raise SystemError('Drop off a wrong passenger!')
        else:
            raise SystemError('Unexpected arrival human type')

        vehicle_agent.loading -= 1
        vehicle_agent.total_served_passenger += 1

        vehicle_agent.future_nodes.pop(0)
        vehicle_agent.nodes_actions.pop(0)
        vehicle_agent.onboarding_count.pop(0)
        vehicle_agent.onboarding_trip_logger.pop(0)

    def next_feeder_node(self, vehicle_agent):
        sp, sp_dist = shortest_path_rustG(self.dynamic_rust_g, shp_G, vehicle_agent.node_id_mutex,
                                          vehicle_agent.future_nodes[0])

        vehicle_agent.routing_queue = sp
        vehicle_agent.routing_queue_dist = sp_dist
        vehicle_agent.status = 1
        vehicle_agent.destination = vehicle_agent.future_nodes[0]

    def feeder_pickup_logic(self, vehicle_agent, tick):

        if len(vehicle_agent.loaded_human_ids) == 0:
            print(vars(vehicle_agent))
            raise SystemError('Wrong Logic')

        waiting_list = self.zone_nodes_attached_human_map.get(vehicle_agent.node_id_mutex, [])
        h = None
        for idx, h in enumerate(waiting_list):

            if h.human_id == vehicle_agent.loaded_human_ids[0]:
                h = waiting_list.pop(idx)  # remove human_agent from ground
                break
        if h:
            h.assigned_vehicle = None
            h.state = 5  # EN_ROUTE
            vehicle_agent.loaded_human.append(h)

            h.trips[h.curr_idx].pickup_tick = tick

            h.trips[h.curr_idx].pickup_time += (h.trips[h.curr_idx].pickup_tick - h.trips[
                h.curr_idx].response_tick)

            vehicle_agent.loading += 1
            h.boarding_time = tick

            trip_o = (shp_G.nodes[h.trips[h.curr_idx].origin].long, shp_G.nodes[h.trips[h.curr_idx].origin].lat)
            if h.mode == 'DRT' or (h.mode == 'DRT_FT' and h.have_take_FT):
                trip_d = (shp_G.nodes[h.trips[h.curr_idx].destination].long,
                          shp_G.nodes[h.trips[h.curr_idx].destination].lat)
            elif h.mode == 'DRT_FT' and not h.have_take_FT:
                trip_d = (shp_G.nodes[h.bus_travel_plan[1][0]].long,
                          shp_G.nodes[h.bus_travel_plan[1][0]].lat)
            else:
                raise SystemError('Unexpected mode')

            trip_distance = np.sqrt((trip_o[0] - trip_d[0]) ** 2 + (trip_o[1] - trip_d[1]) ** 2)

            h.state = 5
            vehicle_agent.future_nodes.pop(0)
            vehicle_agent.nodes_actions.pop(0)
            vehicle_agent.loaded_human_ids.pop(0)
            vehicle_agent.onboarding_count.append(tick)
            vehicle_agent.onboarding_trip_logger.append(trip_distance)

        else:
            # could not find passenger
            print('all_human_in_this_node: ', [p.human_id for p in waiting_list])
            print('this is rank: ', self.rank)
            raise SystemError("err: why no passenger? %s" % vars(vehicle_agent))

    def transit_stop_logic(self, vehicle_agent, tick):

        off_board_passenger_num = 0
        on_board_passenger_num = 0

        off_boarding_list = []

        # off boarding first
        for h_idx in range(0, len(vehicle_agent.loaded_human)):
            h = vehicle_agent.loaded_human[h_idx]

            if h.off_boarding_node == vehicle_agent.node_id_mutex:
                # this is the correct bus stop to GET OFF
                off_boarding_list.append(h_idx)

                h.location = vehicle_agent.node_id_mutex

                # after off boarding from a transit, we face three situation;
                # 1 - transfer to another line;
                # 2 - walk to destination;
                # 3 - need a feeder to pickup

                # situation - 1
                if [h.location, 'transfer', None] in h.bus_travel_plan:
                    h.state = 3

                # situation - 2
                elif h.mode == 'FT':
                    h.have_take_FT = True
                    h.state = 2

                # situation - 3
                elif h.mode == 'DRT_FT':
                    h.have_take_FT = True
                    h.state = 2
                    h.waiting_since_tick = tick
                    h.trips[h.curr_idx].middle_start_time = tick

                else:
                    raise SystemError('Unexpected arrival human type')

                self.zone_nodes_attached_human_map[vehicle_agent.node_id_mutex].append(h)

                off_board_passenger_num += 1

        for idx in reversed(off_boarding_list):
            vehicle_agent.loaded_human.pop(idx)

        # onboard passengers
        if vehicle_agent.node_id_mutex in self.zone_nodes_attached_human_map.keys():
            # some passengers are waiting, but wait...maybe they are NOT waiting THIS BUS

            node_boarding_list = []
            h_list = self.zone_nodes_attached_human_map[vehicle_agent.node_id_mutex]

            for h_idx in range(0, len(h_list)):

                h = h_list[h_idx]

                if h.state != 3:
                    continue

                if h.mode not in ['FT', 'DRT_FT']:
                    raise SystemError('Unexpected human type')

                # we need to check whether bus line is passenger needed
                # we face two situation here: is the first bus line or transferred bus line?

                if [h.location, 'transfer', None] in h.bus_travel_plan:
                    # transfer situation
                    trans_opt_index = h.bus_travel_plan.index([h.location, 'transfer', None])
                    take_bus_name = h.bus_travel_plan[trans_opt_index + 1][-1]

                elif h.location == h.bus_travel_plan[1][0]:
                    # if not a transfer, then this must be the first bus line
                    take_bus_name = h.bus_travel_plan[2][-1]
                else:
                    print(vars(h))
                    print(vars(vehicle_agent))
                    raise SystemError('Wrong logic')

                if vehicle_agent.bus_route_naming == take_bus_name:

                    h.state = 5
                    h.waiting_since_tick = None
                    vehicle_agent.loaded_human.append(h)
                    node_boarding_list.append(h_idx)
                    on_board_passenger_num += 1

                    # we need to find the off boarding node
                    off_boarding_node = next(
                        (node for node, mode, info in reversed(h.bus_travel_plan) if
                         mode == "bus" and info == take_bus_name), None)

                    if off_boarding_node is None:
                        raise SystemError('Wrong logic')

                    h.off_boarding_node = off_boarding_node

            for idx in reversed(node_boarding_list):
                self.zone_nodes_attached_human_map[vehicle_agent.node_id_mutex].pop(idx)

        # print statistics and decide waiting time
        vehicle_agent.loading += on_board_passenger_num
        vehicle_agent.loading -= off_board_passenger_num
        vehicle_agent.total_served_passenger += on_board_passenger_num
        vehicle_agent.bus_stop_countdown = boarding_time_base + max(on_board_passenger_num,
                                                                    off_board_passenger_num) * boarding_time_unit

    @staticmethod
    def bus_next_node(vehicle_agent):
        # to the next bus stop
        vehicle_agent.bus_stop_route.pop(0)

        if len(vehicle_agent.bus_stop_route) != 0:  # still has job to do

            vehicle_agent.destination = vehicle_agent.bus_stop_route[0]
            # locate where we are
            curr_sp_index = vehicle_agent.bus_complete_sp.index(vehicle_agent.node_id_mutex)
            next_sp_index = vehicle_agent.bus_complete_sp.index(vehicle_agent.bus_stop_route[0],
                                                                curr_sp_index)

            vehicle_agent.routing_queue = vehicle_agent.bus_complete_sp[curr_sp_index + 1:next_sp_index + 1].copy()
            vehicle_agent.routing_queue_dist = vehicle_agent.bus_complete_sp_dist[
                curr_sp_index + 1:next_sp_index + 1].copy()
            vehicle_agent.status = 1
            return False
        else:
            # arrive at the end, destroy the bus agent
            if vehicle_agent.loading != 1:
                with open("debug_bus.txt", "a") as f:
                    f.write(f"{vars(vehicle_agent)}\n")
                    for p in vehicle_agent.loaded_human:
                        f.write(f"{vars(p)}\n")
                raise SystemError('err: bus %s arrived at the end station %d, but still has %d passengers on board' % (
                    vehicle_agent.bus_route_naming, vehicle_agent.node_id_mutex, vehicle_agent.loading - 1))

            return True

    def update_drt_passenger(self, tick):
        """
        this function is used to collect all local passenger and vehicle to central threads,
        and the central thread do the dispatch job and scatter the matching results
        """

        if tick % drt_dispatch_op_frq == 0:
            ## Part - 1 : Collect Local Information
            req_tuples = []  # [(hid, loc_node, dest_node, self.rank), ...]
            for node, humans in self.zone_nodes_attached_human_map.items():

                if node not in node_agent_mapping:  # avoid update ghost nodes
                    continue
                for h in humans:
                    if h.state == 2:

                        trip_zone = h.trips[h.curr_idx].trip_zone

                        if h.mode == 'DRT':
                            req_tuples.append((h.human_id, h.location, h.destination, trip_zone, self.rank))
                        elif h.mode == "DRT_FT":
                            if not h.have_take_FT:
                                t_des = h.bus_travel_plan[1][0]
                            else:
                                t_des = h.destination
                            req_tuples.append((h.human_id, h.location, t_des, trip_zone, self.rank))

            # allocate idle vehicle
            veh_tuples = []  # [(vid, node_id_mutex, lng, lat, self.rank), ...]
            for vid, v in agent_group.items():

                if (v.__class__.__name__ == 'VehicleAgent'
                        and len(v.loaded_human) + len(
                            v.loaded_human_ids) < v.capacity - 1  # at least we have one available seat
                        and node_agent_finder(node_agent_mapping, v.routing_arrived[-1]).uid[2] == self.rank):
                    veh_tuples.append(
                        (vid, v.node_id_mutex, v.capacity, v.future_nodes, v.nodes_actions, v.onboarding_count,
                         v.onboarding_trip_logger, v.zone_label, self.rank))

            ## Part - 2 : Communicate with the central thread
            # prepare for dispatcher
            payload = {'reqs': req_tuples, 'vehs': veh_tuples}
            self.comm.gather(payload, root=PROCESS_NUM)
            # get the dispatch from the central
            msg = self.comm.scatter(None, root=PROCESS_NUM)
            # update the human and vehicle status

            ## Part - 3: deal with the matching result
            if msg is not None:
                for hid, vid in msg['hum']:
                    found = False
                    node_lists = self.zone_nodes_attached_human_map.values()
                    for lst in node_lists:
                        for h in lst:
                            if h.human_id == hid:
                                h.assigned_vehicle = vid
                                h.state = 4  # WAIT_PICKUP

                                h.trips[h.curr_idx].response_tick = tick
                                if h.mode == 'DRT_FT' and h.have_take_FT:
                                    h.trips[h.curr_idx].response_time += (h.trips[h.curr_idx].response_tick - h.trips[
                                        h.curr_idx].middle_start_time)
                                else:
                                    h.trips[h.curr_idx].response_time += (h.trips[h.curr_idx].response_tick - h.trips[
                                        h.curr_idx].actual_start)

                                h.waiting_since_tick = None
                                found = True
                                break

                    if not found:
                        raise SystemError(f"Human {hid} not found in waiting list at rank {self.rank}, {vars(h)}")

                for vid, hid, pickup, h_od, pickup_rank in msg['veh']:
                    v = agent_group.get(vid)
                    if v is None:
                        raise SystemError(f"Vehicle {vid} not found in agent group at rank {self.rank}")

                    v.nodes_actions, v.future_nodes = fifo_schedule(v.nodes_actions, v.future_nodes, h_od)
                    v.loaded_human_ids.append(hid)

    def step_local(self):
        """
        repast4py's built-in function of updating simulator's status in each tick
        this function will be executed every tick
        """

        start_step = time.time()
        tick = self.runner.schedule.tick

        self.spawn_human_agents(tick)

        self.spawn_bus_agents(tick)

        self.start_scheduled_trips(tick)

        self.human_step_update(tick)

        self.process_arriving_walkers(tick)  # this function needs to talk with central threads
        self.update_drt_passenger(tick)

        if self.runner.schedule.tick % dynamic_graph_frq == 0 and self.runner.schedule.tick != 0:
            self.update_local_graph()

        self.make_decision()
        self.node_load_vehicle_dict = {}  # should reset here, rather than save() function

        del_agent_id_lst = []
        for agent_id in agent_group.keys():
            agent_i = agent_group[agent_id]
            # check if bus is hitting the fleeting schedule (if yes, then we will move it at NEXT TICK)
            if agent_i.status == -1:  # only for bus agent
                self.bus_init_counting(agent_i)

            if agent_i.status != -1:
                if agent_i.__class__.__name__ == 'BusAgent' and agent_i.bus_stop_countdown != -1:
                    agent_i.bus_stop_countdown -= 1
                    continue

                update_single_agent_next_tick_status(agent_i, shp_G)

                if agent_i.status == 0:
                    # arrival
                    start_node_agent = node_agent_finder(node_agent_mapping, agent_i.node_id_mutex)
                    if start_node_agent is None:
                        raise SystemError("step() start_node_agent None error: %s" % vars(agent_i))

                    if agent_i.__class__.__name__ == 'VehicleAgent':

                        # the feeder is idle
                        if len(agent_i.future_nodes) == 0:
                            agent_i, last_node = random_dispatch(self.dynamic_rust_g, shp_G, agent_i, region_center,
                                                                 cross_region_service, at_destination=True)
                        else:
                            if agent_i.node_id_mutex != agent_i.future_nodes[0]:
                                pass  # we don't do any pickup or drop-off
                            else:
                                # we need to check if there is a pickup node or drop off node;
                                if agent_i.nodes_actions[0] == 'd':
                                    self.feeder_arrival_logic(agent_i, tick)
                                else:
                                    self.feeder_pickup_logic(agent_i, tick)

                            if len(agent_i.future_nodes) == 0:
                                # may be the previous node is the last "d"
                                agent_i, last_node = random_dispatch(self.dynamic_rust_g, shp_G, agent_i, region_center,
                                                                     cross_region_service, at_destination=True)
                            else:
                                self.next_feeder_node(agent_i)

                        agent_i.status = 1
                    elif agent_i.__class__.__name__ == 'BusAgent':  # at least we arrive at a bus stop
                        # offload passengers BEFORE LOADING PASSENGERS
                        if agent_i.node_id_mutex not in self.zone_nodes_attached_human_map.keys():
                            self.zone_nodes_attached_human_map[agent_i.node_id_mutex] = []

                        self.transit_stop_logic(agent_i, tick)
                        del_flag = self.bus_next_node(agent_i)

                        if del_flag:
                            del_agent_id_lst.append(agent_id)

                    # cross threads function are both for Vehicle and Bus Agents
                    agent_i.routing_queue_cross_process_node_id = self.cross_node_generator(
                        agent_i.routing_queue,
                        agent_i.node_id_mutex,
                        agent_i.belonging_rank,
                        False)

                    if agent_i.routing_queue_cross_process_node_id == agent_i.node_id_mutex:
                        agent_i.status = 2

                elif agent_i.status == 2:

                    del_agent_id_lst.append(agent_id)
                    target_node_agent = node_agent_finder(node_agent_mapping, agent_i.routing_queue[0])

                    if target_node_agent is None:
                        print(
                            f"target node agent is None for agent {agent_id} at rank {self.rank}, "
                            f"routing queue: {vars(agent_i)}")
                        exit(1)

                    if self.node2rank[target_node_agent.uid[0]] == self.rank:
                        print(
                            'Why this vehicle %s is trying to transfer to current process %d' % (
                                vars(agent_i), self.rank))

                        agent_i.status = 1

                        agent_i.routing_queue_cross_process_node_id = self.cross_node_generator(
                            agent_i.routing_queue,
                            agent_i.node_id_mutex,
                            agent_i.belonging_rank,
                            False)
                        del_agent_id_lst.remove(agent_id)

                        exit("Don't comment it, should check this error!")

                    if agent_i.node_id_mutex not in list(self.node_load_vehicle_dict.keys()):
                        self.node_load_vehicle_dict[agent_i.node_id_mutex] = [(agent_id, target_node_agent.uid[2])]
                    else:

                        if agent_id not in self.node_load_vehicle_dict[agent_i.node_id_mutex]:
                            self.node_load_vehicle_dict[agent_i.node_id_mutex].append(
                                (agent_id, target_node_agent.uid[2]))

        self.adjust_dynamic_speed()

        with open("node_load_vehicle_dict.txt", "a") as f:
            f.write('At %d, Rank %d, debug node_load_vehicle_dict: %s\n' % (self.runner.schedule.tick, self.rank,
                                                                            str(self.node_load_vehicle_dict)))

        t0 = time.time()
        self.context.synchronize(restore_agent)
        t1 = time.time()

        with open("syn_time_log_rank20.txt", "a") as f:
            f.write(f"Process {self.rank} took {t1 - t0:.2f} seconds to "
                    f"synchronize at tick {model.runner.schedule.tick}\n")

        load_lst.append(len(agent_group))

        end = time.time()
        if self.rank == 0:
            with open("time_log_rank20.txt", "a") as f:
                f.write(
                    f"Process {self.rank} took {end - start_step:.2f} seconds to finish "
                    f"step() at tick {model.runner.schedule.tick}\n")

        for agent_id in del_agent_id_lst:
            del agent_group[agent_id]

        with open("detailed_time_log_rank20.txt", "a") as f:
            f.write(
                f"Process {self.rank} took {end - start_step:.2f} seconds to finish step() at tick"
                f" {model.runner.schedule.tick}, with {t0 - start_step} and {t1 - t0} and {end - t1}"
                f" with {len(agent_group)} vehicles\n")

        self.trip_logger.write()

        if int(self.runner.schedule.tick) % logger_vehicle_time == 0:
            self.logging_coordinates()

        self.vehicle_logger.write()

    def start(self):
        """
        Repast4py's built-in function or executing runner
        """
        self.runner.execute()

    @staticmethod
    def get_lon_lat(node_id):
        node = shp_G.nodes[node_id]
        return utm_longLat(node.long, node.lat, inverse=True)

    def adjust_dynamic_speed(self):
        """
        This function changes every vehicle's speed inside the zone
        current TOY FORMULAE:
        updated_speed = speed - 0.005 * (vehicle count)**2

        @return: None
        """

        # THE FOR-LOOP SHOULD RUN TWICE
        # FIRST TIME: update link load
        # SECOND TIME: update vehicle

        # iterate all vehicles within the zone and update the loading

        self.edge_loading = {}
        self.speed_loading = {}

        for v_id in agent_group:
            agent_i = agent_group[v_id]

            # bus agent arrives terminal station, we will delete it immediately, and it has not future travel plan
            if agent_i.__class__.__name__ == 'BusAgent' and agent_i.vehicle_status == 0:
                continue

            if agent_i.status != -1:

                if len(agent_i.routing_queue) == 0:
                    # in some very special cases, some feeder have not routes at **THIS TICK**, so we continue
                    continue

                last_node_id = agent_i.routing_arrived[-1]
                next_node_id = agent_i.routing_queue[0]

                if next_node_id not in shp_G.nodes[last_node_id].next_Nodes.keys():
                    print(
                        'error: dynamic speed: vehicle %d last node id %d is not connected to next node id %d' % (
                            agent_i.agent_id, last_node_id, next_node_id))
                    # print(vars(agent_i))
                    exit(1)

                # link_key_str = str(last_node_id) + "->" + str(next_node_id)
                link_key = (last_node_id, next_node_id)

                # update accumulate global variable as well
                if link_key not in self.accum_link_loading.keys():
                    self.accum_link_loading[link_key] = 0
                self.accum_link_loading[link_key] += 1
                # update single tick variable

                if link_key not in self.edge_loading.keys():
                    self.edge_loading[link_key] = 0
                self.edge_loading[link_key] += 1

                update_frequency = 1
                if self.runner.schedule.tick % update_frequency == 0 or self.runner.schedule.tick < 0:
                    # cprint('tick %d, link_key %s, edge_loading %d' % (
                    #     self.runner.schedule.tick, str(link_key), self.edge_loading[link_key]), 'red', attrs=['bold'])
                    if link_key not in self.speed_loading.keys():
                        self.speed_loading[link_key] = 0
                    self.speed_loading[link_key] += agent_i.speed

        for v_id in agent_group:
            agent_i = agent_group[v_id]

            if agent_i.__class__.__name__ == 'BusAgent' and agent_i.vehicle_status == 0:
                continue

            if agent_i.status != -1:
                if len(agent_i.routing_queue) == 0:
                    continue

                last_node_id = agent_i.routing_arrived[-1]
                next_node_id = agent_i.routing_queue[0]
                if next_node_id not in shp_G.nodes[last_node_id].next_Nodes.keys():
                    print('adjust_dynamic_speed error: vehicle last node id is not connected to next node id')
                    exit(1)
                # link_key_str = str(last_node_id) + "->" + str(next_node_id)
                link_key = (last_node_id, next_node_id)
                edge_length = shp_G.nodes[last_node_id].next_Nodes[next_node_id].edge_length

                link_loading = self.edge_loading[link_key]
                free_flow_vehicle_count = edge_length / congestion_density
                if link_loading < free_flow_vehicle_count:
                    adjust_alpha = speed_adjust_alpha
                else:
                    adjust_alpha = speed_adjust_alpha * 2
                # agent_i.speed = agent_i.original_speed
                agent_i.speed = max(agent_i.original_speed - adjust_alpha * (link_loading - 1) ** 2, speed_adjust_beta)


def run(params):
    """
    Repast4py's built-in function
    init the process caller (openmpi)
    """

    global DEFAULT_LOAD, PROCESS_NUM, logging_id, load_lst, model, operating_ratio
    PROCESS_NUM = int(params['process_num'])
    print('get process number %d' % PROCESS_NUM)

    if operating_zone is None:
        DEFAULT_LOAD = int(params['vehicles_num']) // PROCESS_NUM + 1
    else:
        DEFAULT_LOAD = sum(operating_fleet) // PROCESS_NUM + 1
        operating_ratio = np.array(operating_fleet) / PROCESS_NUM + 1

    load_lst = [DEFAULT_LOAD]
    logging_id = [i for i in range(0, PROCESS_NUM * DEFAULT_LOAD)]

    model = Model(MPI.COMM_WORLD, params)
    model.start()


if __name__ == "__main__":
    """
    Repast4py's built-in function
    openmpi params and universal controller will be executed here
    """
    global DEFAULT_LOAD, PROCESS_NUM, logging_id, load_lst, model
    global region_center
    global shp_G, rust_G, net_G, simple_travel_plan_subnetwork, simple_travel_plan_subnetwork_rust

    # random.seed(42)
    # np.random.seed(42)

    model = None  # global model object, used in NodeAgent.save() and update()
    agent_group = {}
    shp_G = None
    rust_G = None
    DEFAULT_LOAD = None  # some of them will be converted to Bus obj
    PROCESS_NUM = None
    operating_ratio = None
    utm_longLat = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)
    node_agent_mapping = {}  # key: numeric node id (without rank); value: NodeAgent object reference

    logging_id = None
    load_lst = None
    operating_zone = None
    region_center = None

    all_bus_routes, all_bus_schedules, all_bus_namings, all_bus_fleet_schedules = check_sp_validity.run()
    node_mapping = {}
    reverse_mapping = {}

    all_valid_bus_routes_dict = {}
    for name in all_bus_namings:
        all_valid_bus_routes_dict[name] = all_bus_routes[all_bus_namings.index(name)]

    total_bus_num = 0
    for fleets in all_bus_fleet_schedules.values():
        total_bus_num += len(fleets)

    with open("conf/sim_config.yaml", "r", encoding="utf-8") as file:
        config = dict(yaml.safe_load(file))

    if config['from_front']:
        update_config_path = config['runner_path']
        with open(os.path.join(update_config_path, 'config.json'), 'r', encoding="utf-8") as file:
            config_up = dict(json.load(file))

        if config_up['polygons'] is not None:
            operating_zone = PointInPolygonIndex(config_up['polygons']['polygons'])
            operating_fleet = [z['attrs']['fleet_size'] for z in config_up['polygons']['polygons']]

    if config['from_front']:
        config = {**config, **config_up}

    with open('./conf/calibrated_parameters_five_modes.yaml', 'r') as o_f:
        u_params = yaml.safe_load(o_f)

    logit_model = LogitModel(u_params, walk_threshold=config['walk_threshold'])
    long_bus_stop_list = [item for sublist in all_bus_routes for item in sublist]

    MAX_THREADS = 127
    eta_1 = 30
    eta_2 = 20

    CROSS_TIME_THRESHOLD = 60

    max_pickup_time = 15
    pickup_threshold = 20_000  # 20km

    logger_vehicle_time = 60

    ### global simulator configuration parameters
    walk_speed = config['walk_speed']
    car_speed = config['car_speed']
    transit_speed = config['transit_speed']
    maximum_waiting_time = config['maximum_waiting_time']
    walking_op_frq = config['walking_op_frq']
    drt_dispatch_op_frq = config['drt_dispatch_op_frq']
    dynamic_graph_frq = config['dynamic_graph_frq']
    boarding_time_base = config['boarding_time_base']
    boarding_time_unit = config['boarding_time_unit']
    feeder_capacity = config['feeder_capacity']
    transit_capacity = config['transit_capacity']
    congestion_density = config['congestion_density']
    speed_adjust_alpha = config['speed_adjust_alpha']
    speed_adjust_beta = config['speed_adjust_beta']
    max_detour = config['max_detour']

    dispatcher_method = config.pop('dispatch_policy', 'B')  # A: Standalone; B: FT Integrated

    cross_region_service = True if len(config.pop('cross_region_service', [])) > 0 else False

    choice_multi = config.pop('choice_multi',
                              ['A', 'B', 'C', 'D'])  # A: Private Car; B: Fixed Transit; C: Paratransit; D: Walking

    shp_G, rust_G = rustworkx_shortest_path.run()
    net_G = nx.DiGraph()
    net_G.add_nodes_from(rust_G.nodes())
    net_G.add_weighted_edges_from((u, v, d) for u, v, d in rust_G.weighted_edge_list())
    simple_travel_plan_subnetwork = set_up_transit_graph(all_bus_routes, all_bus_schedules)
    simple_travel_plan_subnetwork_rust = set_up_transit_graph_rustx(shp_G, all_bus_routes, all_bus_schedules,
                                                                    node_mapping, reverse_mapping)

    if config['from_front']:
        region_center = get_shp_g_region_center(shp_G, utm_longLat, config_up['polygons']['polygons'])

    parser = parameters.create_args_parser()
    args = parser.parse_args()
    params = parameters.init_params(args.parameters_file, args.parameters)

    run(params)
