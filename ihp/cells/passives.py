"""Passive components (ESD devices, taps, seal rings, guard rings) for IHP PDK."""

import os
import sys

pdk_root = os.environ.get("PDK_ROOT", "/foss/pdks")
sys.path.append(f"{pdk_root}/ihp-sg13g2/libs.tech/klayout/python")
sys.path.append(f"{pdk_root}/ihp-sg13g2/libs.tech/klayout/python/pycell4klayout-api/source/python/")

from typing import Literal

import gdsfactory as gf
from sg13g2_pycell_lib.ihp.esd_code import esd as esdIHP
from sg13g2_pycell_lib.ihp.guard_ring_code import guard_ring as guardringIHP
from sg13g2_pycell_lib.ihp.isolbox_code import isolbox as isolboxIHP
from sg13g2_pycell_lib.ihp.NoFillerStack_code import NoFillerStack as no_filler_stackIHP
from sg13g2_pycell_lib.ihp.ntap1_code import ntap1 as ntap1IHP
from sg13g2_pycell_lib.ihp.ptap1_code import ptap1 as ptap1IHP
from sg13g2_pycell_lib.ihp.sealring_code import sealring as sealringIHP
from sg13g2_pycell_lib.ihp.utility_functions import CbTapCalc

from .. import tech
from .utils import *


def _resolve_tap(cell, width, length, R):
    """Given at most two of (width, length, R), derive the rest with IHP's
    CbTapCalc, like the Calculate button in the PCell dialog.

    Args:
        cell: Technology cell name ('ptap1', 'ntap1').
        width: Tap width in micrometers, or None to derive it.
        length: Tap length in micrometers, or None to derive it.
        R: Resistance in ohms, or None to derive it. R alone yields a square
            tap; a dimension omitted alongside another dimension falls back
            to the technology default.

    Returns:
        (width_um, length_um, R_ohms), consistent with each other.

    Raises:
        ValueError: If all three are given, or a dimension (given or derived)
            is outside the technology limits.
    """
    if width is not None and length is not None and R is not None:
        raise ValueError(f"{cell}: give at most two of width, length, R - the third is derived")

    # CbTapCalc signature: (calc, r, l, w, cell); lengths in metres
    if R is None:
        width = tech_num(f"{cell}_defW", 1e6) if width is None else width
        length = tech_num(f"{cell}_defL", 1e6) if length is None else length
        R = CbTapCalc("R", 0, length * 1e-6, width * 1e-6, cell)
    elif width is None and length is None:
        width = length = CbTapCalc("wl", R, 0, 0, cell) * 1e6
    elif width is None:
        width = CbTapCalc("w", R, length * 1e-6, 0, cell) * 1e6
    else:
        length = CbTapCalc("l", R, 0, width * 1e-6, cell) * 1e6

    # taps share one limit pair for both dimensions (minLW/maxLW)
    lo, hi = tech_num(f"{cell}_minLW", 1e6), tech_num(f"{cell}_maxLW", 1e6)
    check_limits(cell, [("width", width, lo, hi, "um"), ("length", length, lo, hi, "um")])
    return width, length, R


