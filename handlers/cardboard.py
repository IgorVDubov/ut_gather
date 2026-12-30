"""Combine K-13 raw signals before applying the line timeout once."""

from math import isfinite

from dataconnector import db_put_state

from .state_processor import STATE_OFF, STATE_STAND, STATE_WORK, process_equipment_state


# Same order as 2130.signals and 2130.qualities.
MODES = ("B", "C", "BC", "Z", "BCZ")


def cardboard_switches(args):
    """FC02 returns bits starting at DI 1, possibly padded to a byte."""
    bits = args.bits
    args.valid = bool(args.quality) and isinstance(bits, (list, tuple)) and (
        len(bits) >= 3 and all(bit in (0, 1) for bit in bits[:3])
    )
    args.b_on, args.c_on, args.z_path = (
        tuple(map(bool, bits[:3])) if args.valid else (None, None, None)
    )


def current_flow(mode, b_on, c_on, z_path):
    if mode == "IDLE":
        return "IDLE"
    if mode is None or None in (b_on, c_on, z_path):
        return None
    source = ("B" if b_on else "") + ("C" if c_on else "")
    if not source:
        return None
    route = source + ("Z" if z_path else "")
    # Never animate a stale selector combination during a product change.
    expected = "Z" if route in ("BZ", "CZ") else route
    return route if mode == expected else None


def current_mode(signals, qualities):
    """Only animate a single unambiguous route, independent of state timers."""
    active = None
    for mode, signal, valid in zip(MODES, signals, qualities, strict=True):
        if not valid or signal not in (STATE_OFF, STATE_STAND, STATE_WORK):
            return None
        if signal == STATE_WORK:
            if active is not None:
                return None
            active = mode
    return active or "IDLE"


def detect(signals, qualities):
    valid = [s for s, ok in zip(signals, qualities, strict=True)
             if ok and s in (STATE_OFF, STATE_STAND, STATE_WORK)]
    if STATE_WORK in valid:
        return STATE_WORK
    if len(valid) != 5:
        return None
    return STATE_STAND if STATE_STAND in valid else STATE_OFF


def cardboard_state(vars):
    # Raw pairs (metres, cuts) in B, C, BC, Z, BCZ order.
    # Missing readings contribute zero even when the source reports dost=False.
    counts = [
        0 if n is None else n if ok and type(n) in (float, int) and isfinite(n) and n >= 0 else None
        for n, ok in zip(vars.raw_counts, vars.count_quality, strict=True)
    ]
    b, b_cut, c, c_cut, bc, bc_cut, z, z_cut, bcz, bcz_cut = counts
    vars.sheets_meters = b + c if None not in (b, c) else None
    vars.sheets_cuts = b_cut + c_cut if None not in (b_cut, c_cut) else None
    vars.bc_meters, vars.bc_cuts = bc, bc_cut
    vars.z_meters, vars.z_cuts = z, z_cut
    vars.bcz_meters, vars.bcz_cuts = bcz, bcz_cut
    vars.sheets_meters_valid = vars.sheets_meters is not None
    vars.sheets_cuts_valid = vars.sheets_cuts is not None
    vars.bc_meters_valid, vars.bc_cuts_valid = bc is not None, bc_cut is not None
    vars.z_meters_valid, vars.z_cuts_valid = z is not None, z_cut is not None
    vars.bcz_meters_valid, vars.bcz_cuts_valid = bcz is not None, bcz_cut is not None

    signals, qualities = tuple(vars.signals), tuple(vars.qualities)
    vars.mode = current_mode(signals, qualities)
    vars.mode_valid = vars.mode is not None
    vars.flow = current_flow(vars.mode, vars.b_on, vars.c_on, vars.z_path)
    vars.flow_valid = vars.flow is not None
    state = detect(signals, qualities)
    process_equipment_state(vars, detected_state=state, signal_valid=state is not None,
                            db_put_state=db_put_state)
