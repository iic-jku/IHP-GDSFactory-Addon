"""Waveguide and transmission line primitives for the IHP PDK."""

import warnings
from math import exp, log, sqrt
from typing import get_args

import gdsfactory as gf
from gdsfactory.cross_section import port_names_electrical, port_types_electrical
from gdsfactory.typings import CrossSectionSpec, LayerSpec

from .. import tech
from .resistors import LvsresLayer, lvsres


def _get_stack_geometry(
    signal_cross_section: CrossSectionSpec,
    ground_cross_section: CrossSectionSpec,
) -> tuple[float, float]:
    """Extract stack height and signal layer thickness from the active PDK.

    Args:
        signal_cross_section: Cross-section spec for the signal layer.
        ground_cross_section: Cross-section spec for the ground layer.

    Returns:
        Tuple of (stack_height, signal_layer_thickness) in um.
    """
    layers = gf.get_active_pdk().get_layer_stack().layers

    keys = list(layers.keys())
    start = keys.index(ground_cross_section.split("_")[0])
    end = keys.index(signal_cross_section.split("_")[0])

    if start < end:
        stack_height = 0
        for k in keys[start + 1 : end]:
            stack_height += layers[k].thickness

        signal_layer_thickness = layers[keys[end]].thickness

    else:
        stack_height = 0
        for k in keys[end + 1 : start]:
            stack_height += layers[k].thickness

        signal_layer_thickness = layers[keys[end]].thickness

    return stack_height, signal_layer_thickness


def _calculate_effective_dielectric_constant(
    signal_cross_section: CrossSectionSpec = "topmetal2_routing",
    ground_cross_section: CrossSectionSpec = "metal5_routing",
    e_r: float = 4.1,
) -> float:
    """Calculate the effective dielectric constant for a coplanar waveguide.

    Uses a common approximation that depends on the ratio of width to stack height.
    Approximation from https://wellerpcb.com/pcb-layout-design/impedance-calculation-for-embedded-microstrip-trace-type/

    Args:
        e_r: Relative permittivity of the substrate.
        signal_cross_section: Cross-section spec for the signal layer.
        ground_cross_section: Cross-section spec for the ground layer.

    Returns:
        Estimated effective dielectric constant.
    """
    if isinstance(ground_cross_section, list):
        return e_r

    h_p, t = _get_stack_geometry(signal_cross_section, ground_cross_section)

    # calculate distance from signal layer to surface
    signal_layer_name = signal_cross_section.split("_")[0]
    if signal_layer_name == "topmetal2":
        h_above = 1.5  # passivation/overcoat estimate for topmost metal
    else:
        layers = gf.get_active_pdk().get_layer_stack().layers
        keys = list(layers.keys())
        signal_idx = keys.index(signal_layer_name)
        h_above = sum(layers[keys[i]].thickness for i in range(signal_idx + 1, len(keys)))

    e_eff = e_r * (1 - exp(-1.55 * (h_p + t + h_above) / h_p))

    return e_eff


def _calculate_width_from_Z0(
    Z0: float,
    signal_cross_section: CrossSectionSpec,
    ground_cross_section: CrossSectionSpec | list[CrossSectionSpec],
    e_r: float = 4.1,
) -> float:
    """Calculate the width of a coplanar waveguide given the characteristic impedance Z0.

    Uses an approximate closed-form formula for microstrip transmission lines.
    For a single ground layer, the IPC-2141 embedded microstrip approximation is
    used. For a stripline configuration (two ground layers), a PCBWay-style
    approximation is applied instead.

    Args:
        Z0: Target characteristic impedance (ohms).
        signal_cross_section: CrossSectionSpec for the signal layer.
        ground_cross_section: CrossSectionSpec for the ground layer.
            Lower layer must be listed first if multiple ground layers
            are provided.
        e_r: Relative permittivity of the substrate. Defaults to 4.1
            for silicon dioxide.

    Returns:
        Calculated width (um).

    Raises:
        ValueError: If the calculated width is negative.
    """
    if isinstance(ground_cross_section, list):
        h_below, t = _get_stack_geometry(signal_cross_section, ground_cross_section[0])
        h_above, t = _get_stack_geometry(signal_cross_section, ground_cross_section[1])
        # approximation from https://www.pcbway.com/pcb_prototype/impedance_calculator.html
        width = (1.9 * (2 * h_above + t) * exp(-Z0 * sqrt(e_r) / (80.0 * (1 - h_above / (4 * h_below)))) - t) / 0.8
    else:
        stack_height, signal_layer_thickness = _get_stack_geometry(signal_cross_section, ground_cross_section)
        # approximation from https://chemandy.com/calculators/microstrip-transmission-line-calculator-ipc2141.htm

        width = (exp(-Z0 * sqrt(e_r + 1.41) / 87.0) * 5.98 * stack_height - signal_layer_thickness) / 0.8

    if width < 0:
        raise ValueError("Calculated width is negative. Check Z0 and cross-section choices.")

    width = width - width % (2 * tech.nm)  # truncate to an even number of grid units (10 nm), ports need even widths
    print(f"Calculated width: {width} um for Z0: {round(Z0, 2)} ohm")

    return width


