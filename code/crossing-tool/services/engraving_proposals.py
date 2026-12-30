"""Bot-proposed engraving sources awaiting a human's Illustration review."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from tool.project_access import canonical_registry, project_operation

MAX_PROPOSALS = 100


@project_operation
def create_proposal(project, candidates, *, registry=None):
    """Save explicit bot suggestions under outputs; never modify selection marks."""
    from services.resource_resolution import resolve_silhouette
    root = Path(project).resolve()
    registry = registry or canonical_registry(root)
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= MAX_PROPOSALS:
        raise ValueError(f'Provide 1–{MAX_PROPOSALS} candidates')
    entries, seen = [], set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError('Each candidate must have instance_id and reason')
        identity, reason = candidate.get('instance_id'), candidate.get('reason')
        if not isinstance(identity, str) or not identity.strip() or identity in seen:
            raise ValueError('Each candidate needs a unique instance_id')
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError('Each candidate needs a reason of 1–1000 characters')
        seen.add(identity)
        current = resolve_silhouette(root, identity, registry=registry)
        record = current['record']
        entries.append({'instance_id': identity, 'reason': reason.strip(),
                        'revision': current['revision'], 'label': record.get('label'),
                        'filename': record.get('filename'), 'frame': record.get('frame'),
                        'metadata': str(Path(current['metadata']).relative_to(root)),
                        'image': str(Path(current['image']).relative_to(root)),
                        'already_marked': bool(record.get('human_best'))})
    directory = root / 'outputs' / 'review' / 'engraving-proposals'
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'proposal-{uuid4().hex}.json'
    payload = {'schema_version': 1, 'created_at': datetime.now(timezone.utc).isoformat(),
               'status': 'proposed', 'candidates': entries}
    with path.open('x', encoding='utf-8') as output:
        json.dump(payload, output, indent=2, ensure_ascii=False)
        output.write('\n')
    return path, payload


@project_operation
def resolve_proposal(project, path, *, registry=None):
    """Resolve current active resources and refuse stale proposals before review."""
    from services.resource_resolution import resolve_silhouette
    root = Path(project).resolve()
    directory = (root / 'outputs' / 'review' / 'engraving-proposals').resolve()
    path = Path(path).resolve()
    if path.parent != directory or path.suffix != '.json':
        raise ValueError('Proposal must be a JSON file in outputs/review/engraving-proposals')
    proposal = json.loads(path.read_text(encoding='utf-8'))
    if proposal.get('schema_version') != 1 or proposal.get('status') != 'proposed':
        raise ValueError('Unsupported proposal')
    candidates = proposal.get('candidates')
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= MAX_PROPOSALS:
        raise ValueError('Invalid proposal candidates')
    registry = registry or canonical_registry(root)
    rows, seen = [], set()
    for entry in candidates:
        identity = entry['instance_id']
        if identity in seen:
            raise ValueError('Duplicate candidate')
        seen.add(identity)
        current = resolve_silhouette(root, identity, registry=registry)
        if current['revision'] != entry['revision']:
            raise ValueError(f'{identity}: source changed since proposal; make a new proposal')
        rows.append({**entry, 'path': current['metadata'], 'output_png': current['image'],
                     'record': current['record'], 'location_revision': current['revision'],
                     'resource_registry': str(registry)})
    return rows
