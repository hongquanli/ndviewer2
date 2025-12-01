"""Acquisition monitor for live acquisitions."""

import time
from pathlib import Path
from threading import Thread, Event
from typing import Callable, Optional

from .metadata_reader import get_current_timepoints, AcquisitionMetadata


class AcquisitionMonitor:
    """
    Monitor acquisition folder for new data.
    Periodically checks for new timepoints and notifies callbacks.
    """
    
    def __init__(
        self,
        folder_path: str,
        metadata: AcquisitionMetadata,
        interval_seconds: int = 10,
        on_update: Optional[Callable[[int], None]] = None,
        on_complete: Optional[Callable[[], None]] = None
    ):
        """
        Initialize acquisition monitor.
        
        Args:
            folder_path: Path to acquisition folder
            metadata: Current acquisition metadata
            interval_seconds: Polling interval in seconds (default: 10)
            on_update: Callback when new timepoints are detected (receives current_nt)
            on_complete: Callback when acquisition is complete
        """
        self.folder = Path(folder_path)
        self.metadata = metadata
        self.interval = interval_seconds
        self.on_update = on_update
        self.on_complete = on_complete
        
        self._stop_event = Event()
        self._thread: Optional[Thread] = None
        self._is_running = False
        self._last_nt = metadata.current_nt
    
    def start(self):
        """Start monitoring in a background thread."""
        if self._is_running:
            return
        
        self._is_running = True
        self._stop_event.clear()
        self._thread = Thread(target=self._monitor_loop, daemon=True)
        self._thread.start()
    
    def stop(self):
        """Stop monitoring."""
        if not self._is_running:
            return
        
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=self.interval + 1)
        self._is_running = False
    
    def _monitor_loop(self):
        """Main monitoring loop."""
        while not self._stop_event.is_set():
            try:
                # Check for completion
                done_file = self.folder / "acquisition_done.txt"
                if done_file.exists():
                    if self.on_complete:
                        self.on_complete()
                    self._is_running = False
                    break
                
                # Check current timepoints
                current_nt = get_current_timepoints(
                    str(self.folder),
                    self.metadata.format_type
                )
                
                # If new timepoints detected, notify callback
                if current_nt > self._last_nt:
                    self._last_nt = current_nt
                    self.metadata.current_nt = current_nt
                    
                    if self.on_update:
                        self.on_update(current_nt)
                
            except Exception as e:
                print(f"Error in monitoring loop: {e}")
            
            # Wait for next interval
            self._stop_event.wait(self.interval)
    
    def is_running(self) -> bool:
        """Check if monitor is currently running."""
        return self._is_running
