"""Entry point of the .app bundle."""

import time

_STARTED = time.time()

import sys  # noqa: E402

from deepin_jumplist.app import main  # noqa: E402

sys.exit(main(started=_STARTED))
