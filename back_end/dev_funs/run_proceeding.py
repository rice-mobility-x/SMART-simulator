"""
diff:
1. vehicle generator -> pickle load
2. logging timestamp: + 360
3. skip init function's self.logging_coordinates()
4. some print code changes
5. load_lst = []
6. Oh, now run_proceeding.py has many different code blocks compared to run.py
"""

import hashlib
import os
import random
import time
from pprint import pprint

import networkx as nx
from typing import Dict
import pickle
import pandas as pd
import pyproj
import rustworkx
from mpi4py import MPI
import numpy as np
from dataclasses import dataclass

from repast4py.network import write_network, read_network
from repast4py import context as ctx
from repast4py import core, schedule, logging, parameters
from repast4py.network import read_network
from scipy.spatial import cKDTree

import VehicleAgent
import rustworkx_shortest_path
import shp_reader
from copy import deepcopy
import sys
import my_kd_tree

model = None
agent_group = {}
shp_G = None
rust_G = None
DEFAULT_LOAD = None
utm_longLat = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)
node_agent_mapping = {}  # key: numeric node id (without rank); value: NodeAgent object reference

# logging_id = [0 + DEFAULT_LOAD * i for i in range(0, 20)]
# logging_id.extend([1 + DEFAULT_LOAD * i for i in range(0, 20)])

