"""Place la fenêtre active sur une moitié de la zone de travail de son écran."""
import ctypes
from ctypes import wintypes


class MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize",wintypes.DWORD),("monitor",wintypes.RECT),
                ("work",wintypes.RECT),("flags",wintypes.DWORD)]


def bounds(rect,direction):
    l,t,r,b=rect
    x,y=(l+r)//2,(t+b)//2
    return {"gauche":(l,t,x-l,b-t),"droite":(x,t,r-x,b-t),
            "haut":(l,t,r-l,y-t),"bas":(l,y,r-l,b-y)}[direction]


def placer(direction):
    u=ctypes.WinDLL("user32",use_last_error=True)
    u.GetForegroundWindow.restype=wintypes.HWND
    u.MonitorFromWindow.argtypes=[wintypes.HWND,wintypes.DWORD]
    u.MonitorFromWindow.restype=wintypes.HANDLE
    u.GetMonitorInfoW.argtypes=[wintypes.HANDLE,ctypes.POINTER(MonitorInfo)]
    u.ShowWindow.argtypes=[wintypes.HWND,ctypes.c_int]
    u.IsZoomed.argtypes=[wintypes.HWND]
    u.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,
                             ctypes.c_int,ctypes.c_int,wintypes.UINT]
    hwnd=u.GetForegroundWindow()
    info=MonitorInfo()
    info.cbSize=ctypes.sizeof(info)
    if not hwnd or not u.GetMonitorInfoW(u.MonitorFromWindow(hwnd,2),ctypes.byref(info)):
        return False
    work=info.work
    if u.IsZoomed(hwnd):
        u.ShowWindow(hwnd,9)
    coords=bounds((work.left,work.top,work.right,work.bottom),direction)
    return bool(u.SetWindowPos(hwnd,None,*coords,0x14))
