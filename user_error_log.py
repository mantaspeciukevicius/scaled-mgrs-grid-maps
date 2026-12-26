"""Private rolling error log shared by the API and render workers."""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import gmtime

# One active file and nine backups, each capped at 10 million bytes.
FILE_BYTES = 10_000_000
BACKUPS = 9
error_log = logging.getLogger('map_studio.user_errors')
error_log.setLevel(logging.WARNING)
error_log.propagate = False
error_log.addHandler(logging.NullHandler())


class ByteBoundedFormatter(logging.Formatter):
    def format(self, record):
        # The rotation handler counts characters. ASCII keeps that equal to file bytes.
        return super().format(record).encode('ascii', 'backslashreplace').decode('ascii')


def open_error_log(directory):
    if not directory:
        return None
    handler = RotatingFileHandler(Path(directory) / 'user-errors.log', maxBytes=FILE_BYTES,
                                  backupCount=BACKUPS, encoding='ascii')
    formatter = ByteBoundedFormatter('%(asctime)sZ %(levelname)s %(message)s', datefmt='%Y-%m-%dT%H:%M:%S')
    formatter.converter = gmtime
    handler.setFormatter(formatter)
    error_log.addHandler(handler)
    return handler


def close_error_log(handler):
    if handler:
        error_log.removeHandler(handler)
        handler.close()
