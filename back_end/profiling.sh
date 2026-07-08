#!/usr/bin/env bash
set -euo pipefail

SCRIPT_PATH="${BASH_SOURCE[0]:-$0}"
SCRIPT_DIR="$(cd -- "$(dirname -- "$SCRIPT_PATH")" && pwd -P)"
cd "$SCRIPT_DIR"

CALLER_NAME="${RUNNER_CALLER_NAME:-}"

if [[ -z "${CALLER_NAME}" ]]; then
  if [[ -r "/proc/${PPID}/cmdline" ]]; then
    PARENT_CMD="$(tr '\0' ' ' < "/proc/${PPID}/cmdline" || true)"
  else
    PARENT_CMD="$(ps -o cmd= -p "${PPID}" 2>/dev/null || true)"
  fi
  if echo "$PARENT_CMD" | grep -qE '(^|[ /])this\.sh([ /]|$)'; then
    CALLER_NAME="this.sh"
  else
    CALLER_NAME="direct"
  fi
fi

INVOCATION_KIND="$CALLER_NAME"
echo "[runner] invoked by: ${INVOCATION_KIND}"
echo "[runner] working dir: ${SCRIPT_DIR}"

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <parts_or_threads>" >&2
  exit 1
fi

PARTS="$1"
# shellcheck disable=SC2034
LATEST_RUN_PATH="${2:-}"

if ! [[ "$PARTS" =~ ^[0-9]+$ ]]; then
  echo "Error: <parts_or_threads> must be a positive integer, got \"$PARTS\"" >&2
  exit 1
fi

rm -rf output/*
mkdir -p temp_data
rm -rf temp_data/*

rm -rf geojson_output/*
mkdir -p output/gpmetis_part_archive

rm -f ./*.txt

python3 partition_networkx.py "$PARTS"
python3 export_node_load.py

/home/zz123/local/bin/gpmetis -contig -no2hop -minconn -niter=30 -ncuts=30 -ufactor=100 node_load-metis_011.txt "$PARTS"

python3 partitioning_map_modifier.py "$PARTS"
mv "map_data/400k_random_rank${PARTS}_metis_new.txt"  "map_data/400k_random_rank${PARTS}_metis_init.txt"
mv node_load-metis_011.txt                           output/gpmetis_part_archive/node_load-metis_011_round_0.txt
mv "node_load-metis_011.txt.part.${PARTS}"           "output/gpmetis_part_archive/node_load-metis_011.txt.part.${PARTS}_round_0"

pkill -e gpmetis || true

python3 yaml_modifier.py './conf/sim_config.yaml'            'process_num'  "${PARTS}"
python3 yaml_modifier.py './conf/sim_config.yaml'            'network_file' "map_data/400k_random_rank${PARTS}_metis_init.txt"
python3 yaml_modifier.py './conf/sim_config.yaml'            'runner_path'  "${LATEST_RUN_PATH}"

if [[ "$CALLER_NAME" == "this.sh" ]]; then
  python3 yaml_modifier.py './conf/sim_config.yaml' 'from_front' 1
else
  python3 yaml_modifier.py './conf/sim_config.yaml' 'from_front' 0
fi

rm -f ./SMART/*.pkl
python3 ./SMART/build_spawn_schedule.py "${PARTS}"

mkdir -p profiles
rm -rf ./profiles/*.pstats

time mpirun -n "$((PARTS + 1))" bash -lc '
  python -m cProfile -o profiles/prof_rank_${PMI_RANK}.pstats \
    run.py ./conf/sim_config.yaml
'
