# SMART Simulator

SMART Simulator is a Repast4Py-based multimodal mobility simulator with a Dash
dashboard for configuring and reviewing demand-responsive transit (DRT), fixed
transit (FT), private car, and walking scenarios. The current example network
and transit data target a Birmingham, Alabama style road and bus system.

The project combines a parallel agent-based simulation backend with a web
frontend for scenario setup, operating-zone drawing, run monitoring, and
post-simulation visual analytics.

## Showcase

Scenario configuration and operating-zone setup:

<p align="center">
  <img src="fig/scenario_config_input.png" alt="SMART Simulator scenario configuration screen" width="900">
</p>

Simulation results dashboard:

<p align="center">
  <img src="fig/demo.png" alt="SMART Simulator results dashboard" width="900">
</p>

## Features

- Parallel agent-based traffic and transit simulation built on Repast4Py and MPI.
- Road-network partitioning workflow using NetworkX and gpmetis.
- Multimodal traveler choice across private car, fixed transit, DRT, DRT plus FT,
  and walking.
- Configurable DRT dispatch policy, fleet capacity, transit capacity, walking
  threshold, simulation duration, and cross-region service.
- Interactive Dash and Leaflet frontend for drawing operating zones and starting
  simulation runs.
- Run progress tracking through `progress.json`.
- Post-run analytics for community outcomes, DRT agency reliability, vehicle
  utilization, bus utilization, modal split, and zone-level performance.

## Repository Layout

```text
.
|-- back_end/
|   |-- run.py                         # Main Repast4Py simulation entry point
|   |-- stand_alone.sh                 # Full backend simulation runner
|   |-- conf/                          # Simulation and calibrated choice configs
|   |-- map_data/                      # Road and transit network data
|   |-- new_bus_system/                # Bus route preparation utilities and data
|   |-- SMART/                         # Trip-demand schedule builder
|   |-- utils/                         # Dispatch, choice, output, and graph helpers
|   `-- README.md                      # Backend implementation notes
|-- front_end/
|   |-- app_v2.py                      # Flask/Dash dashboard
|   |-- run.sh                         # Frontend-triggered backend runner
|   |-- f_sim.py                       # Lightweight fake simulator for UI development
|   |-- requirements.txt               # Frontend Python dependencies
|   |-- components/                    # Dashboard result panels and map helpers
|   `-- assets/                        # CSS
`-- fig/                               # README screenshots
```

## Requirements

Frontend:

- Python 3.10 or newer
- Packages listed in `front_end/requirements.txt`

Backend:

- Python 3.10 or newer
- MPI runtime such as OpenMPI
- `mpi4py`
- `repast4py`
- `networkx`
- `rustworkx`
- `numpy`, `pandas`, `scipy`, `shapely`, `pyproj`, `matplotlib`, `PyYAML`
- gpmetis / METIS for graph partitioning

Some development utilities also use `geopandas`, `folium`, `scikit-learn`, and
`tqdm`.

## Quick Start

Clone the repository and create a frontend environment:

```bash
cd repast-sim-main
python3 -m venv .venv
source .venv/bin/activate
pip install -r front_end/requirements.txt
```

Start the dashboard:

```bash
cd front_end
python app_v2.py --host 127.0.0.1 --port 5001
```

Open:

```text
http://127.0.0.1:5001/dashboard/
```

The dashboard can be opened independently for UI work. Starting a new real
simulation from the dashboard launches `front_end/run.sh`, which in turn calls
the backend runner through a conda environment named `repast`.

## Running the Full Backend

The backend runner performs the full simulation pipeline:

1. Partition the road network.
2. Export node load for gpmetis.
3. Run gpmetis.
4. Update `back_end/conf/sim_config.yaml`.
5. Build per-rank trip spawn schedules.
6. Run `mpirun -n <process_num + 1> python run.py`.
7. Convert raw logs into dashboard-ready result files.

After backend dependencies and local data paths are configured:

```bash
cd back_end
bash stand_alone.sh 20
```

When launched by the frontend, the dashboard writes a run folder under
`front_end/runs/run-YYYYMMDD-HHMMSS/`, and `front_end/run.sh` passes the latest
run folder into `back_end/stand_alone.sh`.

## Configuration

The main simulation configuration is:

```text
back_end/conf/sim_config.yaml
```

Important settings include:

- `process_num`: number of worker ranks.
- `network_file`: partitioned Repast4Py network file.
- `stop.at`: simulation stop tick.
- `vehicles_num`: DRT fleet size when no frontend operating zones are provided.
- `walking_op_frq`, `drt_dispatch_op_frq`, `dynamic_graph_frq`: update
  frequencies in seconds.
- `walk_speed`, `car_speed`, `transit_speed`: modal speeds.
- `feeder_capacity`, `transit_capacity`: vehicle capacities.
- `dispatch_policy`: feeder dispatch policy.
- `from_front`: whether to merge dashboard run configuration from
  `front_end/runs/<run_id>/config.json`.

Calibrated modal-choice parameters are stored in:

```text
back_end/conf/calibrated_parameters_five_modes.yaml
```

## Outputs

The raw backend logs are written to `back_end/output/`:

- `trip_log.csv`
- `vehicle_log.csv`

`back_end/utils/read_output.py` converts those logs into dashboard artifacts in
the active run folder:

- `main_res.json`
- `drt_agency.csv`
- `vehicle_df.csv`
- `bus_agg.csv`
- `u_to_t.json`
- `t_to_m.json`
- `zone_<id>.json`
- `progress.json`
- `result.json`

Generated run artifacts are intentionally ignored by git through
`front_end/runs`.

## Current Open-Source Notes

Before publishing a reproducible public release, review these local assumptions:

- `back_end/stand_alone.sh` and `back_end/profiling.sh` currently call gpmetis
  through `.../gpmetis`. Replace this with a portable command
  or an environment variable.
- `back_end/SMART/build_spawn_schedule.py` currently reads trip demand from
  `.../SMART/add_trip_purpose.csv`.
  Move that file into the repository, document how to obtain it, or make the
  path configurable.
- The frontend starts real backend runs with `conda run -n repast bash run.sh`.
  Rename this environment in the script or document the expected conda
  environment file.
- The dashboard start password is hard-coded in `front_end/app_v2.py`; replace
  it with an environment variable before deployment.

## License

This project is released under the MIT License. See `LICENSE` for details.
