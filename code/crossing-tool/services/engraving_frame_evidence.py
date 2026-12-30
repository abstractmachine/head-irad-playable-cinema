"""Frame evidence retained by staged engraving extraction."""

from pathlib import Path


def select_context_crops(rows, limit, requested=None):
    """Select retained same-shot crops, optionally by explicit frame number."""
    available = {}
    for row in rows:
        if row.get('relation') == 'same' and row.get('crop_artifact'):
            available.setdefault(row['frame'], row['crop_artifact'])
    if requested is not None:
        if len(requested) > limit:
            raise ValueError('More context frames requested than the configured maximum')
        missing = [frame for frame in requested if frame not in available]
        if missing:
            raise ValueError(f'Requested same-shot context frame(s) have no retained crop: {missing}')
        return [available[frame] for frame in requested]
    # Fixed-position crops can contain the wrong object or only scenery.
    # They are review-only until the operator names frame numbers explicitly.
    return []


def frame_plan(shots, shot_id, source_frame, best_frames):
    """Plan same-shot and neighbouring frames without inventing best frames."""
    matches = [i for i, shot in enumerate(shots) if shot.get('shot_id') == shot_id]
    if len(matches) != 1:
        raise ValueError(f'Expected one source shot {shot_id}, found {len(matches)}')
    center = matches[0]
    plan = []
    for offset, relation in ((0, 'same'), (-1, 'previous'), (1, 'next')):
        index = center + offset
        if not 0 <= index < len(shots):
            continue
        shot = shots[index]
        start, end = int(shot['start_frame']), int(shot['end_frame'])
        candidates = [('first', start), ('best', best_frames.get(shot['shot_id'])), ('last', end)]
        if offset == 0:
            candidates.extend((('quarter', start + (end-start)//4), ('three-quarter', start + 3*(end-start)//4)))
        for kind, frame in candidates:
            if frame is None:
                plan.append({'relation': relation, 'kind': kind, 'shot_id': shot['shot_id'],
                             'frame': None, 'unavailable': 'No recorded best frame'})
            elif start <= int(frame) <= end:
                row = {'relation': relation, 'kind': kind, 'shot_id': shot['shot_id'], 'frame': int(frame)}
                if offset == 0 and int(frame) == int(source_frame):
                    row['artifact'] = '01-frame.png'
                    row['exact_source'] = True
                plan.append(row)
            else:
                plan.append({'relation': relation, 'kind': kind, 'shot_id': shot['shot_id'],
                             'frame': int(frame), 'unavailable': 'Recorded frame outside shot boundaries'})
    return plan


def retain_frame_evidence(project, record, work, registry=None, padding=None):
    """Save bounded context for review. Same-shot views alone are model candidates."""
    from data.index import load_annotation_items
    from data.shotlist import read_shotlist
    from data.resource_locations import project_file
    from services.frame_match import _get_video_fps
    from services.silhouette import extract_frame_as_pil
    from services.engraving_local_evidence import crop_frame

    filename, media = record['filename'], record['media_type']
    shots = read_shotlist(str(project), filename, media)
    try:
        annotations = load_annotation_items(str(project), filename, media, registry=registry)
    except FileNotFoundError:
        annotations = []
    best = {s['shot_id']: (s.get('best_frame') or {}).get('frame')
            for row in annotations if (s := row.get('shot')) and isinstance(s.get('best_frame') or {}, dict)}
    plan = frame_plan(shots, record['shot_id'], record['frame'], best)
    video = project_file(project, Path(project) / 'media' / 'videos' / media / filename)
    fps = _get_video_fps(str(video))
    saved = {}
    for row in plan:
        frame = row.get('frame')
        if frame is None or row.get('exact_source') or row.get('unavailable'):
            continue
        if frame not in saved:
            image = extract_frame_as_pil(str(video), frame, fps)
            if image is None:
                row['unavailable'] = 'Frame could not be decoded'
                continue
            name = f'01-context-{frame:09d}.png'
            image.save(Path(work) / name)
            saved[frame] = name
        row['artifact'] = saved[frame]
        if row['relation'] == 'same' and record.get('bbox') and padding:
            crop_name = f'01-context-crop-{frame:09d}.png'
            if not (Path(work) / crop_name).is_file():
                crop = crop_frame(Path(work) / saved[frame], record['bbox'], padding, Path(work) / crop_name)
                row['crop_box'] = crop['box']
            row['crop_artifact'] = crop_name
            row['crop_warning'] = 'Uses source-frame bounding box; object movement may leave the crop.'
    return plan
