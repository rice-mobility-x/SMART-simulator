import math
import numpy as np
from scipy.spatial import cKDTree
import networkx as nx


def haversine(lat1, lon1, lat2, lon2, radius=6371):
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(math.sqrt(a))
    d = radius * c
    return d


def euclidean(p, q) -> float:
    p = np.asarray(p, dtype=float)
    q = np.asarray(q, dtype=float)
    return float(np.linalg.norm(p - q))


def input_aux_function(shp_G, req_map, h_trip, gathered, tick, PROCESS_NUM):
    req_orig = []
    req_dest = []

    for human_id, human_rank, pickup_node in req_map:
        pickup_x = shp_G.nodes[pickup_node].long - shp_G.box_x
        pickup_y = shp_G.nodes[pickup_node].lat - shp_G.box_y
        req_orig.append([pickup_x, pickup_y])
        origin_node, dest_node = h_trip[human_id]
        dest_x = shp_G.nodes[dest_node].long - shp_G.box_x
        dest_y = shp_G.nodes[dest_node].lat - shp_G.box_y
        req_dest.append([dest_x, dest_y])

    veh_locs = []
    veh_caps = []
    veh_passengers = []
    for rank_payload in gathered[:PROCESS_NUM]:
        if not rank_payload:
            continue

        for vehicle_id, node_id, vehicle_capacity, vehicle_future_nodes, vehicle_node_actions, vehicle_onboarding_count, vehicle_rank in \
                rank_payload['vehs']:
            vehicle_x = shp_G.nodes[node_id].long - shp_G.box_x
            vehicle_y = shp_G.nodes[node_id].lat - shp_G.box_y
            veh_locs.append([vehicle_x, vehicle_y])
            veh_caps.append(vehicle_capacity)
            passengers = []
            for i, human_agent in enumerate(vehicle_future_nodes):
                if hasattr(human_agent, 'boarding_time') and human_agent.boarding_time is not None:
                    dest_x = shp_G.nodes[human_agent.destination].long - shp_G.box_x
                    dest_y = shp_G.nodes[human_agent.destination].lat - shp_G.box_y
                    elapsed_ticks = tick - human_agent.boarding_time
                    od_dist = euclidean([human_agent.origin_x, human_agent.origin_y],
                                        [dest_x, dest_y])
                    passengers.append((dest_x, dest_y, elapsed_ticks, od_dist))
            veh_passengers.append(passengers)

    return req_orig, req_dest, veh_caps, veh_passengers


