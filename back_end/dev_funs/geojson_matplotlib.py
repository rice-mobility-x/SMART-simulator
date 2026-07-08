# ===============================================================
# 完整修复：地图更新 + 多边形点击
# ===============================================================

# 步骤1: 在 layout 中添加触发器
# ===============================================================
dcc.Store(id='map-trigger', data=0, storage_type='memory'),


# ===============================================================
# 步骤2: 中间层 - 检查是否需要更新地图
# ===============================================================
@dash_app.callback(
    Output('map-trigger', 'data'),
    Input('runs-store', 'data'),
    Input('polygons-store', 'data'),
    State('map-trigger', 'data'),
    prevent_initial_call=False
)
def check_map_update_needed(runs_store, poly_store, current_trigger):
    """只在真正需要更新地图时才发送信号"""

    active = runs_store.get('active')
    polygons = (poly_store or {}).get('polygons', [])

    import hashlib
    state_str = json.dumps({
        'active': active,
        'polygons': polygons
    }, sort_keys=True)
    state_hash = hashlib.md5(state_str.encode()).hexdigest()

    if current_trigger == 0:
        return state_hash

    if current_trigger != state_hash:
        return state_hash

    return dash.no_update


# ===============================================================
# 步骤3: 地图更新回调（注意：这是一个独立的完整函数）
# ===============================================================
@dash_app.callback(
    Output('map-leaflet', 'children'),
    Output('polygon-info-panel', 'style'),
    Input('map-trigger', 'data'),
    State('runs-store', 'data'),
    State('polygons-store', 'data'),
    prevent_initial_call=False
)
def update_main_view(trigger, store, poly_store):
    """只在收到触发信号时更新地图"""

    print(f"🗺️ Map updating (trigger: {trigger})")

    runs = store.get('runs', [])
    active = store.get('active')
    polygons = (poly_store or {}).get('polygons', [])

    # 创建基础地图瓦片
    base_tile = dl.TileLayer(
        url='https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png',
        attribution='&copy; OpenStreetMap contributors &copy; CARTO'
    )

    map_children = [base_tile]

    # Parameter page - 显示轨迹和多边形
    if active is None:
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

    # Results page - 显示多边形
    map_children = add_polygons_to_leaflet(map_children, polygons)
    return (map_children, {'display': 'block'})


# ===============================================================
# 步骤4: 确保 add_polygons_to_leaflet 函数正确添加可点击的多边形
# 找到原来的 add_polygons_to_leaflet 函数，确保它是这样的：
# ===============================================================
def add_polygons_to_leaflet(map_children, polygons):
    """添加多边形到地图，确保可点击"""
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
            # 闭合多边形 - 确保添加了正确的 id 和 n_clicks
            map_children.append(
                dl.Polygon(
                    positions=[positions],
                    color=color,
                    weight=3,
                    fillOpacity=0.25,
                    id={'type': 'polygon', 'id': p['id']},
                    n_clicks=0,  # 重要：初始化点击计数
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


# ===============================================================
# 步骤5: 同步多边形回调
# ===============================================================
@dash_app.callback(
    Output('polygons-store', 'data', allow_duplicate=True),
    Input('runs-store', 'data'),
    State('polygons-store', 'data'),
    prevent_initial_call=True
)
def sync_polygons_on_run_switch(runs_store, poly_store):
    """当切换实验时同步多边形"""

    active = runs_store.get('active')

    if active is None:
        return dash.no_update

    runs = runs_store.get('runs', [])
    active_run = next((r for r in runs if r['id'] == active), None)

    if not active_run:
        return dash.no_update

    run_polygons = active_run.get('polygons', [])
    poly_store = poly_store or {}
    current_polygons = poly_store.get('polygons', [])

    # 严格比较
    if json.dumps(run_polygons, sort_keys=True) == json.dumps(current_polygons, sort_keys=True):
        return dash.no_update

    print(f"🔄 Syncing polygons for {active}: {len(run_polygons)} polygons")

    poly_store['polygons'] = run_polygons
    poly_store['current'] = None
    poly_store['selected'] = None

    return poly_store


# ===============================================================
# 步骤6: 确保多边形点击回调存在且正确
# ===============================================================
@dash_app.callback(
    Output('selected-polygon-store', 'data'),
    Output('polygon-info-content', 'children'),
    Input({'type': 'polygon', 'id': ALL}, 'n_clicks'),
    State('polygons-store', 'data'),
    State('runs-store', 'data'),
    prevent_initial_call=True
)
def handle_polygon_click(n_clicks_list, poly_store, runs_store):
    """处理多边形点击事件"""

    print(f"🖱️ Polygon click detected: {n_clicks_list}")

    if not any(n_clicks_list) or not poly_store:
        return None, 'Click on an operating zone to view simulation results'

    active = runs_store.get('active')
    if not active:
        return None, 'Click on an operating zone to view simulation results'

    ctx_id = ctx.triggered_id
    if not ctx_id:
        return None, 'Click on an operating zone to view simulation results'

    polygon_id = ctx_id['id']
    print(f"📍 Selected polygon: {polygon_id}")

    polygons = poly_store.get('polygons', [])
    selected_polygon = next((p for p in polygons if p['id'] == polygon_id), None)

    if not selected_polygon:
        return None, 'Selected zone not found'

    polygon_name = selected_polygon.get('name', polygon_id)

    # 获取当前run的run_id
    runs = runs_store.get('runs', [])
    active_run = next((r for r in runs if r['id'] == active), None)
    run_id = active_run.get('run_id') if active_run else None

    try:
        results = read_zone_result(polygon_id, polygon_name, run_id)
        content = build_polygon_info_content(results)
        print(f"✅ Zone results loaded for {polygon_name}")
        return polygon_id, content
    except Exception as e:
        print(f"❌ Error loading zone results: {e}")
        return polygon_id, f'Error loading results: {str(e)}'

# ===============================================================
# 调试提示
# ===============================================================
# 如果多边形仍然不显示，检查：
# 1. polygons 数据格式是否正确（有 points, closed=True）
# 2. 在控制台查看 "🔄 Syncing polygons" 消息，确认有多边形
# 3. 点击多边形时查看 "🖱️ Polygon click detected" 消息
# 4. 确认 read_zone_result 函数能正确读取数据