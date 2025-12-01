"""Data loader for Squid acquisition data."""

from pathlib import Path
from typing import Optional, Tuple
import numpy as np

from .metadata_reader import AcquisitionMetadata, read_acquisition_metadata


class AcquisitionDataLoader:
    """
    Lazy data loader for Squid acquisitions.
    Supports both OME-TIFF and INDIVIDUAL_IMAGES formats.
    """
    
    def __init__(self, folder_path: str):
        """
        Initialize data loader.
        
        Args:
            folder_path: Path to acquisition folder
        """
        self.folder = Path(folder_path)
        self.metadata = read_acquisition_metadata(str(self.folder))
        self._data_cache = {}
        
    def load_data(self) -> np.ndarray:
        """
        Load acquisition data as a numpy array.
        
        Returns:
            5D numpy array with dimensions (T, Z, C, Y, X)
        """
        if self.metadata.format_type == "OME_TIFF":
            return self._load_ome_tiff()
        elif self.metadata.format_type == "INDIVIDUAL_IMAGES":
            return self._load_individual_images()
        else:
            raise ValueError(f"Unknown format type: {self.metadata.format_type}")
    
    def _load_ome_tiff(self) -> np.ndarray:
        """Load data from OME-TIFF files."""
        import tifffile
        
        # Find all OME-TIFF files in root and ome_tiff subdirectory
        ome_files = sorted(list(self.folder.glob("*.ome.tif")) + 
                          list(self.folder.glob("*.ome.tiff")))
        
        # Check ome_tiff subdirectory
        ome_tiff_subdir = self.folder / "ome_tiff"
        if ome_tiff_subdir.exists():
            ome_files.extend(sorted(list(ome_tiff_subdir.glob("*.ome.tif"))))
            ome_files.extend(sorted(list(ome_tiff_subdir.glob("*.ome.tiff"))))
        
        if not ome_files:
            raise ValueError("No OME-TIFF files found")
        
        # For single FOV, load the first file
        if len(ome_files) == 1:
            with tifffile.TiffFile(ome_files[0]) as tif:
                # Read with memory mapping for large files
                data = tif.asarray()
                
                # Ensure 5D shape (T, Z, C, Y, X)
                data = self._reshape_to_5d(data)
                return data
        
        # For multiple FOVs, we need to load and concatenate
        # For now, just load the first FOV
        # TODO: Handle multiple FOVs properly
        with tifffile.TiffFile(ome_files[0]) as tif:
            data = tif.asarray()
            data = self._reshape_to_5d(data)
            return data
    
    def _load_individual_images(self) -> np.ndarray:
        """Load data from individual image files."""
        # Find all image files
        image_files = (list(self.folder.glob("*.bmp")) + 
                      list(self.folder.glob("*.tif")) + 
                      list(self.folder.glob("*.png")))
        
        if not image_files:
            raise ValueError("No image files found")
        
        # Load first image to get dimensions
        import imageio.v3 as iio
        first_img = iio.imread(image_files[0])
        img_h, img_w = first_img.shape[:2]
        
        # Determine data type
        dtype = first_img.dtype
        
        # Initialize array
        # Shape: (T, Z, C, Y, X)
        shape = (
            self.metadata.current_nt,
            self.metadata.nz,
            max(1, self.metadata.num_channels),
            img_h,
            img_w
        )
        data = np.zeros(shape, dtype=dtype)
        
        # Parse filenames and load images
        # Expected pattern varies, so we'll try to be flexible
        for img_file in image_files:
            try:
                t, z, c = self._parse_filename(img_file.stem)
                
                # Ensure indices are within bounds
                if (0 <= t < shape[0] and 
                    0 <= z < shape[1] and 
                    0 <= c < shape[2]):
                    
                    img = iio.imread(img_file)
                    # Handle grayscale vs color
                    if len(img.shape) == 2:
                        data[t, z, c, :, :] = img
                    elif len(img.shape) == 3:
                        # If color image but we expect single channel, take first channel
                        data[t, z, c, :, :] = img[:, :, 0]
            except Exception as e:
                print(f"Warning: Could not load {img_file.name}: {e}")
                continue
        
        return data
    
    def _parse_filename(self, filename: str) -> Tuple[int, int, int]:
        """
        Parse filename to extract timepoint, z-slice, and channel indices.
        
        Args:
            filename: Image filename without extension
            
        Returns:
            Tuple of (timepoint, z_slice, channel) indices
        """
        # Common Squid filename patterns:
        # - {region}_{fov}_{t}_{c}_{z}.ext
        # - Region{region}_FOV{fov}_t{t}_c{c}_z{z}.ext
        # This is a simplified parser
        
        parts = filename.split('_')
        
        # Try to find numeric parts
        # Heuristic: look for 3-5 consecutive numeric parts
        numbers = []
        for part in parts:
            if part.isdigit():
                numbers.append(int(part))
        
        # Default to 0 if we can't parse
        t, z, c = 0, 0, 0
        
        if len(numbers) >= 3:
            # Assume pattern: ..._t_c_z or similar
            # Last 3 numbers are likely t, c, z or similar
            t = numbers[-3] if len(numbers) >= 3 else 0
            c = numbers[-2] if len(numbers) >= 2 else 0
            z = numbers[-1] if len(numbers) >= 1 else 0
        
        return t, z, c
    
    def _reshape_to_5d(self, data: np.ndarray) -> np.ndarray:
        """
        Reshape data to 5D (T, Z, C, Y, X) if needed.
        
        Args:
            data: Input array of any dimensionality
            
        Returns:
            5D array
        """
        # Get current shape
        shape = data.shape
        
        # Already 5D
        if len(shape) == 5:
            return data
        
        # 4D: assume (T, Z, Y, X) and add channel dimension
        if len(shape) == 4:
            return data[:, :, np.newaxis, :, :]
        
        # 3D: assume (Z, Y, X) and add T and C dimensions
        if len(shape) == 3:
            return data[np.newaxis, :, np.newaxis, :, :]
        
        # 2D: assume (Y, X) and add T, Z, C dimensions
        if len(shape) == 2:
            return data[np.newaxis, np.newaxis, np.newaxis, :, :]
        
        raise ValueError(f"Cannot reshape data with shape {shape} to 5D")
    
    def refresh_data(self) -> np.ndarray:
        """
        Refresh data by reloading from disk.
        Useful for monitoring ongoing acquisitions.
        
        Returns:
            Updated 5D numpy array
        """
        # Clear cache
        self._data_cache.clear()
        
        # Reload metadata to get current timepoints
        self.metadata = read_acquisition_metadata(str(self.folder))
        
        # Reload data
        return self.load_data()
