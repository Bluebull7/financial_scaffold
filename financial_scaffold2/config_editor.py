"""
Graphical Configuration Editor for Class Mapping
----------------------------------------------

This module implements a simple Tkinter GUI for editing the JSON
configuration used by the transaction categorization pipeline. The config
stores a ``tracking_mode`` (``'transaction'`` or ``'line'``), a list of
vendor/description patterns mapped to QuickBooks class IDs and names, and
a default class applied when no pattern matches. Vendors or descriptions
are matched case‑insensitively against each transaction's ``VendorRef``
name and memo/description fields during classification.

Features
^^^^^^^^

* Load and save configuration from a JSON file (default ``config.json``).
* Display the current list of mappings in a table.
* Add, edit, and delete mapping entries.
* Choose the tracking mode via radio buttons.
* Optionally fetch classes from QuickBooks Online using the API wrapper.

Usage
^^^^^

Run this script standalone to launch the GUI:

    python config_editor.py [--config path/to/config.json]

If executed from another module, call ``launch_editor(path)`` to block
until the user closes the window. Any changes will be saved back to the
specified file if the user clicks “Save”.

Note
----

This editor does not validate class IDs against QuickBooks. You should
ensure that the class IDs entered correspond to actual classes in your
QuickBooks company. You can obtain a list of available classes using
``QuickBooksAPI.get_classes()`` from the ``qbo_api`` module.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import tkinter as tk
    from tkinter import messagebox, filedialog, simpledialog, ttk
except ImportError as exc:  # pragma: no cover
    raise SystemExit("Tkinter is required to run the config editor") from exc

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


DEFAULT_CONFIG = {
    "tracking_mode": "transaction",
    "mappings": [],
    "default_class": {"id": "", "name": ""},
}


def load_config(path: Path) -> Dict[str, Any]:
    if not path.exists():
        logger.info("Config file %s does not exist; using defaults", path)
        return DEFAULT_CONFIG.copy()
    with path.open("r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError as e:
            messagebox.showerror("Invalid JSON", f"Failed to parse {path}: {e}")
            return DEFAULT_CONFIG.copy()
    # Normalise keys
    data.setdefault("tracking_mode", "transaction")
    data.setdefault("mappings", [])
    data.setdefault("default_class", {"id": "", "name": ""})
    return data


def save_config(path: Path, data: Dict[str, Any]) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    logger.info("Configuration saved to %s", path)


@dataclass
class MappingEntry:
    pattern: str
    class_id: str
    class_name: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "pattern": self.pattern,
            "class_id": self.class_id,
            "class_name": self.class_name,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, str]) -> "MappingEntry":
        return cls(d.get("pattern", ""), d.get("class_id", ""), d.get("class_name", ""))


class ConfigEditorApp(tk.Tk):
    def __init__(self, config_path: Path):
        super().__init__()
        self.title("Class Mapping Config Editor")
        self.geometry("700x500")
        self.config_path = config_path
        self.config_data = load_config(config_path)
        self.mappings: List[MappingEntry] = [MappingEntry.from_dict(m) for m in self.config_data.get("mappings", [])]

        # Tracking mode
        self.tracking_var = tk.StringVar(value=self.config_data.get("tracking_mode", "transaction"))
        mode_frame = tk.Frame(self)
        mode_frame.pack(pady=10, fill="x")
        tk.Label(mode_frame, text="Tracking mode:", font=("Arial", 10, "bold")).pack(side="left", padx=(10, 10))
        tk.Radiobutton(mode_frame, text="Transaction level", variable=self.tracking_var, value="transaction").pack(side="left")
        tk.Radiobutton(mode_frame, text="Line level", variable=self.tracking_var, value="line").pack(side="left")

        # Table
        columns = ("pattern", "class_id", "class_name")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        for col, heading in zip(columns, ["Pattern", "Class ID", "Class Name"]):
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=200 if col == "pattern" else 150, anchor="w")
        self.tree.pack(fill="both", expand=True, padx=10, pady=10)
        self.tree.bind("<Double-1>", self.on_edit_selected)

        # Buttons frame
        btn_frame = tk.Frame(self)
        btn_frame.pack(pady=5)
        tk.Button(btn_frame, text="Add", command=self.on_add).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Edit", command=self.on_edit_selected).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Delete", command=self.on_delete_selected).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Save", command=self.on_save).pack(side="left", padx=5)
        tk.Button(btn_frame, text="Close", command=self.destroy).pack(side="left", padx=5)

        # Populate tree
        self.refresh_tree()

    def refresh_tree(self) -> None:
        for row in self.tree.get_children():
            self.tree.delete(row)
        for idx, entry in enumerate(self.mappings):
            self.tree.insert("", "end", iid=str(idx), values=(entry.pattern, entry.class_id, entry.class_name))

    def on_add(self) -> None:
        self.open_mapping_dialog()

    def on_edit_selected(self, event: Optional[Any] = None) -> None:
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("Edit mapping", "Select a mapping to edit.")
            return
        idx = int(selected[0])
        entry = self.mappings[idx]
        self.open_mapping_dialog(existing=entry, index=idx)

    def on_delete_selected(self) -> None:
        selected = self.tree.selection()
        if not selected:
            messagebox.showinfo("Delete mapping", "Select a mapping to delete.")
            return
        idx = int(selected[0])
        entry = self.mappings[idx]
        if messagebox.askyesno("Confirm Delete", f"Delete mapping for pattern '{entry.pattern}'?"):
            self.mappings.pop(idx)
            self.refresh_tree()

    def on_save(self) -> None:
        # Persist modifications
        self.config_data["tracking_mode"] = self.tracking_var.get()
        self.config_data["mappings"] = [m.to_dict() for m in self.mappings]
        save_config(self.config_path, self.config_data)
        messagebox.showinfo("Saved", f"Configuration saved to {self.config_path}")

    def open_mapping_dialog(self, existing: Optional[MappingEntry] = None, index: Optional[int] = None) -> None:
        """Open a modal dialog to add or edit a mapping."""
        dialog = tk.Toplevel(self)
        dialog.transient(self)
        dialog.title("Add Mapping" if existing is None else "Edit Mapping")
        dialog.grab_set()

        # Input fields
        tk.Label(dialog, text="Vendor/Description pattern:").grid(row=0, column=0, sticky="e", padx=5, pady=5)
        pattern_var = tk.StringVar(value=existing.pattern if existing else "")
        tk.Entry(dialog, textvariable=pattern_var, width=40).grid(row=0, column=1, padx=5, pady=5)

        tk.Label(dialog, text="Class ID:").grid(row=1, column=0, sticky="e", padx=5, pady=5)
        class_id_var = tk.StringVar(value=existing.class_id if existing else "")
        tk.Entry(dialog, textvariable=class_id_var, width=30).grid(row=1, column=1, padx=5, pady=5)

        tk.Label(dialog, text="Class Name:").grid(row=2, column=0, sticky="e", padx=5, pady=5)
        class_name_var = tk.StringVar(value=existing.class_name if existing else "")
        tk.Entry(dialog, textvariable=class_name_var, width=30).grid(row=2, column=1, padx=5, pady=5)

        def on_ok() -> None:
            pattern = pattern_var.get().strip()
            class_id = class_id_var.get().strip()
            class_name = class_name_var.get().strip()
            if not pattern or not class_id:
                messagebox.showerror("Invalid input", "Pattern and Class ID are required")
                return
            entry = MappingEntry(pattern, class_id, class_name)
            if existing is not None and index is not None:
                self.mappings[index] = entry
            else:
                self.mappings.append(entry)
            self.refresh_tree()
            dialog.destroy()

        tk.Button(dialog, text="OK", command=on_ok).grid(row=3, column=0, padx=5, pady=10)
        tk.Button(dialog, text="Cancel", command=dialog.destroy).grid(row=3, column=1, padx=5, pady=10)

        dialog.wait_window()


def launch_editor(config_path: str | Path) -> None:
    """Launch the Tkinter configuration editor and block until closed."""
    path = Path(config_path).expanduser()
    app = ConfigEditorApp(path)
    app.mainloop()


def main(argv: Optional[List[str]] = None) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Edit class mapping configuration")
    parser.add_argument(
        "--config", "-c", type=str, default="config.json", help="Path to configuration JSON file",
    )
    args = parser.parse_args(argv)
    launch_editor(args.config)


if __name__ == "__main__":
    main()
