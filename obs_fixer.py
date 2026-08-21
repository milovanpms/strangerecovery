"""
Strange Recovery - Réparation en 1 clic des fichiers MP4 cassés par une coupure OBS.

Fonctionnement :
- L'utilisateur dépose un fichier MP4 cassé (moov atom manquant).
- Le programme utilise un "échantillon de référence" (un MP4 sain enregistré
  avec les mêmes réglages OBS) pour reconstruire l'index via untrunc.
- L'échantillon de référence est mémorisé entre les lancements (%APPDATA%),
  donc il n'a besoin d'être sélectionné qu'une seule fois.
"""

import json
import locale
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD  # pyright: ignore[reportMissingImports]
    HAS_DND = True
except ImportError:
    HAS_DND = False

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

APP_NAME = "StrangeRecovery"
LEGACY_APP_NAME = "OBSFixer"

TRANSLATIONS = {
    "fr": {
        "app_title": "Strange Recovery",
        "app_heading": "Strange Recovery",
        "app_subtitle": "Répare les MP4 cassés par une coupure pendant l'enregistrement",
        "reference_frame": "Échantillon de référence (mémorisé)",
        "reference_missing": "Aucun échantillon valide. Choisis un MP4 sain enregistré avec les mêmes réglages OBS (même résolution, même encodeur).",
        "reference_button": "Changer l'échantillon...",
        "broken_frame": "Fichier à réparer",
        "drop_idle": "Glisse ton fichier .mp4 cassé ici\nou clique pour parcourir",
        "drop_selected": "Fichier sélectionné :\n{filename}",
        "repair_button": "Réparer",
        "repairing": "Réparation en cours...",
        "success_status": "OK, va regarder si ça a fonctionné. Fichier réparé : {filename}",
        "open_directory_button": "Ouvrir le répertoire",
        "logs_button": "Voir les logs",
        "logs_title": "Logs de réparation",
        "logs_empty": "Aucun log pour l'instant.",
        "logs_close": "Fermer",
        "language_fr": "FR",
        "language_en": "EN",
        "language_tooltip": "Langue",
        "choose_reference_title": "Choisir un MP4 de référence (sain)",
        "choose_broken_title": "Choisir le MP4 cassé",
        "invalid_file": "Merci de déposer un fichier .mp4",
        "reference_filetype": "Fichiers MP4",
        "success_result": "{filename}",
        "failure_result": "Consulte les logs pour les détails.",
        "log_start": "Réparation lancée",
        "log_command": "Commande: {command}",
        "log_reference": "Référence: {path}",
        "log_broken": "Fichier cassé: {path}",
        "log_expected": "Sortie attendue: {path}",
        "log_returncode": "Code retour: {code}",
        "log_stdout": "Sortie standard:",
        "log_stderr": "Sortie d'erreur:",
        "log_success": "Réparation réussie",
        "log_failure": "Réparation échouée",
        "log_error_missing": "untrunc.exe introuvable. Réinstalle le programme.",
        "log_error_timeout": "Le fichier est trop volumineux ou la réparation a pris trop de temps.",
        "log_error_unknown": "Échec inconnu.",
        "log_error_exception": "Erreur inattendue: {error}",
    },
    "en": {
        "app_title": "Strange Recovery",
        "app_heading": "Strange Recovery",
        "app_subtitle": "Repairs MP4 files broken by an OBS recording cut-off",
        "reference_frame": "Reference sample (saved)",
        "reference_missing": "No valid sample yet. Choose a healthy MP4 recorded with the same OBS settings (same resolution, same encoder).",
        "reference_button": "Change sample...",
        "broken_frame": "File to repair",
        "drop_idle": "Drop your broken .mp4 file here\nor click to browse",
        "drop_selected": "Selected file:\n{filename}",
        "repair_button": "Repair",
        "repairing": "Repairing...",
        "success_status": "OK, go check whether it worked. Repaired file: {filename}",
        "open_directory_button": "Open directory",
        "logs_button": "View logs",
        "logs_title": "Repair logs",
        "logs_empty": "No logs yet.",
        "logs_close": "Close",
        "language_fr": "FR",
        "language_en": "EN",
        "language_tooltip": "Language",
        "choose_reference_title": "Choose a healthy reference MP4",
        "choose_broken_title": "Choose the broken MP4",
        "invalid_file": "Please drop an .mp4 file",
        "reference_filetype": "MP4 files",
        "success_result": "{filename}",
        "failure_result": "Check the logs for details.",
        "log_start": "Repair started",
        "log_command": "Command: {command}",
        "log_reference": "Reference: {path}",
        "log_broken": "Broken file: {path}",
        "log_expected": "Expected output: {path}",
        "log_returncode": "Return code: {code}",
        "log_stdout": "Standard output:",
        "log_stderr": "Standard error:",
        "log_success": "Repair succeeded",
        "log_failure": "Repair failed",
        "log_error_missing": "untrunc.exe not found. Reinstall the program.",
        "log_error_timeout": "The file is too large or the repair took too long.",
        "log_error_unknown": "Unknown failure.",
        "log_error_exception": "Unexpected error: {error}",
    },
}


