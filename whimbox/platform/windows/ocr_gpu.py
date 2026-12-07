"""Select a DirectML device using MaaFramework's Windows adapter policy."""
import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from datetime import date
from uuid import UUID
import winreg


class Luid(C.Structure):
    _fields_ = [("low", W.DWORD), ("high", W.LONG)]


class AdapterDesc(C.Structure):  # DXGI_ADAPTER_DESC1
    _fields_ = [
        ("name", W.WCHAR * 128), ("vendor", W.UINT), ("device", W.UINT),
        ("subsystem", W.UINT), ("revision", W.UINT), ("vram", C.c_size_t),
        ("system", C.c_size_t), ("shared", C.c_size_t), ("luid", Luid), ("flags", W.UINT),
    ]


class AdapterName(C.Structure):  # DISPLAYCONFIG_ADAPTER_NAME, including its header
    _fields_ = [
        ("type", W.UINT), ("size", W.UINT), ("luid", Luid), ("id", W.UINT),
        ("path", W.WCHAR * 128),
    ]


@dataclass(frozen=True)
class Gpu:
    index: int  # Original EnumAdapters1 index; DirectML uses the same numbering.
    name: str
    vendor: int
    vram: int

    def priority(self):
        rank = 2 if self.vendor in (0x10DE, 0x1002) else int(self.vendor == 0x8086)
        return rank, self.vram


def _guid(value):
    return (C.c_ubyte * 16).from_buffer_copy(UUID(value).bytes_le)


def _method(obj, slot, result, *args):
    vtable = C.cast(obj, C.POINTER(C.POINTER(C.c_void_p)))[0]
    return C.WINFUNCTYPE(result, C.c_void_p, *args)(vtable[slot])


def _driver_ok(luid):
    request = AdapterName(type=4, size=C.sizeof(AdapterName), luid=luid)
    if C.windll.user32.DisplayConfigGetDeviceInfo(C.byref(request)):
        return False
    # Resolve the adapter interface to its PnP instance, not its display name
    # (several physical/virtual adapters can have the same display name).
    key = (C.c_ubyte * 20).from_buffer_copy(
        UUID("78c34fc8-104a-4aca-9ea4-524d52996e57").bytes_le + (256).to_bytes(4, "little"))
    instance = C.create_unicode_buffer(512)
    size, kind = W.ULONG(C.sizeof(instance)), W.ULONG()
    if C.windll.cfgmgr32.CM_Get_Device_Interface_PropertyW(
            request.path, C.byref(key), C.byref(kind), instance, C.byref(size), 0):
        return False
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SYSTEM\CurrentControlSet\Enum" + "\\" + instance.value) as dev:
        try:
            filters, _ = winreg.QueryValueEx(dev, "UpperFilters")
        except FileNotFoundError:
            filters = []
        if any("indirectkmd" in value.lower() for value in filters):
            return False
        driver, _ = winreg.QueryValueEx(dev, "Driver")
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"SYSTEM\CurrentControlSet\Control\Class" + "\\" + driver) as dev:
        raw, _ = winreg.QueryValueEx(dev, "DriverDateData")  # FILETIME
    return (date(1601, 1, 1).toordinal() + int.from_bytes(raw, "little") // 864000000000
            >= date(2019, 5, 21).toordinal())


def preferred_gpu():
    factory = C.c_void_p()
    iid = _guid("770aae78-f26f-4dba-a829-253c83d1b387")  # IDXGIFactory1
    if C.windll.dxgi.CreateDXGIFactory1(C.byref(iid), C.byref(factory)) < 0:
        return None
    candidates = []
    try:
        enum = _method(factory, 12, W.LONG, W.UINT, C.POINTER(C.c_void_p))
        for index in range(64):
            adapter = C.c_void_p()
            hr = enum(factory, index, C.byref(adapter))
            if hr & 0xffffffff == 0x887A0002:  # DXGI_ERROR_NOT_FOUND
                break
            if hr < 0:
                continue
            try:
                desc = AdapterDesc()
                if _method(adapter, 10, W.LONG, C.POINTER(AdapterDesc))(adapter, C.byref(desc)) < 0:
                    continue
                if desc.flags & 2 or desc.vram < 2 * 1024**3:
                    continue
                device_iid = _guid("189819f1-1db6-4b57-be54-1821339b85f7")
                if C.windll.d3d12.D3D12CreateDevice(adapter, 0xc000, C.byref(device_iid), None) < 0:
                    continue
                if _driver_ok(desc.luid):
                    candidates.append(Gpu(index, desc.name, desc.vendor, desc.vram))
            except OSError:
                continue  # An inaccessible adapter must not hide other candidates.
            finally:
                _method(adapter, 2, W.ULONG)(adapter)
    finally:
        _method(factory, 2, W.ULONG)(factory)
    return max(candidates, key=Gpu.priority, default=None)