def dispatcher(request_origins, request_dests, vehicle_locs,
               rv_clip=2, method: str = "mcmf",
               veh_caps=None,
               veh_passengers=None,  # [[(dest_x, dest_y, elapsed_ticks), ...], ...]
               alpha: float = 3.0,
               ratio: float = 7.0,  # Changed from max_onboard_ticks
               time_per_dist: float = 1.0):
    """
    Input:
        request_origins: New request pickup locations [[x,y], ...]
        request_dests: New request dropoff locations [[x,y], ...]
        vehicle_locs: Current vehicle positions [[x,y], ...]
        rv_clip: KD-tree search radius limit
        method: "greedy" or "mcmf"
        veh_caps: Remaining capacity per vehicle
        veh_passengers: Existing passengers in each vehicle (FIFO order)
                       [[(dest_x, dest_y, elapsed_ticks, od_dist), ...], ...]
        alpha: Time estimation factor
        ratio: Maximum onboard time ratio (replaces max_onboard_ticks)
        time_per_dist: Distance to time conversion factor

    Output:
        matches: [(request_idx, vehicle_idx), ...]
    """
    n_req, n_veh = len(request_origins), len(vehicle_locs)
    if n_req == 0 or n_veh == 0:
        return []

    # Calculate OD distances for new requests
    od_dists = np.array([euclidean(o, d) for o, d in zip(request_origins, request_dests)], dtype=float)

    # Initialize passenger info if not provided
    if veh_passengers is None:
        veh_passengers = [[] for _ in range(n_veh)]

    # Build KD-tree for spatial search
    tree = cKDTree(request_origins)
    veh_to_rs, candidate_rs = [], set()

    for v_loc in vehicle_locs:
        k = min(rv_clip, n_req)
        _, idxs = tree.query(v_loc, k=k)

        if k == 1: idxs = [idxs]

        veh_to_rs.append(list(idxs))
        candidate_rs.update(idxs)

    # Process capacity
    if veh_caps is None:
        veh_caps = np.ones(n_veh, dtype=int)
    else:
        veh_caps = np.asarray(veh_caps, dtype=int)

    def check_detour_constraints(v_idx, r_idx, current_veh_passengers):
        """
        Check if picking up new request r violates time constraints
        Returns: (feasible, total_cost)
        """
        v_loc = vehicle_locs[v_idx]
        r_orig = request_origins[r_idx]
        r_dest = request_dests[r_idx]
        passengers = current_veh_passengers[v_idx]
        # passengers = veh_passengers[v_idx]

        # Build route: vehicle -> new pickup -> existing dropoffs (FIFO) -> new dropoff
        cumulative_dist = 0
        current_pos = v_loc

        # Leg 1: vehicle to new pickup
        pickup_dist = euclidean(current_pos, r_orig)
        cumulative_dist += pickup_dist
        current_pos = r_orig

        # Check constraints for existing passengers
        for passenger_info in passengers:
            if len(passenger_info) == 4:
                dest_x, dest_y, elapsed, passenger_od = passenger_info
            else:  # Backward compatibility
                dest_x, dest_y, elapsed = passenger_info
                passenger_od = 1000  # Default fallback

            dest = [dest_x, dest_y]
            dist_to_dest = euclidean(current_pos, dest)
            cumulative_dist += dist_to_dest

            # Dynamic threshold for this existing passenger
            max_time_i = ratio * time_per_dist * passenger_od * alpha

            # Total time for existing passenger i (including detour)
            remaining_time = cumulative_dist * time_per_dist * alpha
            total_time_i = elapsed + remaining_time

            if total_time_i > max_time_i:
                return False, float('inf')

            current_pos = dest

        # Final leg: to new passenger's destination
        dist_to_new_dest = euclidean(current_pos, r_dest)
        cumulative_dist += dist_to_new_dest

        # Dynamic threshold for new passenger
        max_time_new = ratio * time_per_dist * od_dists[r_idx] * alpha

        # New passenger's total onboard time
        new_passenger_time = (cumulative_dist - pickup_dist) * time_per_dist * alpha
        if new_passenger_time > max_time_new:
            return False, float('inf')

        return True, cumulative_dist

    # Greedy method
    if method.lower() == "greedy":
        dynamic_veh_passengers = [passengers.copy() for passengers in veh_passengers]  # new
        edges = []
        for v, idxs in enumerate(veh_to_rs):
            if veh_caps[v] <= 0:
                continue
            for r in idxs:
                feasible, cost = check_detour_constraints(v, r, dynamic_veh_passengers)
                if feasible:
                    edges.append((cost, v, r))

        if not edges:
            return []

        edges.sort(key=lambda x: x[0])
        used_v_slots = {}
        used_r = set()
        matches = []

        for cost, v, r in edges:
            if used_v_slots.get(v, 0) >= veh_caps[v] or r in used_r:
                continue
            used_v_slots[v] = used_v_slots.get(v, 0) + 1
            used_r.add(r)
            matches.append((r, v))
            new_passenger = (request_dests[r][0], request_dests[r][1], 0, od_dists[r])
            dynamic_veh_passengers[v].append(new_passenger)

        return matches

    # MCMF method with slot expansion
    slot2veh, veh_slots = [], []
    for v, cap in enumerate(veh_caps):
        if cap <= 0:
            veh_slots.append([])
            continue
        slots = list(range(len(slot2veh), len(slot2veh) + cap))
        slot2veh.extend([v] * cap)
        veh_slots.append(slots)

    n_slots = len(slot2veh)
    if n_slots == 0:
        return []

    # Build flow network
    G = nx.DiGraph()
    src, sink = "s", "t"

    # Source to slots
    for vs in range(n_slots):
        G.add_edge(src, f"S{vs}", capacity=1, weight=0)

    # Slots to requests (if feasible)
    valid_requests = set()
    for v, idxs in enumerate(veh_to_rs):
        for vs in veh_slots[v]:
            for r in idxs:
                feasible, cost = check_detour_constraints(v, r, dynamic_veh_passengers)
                if feasible:
                    G.add_edge(f"S{vs}", f"R{r}", capacity=1, weight=cost)
                    valid_requests.add(r)

    # Requests to sink
    for r in valid_requests:
        G.add_edge(f"R{r}", sink, capacity=1, weight=0)

    if not valid_requests:
        return []

    # Solve min-cost max-flow
    try:
        flow = nx.max_flow_min_cost(G, src, sink)
    except nx.NetworkXUnfeasible:
        return []

    # Extract matches
    matches = []
    for vs in range(n_slots):
        vs_node = f"S{vs}"
        if vs_node not in flow:
            continue
        for r_node, f in flow[vs_node].items():
            if f > 0 and r_node.startswith("R"):
                r_idx = int(r_node[1:])
                matches.append((r_idx, slot2veh[vs]))

    return matches


