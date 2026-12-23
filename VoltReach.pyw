"""Double-click on Windows with Python 3.10+ and Tcl/Tk."""
from pathlib import Path
import sys

if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent/'verify'))
    from desktop_ui import main
    main()
