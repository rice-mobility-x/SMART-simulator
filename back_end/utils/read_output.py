import json

import matplotlib.pyplot as plt
import pandas as pd
import yaml
import numpy as np
import os

try:
    from read_output_aux import estimate_r_coverage, haversine
    from ut_funs import save_progress
except ModuleNotFoundError:
    from utils.read_output_aux import estimate_r_coverage, haversine
    from utils.ut_funs import save_progress

def _np_default(o):
    """Convert NumPy scalar/array types to native Python types for JSON."""
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f'Object of type {o.__class__.__name__} is not JSON serializable')


emission_factor = 0.25 / 1000
fuel_cost_per_km = 0.15
labor_cost_per_min = 0.25

pd.set_option('display.max_columns', None)

trip_csv = pd.read_csv('./output/trip_log.csv')
vehicle_csv = pd.read_csv('./output/vehicle_log.csv')

with open("conf/sim_config.yaml", "r", encoding="utf-8") as file:
    config = dict(yaml.safe_load(file))

# zone_specific
zone_ids = set(trip_csv['zone'].values)

for zone in zone_ids:
    if zone == -1:
        continue

    temp_vehicle = vehicle_csv[vehicle_csv['vehicle_zone'] == zone].copy()

    v_l = temp_vehicle['loading'].values
    v_u = len(v_l[v_l > 1]) / len(v_l)

    temp_trip = trip_csv[trip_csv['zone'] == int(zone)].copy()

    temp_trip['label'] = temp_trip['modal'].apply(lambda x: 'A' if x in ['DRT', 'DRT_FT'] else 'B')

    drt_trip = temp_trip[temp_trip['modal'].isin(['DRT', 'DRT_FT'])]

    total_choice_drt_use = len(drt_trip)

    drt_trip = drt_trip[drt_trip['expired'] == 0]

    drt_trip["distance_m"] = haversine(drt_trip["o_lng"], drt_trip["o_lat"], drt_trip["d_lng"], drt_trip["d_lat"])
    drt_trip['direct_travel_time'] = drt_trip["distance_m"] / (int(config['car_speed']) * 0.44704) * 1.2
    drt_trip['actual_onboarding_time'] = drt_trip['total_travel_time'] - drt_trip['response_time'] - drt_trip[
        'pickup_time']
    drt_trip['time_detour'] = drt_trip['actual_onboarding_time'] / (1e-4 + drt_trip['direct_travel_time'])
    drt_trip["est_dist_m"] = drt_trip["distance_m"] * (drt_trip["total_travel_time"] / drt_trip["direct_travel_time"])
    drt_trip["co2_kg"] = drt_trip["est_dist_m"] * emission_factor
    drt_trip["est_dist_km"] = drt_trip["est_dist_m"] / 1000
    drt_trip["cost_dist"] = drt_trip["est_dist_km"] * fuel_cost_per_km
    drt_trip["cost_time"] = (drt_trip["total_travel_time"] / 60) * labor_cost_per_min
    drt_trip["cost_total"] = drt_trip["cost_dist"] + drt_trip["cost_time"]

    cover_r = estimate_r_coverage(temp_trip, [500], 100_000)['coverage'].values[0]

    temp_trip['time_hour'] = temp_trip['tick'] // 3600

    temp_hour_count = temp_trip.groupby('time_hour').agg({'tick': 'count'}).reset_index()
    time_hour_idx = temp_hour_count['time_hour']
    time_hour_count = temp_hour_count['tick']

    max_time_hour_idx = time_hour_idx[np.argmax(time_hour_count)]

    temp_trip_modal = temp_trip.groupby('modal').agg({'tick': 'count'}).reset_index()
    temp_trip_modal['tick'] = temp_trip_modal['tick'] / np.sum(temp_trip_modal['tick']) * 100

    temp_trip_modal_dict = dict(zip(temp_trip_modal['modal'], temp_trip_modal['tick']))
    if 'DRT' not in temp_trip_modal_dict.keys():
        temp_trip_modal_dict['DRT'] = 0

    zone_res = {"total_trips": len(temp_trip),
                "avg_waiting_time":
                    np.around((drt_trip['response_time'].mean() + drt_trip['pickup_time'].mean()) / 60,
                              1),
                'service_coverage': np.around(cover_r * 100, 1),
                'vehicle_utilization': np.around(v_u * 100, 1),
                'avg_detour_ratio': np.around(drt_trip['time_detour'].mean(), 1),
                'co2_reduction': np.around(drt_trip['co2_kg'].mean(), 1),
                'cost_efficiency': np.around(drt_trip['cost_total'].mean(), 1),
                'passenger_satisfaction': np.around(len(drt_trip) / (total_choice_drt_use * 100 + 1e-4), 1),
                'peak_demand_hour': rf'{6 + max_time_hour_idx}:00-{7 + max_time_hour_idx}:00',
                'modal_split': {
                    'private_car': np.around(temp_trip_modal_dict['PC'], 1),
                    'fixed_transit': np.around(temp_trip_modal_dict['FT'], 1),
                    'paratransit': np.around(temp_trip_modal_dict['DRT'], 1),
                    'walking': np.around(temp_trip_modal_dict['W'], 1),
                }}

    with open(config['runner_path'] + rf'/zone_{zone}.json', 'w') as outfile:
        outfile.write(json.dumps(zone_res, default=_np_default))

