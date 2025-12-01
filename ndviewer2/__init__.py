"""ndviewer2 - Standalone ND acquisition viewer for Squid microscopy data."""

__version__ = "0.1.0"

from .metadata_reader import AcquisitionMetadata, read_acquisition_metadata
from .data_loader import AcquisitionDataLoader

__all__ = [
    "__version__",
    "AcquisitionMetadata",
    "read_acquisition_metadata",
    "AcquisitionDataLoader",
]
