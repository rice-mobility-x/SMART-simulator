
import pandas as pd
import sys

def count_node_types(nodes_fp="nodes.csv"):
    nodes = pd.read_csv(nodes_fp)
    
    nodes.columns = nodes.columns.str.lower()
    if "type" not in nodes.columns:
        print("❌ Error: 'type' column not found in nodes.csv")
        return

    type_counts = nodes["type"].value_counts()
    print("📊 Node type counts:")
    print(type_counts)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        count_node_types(sys.argv[1])
    else:
        count_node_types()  
