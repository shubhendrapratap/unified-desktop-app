import json
import os
import subprocess
import tkinter as tk
from tkinter import messagebox, ttk

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools.json")


def load_tools():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        messagebox.showerror("Config error", f"Could not read tools.json:\n{e}")
        return []


# def run_tool(tool):
#     try:
#         subprocess.Popen(tool["command"], cwd=os.path.dirname(tool["command"][-1])
#                          if os.path.isfile(tool["command"][-1]) else None)
#         status.set(f"Started {tool['name']}")
#     except OSError as e:
#         messagebox.showerror("Could not start", f"{tool['name']}:\n{e}")
#         status.set(f"Failed: {tool['name']}")

import ctypes

def run_tool(tool):
    cmd = tool["command"]
    cwd = tool.get("cwd") or None
    try:
        if tool.get("admin"):
            # ShellExecute with "runas" shows the Windows UAC prompt
            args = " ".join(f'"{a}"' if " " in a else a for a in cmd[1:])
            ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", cmd[0], args, cwd, 1)
            if ret <= 32:
                raise OSError(f"Elevation failed or was cancelled (code {ret})")
        else:
            subprocess.Popen(cmd, cwd=cwd)
        status.set(f"Started {tool['name']}")
    except OSError as e:
        messagebox.showerror("Could not start", f"{tool['name']}:\n{e}")
        status.set(f"Failed: {tool['name']}")
        
        
root = tk.Tk()
root.title("My Tools")
root.geometry("420x420")
root.resizable(False, False)

status = tk.StringVar(value="Click a tool to start it")

frame = ttk.Frame(root, padding=16)
frame.pack(fill="both", expand=True)

ttk.Label(frame, text="My Tools", font=("Segoe UI", 14, "bold")).pack(anchor="w", pady=(0, 10))

for tool in load_tools():
    row = ttk.Frame(frame)
    row.pack(fill="x", pady=4)
    ttk.Button(row, text=tool["name"], width=24,
               command=lambda t=tool: run_tool(t)).pack(side="left")
    ttk.Label(row, text=tool.get("description", ""), foreground="gray",
              wraplength=180).pack(side="left", padx=8)

ttk.Label(frame, textvariable=status, foreground="gray", wraplength=380).pack(
    side="bottom", anchor="w", pady=(12, 0))

root.mainloop()