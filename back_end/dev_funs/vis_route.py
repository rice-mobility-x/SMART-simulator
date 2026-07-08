import pandas as pd
import matplotlib.pyplot as plt

pd.set_option('display.max_columns', None)

target_data = pd.read_csv(r'../output/vehicle_log.csv')
trip_data = pd.read_csv(r'../output/trip_log.csv')

zone = 1

trip_data_z1 = trip_data[trip_data['zone'] == zone].copy()
trip_data_z1 = trip_data_z1[trip_data_z1['expired'] == 1]

trip_data_z1_agg = trip_data_z1.groupby('tick').agg({'expired': 'sum'}).reset_index()

target_data_z1 = target_data[target_data['vehicle_zone'] == zone]
vehicle_id_set = list(set(target_data_z1['vehicle_id']))

plt.figure(figsize=(14, 7), layout='constrained')
plt.rcParams.update({'font.size': 20})

plt.plot(trip_data_z1_agg['tick'], trip_data_z1_agg['expired'], lw=4, ls='--', c='k')

for v_id in vehicle_id_set:
    temp_pd = target_data_z1[target_data_z1['vehicle_id'] == v_id].copy()
    plt.plot(temp_pd['tick'], temp_pd['loading'], lw=4)

plt.show()
