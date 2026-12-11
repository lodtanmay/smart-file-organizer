# Smart Folder & File Organizer

A zero-dependency Python CLI and Tkinter desktop application that sorts cluttered folders (such as `Downloads`) into clean category subfolders, optionally organizes by date or archives old files, supports dry-run previews, and includes one-command undo and watch mode.

## Features

- **Desktop GUI (`gui.py`)**: Pick source/destination folders with a native browser, toggle options, preview or run organization in the background, undo the last run, and inspect a detailed transfer table (`File Name`, `Category`, `Size`, `Status`, `Source Path`, `Destination Path`).
- **Category sorting**: Automatically sorts files into `Images`, `Documents`, `Spreadsheets`, `Presentations`, `Audio`, `Video`, `Archives`, `Code`, `Installers`, or `Other` based on `config.json`.
- **Safe dry-run mode (`--dry-run`)**: Preview every move before touching any files.
- **Collision & duplicate handling**: Safely renames colliding filenames (`report (1).pdf`) or optionally skips exact SHA-256 duplicates (`"skip_exact_duplicates": true`).
- **Ignore in-progress downloads**: Skips `.crdownload`, `.part`, `.tmp`, hidden dotfiles, and system files like `desktop.ini`.
- **Date grouping (`--by-date`)**: Optionally places files into `YYYY-MM` subfolders inside each category.
- **Old file archiving (`--archive-days N`)**: Moves files older than `N` days into `Archive/YYYY-MM`.
- **Undo support (`--undo`)**: Reverts the most recent run using `.organizer_history.json`.
- **Watch mode (`--watch`)**: Continuously polls a folder for newly added files.

## Project Structure

```text
smart-file-organizer/
├── .github/workflows/ci.yml   # GitHub Actions test matrix (Windows & Ubuntu)
├── tests/
│   ├── test_gui.py            # GUI helper & table population tests
│   └── test_organizer.py      # Core organizer, archive, duplicate & undo tests
├── config.json                # Editable extension & ignore rules
├── gui.py                     # Tkinter desktop UI
├── organizer.py               # CLI & core sorting engine
├── pyproject.toml             # Package metadata & console entry points
├── setup_schedule.ps1         # Windows Task Scheduler helper
├── LICENSE                    # MIT License
└── README.md
```

## Quick Start

Requires **Python 3.10+** (no third-party `pip` dependencies required).

### Desktop UI

```powershell
python gui.py
```

### Command Line (CLI)

Preview what would happen to your `Downloads` folder without moving anything:

```powershell
python organizer.py --dry-run
```

Organize a specific folder:

```powershell
python organizer.py --source "C:\path\to\Downloads"
```

Organize with `YYYY-MM` subfolders and archive files older than 90 days:

```powershell
python organizer.py --source "C:\path\to\Downloads" --by-date --archive-days 90
```

Undo the last run:

```powershell
python organizer.py --source "C:\path\to\Downloads" --undo
```

Run in watch mode (checks every 10 seconds):

```powershell
python organizer.py --source "C:\path\to\Downloads" --watch --interval 10
```

### Optional Package Install

If you want `smart-organizer` and `smart-organizer-gui` available globally:

```powershell
pip install .
```

## Configuration

Customize categories, ignored extensions, date format, or duplicate skipping in [config.json](config.json):

- `categories`: Maps folder names to lists of file extensions.
- `default_category`: Fallback folder for unmatched extensions (`"Other"`).
- `ignore_extensions` / `ignore_names`: Files skipped during sorting.
- `organize_by_date`: Default `true`/`false` for `YYYY-MM` subfolders.
- `skip_exact_duplicates`: When `true`, skips files whose SHA-256 matches an existing destination file instead of renaming them.

## Schedule Daily on Windows

Use `setup_schedule.ps1` to register a daily Windows Task Scheduler job (default `21:00` on `Downloads`):

```powershell
# Preview-only scheduled run first:
.\setup_schedule.ps1 -DryRun

# Register real daily run at 9:00 PM:
.\setup_schedule.ps1 -Time "21:00"

# Remove the scheduled task:
.\setup_schedule.ps1 -Unregister
```

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

## License

Licensed under the [MIT License](LICENSE).
