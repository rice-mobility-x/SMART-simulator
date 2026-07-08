from flask import Flask, jsonify
import dash
from dash import dcc, html
from dash import Input, Output, State, ALL, ctx
import plotly.graph_objects as go
import subprocess
import json
import pandas as pd
import os
import yaml
import time
import argparse
from datetime import datetime
from pathlib import Path
from dash import no_update
from components.results_panels import create_results_panels
from components.busline import generate_trajectories
import plotly.express as px

import dash_leaflet as dl

# ===============================================================
# Path and Tools
# ===============================================================

SIMULATION_PASSWORD = "mobi_x321123"

RUNS_DIR = Path("runs")
RUNS_DIR.mkdir(exist_ok=True)

PALETTE = [
    '#FF6B6B', '#4DD0E1', '#FFD166', '#6CBF77', '#A29BFE',
    '#FFA600', '#00BFA6', '#F06595', '#8287FF', '#F4A261']

ZOOM_LEVEL = 13


def run_dir(run_id: str) -> Path:
    p = RUNS_DIR / run_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def progress_path(run_id: str) -> Path:
    return run_dir(run_id) / "progress.json"


def result_path(run_id: str) -> Path:
    return run_dir(run_id) / "result.json"


def read_json(path: Path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def format_eta(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:d}:{s:02d}"


def haversine_m(lat1, lon1, lat2, lon2):
    R = 6371000.0
    import math as _m
    dlat = _m.radians(lat2 - lat1)
    dlon = _m.radians(lon2 - lon1)
    a = _m.sin(dlat / 2) ** 2 + _m.cos(_m.radians(lat1)) * _m.cos(_m.radians(lat2)) * _m.sin(dlon / 2) ** 2
    c = 2 * _m.asin(_m.sqrt(a))
    return R * c


def load_existing_runs():
    """扫描runs文件夹,加载所有已完成的实验"""
    if not RUNS_DIR.exists():
        return {'active': None, 'runs': [], 'counter': 0}

    runs = []
    counter = 0

    for run_dir_path in sorted(RUNS_DIR.iterdir()):
        if not run_dir_path.is_dir():
            continue

        run_id = run_dir_path.name
        result_file = result_path(run_id)

        if not result_file.exists():
            continue

        result_data = read_json(result_file)
        if not result_data or result_data.get('status') != 'finished':
            continue

        config_file = run_dir_path / "config.json"
        config = read_json(config_file) or {}

        try:
            timestamp = run_id.split('-', 1)[1] if '-' in run_id else run_id
            label = f"Run {timestamp}"
        except:
            label = run_id

        run = {
            'id': f'run-{counter + 1}',
            'label': label,
            'thread_num': config.get('process_num', 20),
            'params': config,
            'trajectories': result_data.get('trajectories', []),
            'stats': {'time': timestamp.replace('-', ':') if '-' in timestamp else 'Unknown'},
            'status': 'done',
            'progress': 100,
            'eta_seconds': 0,
            'run_id': run_id,
            'polygons': config.get('polygons', {}).get('polygons', [])
        }

        runs.append(run)
        counter += 1

    print(f"✅ Loaded {len(runs)} existing runs from {RUNS_DIR}")

    return {
        'active': None,
        'runs': runs,
        'counter': counter
    }


# ===============================================================
# Flask Application and Backend API
# ===============================================================
app = Flask(__name__)


@app.route('/')
def index():
    # Redirect to dashboard directly
    from flask import redirect
    return redirect('/dashboard/')


@app.route('/progress/<run_id>')
def get_progress(run_id):
    pj = read_json(progress_path(run_id))
    if not pj:
        return jsonify({"run_id": run_id, "status": "unknown"}), 404
    return jsonify({
        "run_id": run_id,
        "status": pj.get("status", "running"),
        "progress": pj.get("progress", 0),
        "eta_seconds": pj.get("eta_seconds", None),
        "updated_at": pj.get("updated_at", None)})


# ===============================================================
# Dash Application
# ===============================================================
dash_app = dash.Dash(
    __name__,
    server=app,
    url_base_pathname="/dashboard/",
    suppress_callback_exceptions=True)

STATIC_TRAJECTORIES = []


def load_static_trajectories():
    """Load trajectories once at application startup"""
    global STATIC_TRAJECTORIES
    print("🚀 Loading static trajectories...")
    STATIC_TRAJECTORIES = generate_trajectories()
    print(f"✅ Loaded {len(STATIC_TRAJECTORIES)} static trajectories")


# ------------------ Utility Functions ------------------
def empty_fig():
    fig = go.Figure()
    fig.update_layout(
        xaxis={'visible': False},
        yaxis={'visible': False},
        annotations=[{'text': 'No data available', 'showarrow': False, 'font': {'color': '#888'}}],
        paper_bgcolor='rgba(0,0,0,0)',
        plot_bgcolor='rgba(0,0,0,0)',
        margin=dict(l=10, r=10, t=10, b=10)
    )
    return fig


load_static_trajectories()


def base_map_leaflet():
    return dl.Map(
        id="map-leaflet",
        style={'width': '100%', 'height': '100%'},
        center=[33.5200, -86.80341],
        zoom=ZOOM_LEVEL,
        children=[
            dl.TileLayer(
                url='https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png',
                attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>'
            )
        ]
    )


def build_map_leaflet(trajectories, selected_values, preserve_viewport=True, uirevision_key=None, viewport=None):
    if not trajectories:
        center = [33.5200, -86.80341]
        zoom = ZOOM_LEVEL
    else:
        selected_set = set(selected_values or [])
        all_lat, all_lon = [], []

        children = [dl.TileLayer()]

        for i, traj in enumerate(trajectories):
            if not traj:
                continue
            name = f'B{i + 1}'
            df = pd.DataFrame(traj, columns=['lat', 'lon'])
            all_lat.extend(df.lat.tolist())
            all_lon.extend(df.lon.tolist())
            color = PALETTE[i % len(PALETTE)]
            highlight = name in selected_set
            weight = 10 if highlight else 5
            opacity = 1.0 if highlight else 0.55

            # 轨迹线
            positions = [[row['lat'], row['lon']] for _, row in df.iterrows()]
            children.append(
                dl.Polyline(
                    positions=positions,
                    color=color,
                    weight=weight,
                    opacity=opacity,
                    children=[
                        dl.Tooltip(f'{name} - Trajectory')
                    ]
                )
            )

            # 起点标记
            children.append(
                dl.CircleMarker(
                    center=[df.lat.iloc[0], df.lon.iloc[0]],
                    radius=7 if highlight else 5,
                    color=color,
                    fillOpacity=opacity,
                    children=[dl.Tooltip(f'{name} Start')]
                )
            )

            # 终点标记
            children.append(
                dl.CircleMarker(
                    center=[df.lat.iloc[-1], df.lon.iloc[-1]],
                    radius=11 if highlight else 8,
                    color=color,
                    fillOpacity=opacity,
                    children=[dl.Tooltip(f'{name} End')]
                )
            )

        if all_lat:
            center = [sum(all_lat) / len(all_lat), sum(all_lon) / len(all_lon)]
            zoom = ZOOM_LEVEL
        else:
            center = [33.5200, -86.80341]
            zoom = ZOOM_LEVEL

    # 使用viewport参数设置中心和缩放
    if viewport and viewport.get('center') and viewport.get('zoom') is not None:
        center = [viewport['center']['lat'], viewport['center']['lon']]
        zoom = viewport['zoom']

    return dl.Map(
        id="map-leaflet",
        style={'width': '100%', 'height': '100%'},
        center=center,
        zoom=zoom,
        children=children or [dl.TileLayer()]
    )


def add_polygons_to_leaflet(map_children, polygons):
    if not polygons:
        return map_children

    for i, p in enumerate(polygons):
        pts = p.get('points', [])
        if not pts:
            continue

        positions = [[pt['lat'], pt['lon']] for pt in pts]
        color = p.get('color', '#FF6B6B')
        name = p.get('name') or p.get('id')
        closed = p.get('closed', False)

        if len(pts) >= 3 and closed:
            # 多边形
            map_children.append(
                dl.Polygon(
                    positions=[positions],  # 注意这里需要嵌套数组
                    color=color,
                    weight=3,
                    fillOpacity=0.25,
                    id={'type': 'polygon', 'id': p['id']},
                    children=[dl.Tooltip(f'{name} - Click to view analysis')]
                )
            )
        else:
            # 绘制中的线条
            if len(positions) > 1:
                map_children.append(
                    dl.Polyline(
                        positions=positions,
                        color=color,
                        weight=2,
                        children=[dl.Tooltip(f'{name} (Drawing)')]
                    )
                )

            # 点标记
            for idx, pos in enumerate(positions):
                map_children.append(
                    dl.CircleMarker(
                        center=pos,
                        radius=7,
                        color=color,
                        children=[dl.Tooltip(f'{name} Point{idx + 1}')]
                    )
                )

    return map_children


def read_zone_result(polygon_id, polygon_name, run_id=None):
    """读取区域结果,支持历史实验"""

    # 确定结果路径 - 根据run_id动态选择
    if run_id:
        # 历史实验或当前实验: 使用runs文件夹下的对应路径
        runner_path = str(run_dir(run_id))
    else:
        # 没有run_id时使用yaml配置(这种情况理论上不应该发生)
        with open("../back_end/conf/sim_config.yaml", "r", encoding="utf-8") as file:
            config = dict(yaml.safe_load(file))
        runner_path = config['runner_path']

    zone_id = int(polygon_id.split('-')[1])

    with open(os.path.join(runner_path, f'zone_{zone_id}.json'), 'r', encoding="utf-8") as file:
        zone_result = json.load(file)

    zone_result['zone_name'] = polygon_name
    zone_result['zone_id'] = polygon_id

    return zone_result


def build_polygon_info_content(polygon_results):
    if not polygon_results:
        return 'Click on an operating zone to view simulation results'

    modal_split = polygon_results['modal_split']

    return html.Div([
        html.Div(className='polygon-result-header', children=[
            html.H4(f"Zone: {polygon_results['zone_name']}", className='zone-name'),
            html.Span(f"ID: {polygon_results['zone_id']}", className='zone-id')
        ]),

        html.Div(className='polygon-metrics-grid', children=[
            html.Div(className='metric-item', children=[
                html.Div('Total Trips', className='metric-label'),
                html.Div(f"{polygon_results['total_trips']}", className='metric-value primary')
            ]),
            html.Div(className='metric-item', children=[
                html.Div('Avg Waiting (min)', className='metric-label'),
                html.Div(f"{polygon_results['avg_waiting_time']}", className='metric-value')
            ]),
            html.Div(className='metric-item', children=[
                html.Div('Service Coverage (%)', className='metric-label'),
                html.Div(f"{polygon_results['service_coverage']}", className='metric-value success')
            ]),
            html.Div(className='metric-item', children=[
                html.Div('Vehicle Utilization (%)', className='metric-label'),
                html.Div(f"{polygon_results['vehicle_utilization']}", className='metric-value')
            ]),

            html.Div(className='metric-item', children=[
                html.Div('Peak Demand Hour', className='metric-label'),
                html.Div(f"{polygon_results['peak_demand_hour']}", className='metric-value info')
            ]),
            html.Div(className='metric-item', children=[
                html.Div('Avg Detour Ratio', className='metric-label'),
                html.Div(f"{polygon_results['avg_detour_ratio']}", className='metric-value')
            ]),
            html.Div(className='metric-item', children=[
                html.Div('CO₂ Reduction (%)', className='metric-label'),
                html.Div(f"{polygon_results['co2_reduction']}", className='metric-value success')
            ]),
            html.Div(className='metric-item', children=[
                html.Div('Cost Efficiency', className='metric-label'),
                html.Div(f"${polygon_results['cost_efficiency']}", className='metric-value')
            ])
        ]),

        html.Div(className='modal-split-section', children=[
            html.H5('Modal Split Distribution', className='section-subtitle'),
            html.Div(className='modal-split-bars', children=[
                html.Div(className='modal-bar', children=[
                    html.Div('Private Car', className='modal-label'),
                    html.Div(className='modal-progress', children=[
                        html.Div(className='modal-fill private',
                                 style={'width': f"{modal_split['private_car']}%"}),
                        html.Span(f"{modal_split['private_car']}%", className='modal-percent')
                    ])
                ]),
                html.Div(className='modal-bar', children=[
                    html.Div('Fixed Transit', className='modal-label'),
                    html.Div(className='modal-progress', children=[
                        html.Div(className='modal-fill transit',
                                 style={'width': f"{modal_split['fixed_transit']}%"}),
                        html.Span(f"{modal_split['fixed_transit']}%", className='modal-percent')
                    ])
                ]),
                html.Div(className='modal-bar', children=[
                    html.Div('DRT', className='modal-label'),
                    html.Div(className='modal-progress', children=[
                        html.Div(className='modal-fill para',
                                 style={'width': f"{modal_split['paratransit']}%"}),
                        html.Span(f"{modal_split['paratransit']}%", className='modal-percent')
                    ])
                ]),
                html.Div(className='modal-bar', children=[
                    html.Div('Walking', className='modal-label'),
                    html.Div(className='modal-progress', children=[
                        html.Div(className='modal-fill walk',
                                 style={'width': f"{modal_split['walking']}%"}),
                        html.Span(f"{modal_split['walking']}%", className='modal-percent')
                    ])
                ])
            ])
        ]),

        html.Div(className='polygon-footer', children=[
            html.Div([
                html.Span('Passenger Satisfaction: ', className='footer-label'),
                html.Span(f"{polygon_results['passenger_satisfaction']}%", className='footer-value')
            ])
        ])
    ])


def create_new_run_shell(thread_num, params=None):
    stats = {'time': datetime.now().strftime('%H:%M:%S')}

    return {
        'id': None,
        'label': f'Run {datetime.now().strftime("%H%M%S")}',
        'thread_num': thread_num,
        'params': params or {},
        'trajectories': None,  # No trajectories while running
        'stats': stats,
        'status': 'running',
        'progress': 0,
        'eta_seconds': None,
        'run_id': None
    }


# ===============================================================
# Layout: Left Navigation + Right Main Area
# ===============================================================

dash_app.layout = html.Div(className='app-container', children=[
    html.Div(className='sidebar', children=[
        html.Div(className='logo', children='SMART Simulator'),
        html.Div(id='nav-list', className='run-tabs-container',
                 children=[html.Div('No runs available, click "Start Simulation" to create', className='no-runs-hint')])
    ]),
    html.Div(className='main-area', children=[
        html.Div(className='content', style={"minHeight": 0}, children=[
            html.Div(className='left-col', style={"minHeight": 0}, children=[
                html.Div(className='map-panel card', children=[
                    dcc.Loading(type='circle', color='#4dd0e1', className='map-loading',
                                children=html.Div(id='map', className='full-graph',
                                                  style={"height": "100%", "width": "100%"},
                                                  children=[
                                                      dl.Map(
                                                          id="map-leaflet",
                                                          style={'width': '100%', 'height': '100%'},
                                                          center=[33.5200, -86.80341],
                                                          zoom=ZOOM_LEVEL,
                                                          children=[
                                                              dl.TileLayer(
                                                                  url='https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png',
                                                                  attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>'
                                                              )
                                                          ]
                                                      )
                                                  ]))
                ]),
                html.Div(id='polygon-info-panel', className='polygon-info-panel card', children=[
                    html.Div(className='polygon-info-title', children='Operating Zone Analysis'),
                    html.Div(id='polygon-info-content', className='polygon-info-content',
                             children='Click on an operating zone to view simulation results')
                ]),

                # Parameter page visible; results page hidden
                html.Div(id='polygon-panel', className='polygon-panel card', children=[
                    html.Div(className='section-title', children='Operating Zone'),
                    html.Div(className='polygon-tools', children=[
                        html.Button('Create', id='btn-new-poly', n_clicks=0, className='secondary-btn'),
                        html.Button('Finish', id='btn-finish-poly', n_clicks=0, className='secondary-btn'),
                        html.Button('Undo', id='btn-undo-point', n_clicks=0, className='secondary-btn'),
                        html.Button('Delete', id='btn-delete-poly', n_clicks=0, className='danger-btn'),
                        html.Button('Clear', id='btn-clear-polys', n_clicks=0, className='danger-btn'),
                        dcc.Dropdown(id='poly-select', placeholder='Select Operating Zone', options=[], value=None,
                                     className='poly-select', clearable=True)
                    ]),
                    html.Div(id='poly-attr-form', className='poly-attr-form')
                ]),
            ]),

            html.Div(id='right-panels', className='right-panels', style={"minHeight": 0}, children=[
                # Replace the param-card section in your app.py with this enhanced version:
                html.Div(id='param-card', className='card param-card-enhanced', children=[

                    # Basic Parameters Section
                    html.Div(className='form-section-enhanced', children=[
                        html.Div(className='form-section-title-enhanced', children=[
                            html.Span('Simulator Parameters')
                        ]),
                        html.Div(className='form-grid-enhanced two-col', children=[
                            html.Div(className='form-row-enhanced', children=[
                                html.Label('Number of Threads', className='form-label-enhanced'),
                                html.Div(className='input-wrapper', children=[
                                    dcc.Input(
                                        id='process_num',
                                        type='number',
                                        min=2,
                                        max=40,
                                        value=20,
                                        placeholder='2-40',
                                        className='form-input-enhanced'
                                    )
                                ]),
                                html.Small('Select between 2-40 threads for simulation', className='form-helper-text')
                            ]),
                            html.Div(className='form-row-enhanced', children=[
                                html.Label('Simulation Duration', className='form-label-enhanced'),
                                html.Div(className='input-wrapper', children=[
                                    dcc.Input(
                                        id='sim_duration',
                                        type='number',
                                        min=1,
                                        max=24,
                                        value=12,
                                        placeholder='1-24',
                                        className='form-input-enhanced'
                                    )
                                ]),
                                html.Small('Simulation hours (hours)', className='form-helper-text')
                            ])
                        ]),

                        # Advanced Configuration Section (Collapsible)
                        html.Div(className='advanced-config-section', children=[
                            html.Div(
                                id='advanced-toggle',
                                className='advanced-toggle',
                                n_clicks=0,
                                children=[
                                    html.Span('Cross-threads Communication', className='advanced-toggle-text'),
                                    html.Span('▼', id='advanced-arrow', className='advanced-arrow collapsed')
                                ]
                            ),
                            html.Div(
                                id='advanced-content',
                                className='advanced-content collapsed',
                                children=[
                                    html.Div(className='form-grid-enhanced three-col', children=[
                                        html.Div(className='form-row-enhanced', children=[
                                            html.Label('Human Update', className='form-label-enhanced'),
                                            html.Div(className='input-wrapper', children=[
                                                dcc.Input(
                                                    id='walking_op_frq',
                                                    type='number',
                                                    min=1,
                                                    max=300,
                                                    step=1,
                                                    value=30,
                                                    placeholder='30',
                                                    className='form-input-enhanced'
                                                )
                                            ]),
                                            html.Small('Human state update frequency (sec)',
                                                       className='form-helper-text')
                                        ]),
                                        html.Div(className='form-row-enhanced', children=[
                                            html.Label('Global Dispatch', className='form-label-enhanced'),
                                            html.Div(className='input-wrapper', children=[
                                                dcc.Input(
                                                    id='drt_dispatch_op_frq',
                                                    type='number',
                                                    min=1,
                                                    max=300,
                                                    value=30,
                                                    placeholder='30',
                                                    className='form-input-enhanced'
                                                )
                                            ]),
                                            html.Small('Feeder dispatch frequency (sec)', className='form-helper-text')
                                        ]),
                                        html.Div(className='form-row-enhanced', children=[
                                            html.Label('Dynamic Impedance', className='form-label-enhanced'),
                                            html.Div(className='input-wrapper', children=[
                                                dcc.Input(
                                                    id='dynamic_graph',
                                                    type='number',
                                                    min=10,
                                                    max=300,
                                                    value=60,
                                                    placeholder='60',
                                                    className='form-input-enhanced'
                                                )
                                            ]),
                                            html.Small('Road congestion update frequency (sec)',
                                                       className='form-helper-text')
                                        ])
                                    ])
                                ]
                            )
                        ])
                    ]),

                    html.Div(className='form-section-enhanced', children=[
                        html.Div(className='form-section-title-enhanced', children=[
                            html.Span('Scenario Parameters')
                        ]),
                        html.Div(className='form-grid-enhanced', children=[
                            html.Div(className='form-grid-enhanced three-col', children=[
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Waiting Time', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='maximum_waiting_time',
                                            type='number',
                                            min=1,
                                            max=30,
                                            value=10,
                                            placeholder='1-30',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Maximum matching time (min)',
                                               className='form-helper-text')
                                ]),
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Maximum Detour', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='max_detour',
                                            type='number',
                                            min=1,
                                            max=10,
                                            value=2,
                                            placeholder='1-10',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Maximum detour ratio', className='form-helper-text')
                                ]),
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Walking Threshold', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='walking_threshold',
                                            type='number',
                                            min=15,
                                            max=120,
                                            value=45,
                                            placeholder='15-120',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Maximum walking time (min)', className='form-helper-text')
                                ])
                            ]),
                            html.Div(className='form-grid-enhanced three-col', children=[
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Walking Speed', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='walking_spd',
                                            type='number',
                                            min=2,
                                            max=5,
                                            value=3,
                                            placeholder='2-5',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Walking Speed (mile/h)', className='form-helper-text')
                                ]),
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Vehicle Speed', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='vehicle_spd',
                                            type='number',
                                            min=10,
                                            max=60,
                                            value=45,
                                            placeholder='10-60',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Vehicle initial speed (mile/h)', className='form-helper-text')
                                ]),
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Transit Speed', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='transit_spd',
                                            type='number',
                                            min=10,
                                            max=60,
                                            value=30,
                                            placeholder='10-60',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Transit initial speed (mile/h)', className='form-helper-text')
                                ])
                            ]),

                            html.Div(className='form-grid-enhanced three-col', children=[
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Feeder Capacity', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='feeder_capacity',
                                            type='number',
                                            min=1,
                                            max=10,
                                            value=5,
                                            placeholder='1-10',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Feeder vehicle capacity', className='form-helper-text')
                                ]),
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Transit Capacity', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='transit_capacity',
                                            type='number',
                                            min=5,
                                            max=50,
                                            value=30,
                                            placeholder='5-50',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Fixed transit capacity', className='form-helper-text')
                                ]),
                                html.Div(className='form-row-enhanced', children=[
                                    html.Label('Near Transit Stop', className='form-label-enhanced'),
                                    html.Div(className='input-wrapper', children=[
                                        dcc.Input(
                                            id='transit_stop',
                                            type='number',
                                            min=1,
                                            max=30,
                                            value=5,
                                            placeholder='1-30',
                                            className='form-input-enhanced'
                                        )
                                    ]),
                                    html.Small('Number of nearby stops allowed', className='form-helper-text')
                                ])
                            ]),
                        ]),
                        html.Div(className='form-row-enhanced', style={'margin-top': '8px'}, children=[
                            html.Label('Human Modal Choice', className='form-label-enhanced'),
                            html.Div(className='checkbox-group-enhanced', children=[
                                dcc.Checklist(
                                    id='choice_multi',
                                    options=[
                                        {'label': 'Private Car', 'value': 'A'},
                                        {'label': 'Fixed Transit', 'value': 'B'},
                                        {'label': 'DRT', 'value': 'C'},
                                        {'label': 'Walking', 'value': 'D'}
                                    ],
                                    value=['A', 'B', 'C', 'D'],
                                    className='checkbox-items-enhanced',
                                    labelClassName='checkbox-option-enhanced',
                                    inputClassName='checkbox-input'
                                )
                            ])
                        ])
                    ]),

                    # Algorithm Parameters Section
                    html.Div(className='form-section-enhanced', children=[
                        html.Div(className='form-section-title-enhanced', children=[
                            html.Span('Dispatcher Policy')
                        ]),
                        html.Div(className='form-grid-enhanced two-col', children=[  # 添加 two-col 类
                            html.Div(className='form-row-enhanced', children=[
                                html.Label('Feeder Dispatcher Algorithm', className='form-label-enhanced'),
                                html.Div(className='radio-group-enhanced', children=[
                                    dcc.RadioItems(
                                        id='dispatch_policy',
                                        options=[
                                            {'label': 'Standalone', 'value': 'A'},
                                            {'label': 'FT Integrated', 'value': 'B'},
                                        ],
                                        value='A',
                                        className='radio-items-enhanced',
                                        labelClassName='radio-option-enhanced',
                                        inputClassName='radio-input'
                                    )
                                ])
                            ]),
                            # Cross-region Service 复选框 - 现在在右边
                            html.Div(className='form-row-enhanced', children=[
                                html.Label('Cross-region Service', className='form-label-enhanced'),
                                html.Div(className='checkbox-group-enhanced', children=[
                                    dcc.Checklist(
                                        id='cross_region_service',
                                        options=[{'label': 'Enable', 'value': 'enabled'}],
                                        value=[],
                                        className='checkbox-items-enhanced',
                                        labelClassName='checkbox-option-enhanced',
                                        inputClassName='checkbox-input'
                                    )
                                ]),
                                html.Small('Allow vehicles to serve across different operating zones',
                                           className='form-helper-text')
                            ])
                        ])
                    ]),

                    # 在 Form Actions 之前添加
                    html.Div(className='form-section-enhanced', children=[
                        html.Div(className='form-section-title-enhanced', children=[
                            html.Span('Security Verification')
                        ]),
                        html.Div(className='form-grid-enhanced', children=[
                            html.Div(className='form-row-enhanced', children=[
                                html.Label('Password', className='form-label-enhanced'),
                                html.Div(className='input-wrapper', children=[
                                    dcc.Input(
                                        id='simulation-password',
                                        type='password',
                                        placeholder='Enter password to start simulation',
                                        className='form-input-enhanced'
                                    )
                                ]),
                                html.Small('Password required to start simulation', className='form-helper-text'),
                                html.Div(id='password-error', className='password-error-message',
                                         style={'color': '#ef4444', 'margin-top': '8px', 'display': 'none'})
                            ])
                        ])
                    ]),

                    # Form Actions
                    html.Div(className='form-actions-enhanced', children=[
                        html.Button('Start Simulation', id='start-button', n_clicks=0, className='primary-btn-enhanced')
                    ])
                ]),

                # Results page card collection
                create_results_panels(empty_fig)
            ])
        ])
    ]),
    # Fixed for dash-dcc 3.2.0 compatibility
    dcc.Store(id='polygons-store', data={"polygons": [], "current": None, "selected": None},
              storage_type='session'),

    dcc.Store(
        id='runs-store',
        data=load_existing_runs(),
        storage_type='session'
    ),

    dcc.Store(
        id='viewport-store',
        data={'center': {'lat': 33.5200, 'lon': -86.80341}, 'zoom': ZOOM_LEVEL},
        storage_type='session'),

    dcc.Store(id='selected-polygon-store', data=None, storage_type='session'),

    # New: poll progress/results every second
    dcc.Interval(id='progress-timer', interval=10000, n_intervals=0, disabled=True)
])