def resource_path(relative_path: str) -> str:
    """Return the correct path whether running in dev mode or packaged with PyInstaller."""
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def _detect_language() -> str:
    locale_name, _ = locale.getlocale()
    if locale_name and locale_name.lower().startswith("fr"):
        return "fr"
    return "en"


def config_path() -> Path:
    appdata = os.environ.get("APPDATA", str(Path.home()))
    folder = Path(appdata) / APP_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "config.json"


def legacy_config_path() -> Path:
    appdata = os.environ.get("APPDATA", str(Path.home()))
    return Path(appdata) / LEGACY_APP_NAME / "config.json"


def load_config() -> dict:
    for path in (config_path(), legacy_config_path()):
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return {}
    return {}


def save_config(data: dict) -> None:
    config_path().write_text(json.dumps(data, indent=2), encoding="utf-8")


class StrangeRecoveryApp:
    def __init__(self, root):
        self.root = root
        self.config = load_config()
        self.language = self.config.get("language", "fr")
        if self.language not in TRANSLATIONS:
            self.language = "fr"

        self.reference_path = self.config.get("reference_path", "")
        self.broken_path = ""
        self.repaired_path = ""
        self.repair_output_dir = ""
        self.expected_repaired_name = ""
        self.final_display_path = ""
        self.repair_state = "idle"
        self.log_lines: list[str] = []
        self.log_lock = threading.Lock()
        self.log_window = None
        self.log_text = None
        self.log_close_btn = None
        self.logo_image = None
        self.repaired_directory_button = None

        self.root.title(self.tr("app_title"))
        self.root.geometry("620x580")
        self.root.minsize(560, 520)
        self.root.resizable(True, True)

        try:
            self.root.iconbitmap(default=resource_path("icon.ico"))
        except tk.TclError:
            pass

        self._build_ui()
        self._apply_language()
        self._refresh_reference_label()
        self._refresh_broken_label()
        self._refresh_result_view()
        self._update_repair_button()

    def tr(self, key: str, **kwargs) -> str:
        value = TRANSLATIONS[self.language][key]
        return value.format(**kwargs) if kwargs else value

    def _build_ui(self):
        self.main_frame = tk.Frame(self.root)
        self.main_frame.pack(fill="both", expand=True, padx=16, pady=14)

        header_frame = tk.Frame(self.main_frame)
        header_frame.pack(fill="x", pady=(0, 14))

        self.logo_label = tk.Label(header_frame)
        self.logo_label.pack(side="left", padx=(0, 12))

        text_frame = tk.Frame(header_frame)
        text_frame.pack(side="left", expand=True, fill="x")

        self.title_label = tk.Label(text_frame, font=("Segoe UI", 18, "bold"))
        self.title_label.pack(anchor="w")

        self.subtitle_label = tk.Label(text_frame, font=("Segoe UI", 9), fg="#666666")
        self.subtitle_label.pack(anchor="w", pady=(2, 0))

        lang_frame = tk.Frame(header_frame)
        lang_frame.pack(side="right", anchor="n")

        self.language_caption = tk.Label(lang_frame, fg="#666666")
        self.language_caption.pack(anchor="e")

        lang_buttons = tk.Frame(lang_frame)
        lang_buttons.pack(anchor="e", pady=(2, 0))

        self.fr_btn = tk.Button(lang_buttons, text="FR", width=4, command=lambda: self.set_language("fr"))
        self.fr_btn.pack(side="left", padx=(0, 6))

        self.en_btn = tk.Button(lang_buttons, text="EN", width=4, command=lambda: self.set_language("en"))
        self.en_btn.pack(side="left")

        self.reference_frame = tk.LabelFrame(self.main_frame, padx=10, pady=10)
        self.reference_frame.pack(fill="x", pady=(0, 10))

        self.ref_label = tk.Label(self.reference_frame, text="", wraplength=520, justify="left", fg="#333333")
        self.ref_label.pack(anchor="w")

        self.ref_btn = tk.Button(self.reference_frame, command=self.choose_reference)
        self.ref_btn.pack(anchor="e", pady=(8, 0))

        self.drop_frame = tk.LabelFrame(self.main_frame, padx=10, pady=10)
        self.drop_frame.pack(fill="both", expand=True, pady=(0, 10))

        self.drop_zone = tk.Label(
            self.drop_frame,
            text="",
            bg="#f0f0f0",
            fg="#555555",
            relief="ridge",
            bd=2,
            height=4,
            cursor="hand2",
            wraplength=500,
        )
        self.drop_zone.pack(fill="both", expand=True)
        self.drop_zone.bind("<Button-1>", lambda e: self.choose_broken_file())

        if HAS_DND:
            self.drop_zone.drop_target_register(DND_FILES)
            self.drop_zone.dnd_bind("<<Drop>>", self.on_drop)

        self.status_label = tk.Label(self.main_frame, text="", fg="#0066cc")
        self.status_label.pack(pady=(0, 8))

        buttons_frame = tk.Frame(self.main_frame)
        buttons_frame.pack(fill="x", pady=(0, 10))

        self.repair_btn = tk.Button(
            buttons_frame,
            font=("Segoe UI", 11, "bold"),
            bg="#8e44ad",
            fg="white",
            activebackground="#a75cc6",
            activeforeground="white",
            state="disabled",
            command=self.run_repair,
        )
        self.repair_btn.pack(side="left", ipadx=18, ipady=6)

        self.logs_btn = tk.Button(
            buttons_frame,
            state="disabled",
            command=self.show_logs,
        )
        self.logs_btn.pack(side="left", padx=(10, 0), ipadx=12, ipady=6)

        self.open_directory_btn = tk.Button(
            buttons_frame,
            state="disabled",
            command=self.open_repaired_directory,
        )
        self.open_directory_btn.pack(side="left", padx=(10, 0), ipadx=12, ipady=6)

        self.result_frame = tk.Frame(self.main_frame)
        self.result_frame.pack(fill="x")

        self.result_label = tk.Label(
            self.result_frame,
            text="",
            wraplength=520,
            justify="left",
            fg="#222222",
        )
        self.result_label.pack(anchor="w")

        self._refresh_logo()

    def _refresh_logo(self):
        if HAS_PIL:
            icon_path = Path(resource_path("icon.ico"))
            if icon_path.exists():
                try:
                    image = Image.open(icon_path).convert("RGBA")
                    resampling = getattr(Image, "Resampling", Image)
                    image.thumbnail((72, 72), resampling.LANCZOS)
                    self.logo_image = ImageTk.PhotoImage(image)
                    self.logo_label.config(image=self.logo_image, text="")
                    return
                except Exception:
                    self.logo_image = None

        self.logo_label.config(
            text="SR",
            width=4,
            height=2,
            bg="#8e44ad",
            fg="white",
            font=("Segoe UI", 18, "bold"),
        )

    def _apply_language(self):
        self.root.title(self.tr("app_title"))
        self.title_label.config(text=self.tr("app_heading"))
        self.subtitle_label.config(text=self.tr("app_subtitle"))
        self.reference_frame.config(text=self.tr("reference_frame"))
        self.ref_btn.config(text=self.tr("reference_button"))
        self.drop_frame.config(text=self.tr("broken_frame"))
        self.logs_btn.config(text=self.tr("logs_button"))
        self.open_directory_btn.config(text=self.tr("open_directory_button"))
        self.repair_btn.config(text=self.tr("repair_button"))
        self.language_caption.config(text=self.tr("language_tooltip"))
        self.fr_btn.config(relief="sunken" if self.language == "fr" else "raised")
        self.en_btn.config(relief="sunken" if self.language == "en" else "raised")
        self.fr_btn.config(bg="#8e44ad" if self.language == "fr" else "#e6e6e6", fg="white" if self.language == "fr" else "#222222")
        self.en_btn.config(bg="#8e44ad" if self.language == "en" else "#e6e6e6", fg="white" if self.language == "en" else "#222222")
        self._refresh_reference_label()
        self._refresh_broken_label()
        self._refresh_status_label()
        self._refresh_result_view()
        self._refresh_logs_window()

    def _refresh_reference_label(self):
        if self.reference_path and Path(self.reference_path).exists():
            self.ref_label.config(text=f"✓ {self.reference_path}")
        else:
            self.ref_label.config(text=self.tr("reference_missing"))

    def _refresh_broken_label(self):
        if self.broken_path:
            self.drop_zone.config(text=self.tr("drop_selected", filename=Path(self.broken_path).name))
        else:
            self.drop_zone.config(text=self.tr("drop_idle"))

    def _refresh_status_label(self):
        if self.repair_state == "running":
            self.status_label.config(text=self.tr("repairing"), fg="#0066cc")
        elif self.repair_state in {"success", "failure"}:
            repaired_filename = self._current_repaired_filename()
            self.status_label.config(
                text=f"OK, va regarder si ça a fonctionné. Fichier réparé : {repaired_filename}" if self.language == "fr" else f"OK, go check whether it worked. Repaired file: {repaired_filename}",
                fg="#107c10",
            )
        else:
            self.status_label.config(text="")

    def _refresh_result_view(self):
        if self.repair_state in {"success", "failure"}:
            repaired_file = Path(self.final_display_path) if self.final_display_path else Path(self.broken_path)
            self.result_label.config(text=self.tr("success_result", filename=repaired_file.name, path=repaired_file))
        else:
            self.result_label.config(text="")

    def _current_repaired_filename(self) -> str:
        if self.final_display_path:
            return Path(self.final_display_path).name
        if self.repaired_path:
            return Path(self.repaired_path).name
        if self.expected_repaired_name:
            return self.expected_repaired_name
        if self.broken_path:
            return f"{Path(self.broken_path).stem}_fixed.mp4"
        return ""

    def _refresh_logs_window(self):
        if self.log_window is None or not self.log_window.winfo_exists():
            return

        self.log_window.title(self.tr("logs_title"))
        if self.log_close_btn is not None:
            self.log_close_btn.config(text=self.tr("logs_close"))

        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        with self.log_lock:
            content = "\n".join(self.log_lines).strip()
        if content:
            self.log_text.insert("end", content)
        else:
            self.log_text.insert("end", self.tr("logs_empty"))
        self.log_text.config(state="disabled")
        self.log_text.yview("end")

    def _append_log(self, line: str) -> None:
        with self.log_lock:
            self.log_lines.append(line)
        if self.root.winfo_exists():
            self.root.after(0, self._refresh_logs_window)

    def _set_language_buttons(self):
        self._apply_language()

    def set_language(self, language: str) -> None:
        if language not in TRANSLATIONS or language == self.language:
            return
        self.language = language
        self.config["language"] = language
        save_config(self.config)
        self._apply_language()

    # ---------- Actions ----------

    def choose_reference(self):
        path = filedialog.askopenfilename(
            title=self.tr("choose_reference_title"),
            filetypes=[(self.tr("reference_filetype"), "*.mp4")],
        )
        if path:
            self.reference_path = path
            self.config["reference_path"] = path
            save_config(self.config)
            self._refresh_reference_label()
            self._update_repair_button()

    def choose_broken_file(self):
        path = filedialog.askopenfilename(
            title=self.tr("choose_broken_title"),
            filetypes=[(self.tr("reference_filetype"), "*.mp4")],
        )
        if path:
            self._set_broken_file(path)

    def on_drop(self, event):
        raw = event.data
        path = raw.strip("{}").split("} {")[0]
        if path.lower().endswith(".mp4"):
            self._set_broken_file(path)
        else:
            messagebox.showwarning(self.tr("app_heading"), self.tr("invalid_file"))

    def _set_broken_file(self, path):
        self.broken_path = path
        self._refresh_broken_label()
        self._update_repair_button()

    def _update_repair_button(self):
        ready = bool(self.broken_path) and bool(self.reference_path) and Path(self.reference_path).exists()
        self.repair_btn.config(state="normal" if ready else "disabled")

    def _format_command(self, parts: list[str]) -> str:
        return " ".join(f'"{part}"' if " " in part else part for part in parts)

    def _reset_logs(self):
        with self.log_lock:
            self.log_lines = []
        self._refresh_logs_window()

    def run_repair(self):
        self._update_repair_button()
        if not self.broken_path or not self.reference_path:
            return

        self.repair_state = "running"
        self.repaired_path = ""
        self.repair_output_dir = str(Path(self.broken_path).parent)
        self.expected_repaired_name = f"{Path(self.broken_path).stem}_fixed.mp4"
        self.final_display_path = ""
        self._reset_logs()
        self.logs_btn.config(state="normal")
        self.open_directory_btn.config(state="disabled")
        self._append_log(self.tr("log_start"))
        self._append_log(self.tr("log_reference", path=self.reference_path))
        self._append_log(self.tr("log_broken", path=self.broken_path))
        self._refresh_status_label()
        self._refresh_result_view()
        self.repair_btn.config(state="disabled")

        threading.Thread(target=self._repair_worker, daemon=True).start()

    def _repair_worker(self):
        untrunc_exe = resource_path(os.path.join("bin", "untrunc.exe"))
        broken = Path(self.broken_path)
        output_dir = broken.parent
        expected_output = output_dir / f"{broken.stem}_fixed.mp4"
        command = [untrunc_exe, self.reference_path, str(broken)]
        started_at = time.time()

        self._append_log(self.tr("log_command", command=self._format_command(command)))
        self._append_log(self.tr("log_expected", path=str(expected_output)))

        try:
            result = subprocess.run(
                command,
                cwd=str(output_dir),
                capture_output=True,
                text=True,
                timeout=600,
            )
        except FileNotFoundError:
            self._append_log(self.tr("log_failure"))
            self._append_log(self.tr("log_error_missing"))
            self._finish_repair(False, "")
            return
        except subprocess.TimeoutExpired:
            self._append_log(self.tr("log_failure"))
            self._append_log(self.tr("log_error_timeout"))
            self._finish_repair(False, "")
            return
        except Exception as error:
            self._append_log(self.tr("log_failure"))
            self._append_log(self.tr("log_error_exception", error=error))
            self._finish_repair(False, "")
            return

        self._append_log(self.tr("log_returncode", code=result.returncode))
        if result.stdout.strip():
            self._append_log(self.tr("log_stdout"))
            self._append_log(result.stdout.strip())
        if result.stderr.strip():
            self._append_log(self.tr("log_stderr"))
            self._append_log(result.stderr.strip())

        repaired_output = self._find_repaired_output(broken, expected_output, output_dir, started_at)
        if repaired_output is not None:
            self._append_log(self.tr("log_success"))
            self._finish_repair(True, str(repaired_output), str(repaired_output))
        else:
            self._append_log(self.tr("log_failure"))
            details = (result.stdout + "\n" + result.stderr).strip() or self.tr("log_error_unknown")
            self._append_log(details)
            self._finish_repair(False, "", str(expected_output))

    def _find_repaired_output(self, broken: Path, expected_output: Path, output_dir: Path, started_at: float) -> Path | None:
        if expected_output.exists() and expected_output.is_file() and expected_output.stat().st_size > 0:
            return expected_output

        candidates = []
        for candidate in output_dir.glob("*.mp4"):
            if candidate == broken:
                continue
            try:
                if candidate.stat().st_mtime >= started_at and candidate.stat().st_size > 0:
                    candidates.append(candidate)
            except OSError:
                continue

        for candidate in sorted(candidates, key=lambda item: item.stat().st_mtime, reverse=True):
            if broken.stem in candidate.stem or candidate.stem.endswith("_fixed"):
                return candidate

        if candidates:
            return candidates[0]

        return None

    def _finish_repair(self, success: bool, repaired_path: str, display_path: str):
        def update():
            self.repair_state = "success" if success else "failure"
            self.repaired_path = repaired_path if success else ""
            self.final_display_path = display_path if display_path else (repaired_path if repaired_path else "")
            self.repair_btn.config(state="normal")
            self.open_directory_btn.config(state="normal" if self.repair_output_dir else "disabled")
            self._refresh_status_label()
            self._refresh_result_view()
            self._refresh_logs_window()

        self.root.after(0, update)

    def show_logs(self):
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.deiconify()
            self.log_window.lift()
            self.log_window.focus_force()
            self._refresh_logs_window()
            return

        self.log_window = tk.Toplevel(self.root)
        self.log_window.title(self.tr("logs_title"))
        self.log_window.geometry("720x460")
        self.log_window.transient(self.root)
        self.log_window.protocol("WM_DELETE_WINDOW", self.close_logs_window)

        log_frame = tk.Frame(self.log_window)
        log_frame.pack(fill="both", expand=True, padx=12, pady=12)

        self.log_text = scrolledtext.ScrolledText(log_frame, wrap="word", font=("Consolas", 10))
        self.log_text.pack(fill="both", expand=True)
        self.log_text.config(state="disabled")

        footer = tk.Frame(self.log_window)
        footer.pack(fill="x", padx=12, pady=(0, 12))

        self.log_close_btn = tk.Button(footer, text=self.tr("logs_close"), command=self.close_logs_window)
        self.log_close_btn.pack(side="right")

        self._refresh_logs_window()

    def close_logs_window(self):
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.destroy()
        self.log_window = None
        self.log_text = None
        self.log_close_btn = None

    def open_repaired_directory(self):
        target_directory = self.repair_output_dir or (str(Path(self.repaired_path).parent) if self.repaired_path else "")
        if not target_directory:
            return

        try:
            os.startfile(target_directory)
        except OSError:
            subprocess.Popen(["explorer", target_directory])


def main():
    if HAS_DND:
        try:
            root = TkinterDnD.Tk()
        except tk.TclError:
            root = tk.Tk()
    else:
        root = tk.Tk()
    app = StrangeRecoveryApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
