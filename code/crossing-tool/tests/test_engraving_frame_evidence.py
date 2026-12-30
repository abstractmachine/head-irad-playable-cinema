"""The Extract stage retains traceable, ordered shot context."""

from pathlib import Path
import json

from PIL import Image

import pytest

from services.engraving_frame_evidence import frame_plan, retain_frame_evidence, select_context_crops


def test_frame_plan_retains_recorded_best_and_boundaries():
    shots = [dict(shot_id='a', start_frame=0, end_frame=9),
             dict(shot_id='b', start_frame=10, end_frame=29),
             dict(shot_id='c', start_frame=30, end_frame=39)]
    rows = frame_plan(shots, 'b', 15, {'a': 3, 'b': 15})
    assert next(r for r in rows if r['shot_id'] == 'b' and r['kind'] == 'best')['exact_source']
    assert next(r for r in rows if r['shot_id'] == 'c' and r['kind'] == 'best')['unavailable']
    assert {(r['shot_id'], r['frame']) for r in rows if r['frame'] is not None} >= {
        ('a', 0), ('a', 3), ('a', 9), ('b', 10), ('b', 29), ('c', 30), ('c', 39)}


def test_retained_context_deduplicates_and_marks_missing_best(tmp_path, monkeypatch):
    import data.index
    import data.resource_locations
    import data.shotlist
    import services.frame_match
    import services.silhouette

    shots = [dict(shot_id='a', start_frame=0, end_frame=3),
             dict(shot_id='b', start_frame=4, end_frame=7)]
    monkeypatch.setattr(data.shotlist, 'read_shotlist', lambda *a: shots)
    monkeypatch.setattr(data.index, 'load_annotation_items', lambda *a, **k: [
        {'shot': {'shot_id': 'a', 'best_frame': {'frame': 2}}}])
    monkeypatch.setattr(data.resource_locations, 'project_file', lambda *a: Path('/video'))
    monkeypatch.setattr(services.frame_match, '_get_video_fps', lambda *a: 24)
    monkeypatch.setattr(services.silhouette, 'extract_frame_as_pil',
                        lambda path, frame, fps: Image.new('RGB', (8, 8), (frame, 0, 0)))
    record = dict(filename='film.mp4', media_type='movie', shot_id='a', frame=2, bbox=[1, 1, 5, 5])
    rows = retain_frame_evidence(tmp_path, record, tmp_path, padding=[0, 0, 0, 0])
    assert next(r for r in rows if r['kind'] == 'best' and r['relation'] == 'same')['artifact'] == '01-frame.png'
    assert next(r for r in rows if r['kind'] == 'best' and r['relation'] == 'next')['unavailable']
    assert all((tmp_path / r['artifact']).is_file() for r in rows if r.get('artifact') and not r.get('exact_source'))
    assert all((tmp_path / r['crop_artifact']).is_file() for r in rows if r.get('crop_artifact'))


def test_reference_guided_mask_is_only_a_proposal_and_keeps_interior():
    from services.engraving_local_alpha import propose_reference_mask

    original = Image.new('L', (100, 100), 0)
    original.paste(255, (15, 15, 85, 85))
    reference = Image.new('L', (100, 100), 255)
    reference.paste(80, (25, 25, 75, 75))
    reference.paste(255, (40, 40, 60, 60))
    proposal = propose_reference_mask(original, reference)
    assert proposal.getpixel((50, 50)) == 255  # an enclosed highlight
    assert proposal.getpixel((17, 50)) == 0
    assert original.getpixel((17, 50)) == 255  # supplied mask was not changed
    assert propose_reference_mask(original, Image.new('L', (100, 100), 0)) is None


def test_reconstruction_uses_only_retained_same_shot_context(tmp_path, monkeypatch):
    from services.engraving_local_workflow import _evidence
    import services.engraving_local_evidence

    monkeypatch.setattr(services.engraving_local_evidence, 'assess_evidence', lambda *a: {})
    for name in ('subject.png', 'mask.png', '01-frame.png'):
        Image.new('RGB', (8, 8)).save(tmp_path / name)
    rows = [dict(relation='same', artifact='01-frame.png', exact_source=True),
            dict(relation='same', frame=1, artifact='01-context-1.png', crop_artifact='01-context-crop-1.png'),
            dict(relation='same', frame=2, artifact='01-context-2.png', crop_artifact='01-context-crop-2.png'),
            dict(relation='next', artifact='01-context-3.png')]
    (tmp_path / '01-frame-evidence.json').write_text(json.dumps(rows))
    data = _evidence({'record': {}}, {'evidence': {'max_context_frames': 2}},
                     {'record': {}}, tmp_path, tmp_path)
    assert data['context_frames'] == []
    data = _evidence({'record': {}}, {'evidence': {'max_context_frames': 1, 'context_frame_numbers': [2]}},
                     {'record': {}}, tmp_path, tmp_path)
    assert [Path(p).name for p in data['context_frames']] == ['01-context-crop-2.png']
    data = _evidence({'record': {}}, {'evidence': {'max_context_frames': 0}},
                     {'record': {}}, tmp_path, tmp_path)
    assert data['context_frames'] == []


def test_select_context_crops_explicit_and_reject_missing():
    rows = [dict(relation='same', frame=11, crop_artifact='11.png'),
            dict(relation='same', frame=12, crop_artifact='12.png'),
            dict(relation='next', frame=13, crop_artifact='13.png')]
    assert select_context_crops(rows, 1, [12]) == ['12.png']
    assert select_context_crops(rows, 1) == []
    with pytest.raises(ValueError, match='no retained crop'):
        select_context_crops(rows, 1, [13])


def test_reconstruction_prompts_and_records_actual_context(tmp_path, monkeypatch):
    from unittest.mock import Mock
    import services.engraving_local_stages as stages

    monkeypatch.setattr(stages, 'stage_prompt', lambda *a: {'prompt': 'Reconstruct the object.'})
    paths = []
    for name in ('frame.png', 'context-a.png', 'context-b.png'):
        path = tmp_path / name
        Image.new('RGB', (16, 16), 'white').save(path)
        paths.append(str(path))
    model = Mock()
    model.edit.return_value = {'image': Image.new('RGB', (16, 16)), 'seconds': 1, 'peak_vram_bytes': 0}
    config = {'repair': {'negative_prompt': '', 'num_inference_steps': 1, 'true_cfg_scale': 4,
                         'guidance_scale': 1},
              'evidence': {'background_level': 248, 'working_size': 256}}
    evidence = {'subject': Image.new('RGB', (16, 16)), 'source_frame': paths[0],
                'context_frames': paths[1:]}
    result = stages.run_repair(model=model, evidence=evidence, config=config, project_path=tmp_path, seed=42)
    assert [row['artifact'] for row in result['ordered_inputs']] == [
        'subject.png', 'frame.png', 'context-a.png', 'context-b.png']
    assert 'Pictures 3–4' in model.edit.call_args.kwargs['prompt']
    assert result['prompt']['prompt'] == model.edit.call_args.kwargs['prompt']