# ===============================================================
# Callback: Start Simulation (Asynchronous)
# ===============================================================
@dash_app.callback(
    Output('runs-store', 'data', allow_duplicate=True),
    Output('password-error', 'children'),
    Output('password-error', 'style'),
    Output('simulation-password', 'value'),  # 清空密码框
    Input('start-button', 'n_clicks'),
    State('simulation-password', 'value'),  # 添加密码状态
    State('process_num', 'value'),
    State('sim_duration', 'value'),
    State('maximum_waiting_time', 'value'),
    State('max_detour', 'value'),
    State('dispatch_policy', 'value'),
    State('choice_multi', 'value'),
    State('walking_op_frq', 'value'),
    State('drt_dispatch_op_frq', 'value'),
    State('dynamic_graph', 'value'),
    State('cross_region_service', 'value'),
    State('runs-store', 'data'),
    State('polygons-store', 'data'),
    State('walking_threshold', 'value'),
    State('walking_spd', 'value'),
    State('vehicle_spd', 'value'),
    State('transit_spd', 'value'),
    State('feeder_capacity', 'value'),
    State('transit_capacity', 'value'),
    State('transit_stop', 'value'),
    prevent_initial_call=True)
def add_new_run(n_clicks, password, process_num, sim_duration, maximum_waiting_time, max_detour,
                dispatch_policy, choice_multi, walking_op_frq, drt_dispatch_op_frq, dynamic_graph,
                cross_region_service, store, poly_store, walking_threshold, walking_spd,
                vehicle_spd, transit_spd, feeder_capacity, transit_capacity, transit_stop):
    if not n_clicks:
        return store, '', {'display': 'none'}, ''

    if not password or password != SIMULATION_PASSWORD:
        error_msg = 'Incorrect password. Please enter the correct password to start simulation.'
        error_style = {'color': '#ef4444', 'margin-top': '8px', 'display': 'block', 'font-weight': '500'}
        return store, error_msg, error_style, ''

    # Call asynchronous start API (directly using subprocess.Popen for consistency)
    run_id = f"run-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    p_path = str(progress_path(run_id))

    # processing bar
    with open(p_path, "w", encoding="utf-8") as f:
        json.dump({
            "run_id": run_id,
            "status": "running",
            "progress": 0,
            "eta_seconds": int(sim_duration or 60),
            "started_at": int(time.time()),
            "updated_at": int(time.time())
        }, f, ensure_ascii=False)

    # config file
    config_file = run_dir(run_id) / "config.json"
    with open(config_file, 'w') as f:
        json.dump({
            'process_num': process_num,
            'stop.at': sim_duration * 3600,
            'maximum_waiting_time': maximum_waiting_time * 60,
            'max_detour': max_detour,
            'dispatch_policy': dispatch_policy,
            'choice_multi': choice_multi,
            'walking_op_frq': walking_op_frq,
            'drt_dispatch_op_frq': drt_dispatch_op_frq,
            'dynamic_graph_frq': dynamic_graph,
            'cross_region_service': cross_region_service,
            'run_id': run_id,
            'progress_file': p_path,
            'polygons': poly_store,
            'walk_threshold': walking_threshold,
            'walk_spd': walking_spd,
            'car_speed': vehicle_spd,
            'transit_spd': transit_spd,
            'feeder_capacity': feeder_capacity,
            'transit_capacity': transit_capacity,
            'number_of_near_bus_stop': transit_stop,
        }, f)

    if front_stand_alone:
        import sys
        r_path = str(result_path(run_id))
        cmd = [
            sys.executable, "f_sim.py",
            "--num", str(10),
            "--run_id", run_id,
            "--progress_file", p_path,
            "--result_file", r_path,
            "--duration", str(int(sim_duration or 60))
        ]
        subprocess.Popen(cmd,
                         #  stdout=subprocess.DEVNULL,
                         #  stderr=subprocess.DEVNULL
                         )

    else:
        backend_script = Path(__file__).parent / "run.sh"
        backend_script = backend_script.resolve()

        if not backend_script.exists():
            print(f"Error: Backend script not found at {backend_script}")
            return store

        backend_dir = Path(__file__).parent
        backend_script = (backend_dir / "run.sh").resolve()

        env = os.environ.copy()
        env["RUNNER_CALLER_NAME"] = "front_end"

        cmd = [
            "conda", "run", "-n", "repast",
            "bash", str(backend_script)
        ]

        subprocess.Popen(
            cmd,
            cwd=str(backend_dir),
            env=env,
            # stdout=subprocess.DEVNULL,
            # stderr=subprocess.DEVNULL,
        )

    new_run = create_new_run_shell(process_num)
    new_run['polygons'] = (poly_store or {}).get('polygons', [])
    counter = store.get('counter', 0) + 1
    new_run['id'] = f'run-{counter}'
    new_run['run_id'] = run_id
    runs = store.get('runs', [])
    runs.append(new_run)
    store['runs'] = runs
    store['counter'] = counter
    store['active'] = new_run['id']  # Automatically switch to "results page" (will show running placeholder)

    return store, '', {'display': 'none'}, ''


