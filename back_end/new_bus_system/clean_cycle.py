#!/usr/bin/env python3
# clean_cycles.py
import pandas as pd
from pathlib import Path
from collections import deque

INPUT_DIR  = Path("/home/zz123/Dev/repast-sim/new_network_based/new_bus_system/route_outputs")
OUTPUT_DIR = Path("cleaned")
OUTPUT_DIR.mkdir(exist_ok=True)

def remove_cycles(df: pd.DataFrame) -> pd.DataFrame:

    keep_rows   = []              
    node_pos    = {}             
    for idx, node in enumerate(df["nodes_sequence"]):
        if node not in node_pos:
            node_pos[node] = len(keep_rows)
            keep_rows.append(idx)
        else:
            pos = node_pos[node]
            to_remove = keep_rows[pos + 1 :] + [idx]
            for rem in to_remove:
                rem_node = df.at[rem, "nodes_sequence"]
                if rem_node in node_pos and node_pos[rem_node] >= pos + 1:
                    node_pos.pop(rem_node, None)
            keep_rows = keep_rows[: pos + 1]      

    return df.loc[keep_rows].reset_index(drop=True)


def main() -> None:
    csv_files = sorted(INPUT_DIR.glob("*.csv"))
    if not csv_files:
        return

    count_no_cycle = 0
    count_cycle   = 0
    for f in csv_files:
        df  = pd.read_csv(f)
        req = {"nodes_sequence", "nodes_timing", "osmid"}
        if not req.issubset(df.columns):
            print(f"❌ {f.name} 。")
            continue

        cleaned = remove_cycles(df)
        out_fp  = OUTPUT_DIR / f.name
        cleaned.to_csv(out_fp, index=False)
        print(f"✅ {f.name:30s} → {out_fp}  （ {len(df)} before → now {len(cleaned)} ）")
        if len(cleaned) < len(df):
            count_cycle += 1
        else:
            count_no_cycle += 1

    print(f"✔ intotal {len(csv_files)} files ，{count_no_cycle} no cycles，{count_cycle} cycles.")

if __name__ == "__main__":
    main()