def _calculate_Z0_from_width(
    width: float,
    signal_cross_section: CrossSectionSpec,
    ground_cross_section: CrossSectionSpec | list[CrossSectionSpec],
    e_r: float = 4.1,
) -> float:
    """Estimate the characteristic impedance Z0 from a given signal width.

    Computes the vertical stack height between the ground and signal layers
    using the active PDK layer stack, then applies an approximate closed-form
    formula to estimate Z0. For a single ground layer, the IPC-2141 embedded
    microstrip approximation is used. For a stripline configuration (two
    ground layers), a PCBWay-style approximation is applied instead.

    Args:
        width: Signal line width (um).
        signal_cross_section: CrossSectionSpec for the signal layer.
        ground_cross_section: CrossSectionSpec for the ground layer.
            Lower layer must be listed first if multiple ground layers
            are provided.
        e_r: Relative permittivity of the substrate. Defaults to 4.1
            for silicon dioxide.

    Returns:
        Estimated characteristic impedance Z0 (ohms). May be very small (or, when
        the closed-form approximation is pushed out of its validity range for a
        wide line on a thin dielectric, non-physically negative). The geometry is
        still generated and a warning is emitted.
    """
    if isinstance(ground_cross_section, list):
        h_below, t = _get_stack_geometry(signal_cross_section, ground_cross_section[0])

        h_above, t = _get_stack_geometry(signal_cross_section, ground_cross_section[1])
        # approximation from https://www.pcbway.com/pcb_prototype/impedance_calculator.html
        Z0 = 80 / sqrt(e_r) * log(1.9 * (2 * h_above + t) / (0.8 * width + t)) * (1 - h_above / (4 * h_below))

    else:
        stack_height, signal_layer_thickness = _get_stack_geometry(signal_cross_section, ground_cross_section)

        # https://chemandy.com/calculators/microstrip-transmission-line-calculator-ipc2141.htm
        Z0 = 87.0 / sqrt(e_r + 1.41) * log(5.98 * stack_height / (0.8 * width + signal_layer_thickness))

    if Z0 < 0:
        warnings.warn(
            f"Approximated Z0 is negative ({Z0:.2f} ohm) for width {round(width, 2)} um. "
            "The microstrip approximation is out of range for this wide line / thin "
            "dielectric. A negative impedance is not physical, the real Z0 is just very "
            "small. Generating the geometry anyway.",
            stacklevel=2,
        )
    else:
        print(f"Calculated Z0: {Z0} ohm for width: {round(width, 2)} um")
    return Z0


@gf.cell
def straight(
    length: float = 10,
    cross_section: CrossSectionSpec = "strip",
    width: float | None = None,
    npoints: int = 2,
) -> gf.Component:
    """Returns a straight waveguide.

    Args:
        length: straight length (um).
        cross_section: specification (CrossSection, string or dict).
        width: width of the waveguide. If None, it will use the width of the cross_section.
        npoints: number of points.
    """
    return gf.c.straight(length=length, cross_section=cross_section, width=width, npoints=npoints)


@gf.cell
def wire_corner(
    cross_section: CrossSectionSpec = "metal_routing",
    width: float | None = None,
    radius: float | None = None,
) -> gf.Component:
    """Returns a 90 degree electrical corner wire.

    Args:
        cross_section: spec.
        width: optional width. Defaults to cross_section width.
        radius: is ignored. Defaults to None.
    """
    return gf.c.wire_corner(
        cross_section=cross_section,
        width=width,
        port_names=port_names_electrical,
        port_types=port_types_electrical,
        radius=None,
    )


