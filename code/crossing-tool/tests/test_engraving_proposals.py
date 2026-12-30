"""Proposal creation stays separate from human selection."""
import json

import pytest

from services.engraving_proposals import create_proposal, resolve_proposal
from services.resource_publication import publish_resource
from services.resource_resolution import resolve_silhouette
from services.silhouette_curation import set_human_best
from test_resource_storage import writable


def test_proposal_is_unmarked_until_human_applies_and_stale_is_refused(writable):
    project, registry, instance, record, image = writable
    publish_resource(project, registry, instance, 'silhouettes', record, image, approved=True)
    proposal, payload = create_proposal(project, [{'instance_id': instance, 'reason': 'clear view'}], registry=registry)
    assert proposal.is_relative_to(project / 'outputs' / 'review' / 'engraving-proposals')
    assert payload['status'] == 'proposed'
    assert 'human_best' not in resolve_silhouette(project, instance, registry=registry)['record']
    row = resolve_proposal(project, proposal, registry=registry)[0]
    set_human_best(row['path'], project_path=project, registry=registry,
                   expected_revision=row['location_revision'], human_best=True, approved=True)
    assert resolve_silhouette(project, instance, registry=registry)['record']['human_best'] is True
    with pytest.raises(ValueError, match='source changed'):
        resolve_proposal(project, proposal, registry=registry)


def test_proposals_reject_duplicate_and_external_file(writable, tmp_path):
    project, registry, instance, record, image = writable
    publish_resource(project, registry, instance, 'silhouettes', record, image, approved=True)
    candidate = {'instance_id': instance, 'reason': 'visible'}
    with pytest.raises(ValueError, match='unique'):
        create_proposal(project, [candidate, candidate], registry=registry)
    external = tmp_path / 'elsewhere.json'
    external.write_text(json.dumps({'schema_version': 1, 'status': 'proposed', 'candidates': []}))
    with pytest.raises(ValueError, match='outputs/review'):
        resolve_proposal(project, external, registry=registry)


def test_mcp_proposal_creates_review_file_without_marking(writable, monkeypatch):
    import asyncio
    import mcp_server.mcp_server as server

    project, registry, instance, record, image = writable
    publish_resource(project, registry, instance, 'silhouettes', record, image, approved=True)
    monkeypatch.setenv('CROSSING_PROJECT', str(project))
    result = asyncio.run(server.mcp._tool_manager.call_tool(
        'propose_engraving_sources', {'candidates': [{'instance_id': instance, 'reason': 'clear view'}]}))
    content = result[0].text if isinstance(result, list) else result
    payload = json.loads(content)
    assert payload['ok'] is True
    assert payload['count'] == 1
    assert 'human_best' not in resolve_silhouette(project, instance, registry=registry)['record']


def test_human_review_unchecked_proposal_is_not_marked(monkeypatch, tmp_path):
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QTableWidget, QWidget
    from visualizers.illustration_visualizer import IllustrationPane
    import services.engraving_proposals as proposals
    import services.silhouette_curation as curation
    import services.illustration_index as index

    app = QApplication.instance() or QApplication([])
    class Browser:
        _media_type = 'movie'
        def refresh_selection(self): pass
        def refresh_highlights(self): pass
    class Pane(QWidget):
        def __init__(self):
            super().__init__()
            self._project_path = str(tmp_path)
            self._browser_sil = Browser()
        def _update_best_btn(self): pass
        def _update_eng_buttons(self, **kwargs): pass
    rows = [{'instance_id': str(i), 'path': tmp_path / f'{i}.json', 'output_png': tmp_path / 'missing.png',
             'record': {}, 'resource_registry': 'registry', 'location_revision': 1, 'reason': 'clear'}
            for i in range(2)]
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: ('proposal.json', ''))
    monkeypatch.setattr(proposals, 'resolve_proposal', lambda *a, **k: rows)
    marked = []
    monkeypatch.setattr(curation, 'set_human_best', lambda path, **kwargs: marked.append(path))
    monkeypatch.setattr(index, 'load_index', lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)
    def review(dialog):
        table = dialog.findChild(QTableWidget)
        table.item(0, 0).setCheckState(Qt.Unchecked)
        return QDialog.Accepted
    monkeypatch.setattr(QDialog, 'exec_', review)
    pane = Pane()
    IllustrationPane._review_engraving_proposals(pane)
    assert marked == [rows[1]['path']]
