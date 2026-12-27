import os

import pytest

from abt import files


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / 'files'
    d.mkdir()
    (tmp_path / 'secret.png').write_bytes(b'secret')
    (d / 'old.png').write_bytes(b'old')
    os.utime(d / 'old.png', (1, 1))
    (d / '測試 1.png').write_bytes(b'new')
    (d / 'report.html').write_text('<script>')
    (d / 'link.png').symlink_to(tmp_path / 'secret.png')
    os.mkfifo(d / 'pipe.png')
    (d / 'sub').mkdir()
    return d


def test_listing_is_newest_first_and_regular_files_only(folder):
    names = [f['name'] for f in files.listing(folder)]
    assert set(names) == {'測試 1.png', 'report.html', 'old.png'} and names[-1] == 'old.png'


def test_read(folder):
    assert files.read('測試 1.png', folder) == b'new'


@pytest.mark.parametrize('name', ['link.png', 'pipe.png', 'sub', '../secret.png', '..', '.hidden', '', 'missing.png'])
def test_read_refuses(folder, name):
    assert files.read(name, folder) is None


def test_only_raster_images_are_shown_inline():
    assert files.image_type('a.PNG') == 'image/png'
    assert files.image_type('a.svg') is None and files.image_type('a.html') is None


def test_delete(folder, tmp_path):
    assert files.delete('link.png', folder) and (tmp_path / 'secret.png').exists()
    assert not files.delete('../secret.png', folder) and (tmp_path / 'secret.png').exists()


def test_upload_is_stored_privately_under_a_generated_name(tmp_path):
    path = files.save_upload(b'\x89PNG\r\n\x1a\nrest', tmp_path / 'up')
    assert path.suffix == '.png' and path.read_bytes().endswith(b'rest') and path.stat().st_mode & 0o777 == 0o600
    assert ' ' not in path.name


@pytest.mark.parametrize('data', [b'', b'<svg onload=alert(1)>', b'%PDF-1.7', b'RIFFxxxxAVI '])
def test_upload_refuses_other_content(tmp_path, data):
    with pytest.raises(ValueError):
        files.save_upload(data, tmp_path)
