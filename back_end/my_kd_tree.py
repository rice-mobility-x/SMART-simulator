from scipy.spatial import cKDTree
import numpy as np


class MyKdTree:
    def __init__(self, strict_naming=True):
        self.kdtree_arr = []
        self.kdtree_index = 0
        self.kdtree_naming_mapping = {}
        self.kdtree_naming_set = set()
        self.kdtree = None
        self.last_compiled_kdtree_index = 0
        # strict_naming: if True, it will check duplicate naming
        self.strict_naming = strict_naming

    def add_point(self, x, y, name):
        self.kdtree_naming_mapping[self.kdtree_index] = name
        self.kdtree_index += 1
        self.kdtree_arr.append([x, y])
        # check duplicate naming
        if name in self.kdtree_naming_set and self.strict_naming:
            print('Error: you feed duplicate name x=%f, y=%f, name=%s for a point' % (x, y, str(name)))
            # exit(1)
        self.kdtree_naming_set.add(name)

    def update_kd_tree(self):
        self.kdtree = cKDTree(np.array(self.kdtree_arr))
        self.last_compiled_kdtree_index = self.kdtree_index

    def dist_calculate(self, x1, y1, x2, y2):
        return ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** (1 / 2)

    def find_nearest(self, x, y, limit=-1):
        if self.last_compiled_kdtree_index != self.kdtree_index:
            print('Rebuild kd-tree')
            self.update_kd_tree()

        results = []  # each element: ((x,y), name, kdtree-index, distance)
        if limit == -1:
            nearest_group = self.kdtree.query(np.array([x, y]), k=self.last_compiled_kdtree_index, workers=-1)[
                1].tolist()
        else:
            print(self.kdtree.query(np.array([x, y]), k=limit, workers=-1))
            nearest_group = self.kdtree.query(np.array([x, y]), k=limit, workers=-1)[1].tolist()

        for candidate_index in nearest_group:
            coord = self.kdtree.data[candidate_index]
            distance = self.dist_calculate(x, y, coord[0], coord[1])
            results.append(
                ((coord[0], coord[1]), self.kdtree_naming_mapping[candidate_index], candidate_index, distance))

        return results


if __name__ == '__main__':

    mykd = MyKdTree(strict_naming=False)
    mykd.add_point(0, 0, 'point (0, 0)')
    mykd.add_point(10, 10, 'point (10,10)')
    mykd.add_point(5, 5, 'point (5,5)')
    mykd.add_point(6, 6, 'point (5,5)')

    for item in mykd.find_nearest(5.5, 5.5, 1):
        print(item)

    print()
    for item in mykd.find_nearest(5.6, 5.6):
        print(item)

    print()
    for item in mykd.find_nearest(5.49, 5.49):
        print(item)

    print()
    for item in mykd.find_nearest(11, 11.5):
        print(item)

    mykd.add_point(12, 12, 'point (12,12)')

    print()
    for item in mykd.find_nearest(11, 11.5):
        print(item)
