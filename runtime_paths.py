"""Keep bundled resources separate from portable, persistent usage counters."""
import os
from pathlib import Path
import sys

RESOURCE_ROOT = Path(__file__).resolve().parent


def model_directory():
    override = os.environ.get('PUENTE_MODEL_DIR')
    if override:
        return Path(override).resolve()
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent / 'models'
    return RESOURCE_ROOT / 'models' / 'local'


def data_directory():
    override = os.environ.get('PUENTE_DATA_DIR')
    if override:
        return Path(override).resolve()
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent / 'Puente-datos'
    return RESOURCE_ROOT / '.runtime'
