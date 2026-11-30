"""Tests for the SQLite store."""
from __future__ import annotations
from datetime import datetime
from pathlib import Path
import tempfile

import pytest

from codedna.models import Attribution, AttributionLabel
from codedna.store import Store


class TestStore:
    def setup_method(self):
        # Use temp directory for isolated tests
        self.tmpdir = Path(tempfile.mkdtemp())
        self.store = Store(self.tmpdir / "test.db")

    def teardown_method(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_add_and_get(self):
        attr = Attribution(
            file=Path("test.py"),
            start_line=1,
            end_line=10,
            label=AttributionLabel.HUMAN,
            confidence=0.9,
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
        )
        rowid = self.store.add(attr)
        assert rowid > 0

        attrs = self.store.get_for_file(Path("test.py"))
        assert len(attrs) == 1
        assert attrs[0].file == Path("test.py")
        assert attrs[0].label == AttributionLabel.HUMAN

    def test_add_batch(self):
        attrs = [
            Attribution(file=Path("test.py"), start_line=1, end_line=5, label=AttributionLabel.HUMAN, confidence=0.9),
            Attribution(file=Path("test.py"), start_line=6, end_line=10, label=AttributionLabel.AI_GENERATED, confidence=0.85),
            Attribution(file=Path("other.py"), start_line=1, end_line=3, label=AttributionLabel.AMBIGUOUS, confidence=0.5),
        ]
        ids = self.store.add_batch(attrs)
        assert len(ids) == 3
        assert all(i > 0 for i in ids)

    def test_get_ratio_human_only(self):
        attrs = [
            Attribution(file=Path("test.py"), start_line=1, end_line=10, label=AttributionLabel.HUMAN, confidence=0.9),
            Attribution(file=Path("test.py"), start_line=11, end_line=20, label=AttributionLabel.HUMAN, confidence=0.8),
        ]
        self.store.add_batch(attrs)
        human, ai = self.store.get_ratio(Path("test.py"))
        assert human == 20
        assert ai == 0

    def test_get_ratio_ai_only(self):
        attrs = [
            Attribution(file=Path("test.py"), start_line=1, end_line=10, label=AttributionLabel.AI_GENERATED, confidence=0.9),
            Attribution(file=Path("test.py"), start_line=11, end_line=20, label=AttributionLabel.AI_MODIFIED, confidence=0.8),
        ]
        self.store.add_batch(attrs)
        human, ai = self.store.get_ratio(Path("test.py"))
        assert human == 0
        assert ai == 20

    def test_get_ratio_mixed(self):
        attrs = [
            Attribution(file=Path("test.py"), start_line=1, end_line=10, label=AttributionLabel.HUMAN, confidence=0.9),
            Attribution(file=Path("test.py"), start_line=11, end_line=20, label=AttributionLabel.AI_GENERATED, confidence=0.85),
            Attribution(file=Path("test.py"), start_line=21, end_line=25, label=AttributionLabel.AMBIGUOUS, confidence=0.5),
        ]
        self.store.add_batch(attrs)
        human, ai = self.store.get_ratio(Path("test.py"))
        assert human == 10
        assert ai == 15  # AI_GENERATED + AI_MODIFIED + AMBIGUOUS all count as AI

    def test_get_ratio_empty(self):
        human, ai = self.store.get_ratio(Path("nonexistent.py"))
        assert human == 0
        assert ai == 0

    def test_get_ratio_global(self):
        self.store.add(Attribution(file=Path("a.py"), start_line=1, end_line=5, label=AttributionLabel.HUMAN, confidence=0.9))
        self.store.add(Attribution(file=Path("b.py"), start_line=1, end_line=10, label=AttributionLabel.AI_GENERATED, confidence=0.85))
        human, ai = self.store.get_ratio()
        assert human == 5
        assert ai == 10

    def test_clear(self):
        self.store.add(Attribution(file=Path("test.py"), start_line=1, end_line=5, label=AttributionLabel.HUMAN, confidence=0.9))
        self.store.clear()
        attrs = self.store.get_for_file(Path("test.py"))
        assert len(attrs) == 0

    def test_get_all(self):
        self.store.add(Attribution(file=Path("a.py"), start_line=1, end_line=5, label=AttributionLabel.HUMAN, confidence=0.9))
        self.store.add(Attribution(file=Path("b.py"), start_line=1, end_line=10, label=AttributionLabel.AI_GENERATED, confidence=0.85))
        all_attrs = self.store.get_all()
        assert len(all_attrs) == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])