def read_results_for_run(run_id=None):

    # 确定结果路径
    if run_id:
        # 历史实验:使用runs文件夹下的路径
        runner_path = str(run_dir(run_id))
    else:
        # 新实验:使用yaml配置的路径
        with open("../back_end/conf/sim_config.yaml", "r", encoding="utf-8") as file:
            config = dict(yaml.safe_load(file))
        runner_path = config['runner_path']

    # 读取主结果
    with open(os.path.join(runner_path, 'main_res.json'), 'r', encoding="utf-8") as file:
        main_res = json.load(file)

    # 读取agency数据
    rel_df = pd.read_csv(os.path.join(runner_path, 'drt_agency.csv'))

    # 构建默认reliability图表
    selected_metric = 'drt_count'
    selected_cols = [c for c in rel_df.columns.tolist() if selected_metric in c]
    selected_cols = ['Hour'] + selected_cols
    s_df = rel_df[selected_cols]
    updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]
    s_df.columns = updated_s_df_cols

    rel_chart = px.line(s_df, x="Hour", y=updated_s_df_cols)
    rel_chart.update_traces(line=dict(width=4))
    rel_chart.update_xaxes(
        tickvals=list(range(0, len(rel_df) + 1, 6)),
        ticktext=list(range(6, 6 + len(rel_df)))
    )
    rel_chart.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor="rgba(240,240,240,0.5)",
        paper_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
        height=300, xaxis_title="Time of Day", yaxis_title="Passenger"
    )

    # 读取vehicle数据
    vehicle_df = pd.read_csv(os.path.join(runner_path, 'vehicle_df.csv'))

    selected_metric = 'drt_utilization'
    selected_cols = [c for c in vehicle_df.columns.tolist() if selected_metric in c]
    selected_cols = ['Hour'] + selected_cols
    s_df = vehicle_df[selected_cols]
    updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]
    s_df.columns = updated_s_df_cols

    vehicle_chart = px.line(s_df, x="Hour", y=updated_s_df_cols)
    vehicle_chart.update_traces(line=dict(width=4))
    vehicle_chart.update_xaxes(
        tickvals=list(range(0, len(vehicle_df) + 1, 6)),
        ticktext=list(range(6, 6 + len(vehicle_df)))
    )
    vehicle_chart.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor="rgba(240,240,240,0.5)",
        paper_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
        height=300, xaxis_title="Time of Day", yaxis_title="Percent"
    )

    # 读取Sankey数据
    with open(os.path.join(runner_path, 'u_to_t.json'), 'r', encoding="utf-8") as file:
        human_to_purpose = json.load(file)

    with open(os.path.join(runner_path, 't_to_m.json'), 'r', encoding="utf-8") as file:
        purpose_to_modal = json.load(file)

    # 构建Sankey图
    human_groups = ['General', 'Transit-Dependent', 'Choice Rider', 'Mobility-Constrained']
    travel_purposes = ['Home', 'Work', 'Business', 'Shopping', 'Other']
    modal_splits = ['Walking', 'Private Car', 'Fixed Transit', 'DRT', 'FT+DRT']

    sources, targets, values = [], [], []

    for i, group in enumerate(human_groups):
        flows = human_to_purpose[group]
        for j, flow in enumerate(flows):
            sources.append(i)
            targets.append(len(human_groups) + j)
            values.append(flow)

    purpose_offset = len(human_groups)
    modal_offset = len(human_groups) + len(travel_purposes)

    for i, purpose in enumerate(travel_purposes):
        flows = purpose_to_modal[purpose]
        for j, flow in enumerate(flows):
            sources.append(purpose_offset + i)
            targets.append(modal_offset + j)
            values.append(flow)

    all_labels = human_groups + travel_purposes + modal_splits
    node_colors = (
            ['#3b82f6', '#8b5cf6', '#ec4899', '#f59e0b'] +
            ['#06b6d4', '#14b8a6', '#10b981', '#84cc16', '#eab308'] +
            ['#10b981', '#ef4444', '#f97316', '#eab308', '#06b6d4']
    )

    sankey_fig = go.Figure(data=[go.Sankey(
        node=dict(pad=20, thickness=25, line=dict(color='white', width=1),
                  label=all_labels, color=node_colors, customdata=all_labels,
                  hovertemplate='%{customdata}<br>%{value} trips<extra></extra>'),
        link=dict(source=sources, target=targets, value=values,
                  color='rgba(150, 150, 150, 0.2)',
                  hovertemplate='%{source.label} → %{target.label}<br>%{value} trips<extra></extra>')
    )])

    sankey_fig.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)',
        margin=dict(l=10, r=10, t=10, b=10),
        height=300
    )

    # 组装结果
    main_res['agency']['reliability']['timeseries'] = rel_chart
    main_res['agency']['reliability']['timeseries_df'] = rel_df
    main_res['vehicle']['timeseries'] = vehicle_chart
    main_res['vehicle']['timeseries_df'] = vehicle_df
    main_res['community']['trip_chart'] = sankey_fig

    return main_res


