"""Entry point used by source runs and by the packaged Windows sidecar."""
import asyncio
import os
import sys
from pathlib import Path
import uvicorn

async def serve():
    from novela.app import make_app
    port=int(os.environ.get("NOVELA_PORT","8765"))
    if not 1<=port<=65535:raise ValueError("Invalid port")
    # PyInstaller on Windows sets a DLL directory that can interfere with Blender/FFmpeg.
    if os.name=="nt" and getattr(sys,"frozen",False):
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    server=uvicorn.Server(uvicorn.Config(make_app(),host="127.0.0.1",port=port,loop="asyncio",http="h11",ws="none",lifespan="on",timeout_graceful_shutdown=8))
    stop=os.environ.get("NOVELA_SHUTDOWN_FILE")
    parent_handle=None
    if os.name=="nt" and os.environ.get("NOVELA_PARENT_PID"):
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        parent_handle=kernel.OpenProcess(0x00100000,False,int(os.environ["NOVELA_PARENT_PID"]))
        if not parent_handle:raise RuntimeError("Processo desktop não encontrado.")
    async def watch():
        while not server.should_exit:
            if (stop and Path(stop).is_file()) or (parent_handle and kernel.WaitForSingleObject(parent_handle,0)==0):
                server.should_exit=True
                return
            await asyncio.sleep(.25)
    task=asyncio.create_task(watch())
    try:await server.serve()
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        if parent_handle:kernel.CloseHandle(parent_handle)

def main():asyncio.run(serve())
if __name__=="__main__":main()
