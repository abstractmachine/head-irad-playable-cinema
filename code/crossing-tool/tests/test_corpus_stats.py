"""Canonical corpus-statistics aggregation and indexed-summary contracts."""

from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from data.resource_locations import annotation_destination
from data.resource_storage import ResourceStore
from services.corpus_stats import _aggregate_annotated_shots, get_corpus_stats, get_top_silhouette_labels
from services.resource_publication import publish_resource
from tool.project_access import canonical_registry, enroll


def _write_annotations(project, media_type, filename, entries, media_id):
    enroll(project, approved=True)
    registry = canonical_registry(project)
    media = {"filename": filename, "media_id": media_id}
    metadata = project / "data/metadata" / f"{media_type}.json"
    metadata.parent.mkdir(parents=True, exist_ok=True)
    records = json.loads(metadata.read_text())["media"] if metadata.exists() else []
    metadata.write_text(json.dumps({"media": records + [media]}))
    for index, entry in enumerate(entries):
        if isinstance(entry, dict):
            if not isinstance(entry.get("shot"), dict):
                entry["shot"] = {}
            entry["shot"]["shot_id"] = f"{media_id}@f{index * 10:06d}-f{index * 10 + 9:06d}"
    path = annotation_destination(project, media, media_type)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(entries))
    ResourceStore(project, registry, approved=True).commit_annotation_layout(media, media_type, "media-first-v1")
    return media


def _publish_silhouette(project, media, media_type, field, label):
    registry = canonical_registry(project)
    record = {**media, "media_type": media_type, "filename_stem": Path(media["filename"]).stem,
              "shot_id": f'{media["media_id"]}@f000000-f000009', "frame": 5, "field": field, "label": label}
    key = hashlib.sha256((media["media_id"] + label).encode()).hexdigest()
    instance = ResourceStore(project, registry, approved=True).register_extractions(
        [{**record, "registration_key": key}])[0][1]
    image = project / f'{media["media_id"]}.png'
    Image.new("RGBA", (2, 2), (0, 0, 0, 255)).save(image)
    metadata = {**record, "instance_id": instance, "publication_contract": "media-first-v1",
                "resource_kind": "silhouettes", "bbox": [0, 0, 2, 2], "frame_size": [2, 2],
                "mask_area": 4, "sam_model": "fixture", "frame_match_model": "fixture", "source_frame": "frame:5"}
    publish_resource(project, registry, instance, "silhouettes", metadata, image, approved=True)


def _write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["Scene", "start_time", "end_time"])
        writer.writeheader()
        writer.writerows(rows)


