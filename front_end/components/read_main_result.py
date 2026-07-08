import random
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import yaml
import os
import json


# ===============================================================
# Fake Results Generator for Dashboard (FINAL)
# ===============================================================
def read_results(run_id):
    # ---------- Agency: Reliability headline metrics ----------
    # 确定结果路径
    if run_id:
        # 历史实验:使用runs文件夹下的路径
        runner_path = str(run_dir(run_id))
    else:
        # 新实验:使用yaml配置的路径
        with open("../back_end/conf/sim_config.yaml", "r", encoding="utf-8") as file:
            config = dict(yaml.safe_load(file))
        runner_path = config['runner_path']

    # 读取主结果
    with open(os.path.join(runner_path, 'main_res.json'), 'r', encoding="utf-8") as file:
        main_res = json.load(file)

    # 读取agency数据
    rel_df = pd.read_csv(os.path.join(runner_path, 'drt_agency.csv'))

    # Default reliability chart = On-time performance
    selected_metric = 'drt_count'
    selected_cols = [c for c in rel_df.columns.tolist() if selected_metric in c]
    selected_cols = ['Hour'] + selected_cols

    s_df = rel_df[selected_cols]

    updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]

    s_df.columns = updated_s_df_cols

    rel_chart = px.line(s_df, x="Hour", y=updated_s_df_cols)
    rel_chart.update_traces(line=dict(width=4))

    rel_chart.update_xaxes(
        tickvals=list(range(0, len(rel_df) + 1, 6)),  # 对应刻度位置
        ticktext=list(range(6, 6 + len(rel_df)))  # 对应刻度标签
    )

    rel_chart.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor="rgba(240,240,240,0.5)",
        paper_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
        height=300, xaxis_title="Time of Day", yaxis_title="Passenger"
    )

    # ---------- Community:  ----------

    human_groups = ['General', 'Transit-Dependent', 'Choice Rider', 'Mobility-Constrained']
    travel_purposes = ['Home', 'Work', 'Business', 'Shopping', 'Other']
    modal_splits = ['Walking', 'Private Car', 'Fixed Transit', 'DRT', 'FT+DRT']

    sources = []
    targets = []
    values = []

    # 第一层：Human Group → Travel Purpose
    # 为每个人群分配到不同出行目的

    with open(os.path.join(config['runner_path'], 'u_to_t.json'), 'r', encoding="utf-8") as file:
        human_to_purpose = json.load(file)

    for i, group in enumerate(human_groups):
        flows = human_to_purpose[group]
        for j, flow in enumerate(flows):
            sources.append(i)
            targets.append(len(human_groups) + j)
            values.append(flow)

    # 第二层：Travel Purpose → Modal Split
    # 为每个出行目的分配到不同出行方式

    with open(os.path.join(config['runner_path'], 't_to_m.json'), 'r', encoding="utf-8") as file:
        purpose_to_modal = json.load(file)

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

    vehicle_df = pd.read_csv(os.path.join(config['runner_path'], 'vehicle_df.csv'))

    # Default vehicle chart = DRT Utilization
    selected_metric = 'drt_utilization'
    selected_cols = [c for c in vehicle_df.columns.tolist() if selected_metric in c]
    selected_cols = ['Hour'] + selected_cols
    s_df = vehicle_df[selected_cols]
    updated_s_df_cols = [r.rstrip('_' + selected_metric) if selected_metric in r else r for r in s_df.columns]
    s_df.columns = updated_s_df_cols

    vehicle_chart = px.line(s_df, x="Hour", y=updated_s_df_cols)
    vehicle_chart.update_traces(line=dict(width=4))

    vehicle_chart.update_xaxes(
        tickvals=list(range(0, len(vehicle_df) + 1, 6)),  # 对应刻度位置
        ticktext=list(range(6, 6 + len(vehicle_df)))  # 对应刻度标签
    )

    vehicle_chart.update_layout(
        font=dict(size=15, color='#334155'),
        plot_bgcolor="rgba(240,240,240,0.5)",
        paper_bgcolor="white",
        margin=dict(l=10, r=10, t=10, b=10),
        height=300, xaxis_title="Time of Day", yaxis_title="Percent"
    )

    main_res['agency']['reliability']['timeseries'] = rel_chart
    main_res['agency']['reliability']['timeseries_df'] = rel_df

    main_res['vehicle']['timeseries'] = vehicle_chart
    main_res['vehicle']['timeseries_df'] = vehicle_df

    main_res['community']['trip_chart'] = sankey_fig

    return main_res
