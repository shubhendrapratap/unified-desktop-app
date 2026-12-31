import os
import subprocess
import tkinter as tk
from tkinter import ttk

import clr

HERE = os.path.dirname(os.path.abspath(__file__))
clr.AddReference(os.path.join(HERE, "LibreHardwareMonitorLib.dll"))
from LibreHardwareMonitor import Hardware

REFRESH_MS = 2000
CREATE_NO_WINDOW = 0x08000000

computer = Hardware.Computer()
computer.IsCpuEnabled = True
computer.IsGpuEnabled = True
computer.Open()


def read_cpu():
    """Return CPU package temperature in °C, or None."""
    fallback = None
    for hw in computer.Hardware:
        if hw.HardwareType != Hardware.HardwareType.Cpu:
            continue
        hw.Update()
        for s in hw.Sensors:
            if s.SensorType == Hardware.SensorType.Temperature and s.Value is not None:
                if "Package" in s.Name or "Tctl" in s.Name or "Tdie" in s.Name:
                    return float(s.Value)
                fallback = float(s.Value)
    return fallback


def read_gpu():
    """Return (temperature °C, utilisation %) for the NVIDIA GPU, or None."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=3,
        ).stdout.strip()
        temp, util = (float(x) for x in out.split(",")[:2])
        return temp, util
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def color_for(temp, warn, hot):
    if temp >= hot:
        return "#d93025"
    if temp >= warn:
        return "#f29900"
    return "#188038"


def update():
    cpu = read_cpu()
    if cpu is None:
        cpu_var.set("N/A")
        cpu_label.config(foreground="gray")
        cpu_note.set("Run as administrator to read CPU sensors")
    else:
        cpu_var.set(f"{cpu:.0f} °C")
        cpu_label.config(foreground=color_for(cpu, 80, 95))
        cpu_note.set("")

    gpu = read_gpu()
    if gpu is None:
        gpu_var.set("N/A")
        gpu_label.config(foreground="gray")
        gpu_util.set("nvidia-smi not found")
    else:
        temp, util = gpu
        gpu_var.set(f"{temp:.0f} °C")
        gpu_label.config(foreground=color_for(temp, 75, 85))
        gpu_util.set(f"GPU load: {util:.0f}%")

    root.after(REFRESH_MS, update)


def on_close():
    computer.Close()
    root.destroy()


root = tk.Tk()
root.title("Temperature Monitor")
root.geometry("320x260")
root.resizable(False, False)
root.protocol("WM_DELETE_WINDOW", on_close)

frame = ttk.Frame(root, padding=16)
frame.pack(fill="both", expand=True)

cpu_var = tk.StringVar(value="--")
gpu_var = tk.StringVar(value="--")
cpu_note = tk.StringVar(value="")
gpu_util = tk.StringVar(value="")

ttk.Label(frame, text="CPU", font=("Segoe UI", 11)).pack()
cpu_label = ttk.Label(frame, textvariable=cpu_var, font=("Segoe UI", 28, "bold"))
cpu_label.pack()
ttk.Label(frame, textvariable=cpu_note, foreground="gray", wraplength=280).pack()

ttk.Separator(frame).pack(fill="x", pady=12)

ttk.Label(frame, text="GPU (RTX 3050)", font=("Segoe UI", 11)).pack()
gpu_label = ttk.Label(frame, textvariable=gpu_var, font=("Segoe UI", 28, "bold"))
gpu_label.pack()
ttk.Label(frame, textvariable=gpu_util, foreground="gray").pack()

update()
root.mainloop()