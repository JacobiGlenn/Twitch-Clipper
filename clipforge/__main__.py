"""python -m clipforge"""

import multiprocessing

multiprocessing.freeze_support()

from clipforge.cli import app

if __name__ == "__main__":
    app()