@dash_app.callback(
    Output('drt-count', 'children'),
    Output('ontime-performance', 'children'),
    Output('response-time', 'children'),
    Output('pickup-time', 'children'),
    Output('drt-duration', 'children'),
    Output('drt-revenue', 'children'),
    Output('drt-expired', 'children'),
    Output('reliability-timeseries', 'figure'),
    Output('drt-utilization', 'children'),
    Output('bus-utilization', 'children'),
    Output('drt-load', 'children'),
    Output('bus-load', 'children'),
    Output('drt-travel-distance', 'children'),
    Output('vehicle-timeseries', 'figure'),
    Output('total-trips', 'children'),
    Output('trip-travel-time', 'children'),
    Output('drt-service-rate', 'children'),
    Output('ft-service-rate', 'children'),
    Output('drt-ft-service-rate', 'children'),
    Output('human-modal-sankey', 'figure'),
    Input('runs-store', 'data')
)
def update_results_panel(store):
    runs = store.get('runs', [])
    active = store.get('active')
    empty_return = (
        '--', '--', '--', '--', '--', '--', '--',
        empty_fig(),
        '--', '--', '--', '--', '--',
        empty_fig(),
        '--', '--', '--', '--', '--',
        empty_fig()
    )
    if not runs or not active:
        return empty_return

    active_run = next((r for r in runs if r['id'] == active), None)
    if not active_run or active_run.get('status') != 'done':
        return empty_return

    # 使用run_id读取该实验的结果
    run_id = active_run.get('run_id')
    res = read_results_for_run(run_id)  # 传入run_id

    return (
        f"{res['agency']['reliability']['drt_count']}",
        f"{res['agency']['reliability']['ontime_performance']}",
        f"{res['agency']['reliability']['response_time']}",
        f"{res['agency']['reliability']['pickup_time']}",
        f"{res['agency']['reliability']['drt_duration']}",
        f"{res['agency']['reliability']['drt_revenue']}",
        f"{res['agency']['reliability']['drt_expired']}",
        res['agency']['reliability']['timeseries'],
        f"{res['vehicle']['drt_utilization']}",
        f"{res['vehicle']['bus_utilization']}",
        f"{res['vehicle']['drt_load']}",
        f"{res['vehicle']['bus_load']}",
        f"{res['vehicle']['drt_travel_distance']}",
        res['vehicle']['timeseries'],
        f"{res['community']['total_trips']}",
        f"{res['community']['trip_travel_time']}",
        f"{res['community']['drt_service_rate']}",
        f"{res['community']['ft_service_rate']}",
        f"{res['community']['drt_ft_service_rate']}",
        res['community']['trip_chart'],
    )


