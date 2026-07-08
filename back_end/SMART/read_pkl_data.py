import pickle
from collections import defaultdict

with open(f"./spawn_sched_rank{0}.pkl", "rb") as f:
    raw = pickle.load(f)

trip_schedule = defaultdict(list)

spawn_ticks = sorted(raw)  # [t0, t1, …]
spawn_payload = [raw[t] for t in spawn_ticks]

print(spawn_payload)
