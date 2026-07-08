# -*- coding: utf-8 -*-
"""
r-覆盖度估计（蒙特卡洛采样 + cKDTree）
- 输入: pandas.DataFrame，列为 ['lng', 'lat', 'label']，label 取 'A' / 'B'（大小写均可）
- 输出: 各半径 r 下，区域（点云凸包）内到最近 A 点距离 ≤ r 的覆盖比例及标准误差
依赖: numpy, pandas, scipy, pyproj
"""

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree, ConvexHull
from pyproj import Transformer

# ========= 参数区 =========
# 采样点数（越大结果越稳定；1e5 常用，误差~0.3%量级）
M = 100_000
# 多个半径（单位：米）；一次计算全部半径
R_LIST_M = [100, 200, 500, 1000]
# 随机数种子（可固定复现实验，也可置 None）
RANDOM_SEED = 42
# =========================

rng = np.random.default_rng(RANDOM_SEED)


# ---- 工具函数 ----
def pick_utm_epsg(lon_deg: float, lat_deg: float) -> int:
    """根据经纬度选一个合适的 UTM EPSG（米制），北半球 326xx / 南半球 327xx。"""
    zone = int((lon_deg + 180) // 6) + 1
    if lat_deg >= 0:
        return 32600 + zone
    else:
        return 32700 + zone


def project_lonlat_to_m(lng: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """WGS84 (lon, lat) -> UTM 米坐标，自动按质心挑选 UTM 区。返回 shape (N,2) 的数组。"""
    lon0, lat0 = float(np.mean(lng)), float(np.mean(lat))
    epsg = pick_utm_epsg(lon0, lat0)
    transformer = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    x, y = transformer.transform(lng, lat)
    return np.column_stack([x, y])


def uniform_samples_in_convex_polygon(poly_xy: np.ndarray, m: int, rng: np.random.Generator) -> np.ndarray:
    """
    在凸多边形内做“严格均匀采样”。比拒绝采样更快更稳。
    用扇形三角剖分（v0, vi, vi+1）+ 按三角形面积做分层采样 + 三角形内均匀采样。
    poly_xy: (K,2) 顶点按顺序（来自 ConvexHull.vertices）构成的凸多边形。
    返回: (m,2)
    """
    assert poly_xy.shape[0] >= 3
    v0 = poly_xy[0]
    # 构造 K-2 个三角形
    A = poly_xy[1:-1]
    B = poly_xy[2:]
    # 三角形面积（向量叉积的一半的绝对值）
    areas = 0.5 * np.abs(np.cross(A - v0, B - v0))
    probs = areas / areas.sum()

    # 先在三角形层面采样索引
    tri_idx = rng.choice(len(probs), size=m, p=probs)
    a = A[tri_idx]
    b = B[tri_idx]
    # 三角形内均匀采样（barycentric）
    r1 = rng.random(m)
    r2 = rng.random(m)
    sqrt_r1 = np.sqrt(r1)
    w0 = 1.0 - sqrt_r1
    w1 = sqrt_r1 * (1.0 - r2)
    w2 = sqrt_r1 * r2
    pts = (w0[:, None] * v0) + (w1[:, None] * a) + (w2[:, None] * b)
    return pts


def coverage_with_kdtree(A_pts_xy: np.ndarray, samples_xy: np.ndarray, r_list_m, workers: int = -1):
    """
    给定 A 类点和采样点，计算到最近 A 点的距离，并对多个 r（米）返回覆盖比例与标准误差。
    返回: {r: (coverage, stderr)}
    """
    if len(A_pts_xy) == 0:
        # 没有 A 点时，覆盖度为 0
        return {float(r): (0.0, 0.0) for r in r_list_m}

    treeA = cKDTree(A_pts_xy)
    d, _ = treeA.query(samples_xy, k=1, workers=workers)  # d: 每个样本到最近 A 的距离（米）
    res = {}
    for r in r_list_m:
        hit = (d <= r)
        p = hit.mean()
        # 二项分布标准误差：sqrt(p(1-p)/M)
        se = float(np.sqrt(p * max(1 - p, 0.0) / len(d)))
        res[float(r)] = (float(p), se)
    return res


# ---- 主流程 ----
def estimate_r_coverage(df: pd.DataFrame,
                        r_list_m=R_LIST_M,
                        M_samples=M,
                        rng: np.random.Generator | None = None) -> pd.DataFrame:
    """
    df: 必含列 ['lng','lat','label']，经纬度(WGS84)，label 含 'A' 与 'B'（大小写均可）
    返回: DataFrame，列 ['r_m','coverage','stderr','samples']
    """
    if rng is None:
        rng = np.random.default_rng()

    # 读取 & 清洗
    required_cols = {'o_lng', 'o_lat', 'label'}
    if not required_cols.issubset(df.columns):
        raise ValueError(f"df 缺少列: {required_cols - set(df.columns)}")

    pts_lon = df['o_lng'].to_numpy(dtype=float)
    pts_lat = df['o_lat'].to_numpy(dtype=float)
    labels = df['label'].astype(str).str.upper().str.strip().to_numpy()

    # 投影到米（UTM）
    pts_xy = project_lonlat_to_m(pts_lon, pts_lat)

    # A 类点
    mask_A = (labels == 'A')
    A_pts_xy = pts_xy[mask_A]

    # 用所有点的凸包当作“区域”
    hull = ConvexHull(pts_xy)
    hull_poly = pts_xy[hull.vertices]  # 顺序顶点

    # 在凸包内均匀采样 M 个点（米坐标）
    samples_xy = uniform_samples_in_convex_polygon(hull_poly, M_samples, rng)

    # 用 KDTree 计算到最近 A 点距离，并给出各 r 的覆盖
    res = coverage_with_kdtree(A_pts_xy, samples_xy, r_list_m, workers=-1)

    out = pd.DataFrame({
        'r_m': list(res.keys()),
        'coverage': [v[0] for v in res.values()],
        'stderr': [v[1] for v in res.values()],
        'samples': [M_samples] * len(res)
    }).sort_values('r_m', ignore_index=True)
    return out


def haversine(lon1, lat1, lon2, lat2):
    """
    计算两点之间的球面距离（米）
    """
    R = 6371000  # 地球半径，单位：米
    lon1, lat1, lon2, lat2 = map(np.radians, [lon1, lat1, lon2, lat2])
    dlon = lon2 - lon1
    dlat = lat2 - lat1

    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon / 2.0) ** 2
    c = 2 * np.arcsin(np.sqrt(a))
    return R * c


# ---- 示例：如何调用 ----
if __name__ == "__main__":
    # 这里给一个小 demo；实际使用时，把 df 换成你的数据即可
    # 假设 df 有三列：lng, lat, label
    # 构造一点虚拟数据：
    nA, nB = 500, 500
    # 让 A、B 在同一城市附近（例：休斯敦）两个簇
    centerA = (-95.36, 29.76)  # lng, lat
    centerB = (-95.42, 29.73)
    jitter = 0.02
    df_demo = pd.DataFrame({
        'o_lng': np.concatenate([
            centerA[0] + jitter * (rng.random(nA) - 0.5),
            centerB[0] + jitter * (rng.random(nB) - 0.5),
        ]),
        'o_lat': np.concatenate([
            centerA[1] + jitter * (rng.random(nA) - 0.5),
            centerB[1] + jitter * (rng.random(nB) - 0.5),
        ]),
        'label': np.array(['A'] * nA + ['B'] * nB)
    })

    result = estimate_r_coverage(df_demo, r_list_m=[100], M_samples=100_000, rng=rng)
    print(result)
