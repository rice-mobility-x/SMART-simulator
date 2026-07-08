# generate_schedule.py

import os
import pandas as pd

def generate_bus_schedule(route_output_dir, interval=900, n_departures=48, output_csv="bus_schedule.csv"):
    schedules = []

    for fname in os.listdir(route_output_dir):
        if fname.startswith("route_info_") and fname.endswith(".csv"):
            route_name = fname[:-4]  
            for i in range(n_departures):
                timing = i * interval
                schedules.append((route_name, timing))

    df = pd.DataFrame(schedules, columns=["schedule", "timing"])
    df.to_csv(output_csv, index=False)
    print(f"✅  {output_csv} {len(df)} {len(df) // n_departures} ")

if __name__ == "__main__":
    generate_bus_schedule("route_outputs")
