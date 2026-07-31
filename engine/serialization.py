"""RocketPy serialization + attribute-collection helpers.

Extracted from the former ``src/utils.py`` so the engine's spec/build/result
layer can serialize RocketPy objects without importing any server code. The
gzip ASGI middleware that used to live alongside these helpers now lives in
``src.middleware`` (server-only).
"""

import json
import logging
from datetime import datetime
from typing import Tuple

import numpy as np
from scipy.interpolate import interp1d

from rocketpy import Function, Flight
from rocketpy._encoders import RocketPyEncoder

from engine.views.environment import EnvironmentSimulation
from engine.views.flight import FlightSimulation
from engine.views.motor import MotorSimulation
from engine.views.rocket import RocketSimulation

logger = logging.getLogger(__name__)


class DiscretizeConfig:
    """
    Configuration class for RocketPy function discretization.

    This class allows easy configuration of discretization parameters
    for different types of RocketPy objects and their callable attributes.
    """

    def __init__(
        self, bounds: Tuple[float, float] = (0, 10), samples: int = 200
    ):
        self.bounds = bounds
        self.samples = samples

    @classmethod
    def for_environment(cls) -> 'DiscretizeConfig':
        return cls(bounds=(0, 50000), samples=100)

    @classmethod
    def for_motor(cls) -> 'DiscretizeConfig':
        return cls(bounds=(0, 10), samples=150)

    @classmethod
    def for_rocket(cls) -> 'DiscretizeConfig':
        return cls(bounds=(0, 1), samples=100)

    @classmethod
    def for_flight(cls) -> 'DiscretizeConfig':
        return cls(bounds=(0, 30), samples=200)


class InfinityEncoder(RocketPyEncoder):
    def default(self, o):
        if (
            isinstance(o, Function)
            and not callable(o.source)
            and o.__dom_dim__ == 1
        ):
            size = len(o._domain)
            reduction_factor = 1
            if size > 25:
                reduction_factor = size // 25
            if reduction_factor > 1:
                o = o.set_discrete(
                    o.x_array[0],
                    o.x_array[-1],
                    size // reduction_factor,
                    mutate_self=False,
                )
        if isinstance(o, Flight):
            try:
                o._Flight__evaluate_post_process
            except Exception:
                pass
            solution = np.array(o.solution)
            size = len(solution)
            if size > 25:
                reduction_factor = size // 25
                reduced_solution = np.zeros(
                    (size // reduction_factor, solution.shape[1])
                )
                reduced_scale = np.linspace(
                    solution[0, 0], solution[-1, 0], size // reduction_factor
                )
                for i, col in enumerate(solution.T):
                    reduced_solution[:, i] = interp1d(
                        solution[:, 0], col, assume_sorted=True
                    )(reduced_scale)
                o.solution = reduced_solution.tolist()

            o.flight_phases = None
            o.function_evaluations = None

        return super().default(o)


def rocketpy_encoder(obj):
    """
    Encode a RocketPy object using official RocketPy encoders.

    Uses InfinityEncoder for serialization and reduction.
    """
    json_str = json.dumps(
        obj,
        cls=InfinityEncoder,
        include_outputs=True,
        include_function_data=True,
        discretize=True,
        allow_pickle=False,
    )
    encoded_result = json.loads(json_str)
    return _fix_datetime_fields(encoded_result)


def collect_attributes(obj, attribute_classes=None):
    """Collect and serialize attributes from simulation classes."""
    attribute_classes = attribute_classes or []

    attributes = rocketpy_encoder(obj)
    for attribute_class in attribute_classes:
        _populate_simulation_attributes(obj, attribute_class, attributes)

    return rocketpy_encoder(attributes)


def _populate_simulation_attributes(obj, attribute_class, attributes):
    if not isinstance(attribute_class, type):
        return

    mappings = (
        (FlightSimulation, (), (), {"message", "rocket", "env"}),
        (RocketSimulation, ("rocket",), ("rocket",), {"message", "motor"}),
        (
            MotorSimulation,
            ("rocket", "motor"),
            ("rocket", "motor"),
            {"message"},
        ),
        (EnvironmentSimulation, ("env",), ("env",), {"message"}),
    )

    for klass, source_path, target_path, exclusions in mappings:
        if not issubclass(attribute_class, klass):
            continue

        keys = _annotation_keys(attribute_class, exclusions)
        if not keys:
            return

        source = _resolve_attribute_path(obj, source_path)
        if source is None:
            return

        target = _resolve_attribute_target(attributes, target_path)
        _copy_missing_attributes(source, target, keys)
        return


def _annotation_keys(attribute_class, exclusions):
    annotations = getattr(attribute_class, "__annotations__", {})
    return [key for key in annotations if key not in exclusions]


def _resolve_attribute_path(root, path):
    current = root
    for attr in path:
        if current is None:
            return None
        current = getattr(current, attr, None)
    return current


def _resolve_attribute_target(attributes, path):
    target = attributes
    for key in path:
        target = target.setdefault(key, {})
    return target


def _copy_missing_attributes(source, target, keys):
    for key in keys:
        if key in target:
            continue
        try:
            target[key] = getattr(source, key)
        except AttributeError:
            continue


def _fix_datetime_fields(data):
    """
    Fix datetime fields that RocketPyEncoder converted to lists.
    """
    if isinstance(data, dict):
        fixed = {}
        for key, value in data.items():
            if (
                key in ['date', 'local_date', 'datetime_date']
                and isinstance(value, list)
                and len(value) >= 3
            ):
                # Convert [year, month, day, hour, ...] back to datetime
                try:
                    year, month, day = value[0:3]
                    hour = value[3] if len(value) > 3 else 0
                    minute = value[4] if len(value) > 4 else 0
                    second = value[5] if len(value) > 5 else 0
                    microsecond = value[6] if len(value) > 6 else 0

                    fixed[key] = datetime(
                        year, month, day, hour, minute, second, microsecond
                    )
                except (ValueError, TypeError, IndexError):
                    # If conversion fails, keep the original value
                    fixed[key] = value
            else:
                fixed[key] = _fix_datetime_fields(value)
        return fixed
    if isinstance(data, (list, tuple)):
        return [_fix_datetime_fields(item) for item in data]
    return data