class TestCorpusStats(unittest.TestCase):
    def test_shot_type_aggregation_matches_canonical_shot_total(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            _write_annotations(project, "movie", "film.mp4", [
                {"shot": {"annotation": {"type": value}}}
                for value in ("diegetic", "title", "", None, "untyped", "future-mode", 7)
            ] + ["malformed record"], "tmdb_1")
            _write_annotations(project, "gameplay", "game.mp4", [
                {"shot": {"annotation": {"type": value}}} for value in ("diegetic", "graphics", "   ")
            ], "game_fixture")
            aggregation = _aggregate_annotated_shots(project)
            self.assertEqual(aggregation["by_media_type"], {"movie": 7, "gameplay": 3})
            self.assertEqual(aggregation["total"], 10)
            self.assertEqual(aggregation["types"], [
                {"name": "<untyped>", "count": 4, "synthetic": True},
                {"name": "diegetic", "count": 2, "synthetic": False},
                {"name": "future-mode", "count": 1, "synthetic": False},
                {"name": "graphics", "count": 1, "synthetic": False},
                {"name": "title", "count": 1, "synthetic": False},
                {"name": "untyped", "count": 1, "synthetic": False},
            ])
            self.assertEqual(aggregation["total"], sum(item["count"] for item in aggregation["types"]))

    def test_shot_type_aggregation_omits_synthetic_bucket_when_all_typed(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            _write_annotations(project, "movie", "film.mp4", [
                {"shot": {"annotation": {"type": value}}} for value in ("title", "diegetic")
            ], "tmdb_1")
            self.assertEqual(_aggregate_annotated_shots(project)["types"], [
                {"name": "diegetic", "count": 1, "synthetic": False},
                {"name": "title", "count": 1, "synthetic": False},
            ])

    def test_shot_type_aggregation_all_untyped(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            _write_annotations(project, "gameplay", "game.mp4", [
                {"shot": {"annotation": {}}}, {"shot": {}}, {},
            ], "game_fixture")
            aggregation = _aggregate_annotated_shots(project)
            self.assertEqual(aggregation["types"], [{"name": "<untyped>", "count": 3, "synthetic": True}])
            self.assertEqual(aggregation["total"], 3)

    def test_corpus_stats_counts_and_top_labels(self):
        from data.index import save_vocabulary_fields
        from services.vocabulary_index import build_vocabulary_index
        from services.illustration_index import rebuild_index

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            first = _write_annotations(project, "movie", "Film One.mp4", [
                {"shot": {"annotation": {"animals": ["horse"], "objects": ["building"]}}},
                {"shot": {}},
            ], "tmdb_1")
            second = _write_annotations(project, "movie", "Film Two.mp4", [
                {"shot": {"annotation": {"animals": ["horse"], "objects": ["wagon"]}}},
            ], "tmdb_2")
            gameplay = _write_annotations(project, "gameplay", "Game Clip.mp4", [
                {"shot": {"annotation": {"objects": ["chair"]}}},
            ], "game_fixture")
            save_vocabulary_fields(project, ["animals", "objects"])
            vocabulary = build_vocabulary_index(project)
            _write_csv(project / "data/shotlists/movie/Film One.csv", [
                {"Scene": value, "start_time": "00:00:00.000", "end_time": "00:00:10.000"}
                for value in ("1", "1", "2")
            ])
            _write_csv(project / "data/shotlists/movie/Film Two.csv", [
                {"Scene": "9", "start_time": "00:00:00.000", "end_time": "00:00:12.000"},
            ])
            subtitles = project / "media/subtitles/movie/Film One.srt"
            subtitles.parent.mkdir(parents=True)
            subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
            _publish_silhouette(project, first, "movie", "animals", "horse")
            _publish_silhouette(project, second, "movie", "animals", "horse")
            _publish_silhouette(project, gameplay, "gameplay", "objects", "chair")
            stats = get_corpus_stats(project)
            self.assertEqual((stats["movie_videos"], stats["gameplay_videos"]), (2, 1))
            self.assertEqual(stats["vocabulary_terms"], vocabulary["meta"]["total_tokens"])
            self.assertEqual(stats["annotated_shots"], 4)
            self.assertEqual(stats["annotated_shot_types"], [{"name": "<untyped>", "count": 4, "synthetic": True}])
            self.assertEqual((stats["detected_scenes"], stats["subtitle_files"], stats["shotlists"]), (3, 1, 2))
            self.assertIsNone(stats["silhouette_objects"])
            self.assertIsNone(stats["silhouette_labels"])
            self.assertEqual(stats["silhouette_reason"], "illustration_index_missing")
            self.assertEqual(get_top_silhouette_labels(project), [])
            rebuild_index(project, "silhouettes", "movie")
            rebuild_index(project, "silhouettes", "gameplay")
            stats = get_corpus_stats(project)
            self.assertEqual((stats["silhouette_objects"], stats["silhouette_labels"]), (3, 2))
            self.assertEqual(stats["silhouette_state"], "ready")
            self.assertEqual(get_top_silhouette_labels(project, limit=2), [("horse", 2), ("chair", 1)])
            self.assertFalse((project / "data/silhouettes/catalog").exists())

    def test_motif_count_from_annotation_json(self):
        from services.corpus_stats import _count_motifs

        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            _write_annotations(project, "movie", "film.mp4", [
                {"shot": {"motif": "first"}}, {"shot": {"motif": "second"}}, {"shot": {}},
            ], "tmdb_1")
            self.assertEqual(_count_motifs(project).get("movie"), 2)


if __name__ == "__main__":
    unittest.main()