@dash_app.callback(
    Output('polygons-store', 'data', allow_duplicate=True),
    Input('runs-store', 'data'),
    State('polygons-store', 'data'),
    prevent_initial_call=True
)
def sync_polygons_on_run_switch(runs_store, poly_store):
    """当切换到历史实验时,加载该实验的多边形数据"""
    active = runs_store.get('active')

    # 如果在参数页,不做任何修改
    if active is None:
        return dash.no_update

    runs = runs_store.get('runs', [])
    active_run = next((r for r in runs if r['id'] == active), None)

    if not active_run:
        return dash.no_update

    run_polygons = active_run.get('polygons', [])

    poly_store = poly_store or {}
    poly_store['polygons'] = run_polygons
    poly_store['current'] = None
    poly_store['selected'] = None

    return poly_store


@dash_app.callback(
    Output('reliability-timeseries', 'figure', allow_duplicate=True),
    Input('reliability-metric-dropdown', 'value'),
    State('runs-store', 'data'),
    prevent_initial_call=True
)
def update_reliability_dropdown(selected_metric, store):
    runs = store.get('runs', [])
    active = store.get('active')
    if not runs or not active:
        return empty_fig()

    active_run = next((r for r in runs if r['id'] == active), None)
    if not active_run or active_run.get('status') != 'done':
        return empty_fig()

    run_id = active_run.get('run_id')
    if run_id:
        runner_path = str(run_dir(run_id))
    else:
        with open("../back_end/conf/sim_config.yaml", "r", encoding="utf-8") as file:
            config = dict(yaml.safe_load(file))
        runner_path = config['runner_path']

    df = pd.read_csv(os.path.join(runner_path, 'drt_agency.csv'))

    selected_cols = [c for c in df.columns.tolist() if selected_metric in c]
    selected_cols = ['Hour'] + selected_cols

    s_df = df[selected_cols]

    updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]

    s_df.columns = updated_s_df_cols

    fig = px.line(s_df, x="Hour", y=updated_s_df_cols)
    fig.update_traces(line=dict(width=4))

    fig.update_xaxes(
        tickvals=list(range(0, len(df) + 1, 6)),  # 对应刻度位置
        ticktext=list(range(6, 6 + len(df)))  # 对应刻度标签
    )

    ylabel_dict = {'drt_count': 'Passenger', 'drt_expired': 'Passenger',
                   'ontime_performance': 'Percent',
                   'response_time': 'Minutes', 'pickup_time': 'Minutes',
                   'drt_duration': 'Minutes'}

    fig.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor="rgba(240,240,240,0.5)",
        paper_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
        height=300, xaxis_title="Time of Day", yaxis_title=ylabel_dict[selected_metric],
    )

    return fig