@gf.cell
def wire_corner45(
    cross_section: CrossSectionSpec = "metal_routing",
    radius: float = 10,
    width: float | None = None,
    layer: LayerSpec | None = None,
    with_corner90_ports: bool = True,
) -> gf.Component:
    """Returns a 45 degree electrical corner wire.

    Args:
        cross_section: spec.
        radius: corner radius (um).
        width: optional width. Defaults to cross_section width.
        layer: optional layer override.
        with_corner90_ports: if True, adds ports at 90 degrees.
    """
    return gf.c.wire_corner45(
        cross_section=cross_section,
        radius=radius,
        width=width,
        layer=layer,
        with_corner90_ports=with_corner90_ports,
    )


####################
# Metal waveguides
####################


@gf.cell
def straight_metal(
    length: float = 10,
    cross_section: CrossSectionSpec = "metal_routing",
    width: float | None = None,
) -> gf.Component:
    """Returns a straight waveguide.

    Args:
        length: straight length (um).
        cross_section: specification (CrossSection, string or dict).
        width: width of the waveguide. If None, it will use the width of the cross_section.
    """
    return gf.c.straight(length=length, cross_section=cross_section, width=width, npoints=2)


@gf.cell
def straight_lvsres(
    length: float = 10,
    cross_section: CrossSectionSpec = "metal_routing",
    width: float | None = None,
    lvsres_length: float = 1,
) -> gf.Component:
    """Returns a straight metal line with an lvsres in its middle.

    The lvsres splits the line into two nets for LVS, for example the feeds
    of a microstrip network that is one metal net at DC, and the line keeps
    its outline: the resistor is as wide as the line, and the two pieces of
    the line end at its ports, so its metal fills the gap between them. The
    drawn metal is that of a straight of the same length, plus the resistor
    marker (<metal>/29) and the pins of the lvsres.

    The first piece is half of the line next to the resistor, rounded down
    to the 5 nm grid, and the second piece takes the rest. The line has to be
    at least 10 nm longer than the resistor with its pins. Needs a PDK with
    the lvsres PyCell, see lvsres.

    Args:
        length: length of the line with the resistor in it (um).
        cross_section: metal cross-section of the line, a single section on
            Metal1 to TopMetal2 with the electrical ports e1 and e2 (CrossSection,
            string or dict). Cladding sections and bbox layers are refused,
            since they would be missing along the resistor.
        width: width of the line and the resistor (um), a multiple of 0.01 um.
            If None, it will use the width of the cross_section.
        lvsres_length: length of the resistor body along the line (um), on
            the 5 nm grid. Each end of the body adds 0.2 um of metal with a pin.
    """
    xs = gf.get_cross_section(cross_section)
    if len(xs.sections) != 1 or xs.bbox_layers:
        raise ValueError(
            f"straight_lvsres: the cross-section has {len(xs.sections)} sections and "
            f"{len(xs.bbox_layers or ())} bbox layers, only a single metal section can run through the resistor"
        )
    port_names = tuple(xs.sections[0].port_names)
    if port_names != ("e1", "e2"):
        raise ValueError(
            f"straight_lvsres: the cross-section has the ports {port_names}, "
            "the lvsres connects to the electrical ports e1 and e2"
        )
    metal = gf.get_layer(xs.layer)
    layer = next(
        (name for name in get_args(LvsresLayer) if gf.get_layer(getattr(tech.LAYER, f"{name}drawing")) == metal),
        None,
    )
    if layer is None:
        raise ValueError(
            f"straight_lvsres: the cross-section is on {metal!r}, the lvsres needs one of "
            f"{', '.join(get_args(LvsresLayer))}"
        )
    width = xs.width if width is None else width

    c = gf.Component()
    res = lvsres(width=width, length=lvsres_length, layer=layer)
    res_span = res.ports["e2"].dcenter[0] - res.ports["e1"].dcenter[0]  # the body and the metal of its two pins
    # in integer nm, so that a length on the grid is split exactly
    grid = round(tech.nm * 1000)
    rest = round(length * 1000) - round(res_span * 1000)
    first = rest // 2 // grid * grid
    second = rest - first
    if first <= 0 or second <= 0:
        raise ValueError(
            f"straight_lvsres: length={length} um leaves no line next to the resistor, "
            f"which with its pins is {res_span:.3f} um long"
        )

    line_1 = c << straight(length=first / 1000, cross_section=cross_section, width=width)
    res_ref = c << res
    res_ref.connect("e1", line_1.ports["e2"])
    line_2 = c << straight(length=second / 1000, cross_section=cross_section, width=width)
    line_2.connect("e1", res_ref.ports["e2"])
    c.add_port("e1", port=line_1.ports["e1"])
    c.add_port("e2", port=line_2.ports["e2"])
    c.info["length"] = length
    c.info["width"] = width
    c.info["lvsres_length"] = lvsres_length
    c.info["layer"] = layer

    return c


