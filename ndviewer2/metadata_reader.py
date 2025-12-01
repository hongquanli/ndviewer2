"""Metadata reader for Squid acquisition folders."""

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import re

IMAGE_SUFFIXES = (".bmp", ".tif", ".tiff", ".png")


@dataclass
class AcquisitionMetadata:
    """Container for acquisition metadata."""
    
    # Spatial dimensions
    nx: int = 1
    ny: int = 1
    nz: int = 1
    nt: int = 1  # Total timepoints
    current_nt: int = 1  # Current timepoints (for live monitoring)
    
    # Physical sizes
    dx_mm: float = 0.0
    dy_mm: float = 0.0
    dz_um: float = 0.0
    pixel_size_um: float = 0.0
    
    # Channel information
    channels: List[str] = None
    num_channels: int = 0
    
    # Acquisition format
    format_type: str = "UNKNOWN"  # "OME_TIFF" or "INDIVIDUAL_IMAGES"
    
    # Objective info
    objective: Dict = None
    
    # FOV information
    num_fovs: int = 1
    coordinates: List[Tuple[float, float, float]] = None  # List of (x, y, z) in mm
    fov_names: List[str] = None
    
    # Acquisition status
    is_complete: bool = False
    
    def __post_init__(self):
        if self.channels is None:
            self.channels = []
        if self.coordinates is None:
            self.coordinates = []
        if self.fov_names is None:
            self.fov_names = []
        if self.objective is None:
            self.objective = {}


def read_acquisition_metadata(folder_path: str) -> AcquisitionMetadata:
    """
    Read metadata from a Squid acquisition folder.
    
    Args:
        folder_path: Path to acquisition folder
        
    Returns:
        AcquisitionMetadata object with extracted information
    """
    folder = Path(folder_path)
    if not folder.exists():
        raise ValueError(f"Folder does not exist: {folder_path}")
    
    metadata = AcquisitionMetadata()
    
    # Determine format type by checking for OME-TIFF files
    # Check both root folder and ome_tiff subdirectory
    ome_tiff_files = list(folder.glob("*.ome.tif")) + list(folder.glob("*.ome.tiff"))
    ome_tiff_subdir = folder / "ome_tiff"
    if ome_tiff_subdir.exists():
        ome_tiff_files.extend(list(ome_tiff_subdir.glob("*.ome.tif")))
        ome_tiff_files.extend(list(ome_tiff_subdir.glob("*.ome.tiff")))
    
    if ome_tiff_files:
        metadata.format_type = "OME_TIFF"
    else:
        # Check for individual images in root folder or numbered subdirectories
        image_files = _collect_individual_image_files(folder)
        if image_files:
            metadata.format_type = "INDIVIDUAL_IMAGES"
    
    # Read acquisition parameters JSON
    params_file = folder / "acquisition parameters.json"
    if params_file.exists():
        with open(params_file, 'r') as f:
            params = json.load(f)
            
        metadata.nx = params.get("Nx", 1)
        metadata.ny = params.get("Ny", 1)
        metadata.nz = params.get("Nz", 1)
        metadata.nt = params.get("Nt", 1)
        metadata.current_nt = metadata.nt  # Will be updated by monitor
        
        metadata.dx_mm = params.get("dx(mm)", 0.0)
        metadata.dy_mm = params.get("dy(mm)", 0.0)
        metadata.dz_um = params.get("dz(um)", 0.0)
        metadata.pixel_size_um = params.get("sensor_pixel_size_um", 0.0)
        
        metadata.objective = params.get("objective", {})
    
    # Read channel configurations from XML
    config_file = folder / "configurations.xml"
    if config_file.exists():
        metadata.channels = _read_channels_from_xml(config_file)
        metadata.num_channels = len(metadata.channels)
    
    # Read coordinates CSV
    coord_file = folder / "coordinates.csv"
    if coord_file.exists():
        coords, fov_names = _read_coordinates_csv(coord_file)
        metadata.coordinates = coords
        metadata.fov_names = fov_names
        metadata.num_fovs = len(metadata.coordinates)
    
    # Check if acquisition is complete
    # Squid uses .done file, not acquisition_done.txt
    done_file = folder / ".done"
    if not done_file.exists():
        done_file = folder / "acquisition_done.txt"  # Fallback
    metadata.is_complete = done_file.exists()
    
    # For OME-TIFF, also read metadata from first TIFF file
    if metadata.format_type == "OME_TIFF" and ome_tiff_files:
        _update_from_ome_tiff(metadata, ome_tiff_files[0])
    
    return metadata