@dash_app.callback(
    Output('vehicle-timeseries', 'figure', allow_duplicate=True),
    Input('vehicle-metric-dropdown', 'value'),
    State('runs-store', 'data'),
    prevent_initial_call=True
)
def update_vehicle_dropdown(selected_metric, store):
    runs = store.get('runs', [])
    active = store.get('active')
    if not runs or not active:
        return empty_fig()

    active_run = next((r for r in runs if r['id'] == active), None)
    if not active_run or active_run.get('status') != 'done':
        return empty_fig()

    # 使用run_id确定路径
    run_id = active_run.get('run_id')
    if run_id:
        runner_path = str(run_dir(run_id))
    else:
        with open("../back_end/conf/sim_config.yaml", "r", encoding="utf-8") as file:
            config = dict(yaml.safe_load(file))
        runner_path = config['runner_path']

    if selected_metric in ['drt_load', 'drt_utilization']:
        df = pd.read_csv(runner_path + '/vehicle_df.csv')

        selected_cols = [c for c in df.columns.tolist() if selected_metric in c]
        selected_cols = ['Hour'] + selected_cols
        s_df = df[selected_cols]
        updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]
        s_df.columns = updated_s_df_cols
        fig = px.line(s_df, x="Hour", y=updated_s_df_cols)
        fig.update_traces(line=dict(width=4))

        fig.update_xaxes(
            tickvals=list(range(0, len(df) + 1, 6)),  # 对应刻度位置
            ticktext=list(range(6, 6 + len(df)))  # 对应刻度标签
        )

        ylabel_dict = {'drt_load': 'Passenger', 'drt_utilization': 'Percent'}

        fig.update_layout(
            font=dict(size=15, color='#334155'),
            plot_bgcolor="rgba(240,240,240,0.5)",
            paper_bgcolor="white",
            margin=dict(l=10, r=10, t=10, b=10),
            height=300, xaxis_title="Time of Day", yaxis_title=ylabel_dict[selected_metric],
        )

    else:
        df = pd.read_csv(runner_path + '/bus_agg.csv')

        df["short_name"] = df["bus_name"].apply(lambda x: x[:15] if len(x) > 15 else x)
        df = df.sort_values('avg_served_per_vehicle', ascending=False)
        fig = px.bar(df, x='short_name', y='avg_served_per_vehicle', hover_name='bus_name')

        fig.update_layout(
            font=dict(size=12, color='#334155'),
            plot_bgcolor="rgba(240,240,240,0.5)",
            paper_bgcolor="white",
            margin=dict(l=10, r=10, t=10, b=10),
            height=300, xaxis_title="", yaxis_title="Passenger"
        )

    return fig


