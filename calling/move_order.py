"""One proven Windows post: ordinary CMoveCommand for one army.

Factory 0x13FB070 (idx 1402, 1.19.5) builds CMoveCommand + CUnitMoveAction embed.
Province destinations: always ucrtbase!malloc u32[1], never freed (dry run included)
(2ijy: VirtualAllocEx + vector dtor → 0xC0000374 heap corruption).
IsValid: action RVA 0x12C2D10 (rcx=cmd+0x28). Post: FN_CMD_QUEUE_POST.
"""
from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes as wt

import post_abi
from config import assert_post_allowed, allow_post
from handle import HANDLE_TYPE_ARMY, resolve_handle
from process import Backend, find_pid

# 1.19.5.0.7c6c rebase (t191): same factory idx / size 0x88, RVAs slid ~+0x70;
# vtables from RTTI; factory from live TYPEID_FACTORY_TABLE idx 1402.
FACTORY_RVA = 0x13FB070
FACTORY_IDX = 1402
ACTION_ISVALID_RVA = 0x12C2D10  # CUnitMoveAction vt+0x50; 1.19.4 was 0x12C2CA0
MOVE_VT = 0x2A2CDE0
ACTION_VT = 0x2A1FAC8
ARMY_VT = 0x29D6D98  # matches offsets_input_windows_1.19.5.json CArmy
PATH_OFF = 0x200
HANDLE_TYPE = 0x33

PROCESS_CREATE_THREAD = 0x0002
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_ALL = 0x1F0FFF
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_EXECUTE_READWRITE = 0x40


def _stub(fn: int, slot: int, regs: dict) -> bytes:
    code = bytearray(b"\x48\x83\xEC\x28")
    if "rcx" in regs:
        code += b"\x48\xB9" + struct.pack("<Q", regs["rcx"])
    if "rdx" in regs:
        code += b"\x48\xBA" + struct.pack("<Q", regs["rdx"])
    if "r8" in regs:
        code += b"\x49\xB8" + struct.pack("<Q", regs["r8"])
    code += b"\x48\xB8" + struct.pack("<Q", fn)
    code += b"\xFF\xD0"
    code += b"\x48\xB9" + struct.pack("<Q", slot)
    code += b"\x48\x89\x01\x31\xC0\x48\x83\xC4\x28\xC3"
    return bytes(code)


def _k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
    k.VirtualAllocEx.restype = ctypes.c_void_p
    k.VirtualFreeEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD]
    k.VirtualFreeEx.restype = wt.BOOL
    k.WriteProcessMemory.argtypes = [
        wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
    ]
    k.WriteProcessMemory.restype = wt.BOOL
    k.ReadProcessMemory.argtypes = [
        wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)
    ]
    k.ReadProcessMemory.restype = wt.BOOL
    k.CreateRemoteThread.argtypes = [
        wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)
    ]
    k.CreateRemoteThread.restype = wt.HANDLE
    k.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    k.WaitForSingleObject.restype = wt.DWORD
    return k


