import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

import config  # noqa: E402
from src.data_loader import load_dataset  # noqa: E402


@pytest.fixture(scope="session")
def dataset():
    return load_dataset()


@pytest.fixture(scope="session")
def short_dataset(dataset):
    """Three days - enough for two day-ahead cycles and a cross-midnight gate."""
    return dataset.iloc[: 3 * config.BLOCKS_PER_DAY].reset_index(drop=True)
