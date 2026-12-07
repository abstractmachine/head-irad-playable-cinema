import json
import sqlite3

import pytest

from data import resource_locations as locations
from data.media_id import build_shot_id, instance_identifier
from services import resource_resolution as resolution
from services.silhouette_canonical_identity import InstanceRegistry, RESEARCH, prepare_registration






@pytest.mark.parametrize("media_type", ["movie", "gameplay"])
def test_approved_destinations_are_pure(tmp_path, media_type):
    media_id = "tmdb_61044" if media_type == "movie" else "game_rdr2_ce5e0bba"
    record = {"media_id": media_id, "filename": "Companeros (1970) {tmdb-61044}.mp4"}
    item = "Companeros (1970) {tmdb-61044}" if media_type == "movie" else media_id
    instance = instance_identifier(build_shot_id(media_id, 78383, 78476), 1)
    annotation = locations.annotation_destination(tmp_path, record, media_type)
    assert annotation == tmp_path / f"data/annotations/shots/{media_type}/{item}/{record['filename'][:-4]}.annotations.json"
    for kind in ("silhouettes", "engravings"):
        path = locations.artifact_directory(tmp_path, kind, record, media_type, instance, "animals", "NOTICES board")
        assert path == tmp_path / f"data/{kind}/{media_type}/{item}/animals/notices-board/{instance}"
        assert "catalog" not in path.parts and "object_0001" not in path.parts
        assert path == locations.artifact_directory(tmp_path, kind, record, media_type, instance, "animals", "notices board")
    for mode in locations.MODES:
        publication = locations.engraving_destination(tmp_path, record, media_type, instance, "animals", "bird", mode)
        assert publication["metadata"].name == f"engraving-{mode}.json"
        assert publication["image"].name == f"engraving-{mode}.png"
    for provider in locations.PROVIDERS:
        run = locations.generation_run_destination(tmp_path, record, media_type, instance, "animals", "bird", provider, 1)
        assert run.parts[-3:] == ("runs", provider, "run-001")
    assert not list(tmp_path.iterdir())


def test_missing_classification_and_temporal_contract(tmp_path):
    record = {"media_id": "tmdb_1", "filename": "film.mp4"}
    instance = "tmdb_1@f000010-f000020#0001"
    with pytest.raises(ValueError):
        locations.silhouette_destination(tmp_path, record, "movie", instance, "", "bird")
    assessment = locations.source_validation(instance, "tmdb_1@f000010-f000030")
    assert assessment["dirty"] and assessment["instance_id"] == instance
    assert not locations.source_validation(instance, "tmdb_1@f000010-f000020")["dirty"]




















@pytest.mark.parametrize("value", ["", "../escape", "bad/name", "bad\\name", "trailing.", "a" * 256])
def test_unsafe_components_rejected(value):
    with pytest.raises(ValueError):
        locations.component(value)
