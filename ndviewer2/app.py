"""Application entry point for ndviewer2."""

import sys
import subprocess
import argparse
from pathlib import Path

from qtpy.QtWidgets import QApplication

from .main_window import DropWindow, ViewerWindow


def main():
    """Main application entry point."""
    # Parse command line arguments
    parser = argparse.ArgumentParser(
        description="ndviewer2 - Standalone ND acquisition viewer for Squid microscopy data"
    )
    parser.add_argument(
        "path",
        nargs="?",
        help="Path to acquisition folder to open"
    )
    parser.add_argument(
        "--monitor",
        action="store_true",
        help="Enable live monitoring for ongoing acquisitions (use when launched from acquisition software)"
    )
    
    args = parser.parse_args()
    
    # Create Qt application
    app = QApplication(sys.argv)
    app.setApplicationName("ndviewer2")
    
    # If path provided, open viewer directly
    if args.path:
        folder = Path(args.path)
        if folder.exists():
            # Create viewer window with monitoring if requested
            window = ViewerWindow(enable_monitoring=args.monitor)
            window.show()
            window.load_acquisition(str(folder))
        else:
            print(f"Error: Path does not exist: {args.path}")
            sys.exit(1)
    else:
        # Show drop window
        def on_folder_dropped(folder_path: str):
            """Launch a separate viewer process for the dropped folder."""
            cmd = [sys.executable, "-m", "ndviewer2", folder_path]
            try:
                subprocess.Popen(cmd)
                print(f"Launching viewer process: {' '.join(cmd)}")
            except Exception as exc:
                print(f"Failed to launch viewer for {folder_path}: {exc}")
        
        drop_window = DropWindow(on_folder_dropped=on_folder_dropped)
        drop_window.show()
    
    # Run application
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