####################
# Coplanar transmission lines
####################


@gf.cell
def tline(
    length: float = 10,
    signal_cross_section: CrossSectionSpec = "topmetal2_routing",
    ground_cross_section: CrossSectionSpec | list[CrossSectionSpec] = "metal5_routing",
    width: float | None = None,
    Z0: float | None = None,
    npoints: int = 2,
) -> gf.Component:
    """Return a straight coplanar transmission line.

    Creates a signal straight and a wider ground straight aligned around it.
    The ground line has the same length as the signal line and is seven
    times as wide. When two ground cross-sections are provided the
    component produces a stripline (ground above and below).

    Args:
        length: Length of the signal line (um).
        signal_cross_section: Cross-section for the signal line.
        ground_cross_section: Cross-section for the ground line.
            Accepts a single spec for microstrip or a two-element list
            ``[lower, upper]`` for stripline.
        width: Signal line width (um). Mutually exclusive with Z0.
        Z0: Target characteristic impedance (ohms). Mutually exclusive
            with width.
        npoints: Number of points used to draw the straights.

    Returns:
        A Component containing signal and ground lines.

    Raises:
        ValueError: If neither or both of *width* and *Z0* are provided.
    """
    if width is None and Z0 is None:
        raise ValueError("Provide either width or Z0")

    if width is not None and Z0 is not None:
        raise ValueError("Provide only one of width or Z0")

    if width is None:
        width = _calculate_width_from_Z0(
            Z0=Z0,
            ground_cross_section=ground_cross_section,
            signal_cross_section=signal_cross_section,
        )

    else:
        Z0 = _calculate_Z0_from_width(
            width=width,
            ground_cross_section=ground_cross_section,
            signal_cross_section=signal_cross_section,
        )

    c = gf.Component()

    signal = c.add_ref(
        gf.c.straight(
            length=length,
            cross_section=signal_cross_section,
            width=width,
            npoints=npoints,
        )
    )
    c.add_ports(signal.ports)

    if isinstance(ground_cross_section, list):
        c.add_ref(
            gf.c.straight(
                length=length,
                cross_section=ground_cross_section[0],
                width=7 * width,
                npoints=npoints,
            )
        )
        c.add_ref(
            gf.c.straight(
                length=length,
                cross_section=ground_cross_section[1],
                width=7 * width,
                npoints=npoints,
            )
        )
    else:
        c.add_ref(
            gf.c.straight(
                length=length,
                cross_section=ground_cross_section,
                width=7 * width,
                npoints=npoints,
            )
        )

    return c


