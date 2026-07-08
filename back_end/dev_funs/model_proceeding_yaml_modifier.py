import sys

yaml_filename = sys.argv[1]
item = sys.argv[2]
value = sys.argv[3]

with open(yaml_filename, 'r') as file:
    lines = file.readlines()
    file.close()
for i in range(0, len(lines)):
    if item in lines[i]:
        lines[i] = '%s: ' % item + value + '\n'
with open(yaml_filename, 'w') as file:
    file.writelines(lines)
    file.close()