@gf.cell
def esd(
    model: Literal[
        "diodevdd_2kv",
        "diodevss_2kv",
        "diodevdd_4kv",
        "diodevss_4kv",
        "nmoscl_2",
        "nmoscl_4",
    ] = "diodevdd_2kv",
) -> gf.Component:
    """Create an ESD protection device layout.

    This function generates an electrostatic discharge (ESD) protection device
    using the specified model. Available models include diodes and NMOS clamps
    for different voltage ratings.

    Args:
        model: Device model name. Options:
            - 'diodevdd_2kv': Diode from VDD for 2 kV rating.
            - 'diodevss_2kv': Diode to VSS for 2 kV rating.
            - 'diodevdd_4kv': Diode from VDD for 4 kV rating.
            - 'diodevss_4kv': Diode to VSS for 4 kV rating.
            - 'nmoscl_2': NMOS clamp for 2 kV rating.
            - 'nmoscl_4': NMOS clamp for 4 kV rating.

    Returns:
        gdsfactory.Component: The generated ESD protection layout.
    """

    params = {
        "cdf_version": tech.techParams["CDFVersion"],  # not declared in KLayout, ignored
        "Display": "Selected",  # not declared in KLayout, ignored
        "model": model,
    }

    c = generate_gf_from_ihp(cell_name="esd", cell_params=params, function_name=esdIHP())

    # add ports to the component
    # default direction should be away from the device center
    # set port names and orientations based on model

    def add_pins(layer, prefix):
        gf.add_ports.add_ports_from_markers_center(
            c,
            pin_layer=layer,
            port_type="electrical",
            inside=True,
            auto_rename_ports=False,
            port_name_prefix=prefix,
        )
        return [port for port in c.ports if port.name.startswith(prefix)]

    if model.startswith("nmoscl"):
        bottom, top = sorted(add_pins(tech.LAYER.Metal3pin, "_m3"), key=lambda port: port.center[1])
        bottom.name, bottom.orientation = "VSS", 270
        top.name, top.orientation = "VDD", 90
    else:
        (supply,) = add_pins(tech.LAYER.Metal1pin, "_m1")
        left, right = sorted(add_pins(tech.LAYER.Metal2pin, "_m2"), key=lambda port: port.center[0])
        left.name, left.orientation = "PAD", 180
        if model.startswith("diodevdd"):
            supply.name, supply.orientation = "VSS", 270
            right.name, right.orientation = "VDD", 0
        else:
            supply.name, supply.orientation = "VDD", 90
            right.name, right.orientation = "VSS", 0

    return c


@gf.cell
def ptap1(
    width: float | None = None,
    length: float | None = None,
    R: float | None = None,
) -> gf.Component:
    """Create a P+ substrate tap layout.

    This function generates a parametric P+ substrate tap with configurable
    width and length. It is typically used for connecting the P-substrate
    to a reference potential.

    Give any two of width, length and R (or fewer - missing dimensions fall
    back to the technology defaults) and the remaining one is derived with
    IHP's CbTapCalc. The realised resistance is reported as
    `component.info['R']`.

    Args:
        width: Width of the tap in micrometers. Derived when omitted.
        length: Length of the tap in micrometers. Derived when omitted.
        R: Resistance in ohms. Derived from the geometry when omitted.

    Returns:
        gdsfactory.Component: The generated P+ substrate tap layout.
    """

    width, length, R = _resolve_tap("ptap1", width, length, R)
    area = width * length
    perimeter = 2 * (width + length)
    params = {
        "cdf_version": tech.techParams["CDFVersion"],  # not declared in KLayout, ignored
        "Display": "Selected",  # not declared in KLayout, ignored
        "Calculate": "R,A",  # not read by IHP code
        "R": R,  # display-only; resolved by _resolve_tap
        "w": width * 1e-6,  # um to m
        "l": length * 1e-6,  # um to m
        "A": area,  # not read by IHP code
        "Perim": perimeter,  # not read by IHP code
        "Rspec": 0.980 * 1e-9,  # hardcoded in the PCell, not read by IHP code
        "Wmin": tech_num("ptap1_minLW"),  # not declared in KLayout, ignored
        "Lmin": tech_num("ptap1_minLW"),  # not declared in KLayout, ignored
        "m": 1,  # not declared in KLayout, ignored
    }

    c = generate_gf_from_ihp(cell_name="ptap1", cell_params=params, function_name=ptap1IHP())

    # add ports to the component
    gf.add_ports.add_ports_from_boxes(
        c,
        pin_layer=(tech.LAYER.Metal1pin),
        port_type="electrical",
        ports_on_short_side=True,
    )
    c.info["R"] = R

    return c


