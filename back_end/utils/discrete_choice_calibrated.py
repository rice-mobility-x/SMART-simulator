import math
import random
import numpy as np

try:
    from utils.ut_funs import yen_k_shortest_paths
except ModuleNotFoundError:
    from ut_funs import yen_k_shortest_paths
from scipy.special import softmax

# we need to update the following to be calibrated for car (instead of taxi), walking and bus
# we need two more modes which are paratransit (door to door) and paratransit (connect to fixed transit)
# we also need an optional input which is saying whether both modes are available or specifies which one (default is both)

# let's update this following the instructions below:
# first, note that the agent attributes that we are using is all we have and we cannot change any other part of the simulator.
# so we shuold only use them. for instance, since we dont have taxi, we shuold use the related params of taxi for car if appropriate, etc or esimate the ones for paratransit based on what we have
# still we need to have comments for the ones we are missing in case we can add them later to the features of agents in other parts

# second, we assign a segment based on the proabilities like this to each agent:
# Segment distribution from Birmingham survey
# SEGMENT_PROBABILITIES = {
#     'general': 0.380117,
#     'transit_dependent': 0.210526,
#     'choice_rider': 0.208577,
#     'mobility_constrained': 0.200780
# }
# SEGMENT_INDEX_MAP = {
#     'transit_dependent': 0,
#     'general': 1,
#     'choice_rider': 2,
#     'mobility_constrained': 3
# }

# third, the output should remain the same as well.

# forth, for walking, let's have a thresholds where if it is higher than that, the utility becomes basically infeasible, the dafult should be a high value.

# fifth, we want to also have an input that is determining whether the agent has options to pick between microtransit, or only gets to pick a certain one of them (so three optinos).
# the defauls shuold be set to both. if it is only one of them, the other one should not be considered as a choice.

# Parameter names for five-mode system
param_names = [
    # Bus parameters
    "alpha_bus", "beta_travel_time_bus", "beta_waiting_time_bus",
    "beta_num_of_transfers", "beta_transfer_time_bus", "beta_cost_bus",
    "lambda_cost_bus", "theta_cost_bus",

    # Car parameters (replacing taxi)
    "alpha_car", "beta_travel_time_car", "beta_cost_car",
    "lambda_cost_car", "theta_cost_car",

    # Door-to-door microtransit parameters
    "alpha_micro_door", "beta_travel_time_micro_door", "beta_waiting_time_micro_door",
    "beta_cost_micro_door", "lambda_cost_micro_door", "theta_cost_micro_door",

    # Feeder microtransit parameters
    "alpha_micro_feeder", "beta_travel_time_micro_feeder", "beta_waiting_time_micro_feeder",
    "beta_transfer_micro", "beta_transfer_time_micro", "beta_cost_micro_feeder",
    "lambda_cost_micro_feeder", "theta_cost_micro_feeder",

    # Walk parameters
    "alpha_walk", "beta_travel_time_walk"
]

# Segment distribution from Birmingham survey
SEGMENT_PROBABILITIES = {
    'general': 0.380117,
    'transit_dependent': 0.210526,
    'choice_rider': 0.208577,
    'mobility_constrained': 0.200780
}

SEGMENT_INDEX_MAP = {
    'transit_dependent': 0,
    'general': 1,
    'choice_rider': 2,
    'mobility_constrained': 3
}


def flatten_param_dict_to_array(param_dict, num_types=4):
    """Convert parameter dictionary to array format"""
    param_array = {}
    for key, value in param_dict.items():
        *name_parts, idx = key.rsplit("_", 1)
        try:
            idx = int(idx)
        except ValueError:
            continue
        param_name = "_".join(name_parts)

        if param_name not in param_array:
            param_array[param_name] = np.zeros(num_types)

        param_array[param_name][idx] = value

    return param_array


def param_array_to_matrix(param_array, param_names):
    """Convert parameter array to matrix for vectorized computation"""
    return np.array(np.stack([param_array.get(name, np.zeros(4)) for name in param_names], axis=1))


