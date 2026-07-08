import random
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go


# ===============================================================
# Fake Results Generator for Dashboard (FINAL)
# ===============================================================
def generate_fake_results_for_dashboard():
    # ---------- Agency: Reliability headline metrics ----------

    hours = list(range(1, 25))

    # Build a wide DF with all reliability series the dropdown may select
    rel_df = pd.DataFrame({
        "Hour": hours,
        "overall_drt_count": [random.uniform(75, 95) for _ in hours],
        "zone_1_drt_count": [random.uniform(70, 95) for _ in hours],
        "zone_2_drt_count": [random.uniform(80, 98) for _ in hours],

        "overall_ontime_performance": [random.uniform(75, 95) for _ in hours],
        "zone_1_ontime_performance": [random.uniform(70, 95) for _ in hours],
        "zone_2_ontime_performance": [random.uniform(80, 98) for _ in hours],

        "overall_response_time": [random.uniform(75, 95) for _ in hours],
        "zone_1_response_time": [random.uniform(70, 95) for _ in hours],
        "zone_2_response_time": [random.uniform(80, 98) for _ in hours],

        "overall_pickup_time": [random.uniform(75, 95) for _ in hours],
        "zone_1_pickup_time": [random.uniform(70, 95) for _ in hours],
        "zone_2_pickup_time": [random.uniform(80, 98) for _ in hours],

        "overall_drt_duration": [random.uniform(75, 95) for _ in hours],
        "zone_1_drt_duration": [random.uniform(70, 95) for _ in hours],
        "zone_2_drt_duration": [random.uniform(80, 98) for _ in hours],

        "overall_drt_expired": [random.uniform(75, 95) for _ in hours],
        "zone_1_drt_expired": [random.uniform(70, 95) for _ in hours],
        "zone_2_drt_expired": [random.uniform(80, 98) for _ in hours],

    })
    # Default reliability chart = On-time performance
    selected_metric = 'drt_count'
    selected_cols = [c for c in rel_df.columns.tolist() if selected_metric in c]
    selected_cols = ['Hour'] + selected_cols

    s_df = rel_df[selected_cols]

    updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]

    s_df.columns = updated_s_df_cols

    rel_chart = px.line(s_df, x="Hour", y=updated_s_df_cols)
    rel_chart.update_traces(line=dict(width=4))
    rel_chart.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor="rgba(240,240,240,0.5)",
        paper_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
        height=300, xaxis_title="", yaxis_title=""
    )

    # ---------- Community:  ----------

    human_groups = ['General', 'Transit-Dependent', 'Choice Rider', 'Mobility-Constrained']
    travel_purposes = ['Home', 'Work', 'Business', 'Shopping', 'Other']
    modal_splits = ['Walking', 'Private Car', 'FT', 'DRT', 'FT+DRT']

    sources = []
    targets = []
    values = []

    # 第一层：Human Group → Travel Purpose
    # 为每个人群分配到不同出行目的
    human_to_purpose = {
        'General': [200, 250, 80, 150, 120],  # [Home, Work, Business, Shopping, Other]
        'Transit-Dependent': [180, 220, 40, 100, 10],
        'Choice Rider': [150, 280, 120, 80, 20],
        'Mobility-Constrained': [220, 100, 30, 120, 30]
    }

    for i, group in enumerate(human_groups):
        flows = human_to_purpose[group]
        for j, flow in enumerate(flows):
            sources.append(i)
            targets.append(len(human_groups) + j)
            values.append(flow)

    # 第二层：Travel Purpose → Modal Split
    # 为每个出行目的分配到不同出行方式
    purpose_to_modal = {
        'Home': [80, 120, 200, 150, 200],  # [Walk, Car, FT, DRT, FT+DRT]
        'Work': [100, 200, 280, 120, 150],
        'Business': [20, 150, 50, 30, 20],
        'Shopping': [120, 150, 80, 80, 20],
        'Other': [50, 80, 40, 20, 10]
    }

    purpose_offset = len(human_groups)
    modal_offset = len(human_groups) + len(travel_purposes)

    for i, purpose in enumerate(travel_purposes):
        flows = purpose_to_modal[purpose]
        for j, flow in enumerate(flows):
            sources.append(purpose_offset + i)
            targets.append(modal_offset + j)
            values.append(flow)

    # 创建 Sankey 图
    all_labels = human_groups + travel_purposes + modal_splits

    # 为不同层设置不同颜色
    node_colors = (
            ['#3b82f6', '#8b5cf6', '#ec4899', '#f59e0b'] +  # Human groups - 蓝紫粉橙
            ['#06b6d4', '#14b8a6', '#10b981', '#84cc16', '#eab308'] +  # Travel purposes - 青绿系
            ['#10b981', '#ef4444', '#f97316', '#eab308', '#06b6d4']  # Modal splits - 绿红橙黄蓝
    )

    sankey_fig = go.Figure(data=[go.Sankey(
        node=dict(
            pad=20,
            thickness=25,
            line=dict(color='white', width=1),
            label=all_labels,
            color=node_colors,
            customdata=all_labels,
            hovertemplate='%{customdata}<br>%{value} trips<extra></extra>'
        ),
        link=dict(
            source=sources,
            target=targets,
            value=values,
            color='rgba(150, 150, 150, 0.2)',
            hovertemplate='%{source.label} → %{target.label}<br>%{value} trips<extra></extra>'
        )
    )])

    sankey_fig.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor='rgba(0,0,0,0)',
        paper_bgcolor='rgba(0,0,0,0)',
        margin=dict(l=10, r=10, t=10, b=10),
        height=300
    )

    vehicle_df = pd.DataFrame({
        "Hour": hours,
        "overall_drt_utilization": [random.uniform(60, 85) for _ in hours],
        "zone_1_drt_utilization": [random.uniform(55, 80) for _ in hours],
        "zone_2_drt_utilization": [random.uniform(65, 90) for _ in hours],

        "overall_bus_utilization": [random.uniform(70, 90) for _ in hours],
        "zone_1_bus_utilization": [random.uniform(65, 85) for _ in hours],
        "zone_2_bus_utilization": [random.uniform(75, 95) for _ in hours],

        "overall_drt_load": [random.uniform(2, 5) for _ in hours],
        "zone_1_drt_load": [random.uniform(1.5, 4.5) for _ in hours],
        "zone_2_drt_load": [random.uniform(2.5, 5.5) for _ in hours],

        "overall_bus_load": [random.uniform(15, 30) for _ in hours],
        "zone_1_bus_load": [random.uniform(12, 28) for _ in hours],
        "zone_2_bus_load": [random.uniform(18, 32) for _ in hours],
    })

    # Default vehicle chart = DRT Utilization
    selected_metric = 'drt_utilization'
    selected_cols = [c for c in vehicle_df.columns.tolist() if selected_metric in c]
    selected_cols = ['Hour'] + selected_cols
    s_df = vehicle_df[selected_cols]
    updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]
    s_df.columns = updated_s_df_cols

    vehicle_chart = px.line(s_df, x="Hour", y=updated_s_df_cols)
    vehicle_chart.update_traces(line=dict(width=4))
    vehicle_chart.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor="rgba(240,240,240,0.5)",
        paper_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
        height=300, xaxis_title="", yaxis_title=""
    )

    return {
        "agency": {
            "reliability": {
                "drt_count": 1,
                "ontime_performance": 1,
                "response_time": 1,
                "pickup_time": 1,
                "drt_duration": 1,
                "drt_revenue": 1,
                'drt_expired': 1,
                "timeseries": rel_chart,  # default fig for initial load
                "timeseries_df": rel_df  # DF used by dropdown
            },
        },
        "vehicle": {
            "drt_utilization": round(random.uniform(65, 80), 1),
            "bus_utilization": round(random.uniform(75, 88), 1),
            "drt_load": round(random.uniform(2.5, 4.5), 1),
            "bus_load": round(random.uniform(18, 28), 1),
            "drt_travel_distance": round(random.uniform(150, 300), 1),
            "timeseries": vehicle_chart,
            "timeseries_df": vehicle_df
        },
        "community": {
            "trip_chart": sankey_fig,
            "total_trips": 1,
            "trip_travel_time": 1,
            "drt_service_rate": 1,
            "ft_service_rate": 1,
            "drt_ft_service_rate": 1,
        },
    }