@gf.cell
def ntap1(
    width: float | None = None,
    length: float | None = None,
    R: float | None = None,
) -> gf.Component:
    """Create an N+ substrate tap.

    Give any two of width, length and R (or fewer - missing dimensions fall
    back to the technology defaults) and the remaining one is derived with
    IHP's CbTapCalc. The realised resistance is reported as
    `component.info['R']`.

    Args:
        width: Width of the tap in micrometers. Derived when omitted.
        length: Length of the tap in micrometers. Derived when omitted.
        R: Resistance in ohms. Derived from the geometry when omitted.

    Returns:
        Component with N+ tap layout.
    """
    width, length, R = _resolve_tap("ntap1", width, length, R)
    area = width * length
    perimeter = 2 * (width + length)
    params = {
        "cdf_version": tech.techParams["CDFVersion"],  # not declared in KLayout, ignored
        "Display": "Selected",  # not declared in KLayout, ignored
        "Calculate": "R,A",  # not read by IHP code
        "R": R,  # display-only; resolved by _resolve_tap
        "w": width * 1e-6,  # um to m
        "l": length * 1e-6,  # um to m
        "A": area,  # not read by IHP code
        "Perim": perimeter,  # not read by IHP code
        "Rspec": 0.980 * 1e-9,  # hardcoded in the PCell, not read by IHP code
        "Wmin": tech_num("ntap1_minLW"),  # not declared in KLayout, ignored
        "Lmin": tech_num("ntap1_minLW"),  # not declared in KLayout, ignored
        "m": 1,  # not declared in KLayout, ignored
    }

    c = generate_gf_from_ihp(cell_name="ntap1", cell_params=params, function_name=ntap1IHP())

    # add ports to the component
    gf.add_ports.add_ports_from_boxes(
        c,
        pin_layer=(tech.LAYER.Metal1pin),
        port_type="electrical",
        ports_on_short_side=True,
    )
    c.info["R"] = R

    return c


@gf.cell
def sealring(
    width: float = 400.0,
    height: float = 400.0,
    addLabel: Literal["nil", "t"] = "nil",
    addSlit: Literal["nil", "t"] = "nil",
    edgeBox: float = 25.0,
) -> gf.Component:
    """Create a seal ring for die protection.

    This function generates a parametric seal ring around the die with optional
    label and slit features. The seal ring helps protect the chip from mechanical
    stress and contamination.

    Args:
        width: Inner width of the seal ring in micrometers.
        height: Inner height of the seal ring in micrometers.
        addLabel: Include label on the seal ring. Options: 'nil' (no label), 't' (add label).
        addSlit: Include slit in the seal ring. Options: 'nil' (no slit), 't' (add slit).
        edgeBox: Distance from die edge to the seal ring in micrometers.

    Returns:
        gdsfactory.Component: The generated seal ring layout.

    Raises:
        ValueError: If width or height is below the technology minimum.
    """
    # only a minimum is defined for the seal ring (sealring_minL, both axes)
    lo = tech_num("sealring_minL", 1e6)
    check_limits(
        "sealring",
        [("width", width, lo, None, "um"), ("height", height, lo, None, "um")],
    )

    params = {
        "cdf_version": tech.techParams["CDFVersion"],  # not read by IHP code
        "Display": "Selected",  # not read by IHP code
        "l": width * 1e-6,  # um to m
        "w": height * 1e-6,  # um to m
        "addLabel": addLabel,
        "addSlit": addSlit,
        "Wmin": tech_num("sealring_complete_minW"),
        "Lmin": tech_num("sealring_complete_minL"),
        "edgeBox": edgeBox * 1e-6,
    }

    c = generate_gf_from_ihp(cell_name="sealring", cell_params=params, function_name=sealringIHP())

    # add ports to the component
    # ports should be added manually if needed

    return c


