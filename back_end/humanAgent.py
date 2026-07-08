from dataclasses import dataclass, asdict


class HumanAgent:

    def __init__(self, human_id, human_name, bus_travel_plan=None, salary=0, has_decision=False,
                 mode=None, path=None, human_type=None, location=None, destination=None, trips=None, curr_idx=0,
                 state=1):
        # trips=None, curr_idx=0, state="idle"
        """
        currently it only contains simple info
        BE AWARE! complex pixel structures (e.g. list in list) may destroy simulator's core function
        @param human_id: human id
        @param human_name: human name
        @param bus_travel_plan: this human's travel plan
        """
        self.human_id = human_id
        self.human_name = human_name
        self.salary = salary
        self.human_type = human_type

        self.bus_travel_plan = bus_travel_plan
        self.has_decision = has_decision
        self.mode = mode
        self.path = path
        self.location = location
        self.destination = destination

        self.trips = trips  # trip queue
        self.curr_idx = curr_idx  # ongoing trip index trips[curr_idx]
        self.state = state  # check Readme
        self.assigned_vehicle = None
        self.waiting_since_tick = None
        self.trip_spd = None
        self.have_take_FT = None
        self.off_boarding_node = None

        self.boarding_time = None
        self.origin_x = None
        self.origin_y = None

    @property
    def curr_trip(self):
        return self.trips[self.curr_idx] if self.curr_idx < len(self.trips) else None

    def advance_trip(self):
        self.curr_idx += 1

    def to_dict(self) -> dict:
        return {
            "human_id": self.human_id,
            "human_name": self.human_name,
            "salary": self.salary,
            "human_type": self.human_type,
            "location": self.location,
            "destination": self.destination,
            "has_decision": self.has_decision,
            "bus_travel_plan": self.bus_travel_plan,
            "mode": self.mode,
            "path": self.path,
            "trips": [t.to_dict() for t in self.trips] if self.trips else None,
            "curr_idx": self.curr_idx,
            "state": self.state,
            "assigned_vehicle": self.assigned_vehicle,
            "waiting_since_tick": self.waiting_since_tick,
            "trip_spd": self.trip_spd,
            "have_take_FT": self.have_take_FT,
            "off_boarding_node": self.off_boarding_node,
            "boarding_time": self.boarding_time,
            "origin_x": self.origin_x,
            "origin_y": self.origin_y,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "HumanAgent":
        trips = [TripDemand.from_dict(x) for x in d["trips"]] if d["trips"] else None
        h = cls(
            human_id=d["human_id"],
            human_name=d["human_name"],
            bus_travel_plan=d["bus_travel_plan"],
            human_type=d["human_type"],
            location=d["location"],
            destination=d["destination"],
            trips=trips,
            state=d["state"],
            mode=d["mode"],
            path=d["path"],
        )
        h.curr_idx = d["curr_idx"]
        h.waiting_since_tick = d["waiting_since_tick"]
        h.salary = d["salary"]
        h.has_decision = d["has_decision"]
        h.assigned_vehicle = d.get("assigned_vehicle", None)
        h.trip_spd = d["trip_spd"]
        h.have_take_FT = d["have_take_FT"]
        h.off_boarding_node = d["off_boarding_node"]
        # new
        h.boarding_time = d.get("boarding_time", None)
        h.origin_x = d.get("origin_x", None)
        h.origin_y = d.get("origin_y", None)

        h.boarding_time = d.get("boarding_time", None)
        h.origin_x = d.get("origin_x", None)
        h.origin_y = d.get("origin_y", None)

        return h

@dataclass
class TripDemand:
    origin: int
    destination: int
    sched_start: int
    trip_type: str
    delay: int = 0
    actual_start: int | None = None
    actual_end: int | None = None
    trip_zone: int = -1
    response_tick: int | None = None
    pickup_tick: int | None = None

    response_time = 0
    pickup_time = 0

    middle_start_time: int | None = None # only for DRT_FT

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TripDemand":
        return cls(**d)