""" main result panel """

drt_temp = trip_csv[trip_csv['modal'].isin(['DRT', 'DRT_FT'])].copy()
drt_count = len(drt_temp)

drt_temp = drt_temp[drt_temp['expired'] == 0]
if drt_count > 0:
    on_time_rate = np.around((len(drt_temp[drt_temp['pickup_time'] <= 30 * 60]) / drt_count) * 100, 1)
else:
    on_time_rate = 0
res_time = np.around(drt_temp['response_time'].mean(), 1)
pickup_time = np.around(drt_temp['pickup_time'].mean() / 60, 1)

drt_temp['duration'] = drt_temp['total_travel_time'] - drt_temp['pickup_time'] - drt_temp['response_time']

drt_duration = np.around(drt_temp['duration'].mean() / 60, 1)

vehicle_csv['is_feeder'] = vehicle_csv['logging_file_name'].apply(lambda x: 1 if 'Vehicle' in x else 0)

feeder_csv = vehicle_csv[vehicle_csv['is_feeder'] == True]
bus_csv = vehicle_csv[vehicle_csv['is_feeder'] == False]

feeder_loading = feeder_csv['loading'].values
bus_loading = bus_csv['loading'].values
main_res = {
    "agency": {
        "reliability": {
            "drt_count": drt_count,
            "ontime_performance": on_time_rate,
            "response_time": res_time,
            "pickup_time": pickup_time,
            "drt_duration": drt_duration,
            "drt_revenue": len(drt_temp) * 2.5,
            'drt_expired': drt_count - len(drt_temp),
        },
    },
    "vehicle": {
        "drt_utilization": np.around(len(feeder_loading[feeder_loading > 1]) / len(feeder_loading) * 100, 1),
        "bus_utilization": np.around(len(bus_loading[bus_loading > 1]) / len(bus_loading) * 100, 1),
        "drt_load": np.around(feeder_csv['loading'].mean() - 1, 1),
        "bus_load": np.around(bus_csv['loading'].mean() - 1, 1),
        "drt_travel_distance": np.around(feeder_csv['acc_distance'].mean() / 1000, 1),
    },
    "community": {
        "total_trips": len(trip_csv),
        "trip_travel_time": np.around(trip_csv['total_travel_time'].mean() / 60, 1),
        "drt_service_rate": np.around(len(trip_csv[trip_csv['modal'] == 'DRT']) / len(trip_csv) * 100, 1),
        "ft_service_rate": np.around(len(trip_csv[trip_csv['modal'] == 'FT']) / len(trip_csv) * 100, 1),
        "drt_ft_service_rate": np.around(len(trip_csv[trip_csv['modal'] == 'DRT_FT']) / len(trip_csv) * 100, 1),
    },
}

with open(config['runner_path'] + rf'/main_res.json', 'w') as outfile:
    outfile.write(json.dumps(main_res, default=_np_default))