def assign_segments(n_agents, seed=None):
    """
    Assign segments to agents based on Birmingham probabilities

    :param n_agents: Number of agents
    :param seed: Random seed for reproducibility
    :return: np.ndarray of segment indices
    """
    if seed is not None:
        np.random.seed(seed)

    segments = list(SEGMENT_PROBABILITIES.keys())
    probs = list(SEGMENT_PROBABILITIES.values())

    # Draw segments for all agents
    segment_names = np.random.choice(segments, size=n_agents, p=probs)

    # Convert to indices
    segment_indices = np.array([SEGMENT_INDEX_MAP[seg] for seg in segment_names])

    return segment_indices


class ChoiceAlternative:
    def __init__(self, mode, path, attributes):
        self.mode = mode
        self.path = path
        self.attributes = attributes
        self.utility = None

    def __repr__(self):
        if self.utility is not None:
            return f"Choice(mode={self.mode}, path={self.path}, utility={self.utility:.2f})"
        else:
            return f"Choice(mode={self.mode}, path={self.path})"


class LogitModel:
    def __init__(self, params, walk_threshold=60.0):
        """
        Initialize five-mode logit model

        :param params: Dictionary of calibrated parameters
        :param walk_threshold: Maximum walking time in minutes (default 60)
        """
        self.params = params
        self.walk_threshold = walk_threshold
        param_array = flatten_param_dict_to_array(params, num_types=4)
        self.param_matrix = param_array_to_matrix(param_array, param_names)

    def compute_utility(self, taxi_choices_matrix, bus_choices_matrix, param_matrix,
                        human_type_vec, microtransit_availability='both'):
        """
        Computes utility for all five modes using existing taxi/bus matrices

        :param taxi_choices_matrix: np.ndarray, shape=(n, a, 4)
            Reused for car and microtransit. Features:
            [fly_distance, cost, travel_time, waiting_time]
        :param bus_choices_matrix: np.ndarray, shape=(n, b, 6)
            Bus choices. Features:
            [fly_distance, transfer_time, cost, travel_time, waiting_time, num_transfers]
        :param param_matrix: np.ndarray, shape=(4, 30)
            Parameter matrix with 4 segment types and 30 parameters per type
        :param human_type_vec: np.ndarray, shape=(n,)
            Each person's segment ∈ {0,1,2,3}
        :param microtransit_availability: str
            'both', 'door_only', 'feeder_only' - which microtransit modes are available
        :return:
            utilities: np.ndarray, shape=(n, total_alternatives)
        """

        n, a, _ = taxi_choices_matrix.shape
        _, b, _ = bus_choices_matrix.shape

        # Get parameters for each agent based on segment
        user_params = param_matrix[human_type_vec]  # shape: (n, 30)

        # === BUS UTILITY (indices 0-7) ===
        alpha_bus = user_params[:, 0][:, None]
        beta_tt_bus = user_params[:, 1][:, None]
        beta_wait_bus = user_params[:, 2][:, None]
        beta_transfers = user_params[:, 3][:, None]
        beta_transfer_time = user_params[:, 4][:, None]
        beta_cost_bus = user_params[:, 5][:, None]
        lambda_bus = user_params[:, 6][:, None]
        theta_bus = user_params[:, 7][:, None]

        # Extract bus features
        fly_distance_bus = bus_choices_matrix[:, :, 0]
        transfer_time_bus = bus_choices_matrix[:, :, 1]
        cost_bus = bus_choices_matrix[:, :, 2]
        travel_time_bus = bus_choices_matrix[:, :, 3]
        waiting_time_bus = bus_choices_matrix[:, :, 4]
        num_transfers = bus_choices_matrix[:, :, 5]

        cost_term_bus = ((fly_distance_bus / theta_bus) ** lambda_bus) * cost_bus

        bus_utility = (
                alpha_bus +
                beta_tt_bus * travel_time_bus +
                beta_wait_bus * waiting_time_bus +
                beta_transfers * num_transfers +
                beta_transfer_time * transfer_time_bus +
                beta_cost_bus * cost_term_bus
        )  # shape: (n, b)

        # === CAR UTILITY (indices 8-12) - using taxi matrix ===
        alpha_car = user_params[:, 8][:, None]
        beta_tt_car = user_params[:, 9][:, None]
        beta_cost_car = user_params[:, 10][:, None]
        lambda_car = user_params[:, 11][:, None]
        theta_car = user_params[:, 12][:, None]

        # Use taxi matrix for car (ignore waiting time)
        fly_distance_car = taxi_choices_matrix[:, :, 0]
        cost_car = taxi_choices_matrix[:, :, 1] * 0.5  # Adjust cost (gas+parking vs taxi fare)
        travel_time_car = taxi_choices_matrix[:, :, 2] * 0.7  # Cars typically faster
        # TODO: Future enhancement - add parking search time and cost as separate attributes

        cost_term_car = ((fly_distance_car / theta_car) ** lambda_car) * cost_car

        car_utility = (
                alpha_car +
                beta_tt_car * travel_time_car +
                beta_cost_car * cost_term_car
        )  # shape: (n, a)

        # === DOOR-TO-DOOR MICROTRANSIT (indices 13-18) ===
        alpha_micro_door = user_params[:, 13][:, None]
        beta_tt_micro_door = user_params[:, 14][:, None]
        beta_wait_micro_door = user_params[:, 15][:, None]
        beta_cost_micro_door = user_params[:, 16][:, None]
        lambda_micro_door = user_params[:, 17][:, None]
        theta_micro_door = user_params[:, 18][:, None]

        # Use taxi matrix for door-to-door micro
        cost_micro_door = taxi_choices_matrix[:, :, 1] * 0.8  # Slightly cheaper than old taxi
        travel_time_micro_door = taxi_choices_matrix[:, :, 2] * 0.9  # Slightly more direct than bus
        waiting_time_micro_door = taxi_choices_matrix[:, :, 3] * 1.2  # Longer wait than taxi
        # TODO: Future enhancement - add booking complexity penalty

        cost_term_micro_door = ((fly_distance_car / theta_micro_door) ** lambda_micro_door) * cost_micro_door

        micro_door_utility = (
                alpha_micro_door +
                beta_tt_micro_door * travel_time_micro_door +
                beta_wait_micro_door * waiting_time_micro_door +
                beta_cost_micro_door * cost_term_micro_door
        )  # shape: (n, a)

        # === FEEDER MICROTRANSIT (indices 19-25) ===
        alpha_micro_feeder = user_params[:, 19][:, None]
        beta_tt_micro_feeder = user_params[:, 20][:, None]
        beta_wait_micro_feeder = user_params[:, 21][:, None]
        beta_transfer_micro = user_params[:, 22][:, None]
        beta_transfer_time_micro = user_params[:, 23][:, None]
        beta_cost_micro_feeder = user_params[:, 24][:, None]
        lambda_micro_feeder = user_params[:, 25][:, None]
        theta_micro_feeder = user_params[:, 26][:, None]

        # Combine taxi (for micro leg) and bus (for fixed route leg)
        # Assume micro handles first/last mile (30% of trip)
        micro_portion = 0.3
        bus_portion = 0.7

        travel_time_feeder = (taxi_choices_matrix[:, :, 2] * micro_portion +
                              travel_time_bus * bus_portion)
        waiting_time_feeder = taxi_choices_matrix[:, :, 3]  # Wait for micro
        cost_feeder = taxi_choices_matrix[:, :, 1] * 0.4 + cost_bus  # Combined fare
        transfer_count = np.ones_like(travel_time_bus)  # Always 1 transfer
        transfer_time_feeder = np.full_like(travel_time_bus, 5.0)  # 5 min transfer
        # TODO: Future enhancement - add service coverage area constraints

        cost_term_feeder = ((fly_distance_bus / theta_micro_feeder) ** lambda_micro_feeder) * cost_feeder

        micro_feeder_utility = (
                alpha_micro_feeder +
                beta_tt_micro_feeder * travel_time_feeder +
                beta_wait_micro_feeder * waiting_time_feeder +
                beta_transfer_micro * transfer_count +
                beta_transfer_time_micro * transfer_time_feeder +
                beta_cost_micro_feeder * cost_term_feeder
        )  # shape: (n, b)

        # === WALK UTILITY (indices 27-28) ===
        alpha_walk = user_params[:, 27][:, None]
        beta_tt_walk = user_params[:, 28][:, None]

        # Convert distance to walk time (3 mph = 20 min/mile)
        walk_time = fly_distance_car * 20  # Using car distance as proxy

        # Apply threshold - make infeasible if too far
        walk_utility = np.where(
            walk_time <= self.walk_threshold,
            alpha_walk + beta_tt_walk * walk_time,
            -999  # Effectively removes from choice set
        )  # shape: (n, a)

        # === HANDLE MICROTRANSIT AVAILABILITY ===
        if microtransit_availability == 'door_only':
            micro_feeder_utility[:] = -999
        elif microtransit_availability == 'feeder_only':
            micro_door_utility[:] = -999
        elif microtransit_availability != 'both':
            raise ValueError(f"Invalid microtransit_availability: {microtransit_availability}")

        # === CONCATENATE ALL UTILITIES ===
        # Order: car alternatives, bus alternatives, micro_door, micro_feeder, walk
        utilities = np.concatenate([
            car_utility,  # shape (n, a)
            bus_utility,  # shape (n, b)
            micro_door_utility,  # shape (n, a)
            micro_feeder_utility,  # shape (n, b)
            walk_utility  # shape (n, a)
        ], axis=1)

        return utilities

    @staticmethod
    def sample_from_utilities(utilities, drt_ft=None, drt_alone=None, dispatcher_method='B',
                              choice_mutli=None):

        # Replace -999 with very negative but finite value for stable softmax
        if choice_mutli is None:
            choice_mutli = ['A', 'B', 'C', 'D']

        utilities = np.where(utilities == -999, -100, utilities)

        if drt_ft is not None:
            utilities[:, 2] += (-100) * (1 - drt_ft)
        if drt_alone is not None:
            utilities[:, 3] += (-100) * (1 - drt_alone)

        if dispatcher_method == 'A':
            utilities[:, 3] += (-100)

        if 'A' not in choice_mutli:
            utilities[:, 0] += (-100)

        if 'B' not in choice_mutli:
            utilities[:, 1] += (-100)
            utilities[:, 3] += (-100)

        if 'C' not in choice_mutli:
            utilities[:, 2] += (-100)
            utilities[:, 3] += (-100)

        if 'D' not in choice_mutli:
            utilities[:, 4] += (-100)

        prob_matrix = softmax(utilities, axis=1)

        random_values = np.random.rand(utilities.shape[0])
        cdf_matrix = np.cumsum(prob_matrix, axis=1)
        chosen_indices = (random_values[:, None] > cdf_matrix).sum(axis=1)

        return chosen_indices


if __name__ == "__main__":
    # Example usage with calibrated parameters
    import yaml

    # Load calibrated parameters
    with open('../conf/calibrated_parameters_five_modes.yaml', 'r') as f:
        params = yaml.safe_load(f)

    # Initialize model
    model = LogitModel(params, walk_threshold=45.0)

    # Example matrices (would come from simulation)
    n_agents = 100
    n_alternatives = 1

    # Assign segments to agents
    agent_segments = assign_segments(n_agents, seed=42)

    # Mock choice matrices
    taxi_matrix = np.random.rand(n_agents, n_alternatives, 4)
    bus_matrix = np.random.rand(n_agents, n_alternatives, 6)

    # Compute utilities
    s_utilities = model.compute_utility(
        taxi_matrix,
        bus_matrix,
        model.param_matrix,
        agent_segments,
        microtransit_availability='both'
    )

    # Sample choices
    choices = model.sample_from_utilities(s_utilities)

    print(f"Agent segments: {agent_segments[:10]}")
    print(f"Chosen alternatives: {choices[:10]}")
