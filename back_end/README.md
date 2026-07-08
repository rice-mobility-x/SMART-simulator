## For bus route modifying
refer to ./new_bus_system

## For activity sequence
refer to ./SMART


## Basics
1. 53628 nodes, 136094 edges, 
2. is directed graph but every edge is actually bi-directionlly built, 
3. node has two types, point and bus_stop

## variable
1. @param vehicle_status: integer, TAXI - (1 for occupied, 0 for idle, 2 for dispatched);
                                   BUS - (0 for terminal station, 1 for station, 2 for traveling between stations)
2. self.status = None # status: 0: not moving 1: moving 2: waiting at the boundary -1: BUS not selectable (has not started)
3. distance_compensation: generated in the tick while cp_id, used for next rank's cp_id computation.
4. bus_stop_route: look at the update again

## Init()
1. default load vehicle agents, convert some vehicle agent to bus, because there is a valid bus and the bus got a schedule
2. len(long_bus_stop_list) random, if true, put some people in the bus stop, give them some bus trave_plan.
3. 10% of local rank bus stops, get some travel_plan. if one of the trave_plan is bus, then first will use taxi. Otherwise the same.
4. if the agent is Vehicle not Bus, then random_dispatch.

## Step()
1. dispatch_idle_taxi every 300s
2. adjust_dynamic_speed every 1s
3. update_single_agent_next_tick_status

### For Both
1. status = 0, at the end, update cp_id.
2. status = 2, waiting to be deleted,
### For BUS
1. status = -1, check if need to start
2. status != -1, if at bus stop, -= countdown
3. status = 0, first onload then offload.
traversal every loaded people, if it's the correct station, then offload this one.
travesal every people in this node, check if the correct bus_naming, onload people and check the plan. delete until get off the bus.
After onloading and offloading, If there is still bus_stop in it, then change BUS's routing.
if there is no, then reverse the sp, assign the routing and other attributes.

### For TAXI
1. status = 0, vehicle_status = 1, drop off 1 people
2. status = 0, vehicle_status = 2, if there is no people in this node, set status = 1, random dispatch. 
else got one people and take it to first bus stop, set status = 1, vehicle_status = 1.
If the people has no plan to go to bus stop, then just set status = 1, random_dispatch
3. status = 0, vehicle_status = 0, random_dispatch, status = 1, vehicle_status = 0.

## functions
1. random_dispatch:(give a random dest, update routing, but still idle).
2. update_taxi_ckd_tree:traversal every human, if their trave_plan first is taxi, add the node to tree.
3. dispatch_idle_taxi: if a taxi is idle, if there's some people's travel plan contains taxi, then dispatch it, otherwise random_distpatch.

## update_single_agent_next_tick_status
1. bus vehicle_status default to 2.
2. special case: already arrived at last node on this rank, and no routing to this node again, cp_id set to none, status to 2.
3. if this tick arrived at cp_id, update status to 2 and sth. (2, 3 not really move to another rank, still waiting at the boundary)
4. if not two situations(2, 3) mentioned above, means the agent is traveling normally. Determine whether arriving at the destination,
  1. if arrived, update and if bus, 
  2. otherwise, update this tick what routing_node agent could arrived. update queue_dist.
  3. note the judgement of long lat of whether minus box_x and box_y.



## Simple_Travel_Plan
1. transit_graph is build on bus_stops. Each edge is like (bus_stop_id-route_id, next_bus_stop_id-route_id), 
if there is a transfer node. will be (bus_stop_id, bus_stop_id-route_id) used to transfer.
2. from start_node_id, get k nearest bus_stop. then could form k edges from strat_node_id to transit graph. Inversely for end_node_id.
3. travel_plan is a three-tuples list like (node_id, way, None). only the way = bus, then the third tuple is bus_naming.
Usually, it's like (start, walk, None), (first_bus, walk, None), ...(a lot of bus and transfer way nodes), (last_bus, walk, None),(target, walk, None)


## HumanAgent
0    WAIT_START     # no need to start current trip(current_trip.schedule_start > current_tick and has arrived at the last destination)
1    CHOOSING       # need to make decision for current trip (initial state)

2    MADE_CHOICE   # has made the decision，wait taxi / bus / walk to pick up()

3    WAIT_FT_PICK
4    WAIT_DRT_PICK

5    EN_ROUTE       # has been pick up, has drop off logic(if true, turn to next, else keep en_route)
6    ALL_TRIP_FINISHED
