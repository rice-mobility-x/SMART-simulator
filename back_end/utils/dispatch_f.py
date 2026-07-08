import numpy as np
from scipy.spatial.distance import cdist
import random

try:
    from utils.ut_funs import shortest_path_rustG
except ModuleNotFoundError:
    from ut_funs import shortest_path_rustG


def dispatcher(shp_G, request_origins, request_dests, vehicle_locs,
               vehicle_future_nodes, vehicle_future_actions,
               vehicle_onboarding_counts, vehicle_onboarding_trip_distance, trip_zones, v_zs,
               tick, pickup_threshold=20000, car_spd=45, max_duration=2, max_pickup_time=15,
               cross_region_service=False):
    if not request_origins or not vehicle_locs:
        return []

    utm_o_s = np.array([(shp_G.nodes[n].long, shp_G.nodes[n].lat) for n in request_origins])
    utm_v = np.array([(shp_G.nodes[n].long, shp_G.nodes[n].lat) for n in vehicle_locs])

    distance_matrix = cdist(utm_v, utm_o_s, metric='euclidean')

    valid_pairs = np.argwhere(distance_matrix <= pickup_threshold)

    if not cross_region_service:
        trip_zones_arr = np.array(trip_zones)
        v_zs_arr = np.array(v_zs)

        same_zone_mask = trip_zones_arr[valid_pairs[:, 1]] == v_zs_arr[valid_pairs[:, 0]]
        valid_pairs = valid_pairs[same_zone_mask]

    if len(valid_pairs) > 0:
        sorted_indices = np.argsort(distance_matrix[valid_pairs[:, 0], valid_pairs[:, 1]])
        valid_pairs = valid_pairs[sorted_indices]

    used_r = set()
    used_v = set()
    matches = []

    speed_factor = car_spd * 0.44704

    node_coords_cache = {}

    def get_node_coord(node):
        if node not in node_coords_cache:
            node_coords_cache[node] = (shp_G.nodes[node].long, shp_G.nodes[node].lat)
        return node_coords_cache[node]

    for v_id, r_id in valid_pairs:
        if r_id in used_r or v_id in used_v:
            continue

        v_loc = utm_v[v_id]
        ro_node, rd_node = request_origins[r_id], request_dests[r_id]
        fn = vehicle_future_nodes[v_id]
        fa = vehicle_future_actions[v_id]
        obt = vehicle_onboarding_counts[v_id]
        otd = vehicle_onboarding_trip_distance[v_id]

        new_fa, new_fn = fifo_schedule(fa, fn, (ro_node, rd_node))

        p_count = new_fa.count('p')
        pickup_distances = []
        dropoff_distances = []
        trip_thresholds = []

        current_loc = v_loc

        for s_idx, (s_fn, s_fa) in enumerate(zip(new_fn, new_fa)):
            next_node_loc = get_node_coord(s_fn)

            if s_fa == 'p':
                des_node = new_fn[s_idx + p_count + len(obt)]
                des_node_loc = get_node_coord(des_node)
                trip_thresholds.append(np.linalg.norm(np.array(next_node_loc) - np.array(des_node_loc)))

            travel_distance = np.linalg.norm(np.array(next_node_loc) - np.array(current_loc))

            if s_fa == 'p':
                pickup_distances.append(travel_distance)
            else:
                dropoff_distances.append(travel_distance)

            current_loc = next_node_loc

        pickup_times = np.array(obt + list(np.cumsum(pickup_distances) / speed_factor + tick))

        if pickup_times[-1] - tick > max_pickup_time * 60:
            continue

        dropoff_times = np.cumsum(dropoff_distances) / speed_factor + pickup_times[-1]

        trip_thresholds = np.array(otd + trip_thresholds) / speed_factor * max_duration
        duration_times = dropoff_times - pickup_times

        if np.all(duration_times <= trip_thresholds):
            matches.append((int(r_id), int(v_id)))
            used_r.add(r_id)
            used_v.add(v_id)
    return matches


def random_dispatch(dynamic_g, shp_G, vehicle_agent, region_center, cross_region_service, at_destination=False):
    last_node = vehicle_agent.routing_arrived[-1]
    start_node = vehicle_agent.routing_queue[0] if not at_destination else None

    if region_center is None:
        while True:
            end_node_id = random.choice(shp_G.nodes).node_id
            if end_node_id not in [last_node, start_node]:
                break
    else:
        if cross_region_service:
            end_node_id = int(random.choice(region_center))
        else:
            end_node_id = int(region_center[vehicle_agent.zone_label - 1])

    vehicle_agent.destination = end_node_id

    if at_destination:
        sp, sp_dist = shortest_path_rustG(dynamic_g, shp_G, last_node, vehicle_agent.destination)
    else:
        rest_dis_to_start_node = vehicle_agent.routing_queue_dist[0]
        sp, sp_dist = shortest_path_rustG(dynamic_g, shp_G, start_node, vehicle_agent.destination)
        sp = [start_node] + sp
        sp_dist = [rest_dis_to_start_node] + sp_dist

    vehicle_agent.routing_queue = sp
    vehicle_agent.routing_queue_dist = sp_dist
    vehicle_agent.vehicle_status = 0

    return vehicle_agent, last_node


def fifo_schedule(action_list, node_list, new_passenger_od):
    if len(action_list) != len(node_list):
        raise ValueError("action_list must have the same length with node_list")

    x, y = new_passenger_od

    try:
        first_d_idx = action_list.index("d")
    except ValueError:
        first_d_idx = len(action_list)

    # 在 p 段结尾插入 'p' 和 x
    new_A = action_list[:first_d_idx] + ["p"] + action_list[first_d_idx:]
    new_B = node_list[:first_d_idx] + [x] + node_list[first_d_idx:]

    new_A.append("d")
    new_B.append(y)

    return new_A, new_B


if __name__ == "__main__":
    from back_end import shp_reader

    shp_G = shp_reader.run()
