import csv, pickle
from collections import defaultdict
import yaml
import sys
import os
import json

num_ranks = int(sys.argv[1])

with open("conf/sim_config.yaml", "r", encoding="utf-8") as file:
    config = yaml.safe_load(file)

if config['from_front']:
    with open(os.path.join(config['runner_path'], 'config.json'), 'r', encoding="utf-8") as file:
        config_up = json.load(file)

    stop_t = config_up['stop.at']
else:
    stop_t = config['stop.at']

node2rank = {}
with open(f"./map_data/400k_random_rank{num_ranks}_metis_init.txt") as f:
    next(f)
    for ln in f:
        if ln.startswith("EDGES"): break
        nid, _, r = map(int, ln.split())
        node2rank[nid] = r

#  rank” ➜ spawn_schedule[rank][start_time].append([rows…])
spawn_schedule = defaultdict(lambda: defaultdict(list))

with open("/home/zz123/Dev/repast-sim/new_network_based/SMART/add_trip_purpose.csv") as fin:
    rdr = csv.DictReader(fin)
    by_uid = defaultdict(list)
    for row in rdr:
        by_uid[row["UID"]].append(row)

for uid, rows in by_uid.items():
    for row in rows:
        row["start_tick"] = int(row["start_tick"])
    first = rows[0].copy()
    r = node2rank[int(first["idx.or"])]
    t = int(first["start_tick"])
    if t <= stop_t:
        spawn_schedule[r][t].append(rows)

# in total number of ranks
for r, d in spawn_schedule.items():
    with open(f"./SMART/spawn_sched_rank{r}.pkl", "wb") as f:
        pickle.dump(dict(d), f)  # defaultdict -> dict
