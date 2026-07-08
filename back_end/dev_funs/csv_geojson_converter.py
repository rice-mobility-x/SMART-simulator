import glob
import json
import os
import pathlib

import pandas as pd
from copy import deepcopy

DEFAULT_LOAD = 50
# geojson_agentid_lst = [0 + DEFAULT_LOAD * i for i in range(0, 20)]
# geojson_agentid_lst.extend([1 + DEFAULT_LOAD * i for i in range(0, 20)])

# if we want to convert all possible agents
geojson_agentid_lst = [i for i in range(0, 100000)]
geojson_dict = {}

# write each agent's trajectory into corresponding geojson file
if not pathlib.Path.is_dir(pathlib.Path('./geojson_output')):
    os.mkdir('./geojson_output')
else:
    files = glob.glob('./geojson_output/*')
    for f in files:
        os.remove(f)

df = pd.read_csv('output/vehicle_log_combo.csv')
df = df.reset_index()
print('read csv complete')
for index, row in df.iterrows():
    agent_id = int(row['vehicle_id'])
    rank = int(row['rank'])
    if agent_id in geojson_agentid_lst:
        timestamp = int(round(row['ts'], 0))
        long = row['long']
        lat = row['lat']
        loading = int(row['loading'])
        total_served_passenger = int(row['total_served_passenger'])
        output_lst = [long, lat, loading, timestamp, total_served_passenger]
        if agent_id in geojson_dict:
            geojson_dict[agent_id]['coord'].append(output_lst)
        else:
            geojson_dict[agent_id] = {}
            geojson_dict[agent_id]['coord'] = [output_lst]
            geojson_dict[agent_id]['filename'] = row['logging_file_name']

print('read rows complete')

for agent_id in geojson_dict.keys():
    output_geojson_obj = {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "properties": {
            "vendor": "A",
            'routeId': geojson_dict[agent_id]['filename'],
        },
        "geometry": {
            "type": "LineString",
            "coordinates": geojson_dict[agent_id]['coord']}
    }]}
    file = open("./geojson_output/%s.geojson" % geojson_dict[agent_id]['filename'], "w")
    file.write(json.dumps(output_geojson_obj))
    file.close()