logging_id = None
load_lst = []
sys_proceeding_tick = None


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
        # if model:
        #     popped_agent_id = []
        #     for agent_id in model.controlled_agent_id:
        #         if something/cross rank check agent_group[agent_id].destination != self.uid[0]:
        #             popped_agent_id.append(agent_id)
        #     return (self.uid, popped_agent_id)
        # else:
        #     return (self.uid, None)
        if model:
            popped_agent_dict = {}
            if self.uid[0] in list(model.node_load_vehicle_dict.keys()):
                popped_agent_info_lst = model.node_load_vehicle_dict[self.uid[0]]
                for info in popped_agent_info_lst:
                    # build "transferring" dict
                    agent_id = info[0]
                    target_rank = info[1]
                    popped_agent_dict[agent_id] = (agent_group[agent_id], target_rank)
                    # print('At %d, process %d is releasing %s, updated len: %d' % (
                    #     model.runner.schedule.tick, model.rank, vars(agent_group[agent_id]),
                    #     len(agent_group.keys())))

                return (self.uid, popped_agent_dict)
            else:
                return (self.uid, None)
        else:
            return (self.uid, None)

        # -----just to test if object can be corrected delivered-----
        # test_v = VehicleAgent.VehicleAgent(2500000)
        # test_v.assign_attributes(100, None, 120.023, 1202.0203, 8, 40, 1, [1, 2, 3], [10, 20, 102.3])
        # popped_agent_dict = {1:test_v}
        # return (self.uid, popped_agent_dict)

    def update(self, popped_agent_dict):
        """Updates the state of this agent when it is a ghost
        agent on some rank other than its local one.

        Args:
            data: the new agent state (received_rumor)
        """
        if model and popped_agent_dict:
            # print('At %d, Process %d is receiving vehicle %s' % (
            #     model.runner.schedule.tick, model.rank, str(popped_agent_dict[1])))
            for agent_id in popped_agent_dict.keys():
                # Example:
                # Supposing node A(rank 1) is connected to B(rank 0) and C(rank 2)
                # And there's a vehicle at A, preparing to move to C
                # so this checking is important, to ensure that C is receiving this vehicle, rather than B
                info = popped_agent_dict[agent_id]
                target_rank = info[1]
                if target_rank == model.rank:
                    agent_group[agent_id] = info[0]
                    agent_i = agent_group[agent_id]
                    agent_i.belonging_rank = model.rank
                    agent_i.status = 1
                    # re-assign the cross boundary check
                    agent_i.routing_queue_cross_process_node_id = model.cross_boundary_node_id_generator(
                        agent_i.routing_queue, agent_i.node_id_mutex, agent_i.belonging_rank, True)
                    # debug only
                    agent_i.debug_history_routing_queue_cross_process_node_id_lst.append(
                        agent_i.routing_queue_cross_process_node_id)
                    agent_i.debug_belong_rank_history.append(model.rank)
                    # print('At %d, process %d is receiving %s, updated len: %d' % (
                    #     model.runner.schedule.tick, model.rank, vars(info[0]),
                    #     len(agent_group.keys())))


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
        """
        Repast4py built-in and default function
        the process's main entrance, after assigned with process context and runner env
        we also use this function to:
        1. init running environment
        2. init Node Agent environment
        3. init vehicle objects
        """

        global sys_proceeding_tick
        sys_proceeding_tick = params['sys_proceeding_tick']
        self.proceeding_round = params['proceeding_round']
        print('Read sys_proceeding_tick: %d, proceeding_round: %d' % (sys_proceeding_tick, self.proceeding_round))

        self.runner = schedule.init_schedule_runner(comm)
        self.runner.schedule_repeating_event(1, 1, self.step)
        # self.runner.schedule_repeating_event(1, 1, self.logging_coordinates)
        self.runner.schedule_stop(params['stop.at'])
        self.runner.schedule_end_event(self.at_end)

        fpath = params['network_file']
        self.context = ctx.SharedContext(comm)
        read_network(fpath, self.context, create_node_agent, restore_agent)
        self.net = self.context.get_projection('size_400k')

        self.rank = comm.Get_rank()
        self.controlled_agent_id = []
        net_nodes_lst = list(self.net.graph.nodes)
        filtered_zone_shp_G_node_id_lst = []  # only captures this zone's EXCLUSIVE node id (NOT GHOST AGENT)
        self.zone_nodes_attached_human_map = {}  # key: this zone's EXCLUSIVE node value: [<humanAgent obj>]

        connect_others_statistics = [0 for _ in range(20)]
        connect_others_statistics[self.rank] = -1
        weight_sum = 0

        # this variable collects link loading status for each tick
        # then export average link loading status to a file before ending this process ends
        # same structure as edge_loading
        self.accum_link_loading = {}

        plotly_pd = pd.DataFrame({'x': [], 'y': []})

        bus_stop_counter = 0  # this is a variable just for debugging: to make sure the number of bus stops is consistent through multiple re-runs
        self.local_kd_tree = my_kd_tree.MyKdTree(strict_naming=False)
        for node in net_nodes_lst:
            if node.uid[2] == self.rank:
                filtered_zone_shp_G_node_id_lst.append(node.uid[0])

            # count the number of bus stops: make sure to count exclusively nodes
            if node.uid[1] == 1 and node.uid[2] == self.rank:
                bus_stop_counter += 1

            node_agent_mapping[node.uid[0]] = node
            # some statistics
            plotly_pd = pd.concat([pd.DataFrame(
                [[shp_G.nodes[node.uid[0]].long - shp_G.box_x, shp_G.nodes[node.uid[0]].lat - shp_G.box_y]],
                columns=plotly_pd.columns), plotly_pd], ignore_index=True)
            if node.uid[2] != self.rank:
                connect_others_statistics[node.uid[2]] += 1
            shp_node = shp_G.nodes[node.uid[0]]
            for next_node_id in shp_node.next_Nodes.keys():
                float_edge_len = shp_node.next_Nodes[next_node_id].edge_length
                weight_sum += float_edge_len

            # build a local kd-tree as well
            self.local_kd_tree.add_point(shp_G.nodes[node.uid[0]].long, shp_G.nodes[node.uid[0]].lat, node.uid[0])

        # Note: be careful when deciding sum(connect_others_statistics) +1 or -1
        print('For Zone %d, sum of weight is %f, exclusive nodes: %d, it has %d ghost nodes: %s and %d bus stops' % (
            self.rank, weight_sum, len(net_nodes_lst) - sum(connect_others_statistics) - 1,
            sum(connect_others_statistics) + 1, str(connect_others_statistics), bus_stop_counter))

        # Create an empty figure to append scatter plots
        import plotly.express as px

        os.system('mkdir -p output/round_%d' % (self.proceeding_round))  # round x
        fig = px.scatter(plotly_pd, x='x', y='y')
        fig.write_image("output/round_%d/zone_%d.png" % (params['proceeding_round'], self.rank), format="png",
                        width=1200, height=800,
                        scale=2)  # DPI = scale * 600

        self.ghost_edge_dict = {}  # storing DIRECTED ghost; may connect to ghost to local, or local to ghost
        # iterating all edges, check start and end
        for edge in list(self.net.graph.edges):
            if edge[0].uid[2] != self.rank or edge[1].uid[2] != self.rank:
                if edge[0] not in self.ghost_edge_dict.keys():
                    self.ghost_edge_dict[edge[0].uid[0]] = [edge[1].uid[0]]
                else:
                    self.ghost_edge_dict[edge[0].uid[0]].append(edge[1].uid[0])

        self.node_load_vehicle_dict = {}
        # storing those "stay on the node"  vehicle agents:
        # for example:
        # key: Agent(0, 0, 3)
        # values: [10, 534, 1003]
        # will only record meaningful vehicle operations: like: preparing to cross the boundary; waiting for passengers without moving (that's a future feature)
        # does not record: a lucky vehicle happens to be on a node without any meaningful operation

        # print("Process: %d, number of nodes: %d, number of edges: %d" % (
        # self.rank, len(net_nodes_lst), len(list(self.net.graph.edges))))
        # for test_node in net_nodes_lst:
        #     if test_node.uid[0]==147:
        #         print('find %s in rank %d'%(str(test_node),self.rank))
        global agent_group

        temp_data_files = os.listdir('../temp_data')
        vehicle_pickle_files = [file for file in temp_data_files if file.endswith('vehicles.pkl')]
        for file_name in vehicle_pickle_files:
            file_path = os.path.join('../temp_data', file_name)
            print('read %s' % (file_path))
            with open(file_path, 'rb') as f:
                temp_vehicle_group = pickle.load(f)
                for vehicle_id in temp_vehicle_group.keys():
                    vehicle_i = temp_vehicle_group[vehicle_id]
                    # condition 1: it can be found in this zone
                    # condition 2: it belongs to this zone (rank)
                    # This makes sure that all vehicles are assigned to their destination processes, WITHOUT DUPLICATION OR MISSING
                    """
                    Note: vehicle_i.routing_queue[0] will be used as the node belonging mark, instead of vehicle_i.routing_arrived[-1]
                    """
                    if vehicle_i.routing_queue[0] in node_agent_mapping.keys() and \
                            node_agent_mapping[vehicle_i.routing_queue[0]].uid[2] == self.rank:
                        # rebuild routing_queue_cross_process_node_id, since the map partitioning changed
                        # This prevents error 'Why this vehicle...is trying to transfer to current process'
                        vehicle_i.belonging_rank = self.rank
                        vehicle_i.routing_queue_cross_process_node_id = self.cross_boundary_node_id_generator(
                            vehicle_i.routing_queue, vehicle_i.routing_arrived[-1], vehicle_i.belonging_rank, True)
                        agent_group[vehicle_id] = vehicle_i

        # restore node-bound humans
        human_pickle_files = [file for file in temp_data_files if file.endswith('node_bind_human.pkl')]
        for file_name in human_pickle_files:
            file_path = os.path.join('../temp_data', file_name)
            print('read %s' % (file_path))
            with open(file_path, 'rb') as f:
                temp_zone_nodes_attached_human_map = pickle.load(f)
                for node_id in temp_zone_nodes_attached_human_map.keys():
                    if node_id in filtered_zone_shp_G_node_id_lst:
                        self.zone_nodes_attached_human_map[node_id] = temp_zone_nodes_attached_human_map[node_id]

        human_counter = 0
        for key in self.zone_nodes_attached_human_map.keys():
            human_counter += len(self.zone_nodes_attached_human_map[key])

        # Note: in the future, this variable cannot be used to check repast4py's consistency, since some humans are attached to vehicles, not nodes
        print("run_proceed round %d: For zone %d, there are %d humans waiting at the bus stop" % (
            self.proceeding_round, self.rank, human_counter))

        print('run_proceed init: process %d has %d Vehicles' % (self.rank, len(agent_group)))
        print('process: %d, len(agent_group): %d, ' % (self.rank, len(agent_group)))

        # logging
        # self.vehicle_logger.log_row(tick, agent_i.agent_id, self.rank, ts, longitude, latitude)
        self.vehicle_logger = logging.TabularLogger(comm, params['vehicle_log_file'],
                                                    ['tick', 'vehicle_id', 'rank', 'ts',
                                                     'long', 'lat', 'x', 'y', 'utm_x', 'utm_y', 'vehicle_type', 'speed',
                                                     'loading', 'total_served_passenger',
                                                     'logging_file_name', 'vehicle_status'])

        # if self.rank==2:
        #     sp_special=[147, 66, 148, 318, 319, 320, 321, 322, 323, 324, 270, 266, 269, 345, 346, 347, 365, 372, 357, 358, 212, 371, 363]
        #     print('the cutting result for %s is %d'%(str(sp_special), self.cross_boundary_node_id_generator(sp_special)))

        # self.logging_coordinates()

    def at_end(self):
        """
        Once the running process reaches the end tick, this function will be called
        1. logging something
        2. save something (e.g. vehicle status)
        """
        # pass
        self.vehicle_logger.close()
        # log
        import matplotlib.pyplot as plt
        plt.figure()
        plt.plot(load_lst)
        plt.savefig("output/round_%d/process_%d_load.png" % (self.proceeding_round, self.rank))
        # export ending node's weight
        import pickle
        load_dict = {}  # key: node_id; value: loading (1 vehicle = 1 loading)
        for vehicle_id in agent_group.keys():
            load_node_id = agent_group[vehicle_id].routing_arrived[-1]
            if load_node_id not in load_dict:
                load_dict[load_node_id] = 0
            load_dict[load_node_id] += 1
        with open('temp_data/node_load_zone_%d.pkl' % (self.rank), 'wb') as f:
            pickle.dump(load_dict, f)
            f.close()
        with open('temp_data/zone_%d_vehicles.pkl' % (self.rank), 'wb') as f:
            pickle.dump(agent_group, f)
            f.close()

        with open('temp_data/zone_%d_node_bind_human.pkl' % (self.rank), 'wb') as f:
            # dump humans RELATED TO NODE
            # humans RELATED TO VEHICLES/BUSES are dumped with vehicle agent_group
            pickle.dump(self.zone_nodes_attached_human_map, f)
            f.close()

        # export link loading
        with open('temp_data/zone_%d_accumulate_link_load.pkl' % (self.rank), 'wb') as file:
            pickle.dump(self.accum_link_loading, file)

    @staticmethod
    def dist_calculate(x1, y1, x2, y2):
        return ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** (1 / 2)

    def update_taxi_ckd_tree(self):
        taxi_ckd_tree_arr = []
        node_list = []
        for node in self.zone_nodes_attached_human_map.keys():
            for human_i in self.zone_nodes_attached_human_map[node]:
                if human_i.bus_travel_plan[0][1] == 'taxi':
                    taxi_ckd_tree_arr.append([shp_G.nodes[node].long, shp_G.nodes[node].lat])
                    node_list.append(node)
                    continue
        if len(node_list) == 0:
            return [], []
        else:
            return node_list, cKDTree(np.array(taxi_ckd_tree_arr))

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
        start_t = time.time()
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
            start_t = time.time()
            # we cannot find local zone's neartest bus stop
            # use shp_G's kd-tree
            nearest_group = \
                shp_G.kdtree.query(np.array([shp_G.nodes[start_node_id].long, shp_G.nodes[start_node_id].lat]),
                                   k=len(shp_G.nodes), workers=-1)[
                    1].tolist()
            for nearest_node_id in nearest_group:
                if shp_G.nodes[nearest_node_id].node_type == 'bus_stop' and nearest_node_id != start_node_id:
                    argmin_node_id = nearest_node_id
                    # print('it took %f seconds to find nearest bus stop in global map' % (time.time() - start_t))
                    break
        return argmin_node_id

    def cross_boundary_node_id_generator(self, sp, curr_node, agent_belonging_rank, jump_first):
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
            next_node_agent = self.node_agent_finder(sp_extend[index])
            if agent_belonging_rank != next_node_agent.uid[2]:
                return sp_extend[index - 1]

    def node_agent_finder(self, node_id_numeric):
        """
        an auxiliary function to search Node Agent with shp_G node_id (numeric)

        Parameters:
            node_id_numeric: shp_G node is (numeric)

        Return:
            the reference to node agent object reference (if it's within the process); otherwise return None
        """
        node_agent = None
        try:
            node_agent = node_agent_mapping[node_id_numeric]
        except KeyError:
            pass
        return node_agent

    def shortest_path(self, start_node_agent, end_node_agent):
        """
        deprecated (not used) shortest_path function using networkx
        """
        sp = [node_agent.uid[0] for node_agent in
              nx.shortest_path(self.net.graph, start_node_agent, end_node_agent, weight="biased_weight")]
        routing_queue_dist = []
        if len(sp) >= 2:
            for i in range(0, len(sp) - 1):
                temp_dist = shp_G.nodes[sp[i]].next_Nodes[sp[i + 1]].edge_length
                routing_queue_dist.append(temp_dist)
        sp.pop(0)
        return sp, routing_queue_dist

    def shortest_path_rustG(self, start_node_id, end_node_id):
        """
         shortest path function using RuestworkX

        Parameters:
            start_node_id: integer start node id (shp_G)
            end_node:id: integer end node id (shp_G)

        Return:
            sp: shortest path, list of integer shp_G node ids (remove heading)
            routing_queue_dist, shortest path distance, list of float values of shortest path's link length
        """

        path_mapping = rustworkx.digraph_dijkstra_shortest_paths(rust_G, start_node_id,
                                                                 end_node_id,
                                                                 float)
        if len(path_mapping) > 0:
            sp = list(path_mapping[next(iter(path_mapping))])
        else:
            sp = [start_node_id]

        routing_queue_dist = []
        if len(sp) >= 2:
            for i in range(0, len(sp) - 1):
                temp_dist = shp_G.nodes[sp[i]].next_Nodes[sp[i + 1]].edge_length
                routing_queue_dist.append(temp_dist)
        sp.pop(0)
        return sp, routing_queue_dist

    def logging_coordinates(self):
        """
        repast4py's built-in function of logging coordinates
        save coordinates and other attributes in csv file
        we can decide the filter of logged vehicles here
        """
        tick = self.runner.schedule.tick

        # 2024-02-01: skip logging_id, log ALL bus routes ONLY
        for agent_id in agent_group.keys():
            agent_i = agent_group[agent_id]
            if agent_i.__class__.__name__ == 'BusAgent' or agent_id in logging_id:
                if agent_i.__class__.__name__ == 'BusAgent':
                    geojson_filename = '%s_%d' % (
                        agent_i.bus_route_naming, agent_i.bus_fleet_timing)  # 2024-03-29: since we have bus fleet
                else:
                    geojson_filename = 'Vehicle_%d' % agent_id
                ts = 1569642545 + tick
                # print(walker.pt.__dir__())
                x = agent_i.long + shp_G.box_x
                y = agent_i.lat + shp_G.box_y
                longitude, latitude = utm_longLat(x, y, inverse=True)
                self.vehicle_logger.log_row(tick, agent_i.agent_id, self.rank, ts, longitude, latitude, agent_i.long,
                                            agent_i.lat, x, y, agent_i.__class__.__name__, agent_i.speed,
                                            agent_i.loading, agent_i.total_served_passenger,
                                            geojson_filename, agent_i.vehicle_status)
        self.vehicle_logger.write()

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

        for v_id in agent_group:
            agent_i = agent_group[v_id]
            if agent_i.status != -1:
                last_node_id = agent_i.routing_arrived[-1]
                next_node_id = agent_i.routing_queue[0]
                if next_node_id not in shp_G.nodes[last_node_id].next_Nodes.keys():
                    print('error: dynamic speed: vehicle last node id is not connected to next node id')
                    exit(1)
                link_key_str = str(last_node_id) + "->" + str(next_node_id)
                # update single tick variable
                if link_key_str not in self.edge_loading.keys():
                    self.edge_loading[link_key_str] = 0
                self.edge_loading[link_key_str] += 1
                # update accumulate global variable as well
                if link_key_str not in self.accum_link_loading.keys():
                    self.accum_link_loading[link_key_str] = 0
                self.accum_link_loading[link_key_str] += 1

        for v_id in agent_group:
            agent_i = agent_group[v_id]
            if agent_i.status != -1:
                last_node_id = agent_i.routing_arrived[-1]
                next_node_id = agent_i.routing_queue[0]
                if next_node_id not in shp_G.nodes[last_node_id].next_Nodes.keys():
                    print('adjust_dynamic_speed error: vehicle last node id is not connected to next node id')
                    exit(1)
                link_key_str = str(last_node_id) + "->" + str(next_node_id)
                edge_length = shp_G.nodes[last_node_id].next_Nodes[next_node_id].edge_length
                link_loading = self.edge_loading[link_key_str]
                free_flow_vehicle_count = edge_length / 25
                if link_loading < free_flow_vehicle_count:
                    adjust_alpha = 1 / 200
                else:
                    adjust_alpha = 1 / 100
                agent_i.speed = max(agent_i.original_speed - adjust_alpha * (link_loading - 1) ** 2, 1)

    def delete_elements_by_indices(self, lst, indices):
        # Sort indices in descending order to avoid index shift after deletion
        indices.sort(reverse=True)

        # Iterate over indices and remove elements from the list
        for index in indices:
            if 0 <= index < len(lst):
                lst.pop(index)

        return lst

    def dispatch_idle_taxi(self):
        node_idxs, taxi_ckd_tree = self.update_taxi_ckd_tree()
        for agent_id in agent_group.keys():
            agent_i = agent_group[agent_id]
            # don't dispatch taxi at ghost nodes.
            if (agent_i.__class__.__name__ == 'VehicleAgent' and agent_i.vehicle_status == 0 and
                    self.node_agent_finder(agent_i.routing_arrived[-1]).uid[2] == self.rank):
                # greedy
                if len(node_idxs) == 0:
                    self.random_dispatch(agent_i)
                else:

                    # print('dis_before: ', vars(agent_i))
                    start_node_id = agent_i.routing_queue[0]
                    rest_dis_to_start_node = agent_i.routing_queue_dist[0]
                    s_node_lng, s_node_lat = shp_G.nodes[start_node_id].long, shp_G.nodes[start_node_id].lat
                    _, nearest_passenger_node = taxi_ckd_tree.query(np.array([s_node_lng, s_node_lat]), k=1,
                                                                    workers=-1)
                    end_node_id = node_idxs[nearest_passenger_node]
                    agent_i.destination = end_node_id

                    if end_node_id != start_node_id:
                        sp, sp_dist = self.shortest_path_rustG(start_node_id, end_node_id)
                    else:
                        sp, sp_dist = [], []

                    sp = [start_node_id] + sp
                    sp_dist = [rest_dis_to_start_node] + sp_dist
                    agent_i.routing_queue = sp
                    agent_i.routing_queue_dist = sp_dist
                    agent_i.vehicle_status = 2
                    agent_i.routing_queue_cross_process_node_id = self.cross_boundary_node_id_generator(
                        agent_i.routing_queue,
                        agent_i.routing_arrived[-1],
                        agent_i.belonging_rank,
                        False)

                    # print('dis_after: ', vars(agent_i))

    def random_dispatch(self, vehicle_agent, at_destination=False):

        last_node = vehicle_agent.routing_arrived[-1]
        start_node = vehicle_agent.routing_queue[0] if not at_destination else None

        while True:
            end_node_id = random.choice(shp_G.nodes).node_id
            if end_node_id not in [last_node, start_node]:
                break
        vehicle_agent.destination = end_node_id

        if at_destination:
            sp, sp_dist = self.shortest_path_rustG(last_node, vehicle_agent.destination)
        else:
            rest_dis_to_start_node = vehicle_agent.routing_queue_dist[0]
            sp, sp_dist = self.shortest_path_rustG(start_node, vehicle_agent.destination)
            sp = [start_node] + sp
            sp_dist = [rest_dis_to_start_node] + sp_dist
            # print('original_status: ', vars(vehicle_agent))
            # print('agent_id: ', vehicle_agent.agent_id, 'sp: ', sp, 'sp_dist: ', sp_dist)
            # print('agent_id: ', vehicle_agent.agent_id, 'start_node: ', start_node, 'rest_dis_to_start_node: ',
            #       rest_dis_to_start_node)
        vehicle_agent.routing_queue = sp
        vehicle_agent.routing_queue_dist = sp_dist
        vehicle_agent.vehicle_status = 0

        vehicle_agent.routing_queue_cross_process_node_id = self.cross_boundary_node_id_generator(
            vehicle_agent.routing_queue,
            last_node,
            vehicle_agent.belonging_rank,
            False)

    def step(self):
        """
        repast4py's built-in function of updating simulator's status in each tick
        this function will be executed every tick
        """
        if self.runner.schedule.tick % 300 == 0 and self.runner.schedule.tick != 0:
            self.dispatch_idle_taxi()

        self.adjust_dynamic_speed()

        print(
            'Before %d, process: %d, len(agent_group): %d, ' % (
                self.runner.schedule.tick + sys_proceeding_tick, self.rank, len(agent_group)))

        self.node_load_vehicle_dict = {}  # should reset here, rather than save() function

        # print('process: %d, len(controlled_agent_id): %d, ' % (self.rank, len(self.controlled_agent_id)))
        # if self.rank == 1:
        #     print('simulator tick: ', self.runner.schedule.tick)

        del_agent_id_lst = []
        for agent_id in agent_group.keys():
            agent_i = agent_group[agent_id]
            # check if bus is hitting the fleeting schedule (if yes, then we will move it at NEXT TICK)
            if agent_i.status == -1:
                if int(self.runner.schedule.tick - 1 + sys_proceeding_tick) == agent_i.bus_fleet_timing:  # this is different compared to run.py
                    print('At %d, bus %s is scheduling to move: status -1 changed to 1' % (
                        int(self.runner.schedule.tick + sys_proceeding_tick), agent_i.bus_route_naming))
                    agent_i.status = 1
                    agent_i.vehicle_status = 2

            if agent_i.status != -1:
                """
                A special logic for bus waiting at a bus stop: then stop all the logics and just continue the for-loop (do not return)
                We may need to worry about re-partitioning logic related to this
                """
                if agent_i.__class__.__name__ == 'BusAgent' and agent_i.bus_stop_countdown != -1:
                    agent_i.bus_stop_countdown -= 1
                    continue

                update_single_agent_next_tick_status(agent_i)

                if agent_i.status == 0:
                    start_node_agent = self.node_agent_finder(agent_i.node_id_mutex)
                    if start_node_agent is None:
                        print("step() start_node_agent None error: %s, %s" % (vars(agent_i), node_agent_mapping))
                        exit(1)

                    # if shp_G.nodes[agent_i.node_id_mutex].node_type != 'bus_stop':
                    #     # that means a vehicle just completed bus_stop -> home, and needs to find next job in nearest bus stop
                    #     end_node_id = self.node_find_nearest_bus_stop_node(
                    #         agent_i.node_id_mutex)  # find nearest bus stop; this function guarantees to find one
                    #     # pick up 1 passenger -> human agent
                    #     if agent_i.__class__.__name__ == "VehicleAgent":
                    #         agent_i.loading -= 1
                    #         agent_i.vehicle_status = 0
                    #
                    #     if end_node_id == agent_i.node_id_mutex:
                    #         print('step() err: nearest bus stop is itself')
                    #         exit(1)
                    #
                    # else:
                    #     # that means a vehicle just completed last place -> bus stop, and needs to take the passenger to home
                    #     if agent_i.__class__.__name__ == "VehicleAgent":
                    #         agent_i.loading += 1
                    #         agent_i.vehicle_status = 1
                    #
                    #     while True:
                    #         end_node_id = random.choice(shp_G.nodes).node_id
                    #         if end_node_id != agent_i.node_id_mutex:
                    #             break
                    #
                    # agent_i.destination = end_node_id
                    # sp, sp_dist = self.shortest_path_rustG(agent_i.node_id_mutex, end_node_id)
                    # agent_i.routing_queue = sp
                    # agent_i.routing_queue_dist = sp_dist
                    # agent_i.status = 1
                    #
                    # # 2024-02-15
                    # # debug something about vehicle: home->bus stop->home->bus stop->home...
                    # if shp_G.nodes[agent_i.node_id_mutex].node_type != 'bus_stop':
                    #     print('Vehicle %d is leaving node %d to nearest bus stop %d, distance %.2f meters' % (
                    #         agent_i.agent_id, agent_i.node_id_mutex, end_node_id, sum(sp_dist)))
                    # else:
                    #     print("""Vehicle %d is leaving bus stop %d to passenger's home %d, distance %.2f meters""" % (
                    #         agent_i.agent_id, agent_i.node_id_mutex, end_node_id, sum(sp_dist)))
                    #     agent_i.total_served_passenger += 1

                    if agent_i.__class__.__name__ == 'VehicleAgent':
                        # print('check_vehicle_status: ', vars(agent_i))
                        if agent_i.vehicle_status == 1:
                            # drop-off passenger
                            p_agent = agent_i.loaded_human.pop()
                            agent_i.loading -= 1
                            agent_i.total_served_passenger += 1
                            if agent_i.node_id_mutex not in self.zone_nodes_attached_human_map.keys():
                                self.zone_nodes_attached_human_map[agent_i.node_id_mutex] = []
                            self.zone_nodes_attached_human_map[agent_i.node_id_mutex].append(p_agent)
                            agent_i.status = 1
                            self.random_dispatch(agent_i, at_destination=True)

                        elif agent_i.vehicle_status == 2:
                            # pick-up passenger if there is a passenger
                            # update vehicle destination
                            # update vehicle status
                            # print('check_vehicle_status-2: ', vars(agent_i))
                            if len(self.zone_nodes_attached_human_map[agent_i.node_id_mutex]) == 0:
                                # print('no-human: ', vars(agent_i))
                                agent_i.status = 1
                                self.random_dispatch(agent_i, at_destination=True)

                            else:
                                p_agent = self.zone_nodes_attached_human_map[agent_i.node_id_mutex].pop()
                                # print('human-vehicle-agent: ', vars(agent_i), vars(p_agent))
                                for t_idx, t_info_s in enumerate(p_agent.bus_travel_plan):
                                    if t_info_s[1] == 'bus':
                                        next_des = t_info_s[0]
                                        p_agent.bus_travel_plan.pop(0)
                                        agent_i.loaded_human.append(p_agent)
                                        agent_i.loading += 1
                                        agent_i.destination = next_des
                                        sp, sp_dist = self.shortest_path_rustG(agent_i.node_id_mutex, next_des)
                                        agent_i.routing_queue = sp
                                        agent_i.routing_queue_dist = sp_dist
                                        agent_i.status = 1
                                        agent_i.vehicle_status = 1
                                        break
                                # print('final_check_update: ', vars(agent_i))
                                # there is a human but not waiting taxi
                                if agent_i.vehicle_status == 2:
                                    agent_i.status = 1
                                    self.random_dispatch(agent_i, at_destination=True)
                        else:
                            # just cruising to a meaningless destination
                            # give it another meaningless destination
                            self.random_dispatch(agent_i, at_destination=True)
                            agent_i.status = 1
                            agent_i.vehicle_status = 0

                    # change end_node_id for bus HERE:
                    elif agent_i.__class__.__name__ == 'BusAgent':
                        # at least we arrive at a bus stop

                        # deal with some passenger actions first
                        """
                        on_board_passenger = random.randint(0, 5)
                        off_board_passenger = random.randint(0, 5)
                        if agent_i.loading + on_board_passenger > agent_i.capacity:
                            on_board_passenger = agent_i.capacity - agent_i.loading
                        if agent_i.loading - off_board_passenger < 1:  # need at least one person as the driver
                            off_board_passenger = agent_i.loading - 1
                        agent_i.loading += on_board_passenger
                        agent_i.loading -= off_board_passenger
    
                        agent_i.bus_stop_countdown = 10 + max(on_board_passenger, off_board_passenger) * 5
                        """
                        off_board_passenger_num = 0
                        on_board_passenger_num = 0

                        # offload passengers BEFORE LOADING PASSENGERS
                        if agent_i.node_id_mutex not in self.zone_nodes_attached_human_map.keys():
                            self.zone_nodes_attached_human_map[agent_i.node_id_mutex] = []

                        delete_humanAgent_index_lst = []
                        for humanAgent_index in range(0, len(agent_i.loaded_human)):
                            if agent_i.loaded_human[humanAgent_index].bus_travel_plan and \
                                    agent_i.loaded_human[humanAgent_index].bus_travel_plan[0][
                                        0] == agent_i.node_id_mutex:
                                # this is the correct bus stop to GET OFF
                                delete_humanAgent_index_lst.append(humanAgent_index)
                                del agent_i.loaded_human[humanAgent_index].bus_travel_plan[
                                    0]  # so the heading plan is "walk" or "transfer"
                                self.zone_nodes_attached_human_map[agent_i.node_id_mutex].append(
                                    deepcopy(agent_i.loaded_human[humanAgent_index]))
                                off_board_passenger_num += 1

                        agent_i.loaded_human = deepcopy(
                            self.delete_elements_by_indices(agent_i.loaded_human, delete_humanAgent_index_lst))

                        # onboard passengers
                        if agent_i.node_id_mutex in self.zone_nodes_attached_human_map.keys():
                            # some passengers are waiting, but wait...maybe they are NOT waiting THIS BUS
                            delete_humanAgent_index_lst = []
                            for waiting_humanAgent_index in range(0, len(
                                    self.zone_nodes_attached_human_map[agent_i.node_id_mutex])):
                                waiting_humanAgent = self.zone_nodes_attached_human_map[agent_i.node_id_mutex][
                                    waiting_humanAgent_index]

                                check_travel_plan = waiting_humanAgent.bus_travel_plan

                                for travel_item_index in range(0, len(check_travel_plan)):
                                    if check_travel_plan[travel_item_index][-1] and \
                                            check_travel_plan[travel_item_index][-1] in agent_i.bus_route_naming:
                                        # the bus naming is matched
                                        # move the passenger to the bus
                                        # delete the travel plan, until current bus route's stop station is at the first place
                                        for del_travel_index in range(travel_item_index, len(check_travel_plan)):
                                            if check_travel_plan[del_travel_index][-1] is None:
                                                # means next item is transfer or walk
                                                del check_travel_plan[:del_travel_index - 1]  # keep the last item
                                                break

                                        agent_i.loaded_human.append(deepcopy(waiting_humanAgent))
                                        print('Passenger %s is loading bus %s, after loading travel plan: %s' % (
                                            agent_i.loaded_human[-1].human_name, agent_i.bus_route_naming,
                                            str(agent_i.loaded_human[-1].bus_travel_plan)))
                                        delete_humanAgent_index_lst.append(waiting_humanAgent_index)
                                        on_board_passenger_num += 1

                                        # then jump to the next passenger to handle
                                        break

                            self.zone_nodes_attached_human_map[agent_i.node_id_mutex] = deepcopy(
                                self.delete_elements_by_indices(
                                    self.zone_nodes_attached_human_map[agent_i.node_id_mutex],
                                    delete_humanAgent_index_lst))

                        # print statistics and decide waiting time
                        agent_i.loading += on_board_passenger_num
                        agent_i.loading -= off_board_passenger_num
                        agent_i.total_served_passenger += on_board_passenger_num

                        agent_i.bus_stop_countdown = 10 + max(on_board_passenger_num, off_board_passenger_num) * 5

                        print('At bus stop %d, for bus %s, there are %d-%d passengers get on/off' % (
                            agent_i.node_id_mutex, agent_i.bus_route_naming, on_board_passenger_num,
                            off_board_passenger_num))

                        # First: check if there's still elements in `bus_stop_route`
                        # if yes, then pop one bus stop as the next stop, then continue moving
                        agent_i.bus_stop_route.pop(0)
                        if len(agent_i.bus_stop_route) != 0:
                            agent_i.destination = agent_i.bus_stop_route[0]
                            # locate where we are
                            curr_sp_index = agent_i.bus_complete_sp.index(agent_i.node_id_mutex)
                            next_sp_index = agent_i.bus_complete_sp.index(
                                agent_i.bus_stop_route[0])  # yes (2024-03-01) it's a node_type bus_stop node index
                            agent_i.routing_queue = deepcopy(
                                agent_i.bus_complete_sp[curr_sp_index + 1:next_sp_index + 1])
                            agent_i.routing_queue_dist = deepcopy(
                                agent_i.bus_complete_sp_dist[curr_sp_index + 1:next_sp_index + 1])
                            agent_i.status = 1
                        else:
                            if agent_i.node_id_mutex == agent_i.start_station:
                                append_final_station = agent_i.end_station
                            elif agent_i.node_id_mutex == agent_i.end_station:
                                append_final_station = agent_i.start_station
                            else:
                                print(
                                    'err: after checking len(agent_i.bus_stop_route)==0, bus cannot locate itself after arriving at start/stop station')
                                exit(1)

                            # logic:
                            # 1. whatever it's at start/end station, we should always reverse something; based on conditions, we add tail station for sp
                            sp_temp = deepcopy(agent_i.bus_complete_sp)
                            sp_dist_temp = deepcopy(agent_i.bus_complete_sp_dist)
                            sp_dist_temp.reverse()
                            sp_temp.pop(-1)  # remove end station id
                            sp_temp.reverse()
                            sp_temp.append(append_final_station)
                            # modify property
                            agent_i.bus_complete_sp = deepcopy(sp_temp)
                            agent_i.bus_complete_sp_dist = deepcopy(sp_dist_temp)
                            agent_i.bus_stop_route = []

                            # filter out bus-stop-only plan
                            agent_i.bus_stop_route = []
                            for bus_complete_sp_i in agent_i.bus_complete_sp:
                                if shp_G.nodes[bus_complete_sp_i].node_type == 'bus_stop':
                                    agent_i.bus_stop_route.append(bus_complete_sp_i)
                            # ... and make sure end station is included
                            # do not need to handle start station
                            if agent_i.bus_stop_route[-1] != agent_i.bus_complete_sp[-1]:
                                agent_i.bus_stop_route.append(agent_i.bus_complete_sp[-1])

                            # modify property related to "pause" action
                            next_sp_index = agent_i.bus_complete_sp.index(agent_i.bus_stop_route[0])
                            agent_i.routing_queue = deepcopy(agent_i.bus_complete_sp[0:next_sp_index + 1])
                            agent_i.routing_queue_dist = deepcopy(agent_i.bus_complete_sp_dist[0:next_sp_index + 1])
                            agent_i.destination = agent_i.bus_stop_route[0]
                            agent_i.status = 1
                    # end bus route modify

                    agent_i.routing_queue_cross_process_node_id = self.cross_boundary_node_id_generator(
                        agent_i.routing_queue,
                        agent_i.node_id_mutex,
                        agent_i.belonging_rank,
                        False)

                    # a special case: the agent arrived at the boundary node and generate a new routing plan, but the new routing plan requires the vehicle:
                    # ... to cross the boundary immediately
                    if agent_i.routing_queue_cross_process_node_id == agent_i.node_id_mutex:
                        # print('debug: changing agent %d status to 2 in status==0 case'%(agent_id))
                        agent_i.status = 2

                    agent_i.debug_history_routing_queue_cross_process_node_id_lst.append(
                        agent_i.routing_queue_cross_process_node_id)
                    agent_i.debug_original_routing_queue = deepcopy(agent_i.routing_queue)

                elif agent_i.status == 2:
                    del_agent_id_lst.append(agent_id)

                    target_node_agent = self.node_agent_finder(agent_i.routing_queue[0])

                    if target_node_agent is None:
                        print('%s cannot find node %d in process %d, with node pool %s' % (
                            vars(agent_i), agent_i.routing_queue[0], self.rank, str(node_agent_mapping)))
                        exit(1)
                    if target_node_agent.uid[2] == self.rank:
                        print(
                            'Why this vehicle %s is trying to transfer to current process %d' % (
                                vars(agent_i), self.rank))
                        exit(1)
                    # node_load_vehicle_dict structure:
                    # key: local agent node reference
                    # value: (agent_id, target agent node reference)
                    if agent_i.node_id_mutex not in list(self.node_load_vehicle_dict.keys()):
                        self.node_load_vehicle_dict[agent_i.node_id_mutex] = [(agent_id, target_node_agent.uid[2])]
                    else:
                        if agent_id not in self.node_load_vehicle_dict[agent_i.node_id_mutex]:
                            self.node_load_vehicle_dict[agent_i.node_id_mutex].append(
                                (agent_id, target_node_agent.uid[2]))

        # print('At %d, Rank %d, debug node_load_vehicle_dict: %s'%(self.runner.schedule.tick, self.rank,str(self.node_load_vehicle_dict)))
        self.context.synchronize(restore_agent)

        # delete after synchronize, due to the reason that a node can be re-visited multiple times
        # it's better to delete in batch, rather in save()
        for agent_id in del_agent_id_lst:
            del agent_group[agent_id]

        print(
            'After %d, process: %d, len(agent_group): %d, ' % (
                self.runner.schedule.tick + sys_proceeding_tick, self.rank, len(agent_group)))
        load_lst.append(len(agent_group))

        self.logging_coordinates()

    def start(self):
        """
        Repast4py's built-in function or executing runner
        """
        self.runner.execute()


