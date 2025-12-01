"""Simplified main window using lazy loading and native ndv."""

from pathlib import Path
from typing import Optional

from qtpy.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QLabel
from qtpy.QtCore import Qt
from qtpy.QtGui import QDragEnterEvent, QDropEvent

try:
    from ndv import ArrayViewer
except ImportError:
    ArrayViewer = None

from .metadata_reader import read_acquisition_metadata
from .lazy_loader import LazyAcquisitionLoader
from .acquisition_monitor import AcquisitionMonitor


class DropWindow(QWidget):
    """Simple drag-and-drop window shown initially."""
    
    def __init__(self, on_folder_dropped):
        super().__init__()
        self.on_folder_dropped = on_folder_dropped
        self.setWindowTitle("ndviewer2 - Drop Acquisition Folder")
        self.setMinimumSize(400, 300)
        
        layout = QVBoxLayout(self)
        
        self.drop_label = QLabel("Drag and drop an acquisition folder here")
        self.drop_label.setAlignment(Qt.AlignCenter)
        self._default_style = """
            QLabel {
                border: 3px dashed #aaa;
                border-radius: 15px;
                padding: 60px;
                font-size: 16pt;
                color: #666;
                background-color: #f5f5f5;
            }
        """
        self._active_style = """
            QLabel {
                border: 3px dashed #4CAF50;
                border-radius: 15px;
                padding: 60px;
                font-size: 16pt;
                color: #4CAF50;
                background-color: #e8f5e9;
            }
        """
        self.drop_label.setStyleSheet(self._default_style)
        layout.addWidget(self.drop_label)
        
        self.setAcceptDrops(True)
    
    def dragEnterEvent(self, event: QDragEnterEvent):
        """Handle drag enter event."""
        try:
            if event.mimeData().hasUrls():
                print(f"DEBUG: URLs detected: {event.mimeData().urls()}")
                event.acceptProposedAction()
                self.drop_label.setStyleSheet(self._active_style)
        except Exception as e:
            print(f"ERROR in dragEnterEvent: {e}")
            import traceback
            traceback.print_exc()
    
    def dragLeaveEvent(self, event):
        """Handle drag leave event."""
        try:
            self.drop_label.setStyleSheet(self._default_style)
        except Exception as e:
            print(f"ERROR in dragLeaveEvent: {e}")
            import traceback
            traceback.print_exc()
    
    def dropEvent(self, event: QDropEvent):
        """Handle drop event."""
        try:
            urls = event.mimeData().urls()
            if urls:
                folder_path = urls[0].toLocalFile()
                print(f"Drop event: Scheduling load for: {folder_path}")
                # Accept the event first
                event.acceptProposedAction()
                # CRITICAL WORKAROUND: Do NOT load during drop event
                # Defer the entire load operation with longer delay
                from qtpy.QtCore import QTimer
                QTimer.singleShot(500, lambda: self.on_folder_dropped(folder_path))
                print("Drop event: Load scheduled (500ms delay)")
                # Restore default style so the drop zone isn't stuck highlighted
                self.drop_label.setStyleSheet(self._default_style)
        except Exception as e:
            print(f"Error in drop event: {e}")
            import traceback
            traceback.print_exc()