def _read_channels_from_xml(xml_path: Path) -> List[str]:
    """Extract active channel names from configurations.xml."""
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        
        nodes = root.findall('.//configuration')
        if not nodes:
            nodes = root.findall('.//mode')
        
        selected_channels = []
        all_channels = []
        for node in nodes:
            name = node.get('Name')
            if not name:
                continue
            all_channels.append(name)
            selected = node.get('Selected')
            if selected is None or selected.lower() == "true":
                selected_channels.append(name)
        
        if selected_channels:
            return selected_channels
        return all_channels
    except Exception as e:
        print(f"Warning: Could not read channels from XML: {e}")
        return []


def _read_coordinates_csv(csv_path: Path) -> Tuple[List[Tuple[float, float, float]], List[str]]:
    """Read FOV coordinates and names from coordinates.csv."""
    import csv
    
    coordinates = []
    fov_names = []
    try:
        with open(csv_path, 'r') as f:
            reader = csv.DictReader(f)
            for row in reader:
                region = row.get('region') or row.get('Region')
                x = _safe_float(row.get('x (mm)'), 0.0)
                y = _safe_float(row.get('y (mm)'), 0.0)
                z = _safe_float(row.get('z (mm)'), 0.0)
                coordinates.append((x, y, z))
                if region:
                    fov_names.append(region.strip())
                else:
                    fov_names.append(f"FOV {len(coordinates)}")
    except Exception as e:
        print(f"Warning: Could not read coordinates: {e}")
    
    return coordinates, fov_names


def _iter_numbered_subdirs(folder: Path) -> List[Path]:
    """Return numbered subdirectories (0, 1, 2, ...)."""
    subdirs = []
    try:
        for subdir in folder.iterdir():
            if subdir.is_dir() and subdir.name.isdigit():
                subdirs.append(subdir)
    except (FileNotFoundError, PermissionError):
        pass
    return subdirs


def _list_image_files(directory: Path) -> List[Path]:
    """List image files with supported suffixes inside a directory."""
    files = []
    try:
        for path in directory.iterdir():
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                files.append(path)
    except (FileNotFoundError, PermissionError):
        pass
    return files


def _collect_individual_image_files(folder: Path) -> List[Path]:
    """Collect candidate individual-image files from folder and numbered subdirs."""
    image_files = _list_image_files(folder)
    for subdir in _iter_numbered_subdirs(folder):
        image_files.extend(_list_image_files(subdir))
    return image_files