def _remote(pid: int, fn: int, regs: dict | None = None, wait_ms: int = 3000) -> dict:
    """Call fn in-process via CRT stub.

    CRITICAL: on WAIT_TIMEOUT do NOT VirtualFreeEx the stub — the remote thread may
    still be inside FN_CMD_QUEUE_POST; freeing exec pages crashes hoi4 (2ijx).
    """
    k = _k32()
    access = (
        PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION
        | PROCESS_VM_OPERATION | PROCESS_VM_WRITE | PROCESS_VM_READ
    )
    hp = k.OpenProcess(access, False, pid)
    if not hp:
        raise OSError(ctypes.get_last_error(), "OpenProcess failed")
    mem = 0
    freed = False
    try:
        mem = k.VirtualAllocEx(hp, None, 0x1000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)
        if not mem:
            raise OSError(ctypes.get_last_error(), "VirtualAllocEx failed")
        mem = int(mem)
        slot = mem + 0x800
        # zero result slot
        z = (ctypes.c_char * 8)()
        written = ctypes.c_size_t(0)
        k.WriteProcessMemory(hp, ctypes.c_void_p(slot), z, 8, ctypes.byref(written))
        stub = _stub(fn, slot, regs or {})
        buf = (ctypes.c_char * len(stub)).from_buffer_copy(stub)
        if not k.WriteProcessMemory(hp, ctypes.c_void_p(mem), buf, len(stub), ctypes.byref(written)):
            raise OSError(ctypes.get_last_error(), "stub write failed")
        tid = wt.DWORD(0)
        th = k.CreateRemoteThread(hp, None, 0, ctypes.c_void_p(mem), None, 0, ctypes.byref(tid))
        if not th:
            raise OSError(ctypes.get_last_error(), "CreateRemoteThread failed")
        # chunked wait: detect early completion; never free stub while thread alive
        budget = max(1, int(wait_ms))
        slice_ms = 500
        elapsed = 0
        wait = 258  # WAIT_TIMEOUT default
        while elapsed < budget:
            step = min(slice_ms, budget - elapsed)
            wait = k.WaitForSingleObject(th, int(step))
            elapsed += step
            if wait == 0:  # WAIT_OBJECT_0
                break
        still_alive = wait != 0
        out = ctypes.c_uint64(0)
        nread = ctypes.c_size_t(0)
        k.ReadProcessMemory(hp, ctypes.c_void_p(slot), ctypes.byref(out), 8, ctypes.byref(nread))
        k.CloseHandle(th)
        if still_alive:
            # LEAK stub pages intentionally — safer than UAF crash (Phase 2ijy)
            freed = False
        else:
            k.VirtualFreeEx(hp, ctypes.c_void_p(mem), 0, MEM_RELEASE)
            freed = True
            mem = 0
        return {
            "wait": int(wait),
            "rax": int(out.value),
            "wait_ms_budget": budget,
            "elapsed_ms": elapsed,
            "stub_freed": freed,
            "stub_leaked_on_timeout": (not freed),
        }
    except Exception:
        # on error, only free if we know thread never started / already joined — best-effort leak
        raise
    finally:
        k.CloseHandle(hp)


def _write(pid: int, addr: int, data: bytes) -> None:
    k = _k32()
    hp = k.OpenProcess(PROCESS_ALL, False, pid)
    if not hp:
        raise OSError(ctypes.get_last_error(), "OpenProcess write failed")
    try:
        written = ctypes.c_size_t(0)
        buf = (ctypes.c_char * len(data)).from_buffer_copy(data)
        if not k.WriteProcessMemory(hp, ctypes.c_void_p(addr), buf, len(data), ctypes.byref(written)):
            raise OSError(ctypes.get_last_error(), "field write failed")
    finally:
        k.CloseHandle(hp)


def _alloc(pid: int, n: int = 0x1000) -> int:
    k = _k32()
    hp = k.OpenProcess(PROCESS_ALL, False, pid)
    if not hp:
        raise OSError(ctypes.get_last_error(), "OpenProcess alloc failed")
    try:
        mem = k.VirtualAllocEx(hp, None, n, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)
        if not mem:
            raise OSError(ctypes.get_last_error(), "VirtualAllocEx buffer failed")
        return int(mem)
    finally:
        k.CloseHandle(hp)


def _free(pid: int, mem: int) -> None:
    if not mem:
        return
    k = _k32()
    hp = k.OpenProcess(PROCESS_ALL, False, pid)
    if not hp:
        return
    try:
        k.VirtualFreeEx(hp, ctypes.c_void_p(mem), 0, MEM_RELEASE)
    finally:
        k.CloseHandle(hp)