class ViewerWindow(QMainWindow):
    """Main viewer window with ndv viewer."""
    
    def __init__(self, enable_monitoring: bool = False):
        super().__init__()
        self.setWindowTitle("ndviewer2")
        self.setGeometry(100, 100, 1200, 800)
        
        self.enable_monitoring = enable_monitoring
        self.current_folder: Optional[Path] = None
        self.loader: Optional[LazyAcquisitionLoader] = None
        self.monitor: Optional[AcquisitionMonitor] = None
        self.viewer: Optional[ArrayViewer] = None
        
        # Central widget
        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.layout = QVBoxLayout(self.central_widget)
        
        # Enable drag and drop
        self.setAcceptDrops(True)
    
    def load_acquisition(self, folder_path: str):
        """
        Load an acquisition folder with lazy loading.
        
        Args:
            folder_path: Path to acquisition folder
        """
        try:
            print(f"DEBUG: load_acquisition called with: {folder_path}")
            
            # Stop existing monitor if any
            if self.monitor and self.monitor.is_running():
                self.monitor.stop()
            
            # Read metadata
            self.current_folder = Path(folder_path)
            metadata = read_acquisition_metadata(folder_path)
            print(f"DEBUG: Metadata read successfully. Format: {metadata.format_type}")
            
            # Update window title
            folder_name = self.current_folder.name
            self.setWindowTitle(f"ndviewer2 - {folder_name}")
            
            # Create lazy loader
            self.loader = LazyAcquisitionLoader(folder_path)
            
            # Load data lazily (dask array - no actual loading yet)
            lazy_data = self.loader.load_lazy()
            print(f"DEBUG: Lazy data loaded. Shape: {lazy_data.shape}, Dtype: {lazy_data.dtype}")
            
            # Define a custom wrapper to provide axis labels
            # This is safer than xarray which caused rendering issues
            try:
                from ndv import DataWrapper
                
                class LabeledWrapper(DataWrapper):
                    def __init__(self, data, channel_names=None):
                        super().__init__(data)
                        self.channel_names = channel_names

                    @classmethod
                    def supports(cls, obj):
                        return True
                        
                    @property
                    def dims(self):
                        return ['FOV', 'T', 'Z', 'C', 'Y', 'X']
                    
                    @property
                    def coords(self):
                        c = {}
                        # Provide default integer coordinates for all dimensions
                        # This prevents KeyError when ndv tries to access coords for a dimension
                        shape = self._data.shape
                        dims = self.dims
                        
                        for i, dim in enumerate(dims):
                            if dim == 'C' and self.channel_names:
                                # Ensure length matches
                                if len(self.channel_names) == shape[i]:
                                    c[dim] = self.channel_names
                                else:
                                    print(f"Warning: Channel names length {len(self.channel_names)} does not match data shape {shape[i]}")
                                    c[dim] = range(shape[i])
                            else:
                                c[dim] = range(shape[i])
                        return c
                
                wrapped_data = LabeledWrapper(lazy_data, channel_names=metadata.channels)
            except ImportError:
                # Fallback only on import error
                print("Warning: Could not import DataWrapper")
                wrapped_data = lazy_data
            
            # Create or update viewer
            # ndv will handle lazy loading automatically with dask arrays
            print(f"DEBUG: Viewer exists: {self.viewer is not None}")
            if self.viewer is None:
                if ArrayViewer is None:
                    error_label = QLabel("ndv library not installed.\\nPlease install with: pip install 'ndv[qt] @ git+https://github.com/pyapp-kit/ndv.git'")
                    error_label.setAlignment(Qt.AlignCenter)
                    self.layout.addWidget(error_label)
                    return
                
                # Pass wrapped data to ndv with channel configuration
                # Configure channel mode to display as colored overlays
                self.viewer = ArrayViewer(
                    wrapped_data,
                    channel_axis='C',  # Use dimension name 'C'
                    channel_mode='composite'  # Display channels as colored overlays
                )
                # ArrayViewer.widget() returns the Qt widget
                viewer_widget = self.viewer.widget()
                
                # WORKAROUND: Defer widget addition to avoid Qt crash during drag-and-drop
                # When this is called from a drop event, Qt is still processing the event
                # Adding a complex widget immediately can cause a segfault
                # Defer to allow Qt to fully complete the drop event processing
                from qtpy.QtCore import QTimer
                def add_viewer_widget():
                    self.layout.addWidget(viewer_widget)
                # Use 100ms delay instead of 0ms to give Qt more time
                QTimer.singleShot(100, add_viewer_widget)
            else:
                # Update existing viewer with new lazy data
                self.viewer.set_data(wrapped_data)
            
            # Manually update channel labels after a delay to allow viewer to initialize
            # ndv creates LUT views asynchronously/lazily
            from qtpy.QtCore import QTimer
            
            # WORKAROUND: Defer viewer widget addition to avoid Qt crash during drag-and-drop
            # When drag-and-drop triggers this, Qt is still processing the drop event
            # Adding the widget immediately can cause a segfault in the Qt event loop
            # Deferring to the next event loop iteration fixes this
            if self.viewer is not None:
                # Viewer already exists, safe to update immediately
                QTimer.singleShot(500, self._update_channel_labels)
            else:
                # New viewer was just created, defer the channel label update
                # This gives Qt time to finish the drop event processing
                QTimer.singleShot(1000, self._update_channel_labels)

            # Start monitoring if enabled and acquisition is not complete
            if self.enable_monitoring and not metadata.is_complete:
                self.monitor = AcquisitionMonitor(
                    self.current_folder,
                    metadata.format_type,
                    self._on_acquisition_update
                )
                self.monitor.start()
                self.statusBar().showMessage("Monitoring acquisition (updates every 10s)")
            else:
                status = "Complete" if metadata.is_complete else "Ready"
                self.statusBar().showMessage(status)
            
            
        except Exception as e:
            error_msg = f"Error loading acquisition: {str(e)}"
            print(f"\\n{error_msg}")
            import traceback
            traceback.print_exc()
            self.statusBar().showMessage(error_msg)

    def _update_channel_labels(self):
        """Manually update channel labels in the viewer."""
        try:
            
            if not self.viewer:
                return
            
            # Access the internal Qt view (private API, but necessary workaround)
            if hasattr(self.viewer, "_view") and hasattr(self.viewer._view, "_luts"):
                luts = self.viewer._view._luts
                print(f"DEBUG: Found luts with keys: {list(luts.keys())}")
                
                # Re-read metadata to get channel names
                metadata = read_acquisition_metadata(self.current_folder)
                print(f"DEBUG: Metadata read, channels: {metadata.channels}")
                
                # If we used channel_axis='C', keys should be the names
                for name in metadata.channels:
                    if name in luts:
                        print(f"DEBUG: Setting label for {name}")
                        luts[name].set_channel_name(str(name))
                    else:
                        # Fallback: try to match by index if keys are integers
                        try:
                            idx = metadata.channels.index(name)
                            if idx in luts:
                                luts[idx].set_channel_name(str(name))
                        except ValueError:
                            pass
                
            else:
                pass  # Could not find _view or _luts in viewer
        except Exception as e:
            print(f"ERROR in _update_channel_labels: {e}")
            import traceback
            traceback.print_exc()
            # Don't re-raise - this is a non-critical feature
    
    def dragEnterEvent(self, event: QDragEnterEvent):
        """Handle drag enter event."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
    
    def dropEvent(self, event: QDropEvent):
        """Handle drop event."""
        try:
            urls = event.mimeData().urls()
            if urls:
                folder_path = urls[0].toLocalFile()
                print(f"Drop event: Loading folder: {folder_path}")
                self.load_acquisition(folder_path)
        except Exception as e:
            error_msg = f"Error loading dropped folder: {e}"
            print(error_msg)
            import traceback
            traceback.print_exc()
            self.statusBar().showMessage(error_msg)
    
    def _on_acquisition_update(self, current_nt: int):
        """
        Callback when new timepoints are detected.
        
        Args:
            current_nt: Current number of timepoints
        """
        # Reload lazy data
        if self.loader and self.viewer:
            try:
                self.loader.refresh_metadata()
                lazy_data = self.loader.load_lazy()
                self.viewer.set_data(lazy_data)
                self.statusBar().showMessage(f"Updated: {current_nt} timepoints", 3000)
            except Exception as e:
                print(f"Error refreshing data: {e}")
    
    def _on_acquisition_complete(self):
        """Callback when acquisition is complete."""
        self.statusBar().showMessage("Acquisition complete")
    
    def closeEvent(self, event):
        """Handle window close event."""
        # Stop monitoring
        if self.monitor and self.monitor.is_running():
            self.monitor.stop()
        event.accept()