# ===============================================================
# Callback: Side Navigation Rendering (with progress/ETA) - FIXED VERSION
# ===============================================================
@dash_app.callback(
    Output('nav-list', 'children'),
    Input('runs-store', 'data')
)
def render_nav_list(store):
    def label_with_progress(r):
        if r.get('status') == 'running':
            p = r.get('progress', 0)
            eta = r.get('eta_seconds')
            eta_txt = f" | ETA {format_eta(eta)}" if eta is not None else ""
            return f"{r['label']}  —  {p}%{eta_txt}"
        return r['label']

    runs = store.get('runs', [])
    active = store.get('active')

    items = []
    config_active = (active is None)
    items.append(
        html.Div(
            id='nav-config',
            className=('run-tab active' if config_active else 'run-tab'),
            children=[html.Span('Parameter Input', className='run-tab-label')]
        )
    )
    if not runs:
        items.append(html.Div('No runs available, click "Start Simulation" to create', className='no-runs-hint'))
    else:
        for r in runs:
            is_active = (r['id'] == active)
            cls = 'run-tab active' if is_active else 'run-tab'
            items.append(
                html.Div(
                    id={'type': 'activate-run', 'run_id': r['id']},
                    className=cls,
                    children=[
                        html.Span(label_with_progress(r), className='run-tab-label'),
                        html.Button('×', id={'type': 'close-run', 'run_id': r['id']}, n_clicks=0,
                                    className='run-tab-close', title='Close')
                    ]
                )
            )
    return items


# ===============================================================
# Callback: Side Navigation Actions (same as original)
# ===============================================================
@dash_app.callback(
    Output('runs-store', 'data', allow_duplicate=True),
    Input('nav-config', 'n_clicks'),
    Input({'type': 'activate-run', 'run_id': ALL}, 'n_clicks'),
    Input({'type': 'close-run', 'run_id': ALL}, 'n_clicks'),
    State('runs-store', 'data'),
    prevent_initial_call=True
)
def handle_nav_actions(config_click, act_clicks, close_clicks, store):
    trig = ctx.triggered_id
    if not trig:
        return no_update

    # Click "Parameter Input"
    if trig == 'nav-config':
        if (config_click or 0) > 0:
            store['active'] = None
            return store
        return no_update

    # Click "activate certain run"
    if isinstance(trig, dict) and trig.get('type') == 'activate-run':
        # Just activate the corresponding run-id when clicked
        store['active'] = trig.get('run_id')
        return store

    # Click "close certain run"
    if isinstance(trig, dict) and trig.get('type') == 'close-run':
        rid = trig.get('run_id')
        runs = [r for r in store.get('runs', []) if r['id'] != rid]
        store['runs'] = runs
        if store.get('active') == rid:
            store['active'] = (runs[-1]['id'] if runs else None)
        return store

    return no_update


# ===============================================================
# Callback: Switch page regions based on page toggle (preserve original logic)
# ===============================================================
@dash_app.callback(
    Output('right-panels', 'style'),
    Output('polygon-panel', 'style'),
    Output('param-card', 'style'),
    Output('results-cards', 'style'),
    Input('runs-store', 'data')
)
def toggle_page_regions(store):
    active = store.get('active')
    if active is None:  # 参数页
        return (
            {'display': 'grid'},
            {'display': 'block'},
            {'display': 'block'},
            {'display': 'none'}
        )

    return (
        {'display': 'grid'},
        {'display': 'none'},
        {'display': 'none'},
        {'display': 'grid'}
    )


# ===============================================================
# Callback: Poll progress every second, update both nav and incidents for progress updates
# ===============================================================
@dash_app.callback(
    Output('progress-timer', 'disabled'),
    Input('runs-store', 'data'),
    prevent_initial_call=False
)
def control_timer(store):
    runs = store.get('runs', [])
    has_running = any(r.get('status') == 'running' for r in runs)
    return not has_running


@dash_app.callback(
    Output('runs-store', 'data', allow_duplicate=True),
    Input('progress-timer', 'n_intervals'),
    State('runs-store', 'data'),
    prevent_initial_call='initial_duplicate'
)
def poll_progress(_ticks, store):
    runs = store.get('runs', [])
    running_runs = [r for r in runs if r.get('status') == 'running']

    if not running_runs:
        return no_update

    changed = False
    for r in running_runs:
        rid = r.get('run_id')
        if not rid:
            continue

        pj = read_json(progress_path(rid))
        if pj:
            new_progress = int(pj.get('progress', r.get('progress', 0)))
            new_eta = pj.get('eta_seconds', r.get('eta_seconds'))
            if new_progress != r.get('progress') or new_eta != r.get('eta_seconds'):
                r['progress'] = new_progress
                r['eta_seconds'] = new_eta
                changed = True

        if (pj and pj.get('status') == 'finished') or result_path(rid).exists():
            rj = read_json(result_path(rid))
            if rj and rj.get('status') == 'finished' and r.get('status') != 'done':
                r['status'] = 'done'
                r['progress'] = 100
                r['eta_seconds'] = 0
                r['trajectories'] = rj.get('trajectories', [])
                changed = True

    return store if changed else no_update


# ===============================================================
# Callback: Main view (map + right results) with proper uirevision handling
# ===============================================================
# 删除 update_map_polygons 回调，只保留这一个
@dash_app.callback(
    Output('map-leaflet', 'children'),
    Output('polygon-info-panel', 'style'),
    Input('runs-store', 'data'),
    Input('polygons-store', 'data'),
    prevent_initial_call=False
)
def update_main_view(store, poly_store):
    """只更新地图内容，不重建地图组件本身"""

    runs = store.get('runs', [])
    active = store.get('active')
    active_run = next((r for r in runs if r['id'] == active), None)
    polygons = (poly_store or {}).get('polygons', [])

    # 创建基础地图瓦片
    base_tile = dl.TileLayer(
        url='https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png',
        attribution='&copy; OpenStreetMap contributors &copy; CARTO'
    )

    map_children = [base_tile]

    # Parameter page - 显示轨迹和多边形
    if active is None:
        # 添加静态轨迹
        trajectory_color = '#01514c'
        if STATIC_TRAJECTORIES:
            for traj in STATIC_TRAJECTORIES:
                if not traj or len(traj) < 2:
                    continue
                try:
                    positions = [[float(point[0]), float(point[1])] for point in traj]
                    map_children.append(
                        dl.Polyline(
                            positions=positions,
                            color=trajectory_color,
                            weight=3,
                            opacity=0.5
                        )
                    )
                except:
                    continue

        # 添加多边形
        map_children = add_polygons_to_leaflet(map_children, polygons)

        return (map_children, {'display': 'none'})

    # Results page - 只显示多边形
    map_children = add_polygons_to_leaflet(map_children, polygons)

    return (map_children, {'display': 'block'})


@dash_app.callback(
    Output('viewport-store', 'data', allow_duplicate=True),
    Input('map-leaflet', 'center'),
    Input('map-leaflet', 'zoom'),
    State('viewport-store', 'data'),
    prevent_initial_call=True
)
def persist_viewport(center, zoom, store):
    print(f"🗺️ Viewport changed - Center: {center}, Zoom: {zoom}")

    store = dict(store or {})
    changed = False

    if center and isinstance(center, (list, tuple)) and len(center) == 2:
        new_center = {'lat': center[0], 'lon': center[1]}
        if store.get('center') != new_center:
            store['center'] = new_center
            changed = True

    if zoom is not None and store.get('zoom') != zoom:
        store['zoom'] = zoom
        changed = True

    if changed:
        print(f"📍 Viewport saved: {store}")

    return store if changed else dash.no_update


