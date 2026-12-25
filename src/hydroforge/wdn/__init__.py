"""WDN / EPANET-specific modelling package.

This package contains all HydroForge code that depends on EPANET / WDN
concepts (WNTR models, ``.inp`` files, ``EPANETNetworkGraph``). It sits on
top of the generic packages
(``hydroforge.auxiliary``, ``hydroforge.uncertainty``,
``hydroforge.sampling``, ``hydroforge.measurements``) and may import from
them, but the reverse is never allowed: top-level generic packages must
never import from ``hydroforge.wdn``.

Subpackages
-----------
backends
    Simulation backend facade (WNTR, TSNet, TSNetPlus, PTSNet).
epanetfile_io
    Typed EPANET ``.inp`` parse / edit / write.
graphs
    ``EPANETNetworkGraph``.
visualization
    ``EPANETGraphPlotter`` for plotting WDN graphs.
modifiers
    WNTR model and graph modifiers.
networks
    ``JunctionLeaks`` and WNTR component selectors.
measurements
    Sensor placement and the sensor-network graph (depends on :mod:`graphs`).
uncertainty
    WNTR-specific application of realized parameter and sensor values.
"""

from .backends import Backend, BackendName, get_backend
from .epanetfile_io import EPANETNetworkModelIO
from .graphs import EPANETNetworkGraph
from .mapping import (
    GenericModelMapper,
    ModelMapper,
    SimulationInstance,
    SimulationResult,
    UncertainModel,
    resolve_sensor_parameter_references,
)

__all__ = [
    "Backend",
    "BackendName",
    "get_backend",
    "EPANETNetworkGraph",
    "EPANETGraphPlotter",
    "EPANETNetworkModelIO",
    "GenericModelMapper",
    "ModelMapper",
    "SimulationInstance",
    "SimulationResult",
    "UncertainModel",
    "resolve_sensor_parameter_references",
]


def __getattr__(name: str):
    # Lazy: EPANETGraphPlotter pulls in matplotlib/TkAgg, which must not be
    # imported merely by importing hydroforge.wdn (e.g. headless backend use).
    if name == "EPANETGraphPlotter":
        from .visualization import EPANETGraphPlotter

        return EPANETGraphPlotter
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(__all__)