@gf.cell
def guard_ring(
    width: float = 3.0,
    height: float = 3.0,
    guardRingType: Literal["nwell", "psub"] = "psub",
) -> gf.Component:
    """Create a guard ring for device isolation.

    This function generates a parametric guard ring around sensitive
    devices. The guard ring helps isolate the device from substrate noise
    and latch-up.

    Args:
        width: Inner width of the guard ring in micrometers.
        height: Inner height of the guard ring in micrometers.
        guardRingType: Type of guard ring. Options: 'nwell' (N-well guard ring), 'psub' (P-substrate guard ring).

    Returns:
        gdsfactory.Component: The generated guard ring layout.
    """

    params = {
        "cdf_version": tech.techParams["CDFVersion"],  # not declared in KLayout, ignored
        "h": height * 1e-6,  # um to m
        "w": width * 1e-6,  # um to m
        "type": guardRingType,
    }

    c = generate_gf_from_ihp(cell_name="guardring", cell_params=params, function_name=guardringIHP())

    # add ports to the component
    # ports should be added manually if needed

    return c


@gf.cell
def no_filler_stack(
    width: float = 10,
    length: float = 10,
    noAct: Literal["Yes", "No"] = "Yes",  # no active filler
    noGP: Literal["Yes", "No"] = "Yes",  # no GatePoly filler
    noM1: Literal["Yes", "No"] = "Yes",  # no M1 filler
    noM2: Literal["Yes", "No"] = "Yes",  # no M2 filler
    noM3: Literal["Yes", "No"] = "Yes",  # no M3 filler
    noM4: Literal["Yes", "No"] = "Yes",  # no M4 filler
    noM5: Literal["Yes", "No"] = "Yes",  # no M5 filler
    noTM1: Literal["Yes", "No"] = "Yes",  # no TM1 filler
    noTM2: Literal["Yes", "No"] = "Yes",  # no TM2 filler
) -> gf.Component:
    """Create a filler exclusion (NoFillerStack) component.

    This function generates exclusion boxes that block dummy filler
    insertion on the selected layers over a width x length region. Each
    layer can be individually excluded using Yes/No flags.

    Args:
        width: Width of the exclusion region in micrometers.
        length: Length of the exclusion region in micrometers.
        noAct: Exclude filler for the active layer. Options: 'Yes', 'No'.
        noGP: Exclude filler for the GatePoly layer. Options: 'Yes', 'No'.
        noM1: Exclude filler for Metal1. Options: 'Yes', 'No'.
        noM2: Exclude filler for Metal2. Options: 'Yes', 'No'.
        noM3: Exclude filler for Metal3. Options: 'Yes', 'No'.
        noM4: Exclude filler for Metal4. Options: 'Yes', 'No'.
        noM5: Exclude filler for Metal5. Options: 'Yes', 'No'.
        noTM1: Exclude filler for TopMetal1. Options: 'Yes', 'No'.
        noTM2: Exclude filler for TopMetal2. Options: 'Yes', 'No'.

    Returns:
        gdsfactory.Component: The generated NoFiller via stack layout.
    """

    params = {
        "cdf_version": tech.techParams["CDFVersion"],  # not declared in KLayout, ignored
        "Display": "Selected",  # not declared in KLayout, ignored
        "w": width * 1e-6,
        "l": length * 1e-6,
        "minLW": 10e-9,  # hardcoded not in tech file, not read by IHP code
        "noAct": noAct,
        "noGP": noGP,
        "noM1": noM1,
        "noM2": noM2,
        "noM3": noM3,
        "noM4": noM4,
        "noM5": noM5,
        "noTM1": noTM1,
        "noTM2": noTM2,
    }

    c = generate_gf_from_ihp(
        cell_name="no_filler_stack",
        cell_params=params,
        function_name=no_filler_stackIHP(),
    )
    return c