def update_single_agent_next_tick_status(agent_i):
    """
    ========check cross boundary case first============
    Cross-boundary acts like a strong road bumper
    whatever the speed is, one vehicle has only two choices:
    1. Stop at the FIRST bumper(status=2)
    2. original logic
    """

    if agent_i.__class__.__name__ == 'BusAgent':
        agent_i.vehicle_status = 2  # default in case of cross_process_node return

    if agent_i.routing_queue_cross_process_node_id:
        # if agent_i.routing_queue_cross_process_node_id not in agent_i.routing_queue:
        #     print('%d not in %s, for agent %s'%(agent_i.routing_queue_cross_process_node_id, str(agent_i.routing_queue), vars(agent_i)))
        #     exit(1)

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

                # VERY IMPORTANT
                return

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

    if not agent_i.routing_queue_dist:
        arrived = True
    elif shadow_dist < agent_i.routing_queue_dist[0]:
        arrived = False
    elif shadow_dist >= sum(agent_i.routing_queue_dist):
        arrived = True

    if arrived:
        # just arrived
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


def run(params: Dict):
    """
    Repast4py's built-in function
    init the process caller (openmpi)
    """
    global shp_G, rust_G
    if os.path.isfile('./temp_data/updated_rust_G.pkl'):
        print('read updated rust_G')
        with open('./temp_data/updated_rust_G.pkl', 'rb') as file:
            rust_G = pickle.load(file)
        shp_G = shp_reader.run()
    else:
        print('err: cannot read updated rust_G')
        # ok, just exit here
        exit(1)
        # shp_G, rust_G = rustworkx_shortest_path.run()

    global DEFAULT_LOAD, PROCESS_NUM, logging_id
    PROCESS_NUM = int(params['process_num'])
    DEFAULT_LOAD = int(params['vehicles_num']) / PROCESS_NUM
    if abs(DEFAULT_LOAD - int(DEFAULT_LOAD)) > 10 ** (-3):
        print('invalid PROCESS NUMBER')
        exit(1)
    DEFAULT_LOAD = int(DEFAULT_LOAD)

    logging_id = [DEFAULT_LOAD * i - 1 for i in range(1, PROCESS_NUM + 1)]
    logging_id.extend([DEFAULT_LOAD * i - 2 for i in range(1, PROCESS_NUM + 1)])

    global model
    model = Model(MPI.COMM_WORLD, params)
    model.start()


if __name__ == "__main__":
    """
    Repast4py's built-in function
    openmpi params and universal controller will be executed here
    """
    parser = parameters.create_args_parser()
    args = parser.parse_args()
    params = parameters.init_params(args.parameters_file, args.parameters)
    run(params)