def test_multi_passenger():
    """Test multi-passenger scenario: 1 vehicle, 5 requests, 1 violates constraint"""

    print("=" * 60)
    print("Multi-passenger test: 5 requests, vehicle capacity 4, expect 1 rejection")
    print("=" * 60)

    # 1 vehicle at origin, capacity 4
    vehicle_locs = [[0.0, 0.0]]
    veh_caps = [4]
    veh_passengers = [[]]  # No existing passengers

    # 5 requests: first 4 normal, 5th designed to violate constraint
    request_origins = [
        [1.0, 0.0],  # Request 0: near, east
        [0.0, 1.0],  # Request 1: near, north
        [-1.0, 0.0],  # Request 2: near, west
        [0.0, -1.0],  # Request 3: near, south
        [50.0, 50.0]  # Request 4: far, should violate constraint
    ]

    request_dests = [
        [2.0, 0.0],  # Destination 0: near
        [0.0, 2.0],  # Destination 1: near
        [-2.0, 0.0],  # Destination 2: near
        [0.0, -2.0],  # Destination 3: near
        [100.0, 100.0]  # Destination 4: very far
    ]

    # Parameter settings
    rv_clip = 10  # Expand search range to consider all requests
    alpha = 3.0
    ratio = 2.0  # Small ratio to make request 5 violate constraint
    time_per_dist = 1.0

    # Calculate key metrics for each request
    print("\nRequest Analysis:")
    print("-" * 40)
    for i in range(5):
        pickup_dist = euclidean(vehicle_locs[0], request_origins[i])
        od_dist = euclidean(request_origins[i], request_dests[i])
        total_dist = pickup_dist + od_dist
        onboard_time = od_dist * time_per_dist * alpha
        max_allowed = ratio * time_per_dist * od_dist * alpha

        print(f"Request {i}:")
        print(f"  Pickup distance: {pickup_dist:.2f}")
        print(f"  OD distance: {od_dist:.2f}")
        print(f"  Estimated onboard time: {onboard_time:.2f}")
        print(f"  Max allowed time: {max_allowed:.2f}")
        print(f"  Satisfies constraint: {'✓' if onboard_time <= max_allowed else '✗'}")

    # Use greedy algorithm
    print("\n" + "=" * 40)
    print("Greedy Algorithm Results:")
    matches_greedy = RTV_dispatcher_newest_capa(
        request_origins, request_dests, vehicle_locs,
        rv_clip=rv_clip, method="greedy",
        veh_caps=veh_caps, veh_passengers=veh_passengers,
        alpha=alpha, ratio=ratio, time_per_dist=time_per_dist
    )

    print(f"Number of matches: {len(matches_greedy)}")
    print(f"Match details: {matches_greedy}")

    matched_requests = [r for r, v in matches_greedy]
    unmatched = [i for i in range(5) if i not in matched_requests]

    print(f"Matched requests: {matched_requests}")
    print(f"Unmatched requests: {unmatched}")

    # Verify results
    print("\nVerification:")
    if 4 in unmatched and len(matches_greedy) == 4:
        print("✓ Correct: Request 4 (long distance) rejected, other 4 requests accepted")
    else:
        print("✗ Error: Matching results not as expected")

    return matches_greedy


def test_with_existing_passengers():
    """Test scenario with existing passengers"""

    print("\n" + "=" * 60)
    print("Test with existing passengers: 1 passenger onboard, 3 new requests")
    print("=" * 60)

    vehicle_locs = [[5.0, 5.0]]
    veh_caps = [3]  # Remaining capacity 3

    # Existing passenger: destination [10,10], elapsed time 50, OD distance 10
    veh_passengers = [[
        (10.0, 10.0, 50.0, 10.0)
    ]]

    # 3 new requests
    request_origins = [
        [6.0, 5.0],  # Request 0: very close
        [5.0, 6.0],  # Request 1: very close
        [4.0, 5.0]  # Request 2: close
    ]

    request_dests = [
        [7.0, 5.0],  # Destination 0
        [5.0, 7.0],  # Destination 1
        [3.0, 5.0]  # Destination 2
    ]

    alpha = 3.0
    ratio = 5.0

    print("Existing passenger:")
    print(f"  Destination: [10, 10]")
    print(f"  Elapsed time: 50")
    print(f"  Max allowed time: {5.0 * 1.0 * 10.0 * 3.0}")

    matches = RTV_dispatcher_newest_capa(
        request_origins, request_dests, vehicle_locs,
        rv_clip=2, method="greedy",
        veh_caps=veh_caps, veh_passengers=veh_passengers,
        alpha=alpha, ratio=ratio, time_per_dist=1.0)

    print(f"\nMatching results: {matches}")
    print(f"Number of matches: {len(matches)}")

    return matches


if __name__ == "__main__":
    # Run main test
    test_multi_passenger()

    # Run test with passengers
    test_with_existing_passengers()