def _remote_module_base(pid: int, want: tuple[str, ...]) -> int:
    """Return base of first matching module name (case-insensitive substring)."""
    import ctypes
    from ctypes import wintypes as wt

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    TH32CS_SNAPMODULE = 0x00000008
    TH32CS_SNAPMODULE32 = 0x00000010

    class MODULEENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wt.DWORD),
            ("th32ModuleID", wt.DWORD),
            ("th32ProcessID", wt.DWORD),
            ("GlblcntUsage", wt.DWORD),
            ("ProccntUsage", wt.DWORD),
            ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
            ("modBaseSize", wt.DWORD),
            ("hModule", wt.HMODULE),
            ("szModule", ctypes.c_wchar * 256),
            ("szExePath", ctypes.c_wchar * 260),
        ]

    k.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k.Module32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    k.Module32FirstW.restype = wt.BOOL
    k.Module32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    k.Module32NextW.restype = wt.BOOL
    snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
    if not snap or int(snap) == -1:
        raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot modules failed")
    try:
        me = MODULEENTRY32W()
        me.dwSize = ctypes.sizeof(MODULEENTRY32W)
        if not k.Module32FirstW(snap, ctypes.byref(me)):
            raise OSError(ctypes.get_last_error(), "Module32FirstW failed")
        want_l = tuple(w.lower() for w in want)
        while True:
            name = (me.szModule or "").lower()
            if any(w in name for w in want_l):
                return int(ctypes.cast(me.modBaseAddr, ctypes.c_void_p).value or 0)
            if not k.Module32NextW(snap, ctypes.byref(me)):
                break
    finally:
        k.CloseHandle(snap)
    raise OSError(0, f"module not found: {want}")


def _local_export_rva(dll_file: str, export: str) -> int:
    import ctypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.LoadLibraryW.argtypes = [ctypes.c_wchar_p]
    k.LoadLibraryW.restype = ctypes.c_void_p
    k.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    k.GetProcAddress.restype = ctypes.c_void_p
    h = k.LoadLibraryW(dll_file)
    if not h:
        raise OSError(ctypes.get_last_error(), f"LoadLibraryW {dll_file}")
    p = k.GetProcAddress(h, export.encode("ascii"))
    if not p:
        raise OSError(ctypes.get_last_error(), f"GetProcAddress {export}")
    return int(p) - int(h)


def _resolve_ucrt_malloc(pid: int) -> int:
    """ucrtbase!malloc in the remote process (same RVA as local ucrtbase)."""
    remote = _remote_module_base(pid, ("ucrtbase.dll", "ucrtbase"))
    rva = _local_export_rva("ucrtbase.dll", "malloc")
    return int(remote) + int(rva)


def _game_malloc(pid: int, n: int = 16) -> int:
    """Allocate n bytes on the game CRT heap (safe for std::vector free)."""
    fn = _resolve_ucrt_malloc(pid)
    got = _remote(pid, fn, {"rcx": int(n)}, wait_ms=3000)
    if got.get("wait") != 0 or int(got.get("rax") or 0) < 0x10000:
        raise OSError(0, f"game malloc failed: {got}")
    return int(got["rax"])


def _u64(b, addr: int) -> int:
    return struct.unpack("<Q", b.read(addr, 8))[0]


def _path(b, base: int, army: int) -> list[int]:
    data, _cap, size = struct.unpack("<Qii", b.read(army + PATH_OFF, 16))
    if data < 0x10000 or not (0 < size <= 24) or base <= data < base + 0x4000000:
        return []
    raw = b.read(data, size * 4)
    vals = list(struct.unpack("<" + "I" * size, raw))
    if not all(1 <= v <= 20000 for v in vals):
        return []
    return vals