@gf.cell
def tline_corner(
    length: float = 10,
    signal_cross_section: CrossSectionSpec = "topmetal2_routing",
    ground_cross_section: CrossSectionSpec | list[CrossSectionSpec] = "metal5_routing",
    width: float | None = None,
    Z0: float | None = None,
) -> gf.Component:
    """Return a square corner piece for coplanar transmission lines.

    Creates a width x width signal square with ports on all four sides and
    an oversized ground plate (or two plates for stripline).

    Args:
        length: Unused, kept for API compatibility.
        signal_cross_section: Cross-section for the signal layer.
        ground_cross_section: Cross-section for the ground layer.
            Accepts a single spec for microstrip or a two-element list
            ``[lower, upper]`` for stripline.
        width: Side length of the corner square (um). Mutually exclusive
            with Z0.
        Z0: Target characteristic impedance (ohms). Mutually exclusive
            with width.
    """
    if width is None and Z0 is None:
        raise ValueError("Provide either width or Z0")

    if width is not None and Z0 is not None:
        raise ValueError("Provide only one of width or Z0")

    if width is None:
        width = _calculate_width_from_Z0(
            Z0=Z0,
            ground_cross_section=ground_cross_section,
            signal_cross_section=signal_cross_section,
        )

    else:
        Z0 = _calculate_Z0_from_width(
            width=width,
            ground_cross_section=ground_cross_section,
            signal_cross_section=signal_cross_section,
        )

    c = gf.Component()
    # signal
    c.add_polygon(
        points=[(0, 0), (0, width), (width, width), (width, 0)],
        layer=gf.get_cross_section(signal_cross_section).layer,
    )

    extension = 3  # extension over signal plate
    if isinstance(ground_cross_section, list):
        # ground planes for stripline
        for gc in ground_cross_section:
            c.add_polygon(
                points=[
                    (0 - extension * width, -extension * width),
                    (0 - extension * width, width + extension * width),
                    (width + extension * width, width + extension * width),
                    (width + extension * width, 0 - extension * width),
                ],
                layer=gf.get_cross_section(gc).layer,
            )
    else:
        # ground plate
        c.add_polygon(
            points=[
                (0 - extension * width, -extension * width),
                (0 - extension * width, width + extension * width),
                (width + extension * width, width + extension * width),
                (width + extension * width, 0 - extension * width),
            ],
            layer=gf.get_cross_section(ground_cross_section).layer,
        )

    c.add_port(
        name="e1",
        center=(0, width / 2),
        width=width,
        orientation=180,
        port_type="electrical",
        layer=gf.get_cross_section(signal_cross_section).layer,
    )
    c.add_port(
        name="e2",
        center=(width / 2, width),
        width=width,
        orientation=90,
        port_type="electrical",
        layer=gf.get_cross_section(signal_cross_section).layer,
    )
    c.add_port(
        name="e3",
        center=(width, width / 2),
        width=width,
        orientation=0,
        port_type="electrical",
        layer=gf.get_cross_section(signal_cross_section).layer,
    )
    c.add_port(
        name="e4",
        center=(width / 2, 0),
        width=width,
        orientation=270,
        port_type="electrical",
        layer=gf.get_cross_section(signal_cross_section).layer,
    )
    return c


@gf.cell
def coupler_tline(
    Z0e: float = 50,
    Z0o: float = 50,
    length: float = 10,
    signal_cross_section: CrossSectionSpec = "topmetal2_routing",
    ground_cross_section: CrossSectionSpec = "metal5_routing",
    e_r: float = 4.1,
    npoints: int = 2,
) -> gf.Component:
    """Return a straight coupled coplanar transmission line.

    Creates two parallel signal lines separated by a gap, each with its
    own ground line underneath (or above and below for stripline). The
    line width is derived from the geometric mean of the even and odd
    mode impedances.

    Args:
        Z0e: Even mode impedance (ohms).
        Z0o: Odd mode impedance (ohms).
        length: Length of the signal lines (um).
        signal_cross_section: Cross-section for the signal lines.
        ground_cross_section: Cross-section for the ground plane.
            Accepts a single spec for microstrip or a two-element list
            ``[lower, upper]`` for stripline.
        e_r: Relative permittivity of the substrate. Defaults to 4.1
            for silicon dioxide.
        npoints: Number of points used to draw the straights.

    Returns:
        A Component with ports ``e1``/``e2`` on the top line and
        ``e4``/``e3`` on the bottom line.
    """
    Z0 = sqrt(Z0e * Z0o)

    width = _calculate_width_from_Z0(
        Z0=Z0,
        ground_cross_section=ground_cross_section,
        signal_cross_section=signal_cross_section,
        e_r=e_r,
    )

    h, t = _get_stack_geometry(signal_cross_section, ground_cross_section)

    # calculate separation gap from even and odd mode impedances
    # https://www.dmcrf.com/microstrip-calculators/differential-microstrip-impedance-calculator/
    Z_d = 2 * Z0o
    d = -h / 0.98 * log(1 - (Z_d * sqrt(e_r + 1.41)) / (174 * log(5.98 * h / (0.8 * width + t))))
    d = 8  # fixed gap override, the analytic value above is currently unused

    c = gf.Component()

    top = c.add_ref(
        tline(
            length=length,
            signal_cross_section=signal_cross_section,
            ground_cross_section=ground_cross_section,
            width=width,
            npoints=npoints,
        )
    )
    top.movey(d / 2 + width / 2)

    bot = c.add_ref(
        tline(
            length=length,
            signal_cross_section=signal_cross_section,
            ground_cross_section=ground_cross_section,
            width=width,
            npoints=npoints,
        )
    )
    bot.movey(-d / 2 - width / 2)

    c.add_port(name="e1", port=top.ports["e1"])
    c.add_port(name="e2", port=top.ports["e2"])
    c.add_port(name="e3", port=bot.ports["e2"])
    c.add_port(name="e4", port=bot.ports["e1"])
    c.flatten()

    return c