# ===============================================================
# Callback: Map click to add points (parameter page)
# ===============================================================
@dash_app.callback(
    Output('polygons-store', 'data', allow_duplicate=True),
    [Input('map-leaflet', 'click_lat_lng'),
     Input('map-leaflet', 'clickData')],  # 尝试多个可能的事件属性
    State('polygons-store', 'data'),
    State('runs-store', 'data'),
    State('viewport-store', 'data'),
    prevent_initial_call=True
)
def add_point_from_map_click(click_lat_lng, click_data, poly_store, runs_store, viewport_store):  # 添加 viewport_store 参数

    coords = None
    if click_lat_lng and len(click_lat_lng) == 2:
        coords = click_lat_lng
    elif click_data and 'latlng' in click_data:
        latlng = click_data['latlng']
        coords = [latlng['lat'], latlng['lng']]

    if not coords:
        return dash.no_update

    active = runs_store.get('active')
    if active is not None:
        return dash.no_update

    ps = poly_store or {"polygons": [], "current": None, "selected": None}
    current = ps.get('current')

    if not current:
        return dash.no_update

    lat, lon = coords
    polygons = ps.get('polygons', [])

    for p in polygons:
        if p['id'] == current and not p.get('closed', False):
            p.setdefault('points', []).append({'lat': float(lat), 'lon': float(lon)})
            break
    else:
        return dash.no_update

    ps['polygons'] = polygons

    if viewport_store:
        ps['viewport'] = viewport_store

    return ps


# ===============================================================
# Callback: Polygon tool buttons/attributes (consistent with original logic)
# ===============================================================
@dash_app.callback(
    Output('polygons-store', 'data', allow_duplicate=True),
    Output('poly-select', 'options'),
    Output('poly-select', 'value'),
    Input('btn-new-poly', 'n_clicks'),
    Input('btn-finish-poly', 'n_clicks'),
    Input('btn-undo-point', 'n_clicks'),
    Input('btn-delete-poly', 'n_clicks'),
    Input('btn-clear-polys', 'n_clicks'),
    Input('poly-select', 'value'),
    State('polygons-store', 'data'),
    prevent_initial_call=True)
def polygon_tool_actions(n_new, n_finish, n_undo, n_delete, n_clear, select_value, poly_store):
    ps = poly_store or {"polygons": [], "current": None, "selected": None}
    trig = ctx.triggered_id
    polygons = ps.get('polygons', [])

    current = ps.get('current')
    selected = ps.get('selected')

    def next_color(idx):
        return PALETTE[idx % len(PALETTE)]

    if trig == 'btn-new-poly':
        new_id = f'poly-{len(polygons) + 1}'
        polygons.append({
            'id': new_id,
            'name': f'Zone{len(polygons) + 1}',
            'color': next_color(len(polygons)),
            'closed': False,
            'points': [],
            'attrs': {'fleet_size': 60}
        })
        ps['current'] = new_id;
        ps['selected'] = new_id;
        selected = new_id

    elif trig == 'btn-finish-poly':
        if current:
            for p in polygons:
                if p['id'] == current and len(p['points']) >= 3:
                    p['closed'] = True
            ps['current'] = None

    elif trig == 'btn-undo-point':
        if current:
            for p in polygons:
                if p['id'] == current and not p.get('closed'):
                    if p['points']:
                        p['points'].pop()
                    break

    elif trig == 'btn-delete-poly':
        if selected:
            polygons = [p for p in polygons if p['id'] != selected]
            if selected == current:
                ps['current'] = None
            ps['selected'] = None
            selected = None

    elif trig == 'btn-clear-polys':
        polygons = []
        ps = {"polygons": [], "current": None, "selected": None}
        selected = None

    elif trig == 'poly-select':
        ps['selected'] = select_value
        selected = select_value

    ps['polygons'] = polygons
    options = [{'label': (p.get('name') or p['id']), 'value': p['id']} for p in polygons]
    return ps, options, selected


@dash_app.callback(
    Output('poly-attr-form', 'children'),
    Input('polygons-store', 'data'))
def render_polygon_attr_form(poly_store):
    ps = poly_store or {}
    polygons = ps.get('polygons', [])
    selected = ps.get('selected')
    if not selected:
        return html.Div('No Zone Selected', className='empty-hint')
    poly = next((p for p in polygons if p['id'] == selected), None)
    if not poly:
        return html.Div('The Zone Does Not Exist', className='error-text')
    attrs = poly.get('attrs', {})
    return html.Div([
        html.Div(className='attr-row', children=[html.Label('Zone Name'),
                                                 dcc.Input(id='poly-name-input', type='text', value=poly.get('name'),
                                                           placeholder='Zone Name')]),
        html.Div(className='attr-row', children=[html.Label('Fleet Size'),
                                                 dcc.Input(id='poly-speed-input', type='number', min=0,
                                                           value=attrs.get('fleet_size', 60))]),

        html.Div(className='attr-row small', children=[
            html.Div(f"Number of Points: {len(poly.get('points', []))} | {'Closed' if poly.get('closed') else 'Open'}",
                     className='poly-status-line')])
    ], className='poly-form-body')


@dash_app.callback(
    Output('polygons-store', 'data', allow_duplicate=True),
    Input('poly-name-input', 'value'),
    Input('poly-speed-input', 'value'),
    State('polygons-store', 'data'),
    prevent_initial_call=True
)
def update_polygon_attrs(name, fleet_size, poly_store):
    ps = poly_store or {}
    polygons = ps.get('polygons', [])
    selected = ps.get('selected')
    if not selected:
        return ps
    for p in polygons:
        if p['id'] == selected:
            if name is not None: p['name'] = name
            p.setdefault('attrs', {})
            if fleet_size is not None: p['attrs']['fleet_size'] = fleet_size
            break
    ps['polygons'] = polygons
    return ps


@dash_app.callback(
    Output('selected-polygon-store', 'data'),
    Output('polygon-info-content', 'children'),
    Input({'type': 'polygon', 'id': ALL}, 'n_clicks'),
    State('polygons-store', 'data'),
    State('runs-store', 'data'),
    prevent_initial_call=True
)
def handle_polygon_click(n_clicks_list, poly_store, runs_store):
    if not any(n_clicks_list) or not poly_store:
        return None, 'Click on an operating zone to view simulation results'

    active = runs_store.get('active')
    if not active:
        return None, 'Click on an operating zone to view simulation results'

    ctx_id = ctx.triggered_id
    if not ctx_id:
        return None, 'Click on an operating zone to view simulation results'

    polygon_id = ctx_id['id']
    polygons = poly_store.get('polygons', [])
    selected_polygon = next((p for p in polygons if p['id'] == polygon_id), None)

    if not selected_polygon:
        return None, 'Selected zone not found'

    polygon_name = selected_polygon.get('name', polygon_id)

    # 获取当前run的run_id
    runs = runs_store.get('runs', [])
    active_run = next((r for r in runs if r['id'] == active), None)
    run_id = active_run.get('run_id') if active_run else None

    results = read_zone_result(polygon_id, polygon_name, run_id)  # 传入run_id
    content = build_polygon_info_content(results)

    return polygon_id, content


# ===============================================================
# Callback: Advanced Configuration Toggle
# ===============================================================
@dash_app.callback(
    Output('advanced-content', 'className'),
    Output('advanced-arrow', 'children'),
    Input('advanced-toggle', 'n_clicks'),
    prevent_initial_call=True
)
def toggle_advanced_config(n_clicks):
    if n_clicks % 2 == 1:
        return 'advanced-content expanded', '▲'
    else:  # 收起状态
        return 'advanced-content collapsed', '▼'


# ===============================================================
# Main Execution with Command Line Arguments
# ===============================================================
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='SMART Simulator')
    parser.add_argument('--host', type=str, default='0.0.0.0', help='Host to bind the server to (default: 0.0.0.0)')
    parser.add_argument('--port', type=int, default=5001, help='Port to bind the server to (default: 5001)')
    parser.add_argument('--debug', action='store_true', help='Enable debug mode')

    front_stand_alone = False

    args = parser.parse_args()

    print(f"SMART available at: http://{args.host}:{args.port}/dashboard/")

    app.run(debug=args.debug, host=args.host, port=args.port)
