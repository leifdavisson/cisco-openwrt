#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure-Python Flattened Device Tree (FDT) CPU clock-frequency updater.

Rewrites existing 32-bit `clock-frequency` cells inside `/cpus/PowerPC,P1020@{0,1}`
in place without requiring an external `fdtput` binary.
"""
from __future__ import annotations

import struct

FDT_MAGIC = 0xD00DFEED
FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9

DEFAULT_CPU_PATHS: tuple[str, ...] = (
    "/cpus/PowerPC,P1020@0",
    "/cpus/PowerPC,P1020@1",
)


def _walk_cpu_clock_offsets(dtb: bytes | bytearray, cpu_paths: tuple[str, ...]) -> dict[str, int]:
    if len(dtb) < 40:
        raise ValueError("DTB buffer is smaller than 40-byte FDT header")
    (
        magic,
        totalsize,
        off_dt_struct,
        off_dt_strings,
        _off_mem_rsvmap,
        version,
        _last_comp_version,
        _boot_cpuid_phys,
        size_dt_strings,
        size_dt_struct,
    ) = struct.unpack_from(">10I", dtb, 0)
    if magic != FDT_MAGIC or version < 16 or totalsize > len(dtb):
        raise ValueError(f"Invalid FDT header (magic={magic:#x}, version={version})")

    targets = set(cpu_paths)
    found: dict[str, int] = {}
    stack: list[str] = []
    pos = off_dt_struct
    struct_end = off_dt_struct + size_dt_struct
    strings_end = off_dt_strings + size_dt_strings

    while pos + 4 <= struct_end:
        (token,) = struct.unpack_from(">I", dtb, pos)
        pos += 4
        if token == FDT_BEGIN_NODE:
            nul = dtb.index(0, pos, struct_end)
            name = bytes(dtb[pos:nul]).decode("ascii")
            pos = (nul + 4) & ~3
            stack.append(name)
        elif token == FDT_END_NODE:
            if not stack:
                raise ValueError("Malformed FDT: unmatched FDT_END_NODE")
            stack.pop()
        elif token == FDT_PROP:
            plen, nameoff = struct.unpack_from(">II", dtb, pos)
            pos += 8
            s_off = off_dt_strings + nameoff
            s_nul = dtb.index(0, s_off, strings_end)
            prop_name = bytes(dtb[s_off:s_nul]).decode("ascii")
            cur_path = "/" + "/".join(part for part in stack if part)
            if cur_path in targets and prop_name == "clock-frequency":
                if plen != 4:
                    raise ValueError(f"{cur_path}/clock-frequency has unexpected length {plen}")
                found[cur_path] = pos
            pos = (pos + plen + 3) & ~3
        elif token == FDT_NOP:
            continue
        elif token == FDT_END:
            break
        else:
            raise ValueError(f"Unknown FDT token {token:#x} at offset {pos - 4:#x}")

    missing = targets - found.keys()
    if missing:
        raise ValueError(f"Missing CPU clock-frequency nodes in DTB: {sorted(missing)}")
    return found


def get_fdt_cpu_clock_hz(dtb: bytes, cpu_paths: tuple[str, ...] = DEFAULT_CPU_PATHS) -> dict[str, int]:
    offsets = _walk_cpu_clock_offsets(dtb, cpu_paths)
    return {path: struct.unpack_from(">I", dtb, off)[0] for path, off in offsets.items()}


def set_fdt_cpu_clock_hz(dtb: bytes, hz: int, cpu_paths: tuple[str, ...] = DEFAULT_CPU_PATHS) -> bytes:
    if not (0 < hz <= 0xFFFFFFFF):
        raise ValueError(f"Invalid clock frequency {hz} Hz")
    out = bytearray(dtb)
    offsets = _walk_cpu_clock_offsets(out, cpu_paths)
    for off in offsets.values():
        struct.pack_into(">I", out, off, hz)
    return bytes(out)
