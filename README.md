# ndviewer2

Standalone ND acquisition viewer for Squid microscopy data.

## Features

- View ND acquisitions from Squid microscopy software
- Support for both OME-TIFF and INDIVIDUAL_IMAGES formats
- Drag-and-drop interface for easy file loading
- Live monitoring of ongoing acquisitions
- Display metadata: channels, pixel sizes, dz, timepoints
- Based on the powerful [ndv](https://pyapp-kit.github.io/ndv/) library

## Installation

```bash
cd ndviewer2
pip install -e .
```

## Usage

### Method 1: Drag and Drop (Interactive)

Launch the viewer without arguments to show a drag-and-drop window:

```bash
python -m ndviewer2
```

Drag an acquisition folder onto the window. The viewer will:
1. Close the drop window
2. Open the native ndv viewer with your data
3. Allow you to drag-and-drop another acquisition to switch datasets

### Method 2: Direct Launch (Command Line)

Open a specific acquisition directly:

```bash
python -m ndviewer2 /path/to/acquisition/folder
```

Or use the installed script:

```bash
ndviewer2 /path/to/acquisition/folder
```

The viewer will open directly with your data loaded.

### Method 3: Launch from Acquisition Software (Live Monitoring)

When launching from the Squid acquisition software for ongoing acquisitions:

```bash
python -m ndviewer2 --path /path/to/acquisition --monitor
```

The `--monitor` flag enables:
- Automatic refresh every 10 seconds
- Detection of new timepoints as they are acquired
- Automatic stop when acquisition completes (`.done` file detected)

**Note:** Live monitoring is ONLY enabled when using the `--monitor` flag. This is intended for launching from the acquisition software, not for manual use.

## Supported Formats

### OME-TIFF
- Multi-dimensional TIFF files with OME-XML metadata
- Reads channel information, pixel sizes, and dimensions from OME-XML
- Supports multi-file acquisitions (one per FOV/region)

### INDIVIDUAL_IMAGES
- Separate image files for each frame
- Reads metadata from `acquisition parameters.json` and `configurations.xml`
- Lazy loading for efficient memory usage

## Metadata Files

The viewer reads the following files from acquisition folders:

- `acquisition parameters.json` - Acquisition settings (dx, dy, dz, Nx, Ny, Nz, Nt)
- `configurations.xml` - Channel configurations and names
- `coordinates.csv` - FOV positions
- OME-XML embedded in TIFF files (for OME-TIFF format)

## Requirements

- Python 3.9+
- Qt5 or Qt6
- See `pyproject.toml` for complete dependency list
