# simulator.py
"""
Long-running simulator that writes progress to a local file and saves final results.
Usage:
  python simulator.py --num 5 --run_id run-123 --progress_file runs/run-123/progress.json --result_file runs/run-123/result.json --duration 20
"""
from typing import ClassVar
import csv
import argparse
import json
import os
import time
from pathlib import Path
import pyproj


def ensure_parent(path: str):
    Path(path).parent.mkdir(parents=True, exist_ok=True)


def write_json(path: str, obj):
    ensure_parent(path)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def generate_trajectories():
    shp_G = Graph()

    with open('../back_end/map_data/400k/nodes.csv', 'r') as file:
        rows = csv.DictReader(file)
        for row in rows:
            x = float(row['x'])
            y = float(row['y'])
            node_type = row['type']
            shp_G.add_node(x, y, node_type)
            # print(x, y, node_type)
    trajectories = []
    utm_longLat = pyproj.Proj(proj='utm', zone=16, ellps='WGS84', preserve_units=True)

    for root, dirs, files in os.walk("../back_end/new_bus_system/cleaned", topdown=False):
        for name in files:
            traj = []
            full_path = os.path.join(root, name)
            if '/route_info' in full_path and full_path.endswith('.csv'):
                # print('check ' + full_path)
                with open(full_path, 'r') as file:
                    rows = csv.DictReader(file)
                    for row in rows:
                        f = shp_G.nodes[int(row['nodes_sequence'])].long
                        ff = shp_G.nodes[int(row['nodes_sequence'])].lat
                        longitude, latitude = utm_longLat(f, ff, inverse=True)
                        traj.append([latitude, longitude])
            trajectories.append(traj)
    return trajectories


def main():
    parser = argparse.ArgumentParser(description='Simulate car trajectories (long-running with progress)')
    parser.add_argument('--num', type=int, default=5, help='Number of cars (5-10)')
    parser.add_argument('--run_id', type=str, required=True)
    parser.add_argument('--progress_file', type=str, required=True)
    parser.add_argument('--result_file', type=str, required=True)
    parser.add_argument('--duration', type=int, default=60, help='Total simulation seconds')
    args = parser.parse_args()

    if not (5 <= args.num <= 10):
        raise ValueError("Number of cars must be between 5 and 10")

    total = max(30, args.duration)
    start_ts = int(time.time())

    # 初始化进度
    write_json(args.progress_file, {
        "run_id": args.run_id,
        "status": "running",
        "progress": 0,
        "eta_seconds": total,
        "started_at": start_ts,
        "updated_at": start_ts,
    })

    # 模拟长时间运算：每秒推进一点点
    for sec in range(1, total + 1):
        time.sleep(0.01)
        progress = int(sec * 100 / total)
        now = int(time.time())
        eta = max(0, total - sec)

        write_json(args.progress_file, {
            "run_id": args.run_id,
            "status": "running",
            "progress": progress,
            "eta_seconds": eta,
            "started_at": start_ts,
            "updated_at": now,
        })

    # 生成最终结果
    trajectories = generate_trajectories()

    write_json(args.result_file, {
        "run_id": args.run_id,
        "status": "finished",
        "trajectories": trajectories
    })

    # 写最后一次进度（100%）
    now = int(time.time())
    write_json(args.progress_file, {
        "run_id": args.run_id,
        "status": "finished",
        "progress": 100,
        "eta_seconds": 0,
        "started_at": start_ts,
        "updated_at": now,
    })


class Graph:
    def __init__(self):
        # a graph is basic constructed by the group of nodes and edges
        self.nodes: ClassVar[list[ClassVar[Node]]] = []
        self.node_reverse_dict = {}  # key: (x,y) value: node_id
        self.box_x = 10 ** 32  # the most left-bottom coordinates in x, min(long)
        self.box_y = 10 ** 32  # the most left-bottom coordinates in y, min(lat)
        # 2024-02-15 new added
        self.kdtree = None

    def add_node(self, x, y, node_type):
        if (x, y) in self.node_reverse_dict:
            print('error: %f, %f already in the network' % (x, y))
            exit(1)

        insert_node_id = len(self.nodes)
        self.node_reverse_dict[(x, y)] = insert_node_id
        self.nodes.append(Node(node_id=insert_node_id, long=x, lat=y, node_type=node_type, next_Nodes={}))
        # update box_x and box_y
        if x < self.box_x:
            self.box_x = x
        if y < self.box_y:
            self.box_y = y


class Node:
    def __init__(self, node_id, long, lat, node_type, next_Nodes):
        self.node_id = node_id
        self.long = long
        self.lat = lat
        self.node_type = node_type
        # next nodes
        # a dict, key: next node id, value: corresponding Edge object reference
        # example :
        # float_edge_len = node_i.next_Nodes[next_node_id].edge_length
        self.next_Nodes: ClassVar[dict:ClassVar[int:Edge]] = next_Nodes


class Edge:
    def __init__(self, node1: Node, node2: Node, edge_length, unit_vector: tuple[float, float]):
        # a simple edge: node1 and node2 as two connected class<Node>
        self.node1 = node1
        self.node2 = node2
        # currently we regard length as weight
        self.edge_length = edge_length
        self.unit_vector = unit_vector


if __name__ == "__main__":
    main()
    # generate_trajectories(5)
