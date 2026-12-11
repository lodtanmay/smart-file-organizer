"""Tkinter desktop UI for Smart Folder & File Organizer.

Lets users pick a source/destination folder, configure options, preview or run
organization in the background, undo the last run, and inspect detailed file
transfer results.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import organizer


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} B"


def summarize_records(records: list[organizer.MoveRecord]) -> dict[str, Any]:
    """Compute summary statistics and per-category counts for a batch of records."""
    action_counts = Counter(r.action for r in records)
    category_counts = Counter(r.category for r in records if r.action != "skipped_duplicate")
    transferred_bytes = sum(r.size_bytes for r in records if r.action != "skipped_duplicate")
    return {
        "total": len(records),
        "moved": action_counts.get("moved", 0),
        "dry_run": action_counts.get("dry_run", 0),
        "restored": action_counts.get("restored", 0),
        "skipped": action_counts.get("skipped_duplicate", 0),
        "total_bytes": transferred_bytes,
        "categories": dict(sorted(category_counts.items())),
    }


def record_to_row(record: organizer.MoveRecord) -> tuple[str, str, str, str, str, str]:
    """Convert a MoveRecord into display columns for the Transfer Details table."""
    src_path = Path(record.source)
    status_labels = {
        "moved": "Moved",
        "dry_run": "Preview (Would Move)",
        "skipped_duplicate": "Skipped (Duplicate)",
        "restored": "Restored",
    }
    dest_display = record.destination if record.destination else "— (duplicate already exists)"
    return (
        src_path.name,
        record.category,
        format_bytes(record.size_bytes),
        status_labels.get(record.action, record.action),
        record.source,
        dest_display,
    )


class SmartOrganizerApp:
    """Desktop GUI for selecting folders and inspecting file transfer details."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Smart Folder & File Organizer")
        self.root.geometry("1040x660")
        self.root.minsize(820, 520)

        self._config = organizer.load_config()
        self._busy = False

        default_source = str(Path.home() / "Downloads")
        self.source_var = tk.StringVar(value=default_source)
        self.dest_var = tk.StringVar(value="")
        self.by_date_var = tk.BooleanVar(value=self._config["organize_by_date"])
        self.skip_dupes_var = tk.BooleanVar(value=self._config["skip_exact_duplicates"])
        self.archive_days_var = tk.StringVar(value="")

        self.status_var = tk.StringVar(value="Select a folder and click Preview or Organize Now.")
        self.summary_var = tk.StringVar(value="Total: 0  |  Transferred: 0  |  Skipped: 0  |  Size: 0 B")
        self.category_var = tk.StringVar(value="Categories: —")

        self._configure_styles()
        self._build_ui()

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        available = style.theme_names()
        if "vista" in available:
            style.theme_use("vista")
        elif "clam" in available:
            style.theme_use("clam")

        style.configure("Header.TLabel", font=("Segoe UI", 14, "bold"))
        style.configure("Subheader.TLabel", font=("Segoe UI", 9), foreground="#555555")
        style.configure("Summary.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"))

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=14)
        container.pack(fill=tk.BOTH, expand=True)

        # Title bar
        header = ttk.Frame(container)
        header.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(header, text="Smart Folder & File Organizer", style="Header.TLabel").pack(
            anchor=tk.W
        )
        ttk.Label(
            header,
            text="Choose a folder to sort by category, preview changes safely, or undo the last run.",
            style="Subheader.TLabel",
        ).pack(anchor=tk.W, pady=(2, 0))

        # Folder Selection
        folder_frame = ttk.LabelFrame(container, text="Folder Selection", padding=10)
        folder_frame.pack(fill=tk.X, pady=(0, 10))
        folder_frame.columnconfigure(1, weight=1)

        ttk.Label(folder_frame, text="Source Folder:").grid(row=0, column=0, sticky=tk.W, padx=(0, 8), pady=4)
        ttk.Entry(folder_frame, textvariable=self.source_var).grid(row=0, column=1, sticky=tk.EW, pady=4)
        ttk.Button(folder_frame, text="Browse...", command=self._browse_source).grid(
            row=0, column=2, padx=(8, 0), pady=4
        )

        ttk.Label(folder_frame, text="Destination (optional):").grid(
            row=1, column=0, sticky=tk.W, padx=(0, 8), pady=4
        )
        ttk.Entry(folder_frame, textvariable=self.dest_var).grid(row=1, column=1, sticky=tk.EW, pady=4)
        dest_btns = ttk.Frame(folder_frame)
        dest_btns.grid(row=1, column=2, padx=(8, 0), pady=4)
        ttk.Button(dest_btns, text="Browse...", command=self._browse_dest).pack(side=tk.LEFT)
        ttk.Button(dest_btns, text="Same as Source", command=lambda: self.dest_var.set("")).pack(
            side=tk.LEFT, padx=(6, 0)
        )

        # Options
        options_frame = ttk.LabelFrame(container, text="Organization Options", padding=10)
        options_frame.pack(fill=tk.X, pady=(0, 10))

        ttk.Checkbutton(
            options_frame,
            text="Group by modified month (YYYY-MM)",
            variable=self.by_date_var,
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Checkbutton(
            options_frame,
            text="Skip exact duplicates (SHA-256)",
            variable=self.skip_dupes_var,
        ).pack(side=tk.LEFT, padx=(0, 16))

        ttk.Label(options_frame, text="Archive older than (days):").pack(side=tk.LEFT, padx=(0, 6))
        ttk.Entry(options_frame, textvariable=self.archive_days_var, width=7).pack(side=tk.LEFT)

        # Action Bar
        action_bar = ttk.Frame(container)
        action_bar.pack(fill=tk.X, pady=(0, 10))

        self.preview_btn = ttk.Button(
            action_bar,
            text="Preview (Dry Run)",
            command=lambda: self._start_organize(dry_run=True),
        )
        self.preview_btn.pack(side=tk.LEFT)

        self.organize_btn = ttk.Button(
            action_bar,
            text="Organize Now",
            style="Primary.TButton",
            command=lambda: self._start_organize(dry_run=False),
        )
        self.organize_btn.pack(side=tk.LEFT, padx=(8, 0))

        self.undo_btn = ttk.Button(
            action_bar,
            text="Undo Last Run",
            command=self._start_undo,
        )
        self.undo_btn.pack(side=tk.LEFT, padx=(8, 0))

        self.open_btn = ttk.Button(
            action_bar,
            text="Open Folder",
            command=self._open_target_folder,
        )
        self.open_btn.pack(side=tk.LEFT, padx=(8, 0))

        self.clear_btn = ttk.Button(
            action_bar,
            text="Clear Table",
            command=self._clear_table,
        )
        self.clear_btn.pack(side=tk.RIGHT)

        # Summary & Progress
        summary_frame = ttk.Frame(container)
        summary_frame.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(summary_frame, textvariable=self.summary_var, style="Summary.TLabel").pack(
            side=tk.LEFT
        )
        self.progress = ttk.Progressbar(summary_frame, mode="indeterminate", length=160)
        self.progress.pack(side=tk.RIGHT)

        # Transfer Details Table
        table_frame = ttk.LabelFrame(container, text="Transfer Details", padding=8)
        table_frame.pack(fill=tk.BOTH, expand=True)
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        columns = ("file", "category", "size", "status", "source", "destination")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        self.tree.heading("file", text="File Name")
        self.tree.heading("category", text="Category")
        self.tree.heading("size", text="Size")
        self.tree.heading("status", text="Status")
        self.tree.heading("source", text="Source Path")
        self.tree.heading("destination", text="Destination Path")

        self.tree.column("file", width=180, minwidth=120)
        self.tree.column("category", width=105, minwidth=80, anchor=tk.CENTER)
        self.tree.column("size", width=80, minwidth=65, anchor=tk.E)
        self.tree.column("status", width=140, minwidth=100, anchor=tk.CENTER)
        self.tree.column("source", width=240, minwidth=140)
        self.tree.column("destination", width=260, minwidth=160)

        self.tree.tag_configure("moved", background="#edf7ed")
        self.tree.tag_configure("dry_run", background="#eef5ff")
        self.tree.tag_configure("skipped_duplicate", background="#fff4e5")
        self.tree.tag_configure("restored", background="#f3e8ff")

        y_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        x_scroll = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        y_scroll.grid(row=0, column=1, sticky=tk.NS)
        x_scroll.grid(row=1, column=0, sticky=tk.EW)

        # Footer status & category breakdown
        footer = ttk.Frame(container)
        footer.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(footer, textvariable=self.category_var, style="Subheader.TLabel").pack(
            anchor=tk.W
        )
        ttk.Label(footer, textvariable=self.status_var, style="Subheader.TLabel").pack(
            anchor=tk.W, pady=(2, 0)
        )

    def _browse_source(self) -> None:
        initial = self.source_var.get().strip() or str(Path.home())
        chosen = filedialog.askdirectory(initialdir=initial, title="Select Folder to Organize")
        if chosen:
            self.source_var.set(chosen)

    def _browse_dest(self) -> None:
        initial = self.dest_var.get().strip() or self.source_var.get().strip() or str(Path.home())
        chosen = filedialog.askdirectory(initialdir=initial, title="Select Destination Folder")
        if chosen:
            self.dest_var.set(chosen)

    def _open_target_folder(self) -> None:
        target = Path(self.dest_var.get().strip() or self.source_var.get().strip()).expanduser()
        if not target.exists():
            messagebox.showerror("Folder Not Found", f"Folder does not exist:\n{target}")
            return
        if hasattr(os, "startfile"):
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])

    def _set_busy(self, busy: bool, status_text: str) -> None:
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for btn in (self.preview_btn, self.organize_btn, self.undo_btn, self.open_btn, self.clear_btn):
            btn.configure(state=state)
        self.status_var.set(status_text)
        if busy:
            self.progress.start(12)
        else:
            self.progress.stop()

    def _parse_archive_days(self) -> int | None:
        raw = self.archive_days_var.get().strip()
        if not raw:
            return None
        days = int(raw)
        if days < 0:
            raise ValueError("Archive days must be 0 or greater.")
        return days

    def _clear_table(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.summary_var.set("Total: 0  |  Transferred: 0  |  Skipped: 0  |  Size: 0 B")
        self.category_var.set("Categories: —")
        self.status_var.set("Cleared transfer table.")

    def populate_results(self, records: list[organizer.MoveRecord], mode_label: str) -> None:
        """Render transfer records and summary counts into the UI."""
        for item in self.tree.get_children():
            self.tree.delete(item)

        for record in records:
            self.tree.insert("", tk.END, values=record_to_row(record), tags=(record.action,))

        stats = summarize_records(records)
        if mode_label == "dry_run":
            action_summary = f"Would Move: {stats['dry_run']}"
        elif mode_label == "undo":
            action_summary = f"Restored: {stats['restored']}"
        else:
            action_summary = f"Moved: {stats['moved']}"

        self.summary_var.set(
            f"Total: {stats['total']}  |  {action_summary}  |  "
            f"Skipped: {stats['skipped']}  |  Size: {format_bytes(stats['total_bytes'])}"
        )

        if stats["categories"]:
            cat_text = "  |  ".join(f"{name}: {count}" for name, count in stats["categories"].items())
            self.category_var.set(f"Categories: {cat_text}")
        else:
            self.category_var.set("Categories: None")

    def _start_organize(self, *, dry_run: bool) -> None:
        if self._busy:
            return

        source_text = self.source_var.get().strip()
        if not source_text:
            messagebox.showwarning("Missing Folder", "Please select a source folder to organize.")
            return

        source_path = Path(source_text).expanduser()
        if not source_path.exists() or not source_path.is_dir():
            messagebox.showerror("Invalid Folder", f"Source folder does not exist:\n{source_path}")
            return

        dest_text = self.dest_var.get().strip()
        dest_path = Path(dest_text).expanduser() if dest_text else None

        try:
            archive_days = self._parse_archive_days()
        except ValueError:
            messagebox.showerror(
                "Invalid Archive Days", "Please enter a valid whole number (e.g. 90) or leave blank."
            )
            return

        cfg = dict(self._config)
        cfg["skip_exact_duplicates"] = bool(self.skip_dupes_var.get())
        by_date = bool(self.by_date_var.get())

        label = "Previewing folder..." if dry_run else "Organizing files..."
        self._set_busy(True, label)

        def worker() -> None:
            try:
                records = organizer.organize_folder(
                    source_path,
                    dest_path,
                    cfg,
                    dry_run=dry_run,
                    by_date=by_date,
                    archive_days=archive_days,
                )
                self.root.after(0, lambda: self._on_organize_complete(records, dry_run))
            except Exception as exc:
                self.root.after(0, lambda err=exc: self._on_worker_error(err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_organize_complete(self, records: list[organizer.MoveRecord], dry_run: bool) -> None:
        mode = "dry_run" if dry_run else "organize"
        self.populate_results(records, mode)
        if not records:
            msg = "No eligible top-level files found to organize."
        elif dry_run:
            msg = f"Preview complete: {len(records)} item(s) inspected. No files were moved."
        else:
            msg = f"Done! Processed {len(records)} file(s)."
        self._set_busy(False, msg)

    def _start_undo(self) -> None:
        if self._busy:
            return

        source_text = self.source_var.get().strip()
        if not source_text:
            messagebox.showwarning("Missing Folder", "Please select the source folder to undo.")
            return

        source_path = Path(source_text).expanduser()
        self._set_busy(True, "Restoring files from last run...")

        def worker() -> None:
            try:
                records = organizer.undo_last_run_records(source_path)
                self.root.after(0, lambda: self._on_undo_complete(records))
            except Exception as exc:
                self.root.after(0, lambda err=exc: self._on_worker_error(err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_undo_complete(self, records: list[organizer.MoveRecord]) -> None:
        self.populate_results(records, "undo")
        msg = (
            f"Undo complete: restored {len(records)} file(s)."
            if records
            else "No undo history available for this folder."
        )
        self._set_busy(False, msg)

    def _on_worker_error(self, error: Exception) -> None:
        self._set_busy(False, f"Error: {error}")
        messagebox.showerror("Operation Failed", str(error))


def main() -> int:
    """Launch the Smart Folder & File Organizer GUI."""
    root = tk.Tk()
    SmartOrganizerApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