def _safe_float(value: Optional[str], default: float = 0.0) -> float:
    """Return float value, falling back to default for blanks/invalid entries."""
    if value is None:
        return default
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _update_from_ome_tiff(metadata: AcquisitionMetadata, tiff_path: Path):
    """Update metadata from OME-TIFF file."""
    try:
        import tifffile
        
        with tifffile.TiffFile(tiff_path) as tif:
            # Try to get OME metadata
            if hasattr(tif, 'ome_metadata') and tif.ome_metadata:
                # Parse OME-XML
                root = ET.fromstring(tif.ome_metadata)
                
                # Define namespace
                ns = {'ome': 'http://www.openmicroscopy.org/Schemas/OME/2016-06'}
                
                # Get image dimensions
                image = root.find('.//ome:Image', ns)
                if image is not None:
                    pixels = image.find('.//ome:Pixels', ns)
                    if pixels is not None:
                        # Update dimensions if not already set
                        if metadata.nz == 1:
                            metadata.nz = int(pixels.get('SizeZ', 1))
                        if metadata.nt == 1:
                            metadata.nt = int(pixels.get('SizeT', 1))
                            metadata.current_nt = metadata.nt
                        
                        # Get physical sizes
                        if metadata.dz_um == 0.0:
                            phys_z = pixels.get('PhysicalSizeZ')
                            if phys_z:
                                metadata.dz_um = float(phys_z)
                        
                        if metadata.pixel_size_um == 0.0:
                            phys_x = pixels.get('PhysicalSizeX')
                            if phys_x:
                                metadata.pixel_size_um = float(phys_x)
                        
                        # Get channels
                        if not metadata.channels:
                            channels = pixels.findall('.//ome:Channel', ns)
                            metadata.channels = [
                                ch.get('Name', f'Channel {i}') 
                                for i, ch in enumerate(channels)
                            ]
                            metadata.num_channels = len(metadata.channels)
            
            # Fallback: use TIFF tags
            elif metadata.nz == 1 or metadata.nt == 1:
                # Get shape from first series
                if hasattr(tif, 'series') and len(tif.series) > 0:
                    shape = tif.series[0].shape
                    # Assume TZCYX order
                    if len(shape) >= 3:
                        if metadata.nt == 1:
                            metadata.nt = shape[0]
                            metadata.current_nt = shape[0]
                        if metadata.nz == 1:
                            metadata.nz = shape[1]
                        if metadata.num_channels == 0:
                            metadata.num_channels = shape[2] if len(shape) > 2 else 1
                            
    except Exception as e:
        print(f"Warning: Could not read OME-TIFF metadata: {e}")


def get_current_timepoints(folder_path: str, format_type: str) -> int:
    """
    Determine the current number of timepoints by scanning the folder.
    Used for live monitoring.
    
    Args:
        folder_path: Path to acquisition folder
        format_type: "OME_TIFF" or "INDIVIDUAL_IMAGES"
        
    Returns:
        Current number of timepoints detected
    """
    folder = Path(folder_path)
    
    if format_type == "OME_TIFF":
        # For OME-TIFF, we need to check file modification times or file sizes
        # to detect new timepoints. This is a simplified version.
        ome_files = list(folder.glob("*.ome.tif")) + list(folder.glob("*.ome.tiff"))
        if ome_files:
            try:
                import tifffile
                # Count timepoints in first file (assumes single FOV per file)
                with tifffile.TiffFile(ome_files[0]) as tif:
                    if hasattr(tif, 'series') and len(tif.series) > 0:
                        shape = tif.series[0].shape
                        # Assume TZCYX order
                        if len(shape) >= 1:
                            return shape[0]
            except (ImportError, Exception) as e:
                print(f"Warning: Could not extract timepoints from OME-TIFF: {e}")
                pass
        return 1
    
    elif format_type == "INDIVIDUAL_IMAGES":
        # Prefer counting numbered subdirectories (each represents a timepoint)
        numbered_subdirs = _iter_numbered_subdirs(folder)
        if numbered_subdirs:
            unique_timepoints = {int(subdir.name) for subdir in numbered_subdirs}
            if unique_timepoints:
                return len(unique_timepoints)

        # Fallback: inspect filenames for numeric tokens
        image_files = _collect_individual_image_files(folder)
        timepoints = set()
        pattern = re.compile(r'_(\d+)_')  # Pattern to find timepoint numbers
        
        for img_file in image_files:
            parts = img_file.stem.split('_')
            for part in parts:
                if part.isdigit():
                    timepoints.add(int(part))
        
        return len(timepoints) if timepoints else 1
    
    return 1
