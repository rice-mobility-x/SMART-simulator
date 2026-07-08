import csv

nodes1_path = 'updated_nodes_with_type.csv'
nodes2_path = 'nodes.csv'
output_path = 'nodes1.csv'

new_coords = []
with open(nodes2_path, 'r') as f2:
    reader2 = csv.DictReader(f2)
    for row in reader2:
        new_coords.append((row['x'], row['y']))

updated_rows = []
with open(nodes1_path, 'r') as f1:
    reader1 = csv.DictReader(f1)
    fieldnames = reader1.fieldnames
    for i, row in enumerate(reader1):
        if i >= len(new_coords):
            raise ValueError("nodes2.csv < nodes1.csv")
        new_x, new_y = new_coords[i]
        row['x'] = new_x
        row['y'] = new_y
        updated_rows.append(row)

with open(output_path, 'w', newline='') as fout:
    writer = csv.DictWriter(fout, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(updated_rows)

