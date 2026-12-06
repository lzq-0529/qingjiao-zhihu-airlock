"""ZIP names keep POSIX separators even when the host uses Windows paths."""
from pathlib import PurePosixPath, PureWindowsPath
from unittest.mock import patch

import pytest
from app.api.routers import documents


@pytest.mark.parametrize("native_path", [PurePosixPath, PureWindowsPath])
def test_colliding_archive_members_keep_zip_separators(native_path):
    used = set()
    with patch.object(documents, "Path", native_path):
        assert documents._unique_archive_name("source/contact.txt", used) == "source/contact.txt"
        assert documents._unique_archive_name("source/contact.txt", used) == "source/contact-2.txt"
        assert documents._unique_archive_name("SOURCE/CONTACT.txt", used) == "SOURCE/CONTACT-3.txt"
    assert len(used) == 3
