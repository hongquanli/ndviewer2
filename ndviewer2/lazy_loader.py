"""Lazy data loader for Squid acquisition data using dask."""

from pathlib import Path
from typing import Optional, List, Dict, Tuple
import re
import numpy as np
import dask
import dask.array as da

from .metadata_reader import AcquisitionMetadata, IMAGE_SUFFIXES, read_acquisition_metadata


class LazyAcquisitionLoader:
    """
    Lazy data loader for Squid acquisitions using dask arrays.
    Provides fast loading and minimal memory footprint.
    """
    
    def __init__(self, folder_path: str):
        """
        Initialize lazy loader.
        
        Args:
            folder_path: Path to acquisition folder
        """
        self.folder = Path(folder_path)
        self.metadata = read_acquisition_metadata(str(self.folder))
        
    def load_lazy(self) -> da.Array:
        """
        Load acquisition data as a lazy dask array.
        Data is only loaded from disk when accessed.
        
        Returns:
            Dask array with dimensions based on format:
            - OME-TIFF: (FOV, T, Z, C, Y, X) 
            - INDIVIDUAL_IMAGES: (FOV, T, Z, C, Y, X)
        """
        if self.metadata.format_type == "OME_TIFF":
            return self._load_ome_tiff_lazy()
        elif self.metadata.format_type == "INDIVIDUAL_IMAGES":
            return self._load_individual_images_lazy()
        else:
            raise ValueError(f"Unknown format type: {self.metadata.format_type}")
    
    def _load_ome_tiff_lazy(self) -> da.Array:
        """Load OME-TIFF files as lazy dask array using chunked loading."""
        import tifffile
        
        # Find all OME-TIFF files
        ome_files = self._find_ome_tiff_files()
        
        if not ome_files:
            raise ValueError("No OME-TIFF files found")
        
        # Load first file to get dimensions and info
        with tifffile.TiffFile(ome_files[0]) as tif:
            # Get shape from first file without loading data
            if hasattr(tif, "series") and len(tif.series) > 0:
                shape_per_file = tif.series[0].shape
                dtype = tif.series[0].dtype
                # Check if we can use page-based access
                num_pages = len(tif.pages)
            else:
                # Fallback
                sample_data = tif.asarray()
                shape_per_file = sample_data.shape
                dtype = sample_data.dtype
                num_pages = 1
        
        # Determine dimensions
        # OME-TIFF shape is typically (T, Z, C, Y, X) or (T, C, Y, X)
        num_fovs = len(ome_files)
        
        # If the file is small or not page-structured as expected, fall back to file-based loading
        # But for the crash case, we assume it has many pages.
        
        # Helper to load a specific page/frame
        def load_chunk(fov_idx, page_idx):
            """Lazy load a single page/chunk."""
            try:
                with tifffile.TiffFile(ome_files[fov_idx]) as tif:
                    if page_idx < len(tif.pages):
                        data = tif.pages[page_idx].asarray()
                        return data
                    else:
                        return np.zeros(shape_per_file[-2:], dtype=dtype)
            except Exception as e:
                print(f"ERROR loading page {page_idx} from FOV {fov_idx}: {e}")
                import traceback
                traceback.print_exc()
                # Return zeros to avoid crashing the entire application
                return np.zeros(shape_per_file[-2:], dtype=dtype)

        # We need to map the 5D/4D coordinates to a linear page index
        # This depends on the storage order (usually TZCYX or similar)
        # For now, we'll try to construct the dask array by stacking delayed objects
        # corresponding to the structure we detected.
        
        # Parse shape to find dimensions
        # Standard OME-TIFF usually puts X and Y last.
        # Remaining dims are T, Z, C in some order.
        
        if len(shape_per_file) == 5:
            # (T, Z, C, Y, X)
            nt, nz, nc, ny, nx = shape_per_file
        elif len(shape_per_file) == 4:
            # (T, C, Y, X) or (Z, C, Y, X) - ambiguous without metadata
            # We'll assume (T, C, Y, X) based on common usage or check metadata
            nt, nc, ny, nx = shape_per_file
            nz = 1
        elif len(shape_per_file) == 3:
            # (T, Y, X) or (Z, Y, X)
            nt, ny, nx = shape_per_file
            nz = 1
            nc = 1
        else:
            # Fallback to loading whole file if shape is weird
             return self._load_ome_tiff_whole_file(ome_files, shape_per_file, dtype)

        # Check if page count matches product of dimensions
        total_frames = nt * nz * nc
        
        if num_pages == total_frames:
            # Perfect match, we can map pages to chunks
            # Assume default order: usually T is outer, then Z, then C?
            # Or C is often interleaved. OME-XML would tell us, but let's assume standard
            # ImageJ/Micro-Manager order: Time, Slice, Channel.
            
            # Create dask array from delayed chunks
            fov_arrays = []
            for fov_idx in range(num_fovs):
                t_blocks = []
                for t in range(nt):
                    z_blocks = []
                    for z in range(nz):
                        c_blocks = []
                        for c in range(nc):
                            # Calculate page index
                            # Note: This order (T, Z, C) is an assumption. 
                            # If it's wrong, channels/z/t will be swapped.
                            # Ideally we read OME metadata for DimensionOrder.
                            # For now, assuming T -> Z -> C (C changes fastest)
                            # Actually, often C changes fastest, then Z, then T.
                            # Let's try: page_idx = t * (nz * nc) + z * nc + c
                            page_idx = t * (nz * nc) + z * nc + c
                            
                            chunk = da.from_delayed(
                                dask.delayed(load_chunk)(fov_idx, page_idx),
                                shape=(ny, nx),
                                dtype=dtype
                            )
                            c_blocks.append(chunk)
                        
                        if nc > 1:
                            z_blocks.append(da.stack(c_blocks, axis=0))
                        else:
                            z_blocks.append(c_blocks[0][np.newaxis, ...]) # Add C dim
                            
                    if nz > 1:
                        t_blocks.append(da.stack(z_blocks, axis=0))
                    else:
                        t_blocks.append(z_blocks[0][np.newaxis, ...]) # Add Z dim
                
                if nt > 1:
                    fov_arrays.append(da.stack(t_blocks, axis=0))
                else:
                    fov_arrays.append(t_blocks[0][np.newaxis, ...]) # Add T dim
            
            if len(fov_arrays) == 1:
                return fov_arrays[0][np.newaxis, ...]
            else:
                return da.stack(fov_arrays, axis=0)
        else:
            # Page count doesn't match, or it's not a simple flat structure.
            # Fall back to file-based loading (the previous implementation)
            return self._load_ome_tiff_whole_file(ome_files, shape_per_file, dtype)

    def _load_ome_tiff_whole_file(self, ome_files, shape_per_file, dtype) -> da.Array:
        """Fallback: Load OME-TIFF files as whole-file chunks."""
        import tifffile
        num_fovs = len(ome_files)
        
        def load_fov(fov_idx):
            """Lazy load function for a single FOV."""
            with tifffile.TiffFile(ome_files[fov_idx]) as tif:
                data = tif.asarray()
                # Ensure 5D: (T, Z, C, Y, X)
                if len(data.shape) == 4:
                    data = data[:, np.newaxis, :, :, :]
                elif len(data.shape) == 3:
                    data = data[np.newaxis, np.newaxis, :, :, :]
                return data
        
        fov_arrays = []
        for fov_idx in range(num_fovs):
            lazy_fov = da.from_delayed(
                dask.delayed(load_fov)(fov_idx),
                shape=shape_per_file if len(shape_per_file) == 5 else (
                    shape_per_file[0], 1, *shape_per_file[1:]
                ) if len(shape_per_file) == 4 else (
                    1, 1, *shape_per_file
                ),
                dtype=dtype
            )
            fov_arrays.append(lazy_fov)
        
        if len(fov_arrays) == 1:
            return fov_arrays[0][np.newaxis, ...]
        else:
            return da.stack(fov_arrays, axis=0)
    
    def _load_individual_images_lazy(self) -> da.Array:
        """Load individual images as lazy dask array."""
        import imageio.v3 as iio
        import dask
        
        # Find all image files
        image_files = self._find_individual_images()
        
        if not image_files:
            raise ValueError("No image files found")
        
        # Load first image to get dimensions
        first_img = iio.imread(image_files[0])
        img_h, img_w = first_img.shape[:2]
        dtype = first_img.dtype
        
        # Build file index: {(fov, t, z, c): filepath}
        file_index = self._build_file_index(image_files)
        
        # Determine dimensions
        fovs = sorted(set(k[0] for k in file_index.keys()))
        ts = sorted(set(k[1] for k in file_index.keys()))
        zs = sorted(set(k[2] for k in file_index.keys()))
        cs = sorted(set(k[3] for k in file_index.keys()))
        
        num_fovs = len(fovs)
        num_t = len(ts)
        num_z = len(zs)
        num_c = len(cs)
        
        # Create lazy loading function
        def load_image(fov, t, z, c):
            """Lazy load a single image."""
            key = (fov, t, z, c)
            if key in file_index:
                img = iio.imread(file_index[key])
                if len(img.shape) == 2:
                    return img
                else:
                    return img[:, :, 0]  # Take first channel if RGB
            else:
                # Return zeros if file doesn't exist
                return np.zeros((img_h, img_w), dtype=dtype)
        
        # Create dask array with lazy loading
        # Shape: (FOV, T, Z, C, Y, X)
        lazy_blocks = []
        for fov in fovs:
            t_blocks = []
            for t in ts:
                z_blocks = []
                for z in zs:
                    c_blocks = []
                    for c in cs:
                        lazy_img = da.from_delayed(
                            dask.delayed(load_image)(fov, t, z, c),
                            shape=(img_h, img_w),
                            dtype=dtype
                        )
                        c_blocks.append(lazy_img)
                    z_blocks.append(da.stack(c_blocks, axis=0))
                t_blocks.append(da.stack(z_blocks, axis=0))
            lazy_blocks.append(da.stack(t_blocks, axis=0))
        
        return da.stack(lazy_blocks, axis=0)
    
    def _find_ome_tiff_files(self) -> List[Path]:
        """Find all OME-TIFF files."""
        ome_files = sorted(list(self.folder.glob("*.ome.tif")) + 
                          list(self.folder.glob("*.ome.tiff")))
        
        # Check ome_tiff subdirectory
        ome_tiff_subdir = self.folder / "ome_tiff"
        if ome_tiff_subdir.exists():
            ome_files.extend(sorted(list(ome_tiff_subdir.glob("*.ome.tif"))))
            ome_files.extend(sorted(list(ome_tiff_subdir.glob("*.ome.tiff"))))
        
        return sorted(set(ome_files))
    
    def _find_individual_images(self) -> List[Path]:
        """Find all individual image files."""
        image_files = self._list_image_files(self.folder)
        try:
            subdirs = [
                subdir for subdir in self.folder.iterdir()
                if subdir.is_dir() and subdir.name.isdigit()
            ]
        except (FileNotFoundError, PermissionError):
            subdirs = []
        
        for subdir in subdirs:
            image_files.extend(self._list_image_files(subdir))
        
        return sorted(image_files)

    @staticmethod
    def _list_image_files(directory: Path) -> List[Path]:
        """Return image files in a directory that match supported suffixes."""
        files = []
        try:
            for path in directory.iterdir():
                if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                    files.append(path)
        except (FileNotFoundError, PermissionError):
            pass
        return sorted(files)
    
    def _build_file_index(self, image_files: List[Path]) -> Dict[Tuple[int, int, int, int], Path]:
        """
        Build index mapping (fov, t, z, c) to file path using folder structure and names.
        """
        file_index: Dict[Tuple[int, int, int, int], Path] = {}
        fov_lookup = self._build_fov_lookup(image_files)
        channel_lookup, channel_names = self._build_channel_lookup()
        
        for img_file in image_files:
            try:
                fov_idx = self._extract_fov_index(img_file, fov_lookup)
                t_idx = self._extract_time_index(img_file)
                z_idx = self._extract_z_index(img_file)
                channel_slug, channel_display = self._extract_channel_info(img_file)
                channel_idx = self._resolve_channel_index(channel_slug, channel_display, channel_lookup, channel_names)
                file_index[(fov_idx, t_idx, z_idx, channel_idx)] = img_file
            except Exception as exc:
                print(f"Warning: Could not index file {img_file}: {exc}")
                continue
        
        # Ensure metadata channel names stay in sync if we discovered new ones
        ordered_channels = [name for _, name in sorted(channel_names.items(), key=lambda kv: kv[0])]
        if ordered_channels:
            self.metadata.num_channels = len(ordered_channels)
            if not self.metadata.channels or len(self.metadata.channels) != len(ordered_channels):
                self.metadata.channels = ordered_channels
        
        return file_index

    def _build_fov_lookup(self, image_files: List[Path]) -> Dict[str, int]:
        """Create mapping from normalized FOV label to index."""
        lookup: Dict[str, int] = {}
        # Prefer FOV names from metadata to preserve acquisition ordering
        for idx, name in enumerate(self.metadata.fov_names or []):
            lookup[self._normalize_label(name)] = idx
        
        # Add any regions discovered from filenames
        for img_file in image_files:
            stem = img_file.stem
            if not stem:
                continue
            region = stem.split('_')[0]
            norm = self._normalize_label(region)
            if norm not in lookup:
                lookup[norm] = len(lookup)
        
        # Update metadata count if we learned new FOVs
        if lookup and self.metadata.num_fovs != len(lookup):
            self.metadata.num_fovs = len(lookup)
        return lookup

    def _build_channel_lookup(self) -> Tuple[Dict[str, int], Dict[int, str]]:
        """Create slug->index map and index->name map for channels."""
        slug_lookup: Dict[str, int] = {}
        index_to_name: Dict[int, str] = {}
        
        for idx, name in enumerate(self.metadata.channels):
            slug = self._slugify(name)
            if slug in slug_lookup:
                continue
            slug_lookup[slug] = idx
            index_to_name[idx] = name
        
        return slug_lookup, index_to_name

    def _extract_fov_index(self, path: Path, lookup: Dict[str, int]) -> int:
        region = path.stem.split('_')[0]
        norm = self._normalize_label(region)
        if norm not in lookup:
            lookup[norm] = len(lookup)
        return lookup[norm]

    def _extract_time_index(self, path: Path) -> int:
        try:
            return int(path.parent.name)
        except (ValueError, TypeError):
            return 0

    def _extract_z_index(self, path: Path) -> int:
        parts = path.stem.split('_')
        if len(parts) >= 3 and parts[2].isdigit():
            return int(parts[2])
        return 0

    def _extract_channel_info(self, path: Path) -> Tuple[str, str]:
        parts = path.stem.split('_')
        if len(parts) > 3:
            channel_tokens = parts[3:]
        else:
            channel_tokens = parts[1:]
        channel_raw = '_'.join(channel_tokens)
        slug = self._slugify(channel_raw.replace('__', '_'))
        display = channel_raw.replace('_', ' ').strip()
        if not display:
            display = path.stem
        return slug, display

    def _resolve_channel_index(
        self,
        slug: str,
        display: str,
        slug_lookup: Dict[str, int],
        index_to_name: Dict[int, str],
    ) -> int:
        if slug in slug_lookup:
            return slug_lookup[slug]
        idx = len(slug_lookup)
        slug_lookup[slug] = idx
        index_to_name[idx] = display
        return idx

    @staticmethod
    def _normalize_label(label: str) -> str:
        """Normalize FOV identifiers for consistent matching."""
        return re.sub(r'[^a-z0-9]+', '', label.lower())

    @staticmethod
    def _slugify(value: str) -> str:
        """Convert channel descriptions to a slug representation."""
        return re.sub(r'[^a-z0-9]+', '_', value.lower()).strip('_')
    
    def refresh_metadata(self):
        """Refresh metadata (for live monitoring)."""
        self.metadata = read_acquisition_metadata(str(self.folder))
