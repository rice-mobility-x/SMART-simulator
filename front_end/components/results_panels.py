"""
Results panels components for the SMART Simulator dashboard (revised design)
"""
from dash import html, dcc

def create_vehicle_bus_block(empty_fig):
    """Vehicle & Bus Metrics"""
    return html.Div(className='card vehicle-bus-card', children=[
        html.Div(className='section-title', children='FT & DRT Operations'),

        # Key metrics row
        html.Div(className='polygon-metrics-grid', children=[
            html.Div(className='metric-item headline', children=[
                html.Div(className='metric-value', id='drt-utilization', children='--'),
                html.Div(className='metric-label', children='DRT Utilization (%)'),
            ]),

            html.Div(className='metric-item headline', children=[
                html.Div(className='metric-value', id='bus-utilization', children='--'),
                html.Div(className='metric-label', children='Bus Utilization (%)'),
            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='drt-load', children='--'),
                html.Div(className='metric-label', children='DRT Load (passengers)'),
            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='bus-load', children='--'),
                html.Div(className='metric-label', children='Bus Load (passengers)'),
            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='drt-travel-distance', children='--'),
                html.Div(className='metric-label', children='DRT Travel Distance (miles)'),
            ]),
        ]),

        # Multi-line time series
        html.Div(className='charts-row', children=[
            html.Div(className='chart-controls', children=[
                dcc.Dropdown(
                    id='vehicle-metric-dropdown',
                    options=[
                        {'label': 'DRT Utilization', 'value': 'drt_utilization'},
                        {'label': 'DRT Load', 'value': 'drt_load'},
                        {'label': 'FT Load', 'value': 'bus_load'}
                    ],
                    value='drt_utilization',
                    className='metric-dropdown'
                )
            ]),
            dcc.Graph(id='vehicle-timeseries', figure=empty_fig(), style={'height': '100%', 'minHeight': '250px'},
                      config={'responsive': True})
        ])
    ])


def create_agency_reliability_block(empty_fig):
    """Agency Metrics - Reliability & Rider Experience"""
    return html.Div(className='card agency-reliability-card', children=[
        html.Div(className='section-title', children='DRT Agency'),

        # Key metrics row
        html.Div(className='polygon-metrics-grid', children=[

            html.Div(className='metric-item headline', children=[
                html.Div(className='metric-value', id='drt-count', children='--'),
                html.Div(className='metric-label', children='Service Provided'),
            ]),

            html.Div(className='metric-item headline', children=[
                html.Div(className='metric-value', id='ontime-performance', children='--'),
                html.Div(className='metric-label', children='On-time Performance (%)'),
            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='response-time', children='--'),
                html.Div(className='metric-label', children='Response Time (s)'),
            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='pickup-time', children='--'),
                html.Div(className='metric-label', children='Pickup Time (min)'),
            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='drt-duration', children='--'),
                html.Div(className='metric-label', children='Onboard Duration (min)')
            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='drt-revenue', children='--'),
                html.Div(className='metric-label', children='Revenue ($)'),

            ]),

            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='drt-expired', children='--'),
                html.Div(className='metric-label', children='Expired'),
            ]),
        ]),

        # Multi-line time series
        html.Div(className='charts-row', children=[
            html.Div(className='chart-controls', children=[
                dcc.Dropdown(
                    id='reliability-metric-dropdown',
                    options=[
                        {'label': 'Service Provided', 'value': 'drt_count'},
                        {'label': 'On-time Performance', 'value': 'ontime_performance'},
                        {'label': 'Response Time', 'value': 'response_time'},
                        {'label': 'Pickup Time', 'value': 'pickup_time'},
                        {'label': 'Onboard Duration', 'value': 'drt_duration'},
                        {'label': 'Expired', 'value': 'drt_expired'}

                    ],
                    value='drt_count',
                    className='metric-dropdown'
                )
            ]),
            dcc.Graph(id='reliability-timeseries', figure=empty_fig(), style={'height': '100%', 'minHeight': '250px'},
                      config={'responsive': True})
        ])
    ])


def create_community_block(empty_fig):
    """Community Metrics - Trip Purpose Distribution"""
    return html.Div(className='card community-card', children=[
        html.Div(className='section-title', children='Community'),

        html.Div(className='polygon-metrics-grid', children=[
            html.Div(className='metric-item headline', children=[
                html.Div(className='metric-value', id='total-trips', children='--'),
                html.Div(className='metric-label', children='Total Trips')
            ]),
            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='trip-travel-time', children='--'),
                html.Div(className='metric-label', children='Average Travel Time (min)')
            ]),
            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='drt-service-rate', children='--'),
                html.Div(className='metric-label', children='DRT Service Rate (%)')
            ]),
            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='ft-service-rate', children='--'),
                html.Div(className='metric-label', children='FT Service Rate (%)')
            ]),
            html.Div(className='metric-item', children=[
                html.Div(className='metric-value', id='drt-ft-service-rate', children='--'),
                html.Div(className='metric-label', children='DRT+FT Service Rate (%)')
            ])
        ]),

        # Distribution chart
        html.Div(className='charts-row', children=[
            dcc.Graph(
                id='human-modal-sankey',
                figure=empty_fig(),
                style={'height': '100%', 'minHeight': '250px'},
                config={'responsive': True}
            )
        ])
    ])


def create_results_panels(empty_fig):
    """Assemble the results cards with revised blocks"""
    return html.Div(id='results-cards', children=[

        html.Div(className='results-row', children=[
            create_community_block(empty_fig)
        ]),

        # Block 1: Agency (Reliability & Efficiency stacked vertically)
        html.Div(className='results-row', children=[
            create_agency_reliability_block(empty_fig)
        ]),

        html.Div(className='results-row', children=[
            create_vehicle_bus_block(empty_fig)
        ])

    ])
