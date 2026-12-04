import hashlib
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from collect_coherent_profile_review import collect_review


def test_crop_hash_matches_displayed_pixels_and_retains_parent_hash(tmp_path):
    study = tmp_path / 'study'
    pool = study / 'pool'
    pool.mkdir(parents=True)
    Image.new('RGB', (64, 64)).save(pool / 'sample.png')
    (pool / 'samples.jsonl').write_text(json.dumps({
        'slot': 0, 'image_path': 'sample.png', 'annotations': [{'bbox': [20, 20, 24, 24]}],
    }))
    (study / 'records.json').write_text(json.dumps([
        {'pool': 'pool', 'family': 'landing', 'variant': 'candidate'},
    ]))
    (tmp_path / 'capture-manifest.json').write_text('{"images": []}')
    output = tmp_path / 'out'
    parent, crop = collect_review([('study', study)], tmp_path, tmp_path, output)['images']
    assert crop['metadata']['image_sha256'] == hashlib.sha256((output / crop['path']).read_bytes()).hexdigest()
    assert crop['metadata']['parent_image_sha256'] == parent['metadata']['image_sha256']
    assert crop['metadata']['image_sha256'] != parent['metadata']['image_sha256']


def test_fresh_3d_gallery_requires_verified_evidence_and_matching_images(tmp_path):
    capture = tmp_path / 'capture'
    capture.mkdir()
    (capture / 'capture-manifest.json').write_text(json.dumps({'images': []}))
    reviewed = tmp_path / 'reviewed'
    gallery = reviewed / 'gallery'
    gallery.mkdir(parents=True)
    image = gallery / 'sample.png'
    image.write_bytes(b'example image bytes')
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    (reviewed / 'evidence.json').write_text(json.dumps({'complete': True, 'provenance_verified': True}))
    (gallery / 'manifest.json').write_text(json.dumps({'images': [{
        'path': 'sample.png', 'engine': 'BlenderProc 3D', 'family': 'landing-pad',
        'condition': 'indoor', 'label': 'sample', 'metadata': {'image_sha256': digest},
    }]}))
    result = collect_review([], capture, tmp_path, tmp_path / 'out', reviewed)
    assert result['images'][0]['condition'] == 'fresh natural sample / indoor'
    assert (tmp_path / 'out' / result['images'][0]['path']).read_bytes() == image.read_bytes()
    image.write_bytes(b'changed')
    with pytest.raises(ValueError, match='checksum'):
        collect_review([], capture, tmp_path, tmp_path / 'invalid', reviewed)
