#!/usr/bin/env python3
"""
Small Tkinter UI for extracting Loopit WebView game bundles from an emulator.

Run from the project directory:
  python tools\\loopit_game_extractor_gui.py
"""

from __future__ import annotations

import datetime as dt
import os
import pathlib
import queue
import socket
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk


ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "tools" / "loopit_game_extractor.py"
DEFAULT_ADB = pathlib.Path(r"E:\MuMuPlayer\nx_main\adb.exe")
DEFAULT_SERIAL = "127.0.0.1:16384"


def now_stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def find_free_port(start: int = 8766) -> int:
    port = start
    while port < start + 100:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                port += 1
    raise RuntimeError("No free local port found.")


class LoopitExtractorApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Loopit Game Extractor")
        self.geometry("920x640")
        self.minsize(820, 560)

        self.log_queue: queue.Queue[str] = queue.Queue()
        self.running = False
        self.server_process: subprocess.Popen[str] | None = None
        self.server_url: str | None = None

        self.adb_var = tk.StringVar(value=str(DEFAULT_ADB if DEFAULT_ADB.exists() else "adb"))
        self.serial_var = tk.StringVar(value=DEFAULT_SERIAL)
        self.work_var = tk.StringVar(value=str(ROOT))
        self.appdata_var = tk.StringVar(value=str(ROOT / "loopit_appdata"))
        self.out_var = tk.StringVar(value=str(ROOT / f"loopit_games_{now_stamp()}"))
        self.clean_var = tk.BooleanVar(value=True)
        self.open_after_var = tk.BooleanVar(value=True)

        self._build_ui()
        self.after(100, self._drain_log_queue)

    def _build_ui(self) -> None:
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)

        config = ttk.LabelFrame(outer, text="配置", padding=10)
        config.pack(fill=tk.X)
        config.columnconfigure(1, weight=1)

        self._row(config, 0, "ADB", self.adb_var, self.browse_adb)
        self._row(config, 1, "设备 Serial", self.serial_var, self.detect_devices)
        self._row(config, 2, "工作目录", self.work_var, self.browse_workdir)
        self._row(config, 3, "App 数据目录", self.appdata_var, self.browse_appdata)
        self._row(config, 4, "游戏输出目录", self.out_var, self.browse_outdir)

        opts = ttk.Frame(config)
        opts.grid(row=5, column=1, sticky="w", pady=(8, 0))
        ttk.Checkbutton(opts, text="拉取前清理旧 appdata", variable=self.clean_var).pack(side=tk.LEFT)
        ttk.Checkbutton(opts, text="完成后启动预览并打开浏览器", variable=self.open_after_var).pack(side=tk.LEFT, padx=(16, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill=tk.X, pady=12)

        self.capture_btn = ttk.Button(actions, text="一键提取当前模拟器游戏", command=self.capture_current_game)
        self.capture_btn.pack(side=tk.LEFT)
        self.extract_btn = ttk.Button(actions, text="只提取已有 appdata", command=self.extract_existing_appdata)
        self.extract_btn.pack(side=tk.LEFT, padx=8)
        self.preview_btn = ttk.Button(actions, text="启动/打开预览", command=self.start_preview)
        self.preview_btn.pack(side=tk.LEFT)
        ttk.Button(actions, text="打开输出目录", command=self.open_output_dir).pack(side=tk.LEFT, padx=8)

        hint = ttk.Label(
            outer,
            text="使用前先在模拟器 App 里刷到目标小游戏，并等 WebView 完整加载。然后点“一键提取当前模拟器游戏”。",
            foreground="#555",
        )
        hint.pack(anchor="w", pady=(0, 8))

        log_frame = ttk.LabelFrame(outer, text="日志", padding=8)
        log_frame.pack(fill=tk.BOTH, expand=True)
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

        self.log_text = tk.Text(log_frame, wrap=tk.WORD, height=18)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scroll.set)

        self.status_var = tk.StringVar(value="就绪")
        ttk.Label(outer, textvariable=self.status_var).pack(anchor="w", pady=(8, 0))

    def _row(self, parent: ttk.Frame, row: int, label: str, var: tk.StringVar, button_command) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        entry = ttk.Entry(parent, textvariable=var)
        entry.grid(row=row, column=1, sticky="ew", padx=8, pady=4)
        ttk.Button(parent, text="选择/检测", command=button_command).grid(row=row, column=2, sticky="e", pady=4)

    def browse_adb(self) -> None:
        path = filedialog.askopenfilename(
            title="选择 adb.exe",
            initialdir=str(pathlib.Path(self.adb_var.get()).parent if self.adb_var.get() else ROOT),
            filetypes=[("adb.exe", "adb.exe"), ("Executable", "*.exe"), ("All files", "*.*")],
        )
        if path:
            self.adb_var.set(path)

    def browse_workdir(self) -> None:
        path = filedialog.askdirectory(title="选择工作目录", initialdir=self.work_var.get())
        if path:
            self.work_var.set(path)
            self.appdata_var.set(str(pathlib.Path(path) / "loopit_appdata"))
            self.out_var.set(str(pathlib.Path(path) / f"loopit_games_{now_stamp()}"))

    def browse_appdata(self) -> None:
        path = filedialog.askdirectory(title="选择 appdata 目录", initialdir=self.work_var.get())
        if path:
            self.appdata_var.set(path)

    def browse_outdir(self) -> None:
        path = filedialog.askdirectory(title="选择输出目录", initialdir=self.work_var.get())
        if path:
            self.out_var.set(path)

    def detect_devices(self) -> None:
        def task() -> None:
            adb = self.adb_var.get().strip()
            self._log("$ " + " ".join([adb, "devices"]))
            try:
                proc = subprocess.run(
                    [adb, "devices"],
                    cwd=self.work_var.get(),
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
                self._log(proc.stdout)
                serials = []
                for line in proc.stdout.splitlines()[1:]:
                    parts = line.split()
                    if len(parts) >= 2 and parts[1] == "device":
                        serials.append(parts[0])
                if serials:
                    self.serial_var.set(serials[0])
                    self._log(f"已选择设备: {serials[0]}")
                else:
                    self._log("没有检测到 device 状态的设备。")
            except Exception as exc:  # noqa: BLE001
                self._log(f"检测失败: {exc}")

        self._run_background("检测设备", task)

    def capture_current_game(self) -> None:
        if self.running:
            return
        appdata = pathlib.Path(self.appdata_var.get()).resolve()
        out = pathlib.Path(self.out_var.get()).resolve()
        adb = self.adb_var.get().strip()
        serial = self.serial_var.get().strip()
        clean = self.clean_var.get()

        def task() -> None:
            self._run_cli([
                "pull",
                "--adb",
                adb,
                "--serial",
                serial,
                "--out",
                str(appdata),
                *(["--clean"] if clean else []),
            ])
            self._run_cli(["extract", "--appdata", str(appdata), "--out", str(out)])
            if self.open_after_var.get():
                self._start_preview_process(out)

        self._run_background("提取当前模拟器游戏", task)

    def extract_existing_appdata(self) -> None:
        if self.running:
            return
        appdata = pathlib.Path(self.appdata_var.get()).resolve()
        out = pathlib.Path(self.out_var.get()).resolve()

        def task() -> None:
            self._run_cli(["extract", "--appdata", str(appdata), "--out", str(out)])
            if self.open_after_var.get():
                self._start_preview_process(out)

        self._run_background("提取已有 appdata", task)

    def start_preview(self) -> None:
        out = pathlib.Path(self.out_var.get()).resolve()
        if not out.exists():
            messagebox.showwarning("目录不存在", f"输出目录不存在:\n{out}")
            return
        self._start_preview_process(out)

    def _start_preview_process(self, out: pathlib.Path) -> None:
        if self.server_process and self.server_process.poll() is None and self.server_url:
            webbrowser.open(self.server_url)
            self._log(f"预览已在运行: {self.server_url}")
            return

        port = find_free_port()
        self.server_url = f"http://127.0.0.1:{port}/"
        self.server_process = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
            cwd=str(out),
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._log(f"预览服务: {self.server_url}")
        webbrowser.open(self.server_url)

    def open_output_dir(self) -> None:
        out = pathlib.Path(self.out_var.get()).resolve()
        out.mkdir(parents=True, exist_ok=True)
        os.startfile(str(out))

    def _run_cli(self, args: list[str]) -> None:
        cmd = [sys.executable, str(CLI), *args]
        self._log("$ " + " ".join(f'"{part}"' if " " in part else part for part in cmd))
        proc = subprocess.Popen(
            cmd,
            cwd=self.work_var.get(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=1,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            self._log(line.rstrip())
        code = proc.wait()
        if code != 0:
            raise RuntimeError(f"命令失败，退出码 {code}")

    def _run_background(self, label: str, func) -> None:
        if self.running:
            return
        self.running = True
        self.capture_btn.configure(state=tk.DISABLED)
        self.extract_btn.configure(state=tk.DISABLED)
        self.preview_btn.configure(state=tk.DISABLED)
        self.status_var.set(f"运行中: {label}")

        def wrapped() -> None:
            try:
                self._log(f"== {label} ==")
                func()
                self._log("== 完成 ==")
                self.log_queue.put("__STATUS__:完成")
            except Exception as exc:  # noqa: BLE001
                self._log(f"错误: {exc}")
                self.log_queue.put("__STATUS__:失败")

        threading.Thread(target=wrapped, daemon=True).start()

    def _log(self, message: str) -> None:
        self.log_queue.put(message)

    def _drain_log_queue(self) -> None:
        try:
            while True:
                message = self.log_queue.get_nowait()
                if message.startswith("__STATUS__:"):
                    status = message.split(":", 1)[1]
                    self.running = False
                    self.capture_btn.configure(state=tk.NORMAL)
                    self.extract_btn.configure(state=tk.NORMAL)
                    self.preview_btn.configure(state=tk.NORMAL)
                    self.status_var.set(status)
                    continue
                self.log_text.insert(tk.END, message + "\n")
                self.log_text.see(tk.END)
        except queue.Empty:
            pass
        self.after(100, self._drain_log_queue)


def main() -> int:
    app = LoopitExtractorApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