@gf.cell
def isolbox(
    width: float = 3.6,
    length: float = 3.6,
    wellWidth: Literal["1.05u", "1.5u"] = "1.05u",
    pwellBlockWidth: float = 0,
    contactRing: Literal["nil", "U", "O"] = "nil",
    diodeLayer: Literal["t", "nil"] = "t",
) -> gf.Component:
    """Create an isolation box layout.

    This function generates a parametric isolation box, an N-well ring with an
    N-buried layer below that isolates the P-well inside from the substrate.
    An optional PWellBlock ring around the box raises the breakdown voltage,
    which is reported as `component.info['Bv']`.

    Larger boxes are not clean in the full KLayout DRC, due to the PyCell: at
    15x10um it reports NW.d with wellWidth '1.05u', and LU.d with contactRing
    'U'. At 6x10um it is clean.

    Args:
        width: Outer width of the N-well ring in micrometers.
        length: Outer length of the N-well ring in micrometers.
        wellWidth: Width of the N-well ring. Options:
            - '1.05u': Box of at least 3.6 um, without PWellBlock ring.
            - '1.5u': Box of at least 4.5 um.
        pwellBlockWidth: Width of the PWellBlock ring in micrometers, 0 (no ring) or 0.62..10.
        contactRing: Contacts and Metal1 on the N-well ring. Options:
            - 'nil': No contacts.
            - 'U': Contacts on three sides, open at the top.
            - 'O': Contacts on all four sides.
        diodeLayer: Include the diode layer, needed by LVS. Options: 't' (add layer), 'nil' (no layer).

    Returns:
        gdsfactory.Component: The generated isolation box layout, with port 'I'
        (left, N-well ring) on Metal1, or on Activ without contacts.

    Raises:
        ValueError: If a dimension is outside the limits, or a PWellBlock ring
            is combined with wellWidth '1.05u'.
    """
    # the limits and the breakdown voltage are those of the GUI callback (isolbox_cb.tcl)
    lo = {"1.05u": 3.6, "1.5u": 4.5}[wellWidth]
    hi = tech_num("isolbox_maxLW", 1e6)
    check_limits(
        "isolbox",
        [("width", width, lo, hi, "um"), ("length", length, lo, hi, "um")],
    )
    Bv = 10.8
    if pwellBlockWidth != 0:
        if wellWidth == "1.05u":
            raise ValueError("isolbox: a PWellBlock ring needs wellWidth '1.5u'")
        check_limits("isolbox", [("pwellBlockWidth", pwellBlockWidth, 0.62, 10, "um")])
        Bv = 64.24 - 68.59 * 0.56491**pwellBlockWidth

    area = width * length
    perimeter = 2 * (width + length)
    params = {
        "cdf_version": tech.techParams["CDFVersion"],  # not read by IHP code
        "Display": "Selected",  # not read by IHP code
        "model": tech.techParams["isolbox_model"],  # not read by IHP code
        "l": length * 1e-6,  # um to m
        "w": width * 1e-6,  # um to m
        "wellwidth": wellWidth,  # eng-format string, e.g. "1.05u"
        "diode_layer": diodeLayer,
        "cont_ring": contactRing,
        "calculate": "Bv",  # only read by the GUI callback, inert here
        "pwell_w": pwellBlockWidth * 1e-6,  # um to m
        "Bv": Bv,  # not read by IHP code
        "a": area * 1e-12,  # not read by IHP code
        "p": perimeter * 1e-6,  # not read by IHP code
        "aw": area * 1e-12,  # inner area, not read by IHP code
        "pw": perimeter * 1e-6,  # inner perimeter, not read by IHP code
        "Wmin": lo * 1e-6,  # not read by IHP code
        "Lmin": lo * 1e-6,  # not read by IHP code
        "bn": "sub!",  # not read by IHP code
    }

    c = generate_gf_from_ihp(cell_name="isolbox", cell_params=params, function_name=isolboxIHP())

    # add ports to the component
    # the PyCell has a pin on Activ only, so with contacts the port is derived from the Metal1 ring
    layer = tech.LAYER.Activpin if contactRing == "nil" else tech.LAYER.Metal1drawing
    box = c.dbbox(gf.get_layer(layer))
    c.add_port(
        name="I",
        center=(box.left, gf.snap.snap_to_grid(box.center().y)),
        width=gf.snap.snap_to_grid2x(box.height()),  # port widths must be even DBU multiples
        orientation=180,
        layer=layer,
        port_type="electrical",
    )
    c.info["Bv"] = Bv

    return c