TIME_INTERVALS = 10 * 60
time_range = np.arange(0, np.max(vehicle_csv['tick']) // TIME_INTERVALS)

rel_df = pd.DataFrame()
rel_df['Hour'] = time_range

drt_related_trip = trip_csv[trip_csv['modal'].isin(['DRT', 'DRT_FT'])].copy()
drt_related_trip = drt_related_trip[drt_related_trip['expired'] == 0]

expired_drt = trip_csv[trip_csv['modal'].isin(['DRT', 'DRT_FT'])].copy()
expired_drt = expired_drt[expired_drt['expired'] == 1]

drt_related_trip['on_time'] = drt_related_trip['pickup_time'].apply(lambda x: 1 if x < 30 * 60 else 0)

drt_related_trip['time_ticks'] = drt_related_trip['tick'] // TIME_INTERVALS
expired_drt['time_ticks'] = expired_drt['tick'] // TIME_INTERVALS

drt_related_trip['duration'] = drt_related_trip['total_travel_time'] - drt_related_trip['response_time'] - \
                               drt_related_trip['pickup_time']

drt_agg = drt_related_trip.groupby(['time_ticks', 'zone']).agg({'tick': 'count',
                                                                'on_time': 'mean',
                                                                'response_time': 'mean',
                                                                'pickup_time': 'mean',
                                                                'duration': 'mean'}).reset_index()

expired_agg = expired_drt.groupby(['time_ticks', 'zone']).agg({'tick': 'count'}).reset_index()

zones = drt_agg["zone"].unique()

full_index = pd.MultiIndex.from_product([time_range, zones], names=["time_ticks", "zone"])
drt_agg_update = drt_agg.set_index(["time_ticks", "zone"]).reindex(full_index, fill_value=0).reset_index()
expired_agg_update = expired_agg.set_index(["time_ticks", "zone"]).reindex(full_index, fill_value=0).reset_index()

zone_counts = drt_agg_update.pivot(index="time_ticks", columns="zone", values="tick").fillna(0)
zone_expired_counts = expired_agg_update.pivot(index="time_ticks", columns="zone", values="tick").fillna(0)
zone_on_times = drt_agg_update.pivot(index="time_ticks", columns="zone", values="on_time").fillna(0)
zone_res_t = drt_agg_update.pivot(index="time_ticks", columns="zone", values="response_time").fillna(0)
zone_pickup_t = drt_agg_update.pivot(index="time_ticks", columns="zone", values="pickup_time").fillna(0)
zone_duration = drt_agg_update.pivot(index="time_ticks", columns="zone", values="duration").fillna(0)

rel_df['overall_drt_count'] = np.zeros(shape=len(time_range))
rel_df['overall_drt_expired'] = np.zeros(shape=len(time_range))
rel_df['overall_ontime_performance'] = np.zeros(shape=len(time_range))
rel_df['overall_response_time'] = np.zeros(shape=len(time_range))
rel_df['overall_pickup_time'] = np.zeros(shape=len(time_range))
rel_df['overall_drt_duration'] = np.zeros(shape=len(time_range))

for col in zone_counts.columns:
    rel_df[rf'zone_{col}_drt_count'] = zone_counts[col]
    rel_df[rf'zone_{col}_drt_expired'] = zone_expired_counts[col]
    rel_df[rf'zone_{col}_ontime_performance'] = zone_on_times[col]
    rel_df[rf'zone_{col}_response_time'] = zone_res_t[col] / 60
    rel_df[rf'zone_{col}_pickup_time'] = zone_pickup_t[col] / 60
    rel_df[rf'zone_{col}_drt_duration'] = zone_duration[col] / 60

    rel_df['overall_drt_count'] = rel_df['overall_drt_count'] + zone_counts[col]
    rel_df['overall_drt_expired'] = rel_df['overall_drt_expired'] + zone_expired_counts[col]
    rel_df['overall_ontime_performance'] = rel_df['overall_ontime_performance'] + zone_counts[col] * zone_on_times[col]
    rel_df['overall_response_time'] = rel_df['overall_response_time'] + zone_counts[col] * zone_res_t[col] / 60
    rel_df['overall_pickup_time'] = rel_df['overall_pickup_time'] + zone_counts[col] * zone_pickup_t[col] / 60
    rel_df['overall_drt_duration'] = rel_df['overall_drt_duration'] + zone_counts[col] * zone_duration[col] / 60

rel_df['overall_ontime_performance'] /= (rel_df['overall_drt_count'] + 1e-4)
rel_df['overall_response_time'] /= (rel_df['overall_drt_count'] + 1e-4)
rel_df['overall_pickup_time'] /= (rel_df['overall_drt_count'] + 1e-4)
rel_df['overall_drt_duration'] /= (rel_df['overall_drt_count'] + 1e-4)

rel_df.to_csv(config['runner_path'] + rf'/drt_agency.csv', index=False)


def build_dicts(df: pd.DataFrame,
                user_col="user_type",
                trip_col="trip_type",
                modal_col="modal"):
    """
    输入: pandas df (包含三列 user_type, trip_type, modal)
    输出: (human_to_purpose, purpose_to_modal)
        - human_to_purpose: user_type -> [Home, Work, Business, Shopping, Other]
        - purpose_to_modal: trip_type -> [Walk, Car, FT, DRT, FT+DRT]
    """
    trip_order = ["Home", "Work", "Business", "Shopping", "Other"]
    modal_order = ["Walking", "Private Car", "FT", "DRT", "FT+DRT"]

    # 1) user_type -> trip_type
    htp = pd.crosstab(df[user_col], df[trip_col])
    htp = htp.reindex(columns=trip_order, fill_value=0)

    human_to_purpose = {
        idx: row.tolist() for idx, row in htp.iterrows()
    }

    # 2) trip_type -> modal
    ptm = pd.crosstab(df[trip_col], df[modal_col])
    ptm = ptm.reindex(columns=modal_order, fill_value=0)
    ptm = ptm.reindex(index=trip_order, fill_value=0)

    purpose_to_modal = {
        idx: row.tolist() for idx, row in ptm.iterrows()
    }

    return human_to_purpose, purpose_to_modal


user_map = {
    0: "Transit-Dependent",
    1: "General",
    2: "Choice Rider",
    3: "Mobility-Constrained"
}

trip_map = {
    "W": "Work",
    'H': "Home",
    'B': 'Business',
    'S': 'Shopping',
    'O': 'Other'
}

modal_map = {
    'PC': 'Private Car',
    'DRT': 'DRT',
    'FT': 'FT',
    'DRT_FT': 'FT+DRT',
    'W': 'Walking'
}

trip_csv["user_type"] = trip_csv["user_type"].map(user_map)
trip_csv["trip_type"] = trip_csv["trip_type"].map(trip_map)
trip_csv["modal"] = trip_csv["modal"].map(modal_map)

u_to_t, t_to_m = build_dicts(trip_csv)

with open(os.path.join(config["runner_path"], "u_to_t.json"), "w", encoding="utf-8") as file:
    file.write(json.dumps(u_to_t, default=_np_default))

with open(os.path.join(config["runner_path"], "t_to_m.json"), "w", encoding="utf-8") as file:
    file.write(json.dumps(t_to_m, default=_np_default))

vehicle_df = pd.DataFrame()

vehicle_csv['is_feeder'] = vehicle_csv['logging_file_name'].apply(lambda x: 1 if 'Vehicle' in x else 0)
vehicle_csv['is_used'] = vehicle_csv['loading'].apply(lambda x: 1 if x > 1 else 0)

vehicle_csv['time_ticks'] = vehicle_csv['tick'] // TIME_INTERVALS

feeder_csv = vehicle_csv[vehicle_csv['is_feeder'] == True]
bus_csv = vehicle_csv[vehicle_csv['is_feeder'] == False]

overall_drt = feeder_csv.groupby('time_ticks').agg({'is_used': 'mean', 'loading': 'mean'}).reset_index()

vehicle_df['Hour'] = overall_drt['time_ticks']
vehicle_df['overall_drt_utilization'] = overall_drt['is_used']
vehicle_df['overall_drt_load'] = overall_drt['loading'] - 1

drt_uti_zone = feeder_csv.groupby(['time_ticks', 'vehicle_zone']).agg(
    {'is_used': 'mean', 'loading': 'mean'}).reset_index()
zone_drt_utis = drt_uti_zone.pivot(index="time_ticks", columns="vehicle_zone", values="is_used").fillna(0)
zone_drt_loading = drt_uti_zone.pivot(index="time_ticks", columns="vehicle_zone", values="loading").fillna(0)

for zol_col in zone_drt_utis.columns:
    vehicle_df[f'zone_{zol_col}_drt_utilization'] = zone_drt_utis[zol_col]
    vehicle_df[f'zone_{zol_col}_drt_load'] = zone_drt_loading[zol_col] - 1

bus_name = list(set(bus_csv['logging_file_name']))
bus_name_map = {}
for s_bus_name in bus_name:
    update_bus_name = s_bus_name.split(': ')[1]
    update_bus_name = update_bus_name.split('_')[0]
    update_bus_name = update_bus_name[:-11]
    bus_name_map[s_bus_name] = update_bus_name

bus_csv['logging_file_name'] = bus_csv['logging_file_name'].map(bus_name_map)

bus_agg = bus_csv.groupby('logging_file_name').agg({'total_served_passenger': 'max'}).reset_index()

route_map = {
    "18th Ave And 19th St Bessemer Pipe Shop‎→Central Station": "18th&19th Bessemer→Cen",
    "1st Ave & 19th St Bessemer→Central Station": "1st&19th Bessemer→Cen",
    "29th Ave S And 18th St S→Bjcc Sheraton Hotel Uptown District": "29th&18th S→Sheraton",
    "30th Avenue & 27th St→Central Station": "30th&27th→Cen",
    "30th St N And 41st Ct N→Central Station": "30th&41st→Cen",
    "43rd St & 43rd Place→Central Station": "43rd&43rd→Cen",
    "4th Ave & 18th St Bessemer→4th Ave N And 10th St": "4th&18th Bessemer→4th&10th",
    "4th Ave N And 10th St→Central Station": "4th&10th→Cen",
    "5th Ave & 18th St- Bessemer‎→Central Station": "5th&18th Bessemer→Cen",
    "7th Ave And Erie St‎→Central Station": "7th&Erie→Cen",
    "Amazon Powder Plant Road‎→Central Station": "PowderRd→Cen",
    "Ave E And 34th St (Ib)‎→Central Station": "AveE&34th→Cen",
    "Bjcc Sheraton Hotel Uptown District→29th Ave S And 18th St S": "Sheraton→29th&18th S",
    "Central Station‎→7th Ave And Erie St": "Cen→7th&Erie",
    "Central Station‎→Amazon Powder Plant Road": "Cen→PowderRd",
    "Central Station‎→Ave E And 34th St (Ib)": "Cen→AveE&34th",
    "Central Station‎→Walmart - Bessemer": "Cen→Wmt Bessemer",
    "Central Station‎→Wildwood Walmart": "Cen→Wmt Wildwood",
    "Central Station→30th Avenue & 27th St": "Cen→30th&27th",
    "Central Station→30th St N And 41st Ct N": "Cen→30th&41st",
    "Central Station→43rd St & 43rd Place": "Cen→43rd&43rd",
    "Central Station→4th Ave N And 10th St": "Cen→4th&10th",
    "Central Station→Columbiana Rd And Greensprings Hwy": "Cen→Colum&Hwy",
    "Central Station→Ensley Ave F & 18th St": "Cen→Ensley&18th",
    "Central Station→Galleria": "Cen→Galleria",
    "Central Station→Hwy 280 & Super Walmart": "Cen→Hwy280 Wmt",
    "Central Station→Hwy 31 And Old Columbiana Rd (Hoover Vil": "Cen→Hwy31 Colum",
    "Central Station→Jefferson State College": "Cen→JeffState",
    "Central Station→Tarrant City Shopping Center": "Cen→Tarrant ShopC",
    "Columbiana Rd And Greensprings Hwy→Central Station": "Colum&Hwy→Cen",
    "Crossplex Transit Center‎→Woodlawn Transit Center": "CrossplexTC→WoodlawnTC",
    "Crossplex Transit Center→Dollar Tree Aronov Ave": "CrossplexTC→DollarTree",
    "Dollar Tree Aronov Ave→Crossplex Transit Center": "DollarTree→CrossplexTC",
    "Eastwood Walmart→Woodlawn Transit Center": "Wmt Eastwood→WoodlawnTC",
    "Electra & Goldenpines→Goldwire St SW & 6th Ave SW": "Electra&Golden→Goldwire&6th",
    "Ensley Ave F & 18th St‎→Central Station": "Ensley&18th→Cen",
    "Galleria→Central Station": "Galleria→Cen",
    "Goldwire St SW & 6th Ave SW→Electra & Goldenpines": "Goldwire&6th→Electra&Golden",
    "Hwy 280 & Super Walmart→Central Station": "Hwy280 Wmt→Cen",
    "Hwy 31 And Old Columbiana Rd (Hoover Vil→Central Station": "Hwy31 Colum→Cen",
    "Jefferson State College→Central Station": "JeffState→Cen",
    "Tarrant City Shopping Center→Central Station": "Tarrant ShopC→Cen",
    "Walmart - Bessemer‎→Central Station": "Wmt Bessemer→Cen",
    "Wildwood Walmart‎→Central Station": "Wmt Wildwood→Cen",
    "Woodlawn Transit Center‎→Crossplex Transit Center": "WoodlawnTC→CrossplexTC",
    "Woodlawn Transit Center→Eastwood Walmart": "WoodlawnTC→Wmt Eastwood",
}

bus_agg.columns = ['bus_name', 'avg_served_per_vehicle']
bus_agg['bus_name'] = bus_agg['bus_name'].map(route_map)

bus_agg.to_csv(os.path.join(config['runner_path'], 'bus_agg.csv'), index=False)
vehicle_df.to_csv(os.path.join(config['runner_path'], 'vehicle_df.csv'), index=False)

if config['from_front']:
    progress_loc = os.path.join(config['runner_path'], 'progress.json')
    run_id = config['runner_path'].split('/')[-1]
    save_progress(progress_loc, run_id, 100, 0, 0)

    with open(os.path.join(config['runner_path'], 'result.json'), 'w', encoding='utf-8') as s_f:
        json.dump({
            "run_id": run_id,
            "status": "finished",
            "trajectories": 'none'
        }, s_f, ensure_ascii=False)
