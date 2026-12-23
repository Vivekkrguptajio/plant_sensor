"""PI points (tags) and their configuration attributes, as in PI System Management Tools."""
from dataclasses import asdict, dataclass


@dataclass
class PIPoint:
    tag: str                 # e.g. "BLR.WTP.P-101.Vibration"
    descriptor: str
    engunits: str
    pointsource: str = "SIM"  # which interface feeds the point
    zero: float = 0.0         # bottom of the expected range
    span: float = 100.0       # size of the expected range
    excdev: float = 0.5       # exception deviation (interface side)
    excmax: int = 600         # max seconds without sending a value
    compdev: float = 1.0      # compression deviation (archive side)
    compmax: int = 28800      # max seconds without archiving a value (8 h, PI default)
    step: int = 0             # 0 = interpolate between values, 1 = step (digital/discrete)

    def as_dict(self):
        return asdict(self)