def move(army_index: int, province_id: int | list[int], dry_run: bool = False) -> dict:
    """Post one ordinary Move, or only check IsValid when dry_run is set. One province: the game finds
    the way, also over several provinces (it does not avoid ground the enemy holds). A list: the
    provinces the division is to pass, in order, the last one its destination."""
    way = [int(province_id)] if isinstance(province_id, int) else [int(x) for x in province_id]
    province_id = way[-1]
    pid = find_pid()
    if not pid:
        return {"ok": False, "result": "NO_PROCESS"}
    b = Backend()
    base = b.image_base
    army = resolve_handle(b, HANDLE_TYPE_ARMY, army_index, base)
    if not army or _u64(b, army) - base != ARMY_VT:
        return {"ok": False, "result": "ARMY_NOT_FOUND", "army": army_index}
    before = _path(b, base, army)
    made = _remote(pid, base + FACTORY_RVA, wait_ms=5000)
    cmd = made["rax"]
    if made["wait"] != 0 or cmd < 0x10000:
        return {"ok": False, "result": "FACTORY_FAIL", "call": made}
    if _u64(b, cmd) - base != MOVE_VT or _u64(b, cmd + 0x28) - base != ACTION_VT:
        return {"ok": False, "result": "FACTORY_VT_MISMATCH"}

    buf = 0
    buf_kind = "none"
    try:
        # Live Post: province_arr MUST be CRT-heap (ucrt malloc). VirtualAllocEx causes
        # STATUS_HEAP_CORRUPTION (0xC0000374) when the command vector dtor frees it (2ijy).
        # Always the game's own CRT heap, never freed by us: IsValid may keep a
        # reference to the province array (2026-11-23 crash 0xC0000005 after a
        # dry run whose VirtualAlloc buffer was then released).
        buf = _game_malloc(pid, max(16, 4 * len(way)))
        buf_kind = "ucrt_malloc"
        _write(pid, buf, struct.pack(f"<{len(way)}I", *way))
        emb = cmd + 0x28
        _write(pid, emb + 0x10, struct.pack("<II", HANDLE_TYPE, int(army_index)))
        _write(pid, emb + 0x18, struct.pack("<Qii", buf, len(way), len(way)))
        _write(pid, emb + 0x50, bytes([1, 0, 0, 0, 0, 0, 0, 0]))
        _write(pid, emb + 0x58, struct.pack("<I", 2))

        # rdx = reason buffer, handed on by the game; null instead of a stale register (2026-11-27)
        valid = _remote(pid, base + ACTION_ISVALID_RVA, {"rcx": emb, "rdx": 0})
        isvalid = valid["rax"] & 0xFF
        if valid["wait"] != 0 or isvalid != 1:
            return {
                "ok": False,
                "result": "ISVALID_FALSE",
                "army": army_index,
                "province": province_id,
                "isvalid": isvalid,
                "path_before": before,
                "factory_idx": FACTORY_IDX,
            }
        if dry_run:
            return {
                "ok": True,
                "result": "DRY_RUN_VALID",
                "army": army_index,
                "province": province_id,
                "path_before": before,
                "factory_idx": FACTORY_IDX,
            }

        assert_post_allowed()
        if not allow_post():
            return {"ok": False, "result": "ALLOW_POST_FALSE"}

        sess = _u64(b, base + post_abi.G_SESSION)
        posted = _remote(pid, base + post_abi.FN_CMD_QUEUE_POST, {"rcx": sess, "rdx": cmd, "r8": 1}, wait_ms=8000)
        if find_pid() != pid:
            return {"ok": False, "result": "PROCESS_EXITED"}
        b = Backend()
        army = resolve_handle(b, HANDLE_TYPE_ARMY, army_index, base)
        after = _path(b, base, army) if army else []
        ok = province_id in after
        return {
            "ok": bool(ok or posted.get("wait") == 0),
            "result": "PATH_CONTAINS_DEST" if ok else "POSTED_DEST_NOT_IN_PATH",
            "army": army_index,
            "province": province_id,
            "post_rax": posted["rax"] & 0xFF,
            "post_wait": posted["wait"],
            "path_before": before,
            "path_after": after,
            "factory_idx": FACTORY_IDX,
            "province_buf_kind": buf_kind,
            "stub_meta": {
                "wait": posted.get("wait"),
                "stub_leaked_on_timeout": posted.get("stub_leaked_on_timeout"),
                "stub_freed": posted.get("stub_freed"),
                "elapsed_ms": posted.get("elapsed_ms"),
            },
        }
    finally:
        # Never free: dry run or live, the game may still reference province_arr.
        if False:
            try:
                _free(pid, buf)
            except Exception:
                pass
