"""Tests for ML classifier module (comprehensive coverage)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from codedna.ai_code_classifier import (
    CodeBERTConfig,
    TrainingSample,
    ClassificationResult,
    ModelMetrics,
    AICodeClassifier,
    CodeBERTDataset,
    create_ai_classifier,
)
from codedna.classifier import ClassifierConfig, EditEvent
from codedna.models import AttributionLabel


class TestCodeBERTConfig:
    """Tests for CodeBERTConfig."""

    def test_defaults(self) -> None:
        cfg = CodeBERTConfig()
        assert cfg.model_name == "microsoft/codebert-base"
        assert cfg.max_length == 512
        assert cfg.hidden_size == 768
        assert cfg.num_labels == 4
        assert cfg.dropout == 0.1
        assert cfg.learning_rate == 2e-5


class TestTrainingSample:
    """Tests for TrainingSample dataclass."""

    def test_to_from_dict(self) -> None:
        sample = TrainingSample(
            code="def hello():\n    return 'world'",
            label=AttributionLabel.AI_GENERATED,
            file_path="test.py",
            start_line=1,
            end_line=2,
            metadata={"source": "test"},
        )
        data = sample.to_dict()
        restored = TrainingSample.from_dict(data)

        assert restored.code == sample.code
        assert restored.label == sample.label
        assert restored.file_path == sample.file_path
        assert restored.start_line == sample.start_line
        assert restored.end_line == sample.end_line
        assert restored.metadata == sample.metadata


class TestClassificationResult:
    """Tests for ClassificationResult dataclass."""

    def test_to_from_dict(self) -> None:
        result = ClassificationResult(
            file=Path("test.py"),
            start_line=1,
            end_line=10,
            label=AttributionLabel.AI_GENERATED,
            confidence=0.9,
            probabilities={"human": 0.05, "ai-generated": 0.9, "ai-modified": 0.03, "ambiguous": 0.02},
            model_used="codebert",
            metadata={"test": True},
        )
        data = result.to_dict()
        restored = ClassificationResult.from_dict(data)

        assert restored.file == result.file
        assert restored.start_line == result.start_line
        assert restored.end_line == result.end_line
        assert restored.label == result.label
        assert restored.confidence == result.confidence
        assert restored.probabilities == result.probabilities
        assert restored.model_used == result.model_used
        assert restored.metadata == result.metadata

    def test_to_attribution(self) -> None:
        result = ClassificationResult(
            file=Path("test.py"),
            start_line=1,
            end_line=10,
            label=AttributionLabel.AI_GENERATED,
            confidence=0.9,
            probabilities={"ai-generated": 0.9},
            model_used="codebert",
            metadata={"source_hint": "copilot"},
        )
        attr = result.to_attribution()

        assert attr.file == Path("test.py")
        assert attr.start_line == 1
        assert attr.end_line == 10
        assert attr.label == AttributionLabel.AI_GENERATED
        assert attr.confidence == 0.9
        assert attr.source_hint == "copilot"
        assert attr.metadata["model_used"] == "codebert"
        assert "probabilities" in attr.metadata


class TestModelMetrics:
    """Tests for ModelMetrics dataclass."""

    def test_to_from_dict(self) -> None:
        metrics = ModelMetrics(
            accuracy=0.95,
            precision={"human": 0.9, "ai-generated": 0.95, "ai-modified": 0.85, "ambiguous": 0.8},
            recall={"human": 0.9, "ai-generated": 0.95, "ai-modified": 0.85, "ambiguous": 0.8},
            f1={"human": 0.9, "ai-generated": 0.95, "ai-modified": 0.85, "ambiguous": 0.8},
            macro_f1=0.875,
            confusion_matrix=[[10, 0, 0, 0], [0, 10, 0, 0], [0, 0, 10, 0], [0, 0, 0, 10]],
            training_samples=100,
            validation_samples=20,
            epochs_trained=3,
            training_time_seconds=120.5,
            model_path="/path/to/model",
        )
        data = metrics.to_dict()
        restored = ModelMetrics.from_dict(data)

        assert restored.accuracy == metrics.accuracy
        assert restored.precision == metrics.precision
        assert restored.recall == metrics.recall
        assert restored.f1 == metrics.f1
        assert restored.macro_f1 == metrics.macro_f1
        assert restored.confusion_matrix == metrics.confusion_matrix
        assert restored.training_samples == metrics.training_samples
        assert restored.validation_samples == metrics.validation_samples
        assert restored.epochs_trained == metrics.epochs_trained
        assert restored.training_time_seconds == metrics.training_time_seconds
        assert restored.model_path == metrics.model_path


class TestCodeBERTDataset:
    """Tests for CodeBERTDataset."""

    def test_dataset_creation(self) -> None:
        samples = [
            TrainingSample(code="def test(): pass", label=AttributionLabel.HUMAN),
            TrainingSample(code="class Foo: pass", label=AttributionLabel.AI_GENERATED),
        ]

        try:
            from transformers import AutoTokenizer
            tokenizer = AutoTokenizer.from_pretrained("microsoft/codebert-base")
            dataset = CodeBERTDataset(samples, tokenizer, max_length=128)

            assert len(dataset) == 2
            item = dataset[0]
            assert "input_ids" in item
            assert "attention_mask" in item
            assert "labels" in item
            assert item["labels"].item() == 0
        except ImportError:
            pytest.skip("transformers not installed")


class TestAICodeClassifier:
    """Tests for AICodeClassifier class."""

    def setup_method(self) -> None:
        """Use heuristic-only mode for testing."""
        self.config = CodeBERTConfig()
        self.classifier = AICodeClassifier(self.config)

    def test_classify_heuristic(self) -> None:
        """Test heuristic classification path."""
        event = EditEvent(
            file=Path("test.py"),
            start_line=1,
            end_line=10,
            inserted_text="\n".join([f"line {i}" for i in range(15)]),
            deleted_text="",
            timestamp=1000,
            duration_ms=50,
            source_hint=None,
        )

        result = self.classifier.classify_heuristic(event)
        assert isinstance(result, ClassificationResult)
        assert result.model_used == "heuristic"
        assert result.label in AttributionLabel

    def test_classify_ensemble_fallback(self) -> None:
        """Test ensemble falls back to heuristic when model not loaded."""
        event = EditEvent(
            file=Path("test.py"),
            start_line=1,
            end_line=1,
            inserted_text="x = 1\n",
            deleted_text="",
            timestamp=1000,
            duration_ms=500,
            source_hint=None,
        )

        result = self.classifier.classify(event, model="ensemble")
        assert isinstance(result, ClassificationResult)
        assert result.model_used in ("heuristic", "ensemble")

    def test_classify_batch(self) -> None:
        """Test batch classification."""
        events = [
            EditEvent(
                file=Path("test.py"),
                start_line=1,
                end_line=1,
                inserted_text="x = 1\n",
                deleted_text="",
                timestamp=1000,
                duration_ms=500,
            ),
            EditEvent(
                file=Path("test.py"),
                start_line=2,
                end_line=2,
                inserted_text="y = 2\n",
                deleted_text="",
                timestamp=1100,
                duration_ms=500,
            ),
        ]

        results = self.classifier.classify_batch(events, model="heuristic")
        assert len(results) == 2
        for r in results:
            assert isinstance(r, ClassificationResult)

    def test_merge_adjacent(self) -> None:
        """Test merging adjacent regions with same label."""
        results = [
            ClassificationResult(
                file=Path("test.py"),
                start_line=1,
                end_line=5,
                label=AttributionLabel.AI_GENERATED,
                confidence=0.9,
                probabilities={"ai-generated": 0.9},
                model_used="codebert",
            ),
            ClassificationResult(
                file=Path("test.py"),
                start_line=6,
                end_line=10,
                label=AttributionLabel.AI_GENERATED,
                confidence=0.85,
                probabilities={"ai-generated": 0.85},
                model_used="codebert",
            ),
            ClassificationResult(
                file=Path("test.py"),
                start_line=11,
                end_line=15,
                label=AttributionLabel.HUMAN,
                confidence=0.8,
                probabilities={"human": 0.8},
                model_used="codebert",
            ),
        ]

        merged = self.classifier._merge_adjacent(results)
        assert len(merged) == 2
        assert merged[0].start_line == 1
        assert merged[0].end_line == 10
        assert merged[0].label == AttributionLabel.AI_GENERATED
        assert merged[1].start_line == 11
        assert merged[1].end_line == 15
        assert merged[1].label == AttributionLabel.HUMAN

    def test_predict_file(self) -> None:
        """Test file prediction with heuristic fallback."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("def hello():\n    return 'world'\n\nclass Foo:\n    pass\n")
            temp_path = Path(f.name)

        try:
            results = self.classifier.predict_file(temp_path, model="heuristic")
            assert len(results) > 0
            for r in results:
                assert isinstance(r, ClassificationResult)
                assert r.file == temp_path
        finally:
            temp_path.unlink()

    def test_invalid_model(self) -> None:
        """Test invalid model raises error."""
        event = EditEvent(
            file=Path("test.py"),
            start_line=1,
            end_line=1,
            inserted_text="x = 1\n",
            deleted_text="",
            timestamp=1000,
            duration_ms=500,
        )

        with pytest.raises(ValueError, match="Unknown model"):
            self.classifier.classify(event, model="invalid")


class TestCreateAIClassifier:
    """Tests for create_ai_classifier factory function."""

    def test_factory(self) -> None:
        classifier = create_ai_classifier(model="ensemble")
        assert isinstance(classifier, AICodeClassifier)

    def test_factory_with_model_path(self) -> None:
        classifier = create_ai_classifier(model_path="/tmp/model")
        assert classifier.config.model_path == "/tmp/model"


class TestTrainingDataLoading:
    """Tests for training data loading."""

    def test_load_jsonl(self) -> None:
        """Test loading training data from JSONL."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            jsonl_file = data_dir / "train.jsonl"

            samples = [
                {"code": "def human(): pass", "label": "human", "file_path": "human.py", "start_line": 1, "end_line": 1, "metadata": {}},
                {"code": "class AI: pass", "label": "ai-generated", "file_path": "ai.py", "start_line": 1, "end_line": 1, "metadata": {}},
            ]

            with jsonl_file.open("w") as f:
                for s in samples:
                    f.write(json.dumps(s) + "\n")

            config = CodeBERTConfig()
            classifier = AICodeClassifier(config)
            loaded = classifier._load_training_data(data_dir)

            assert len(loaded) == 2
            assert loaded[0].label == AttributionLabel.HUMAN
            assert loaded[1].label == AttributionLabel.AI_GENERATED

    def test_load_json(self) -> None:
        """Test loading training data from JSON."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            json_file = data_dir / "train.json"

            samples = [
                {"code": "def human(): pass", "label": "human"},
                {"code": "class AI: pass", "label": "ai-generated"},
            ]

            with json_file.open("w") as f:
                json.dump(samples, f)

            config = CodeBERTConfig()
            classifier = AICodeClassifier(config)
            loaded = classifier._load_training_data(data_dir)

            assert len(loaded) == 2

    def test_load_label_dirs(self) -> None:
        """Test loading training data from label directories."""
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)

            human_dir = data_dir / "human"
            human_dir.mkdir()
            (human_dir / "test1.py").write_text("def human1(): pass\n")
            (human_dir / "test2.py").write_text("def human2(): pass\n")

            ai_dir = data_dir / "ai-generated"
            ai_dir.mkdir()
            (ai_dir / "test3.py").write_text("class AI: pass\n")

            config = CodeBERTConfig()
            classifier = AICodeClassifier(config)
            loaded = classifier._load_training_data(data_dir)

            assert len(loaded) == 3
            human_count = sum(1 for s in loaded if s.label == AttributionLabel.HUMAN)
            ai_count = sum(1 for s in loaded if s.label == AttributionLabel.AI_GENERATED)
            assert human_count == 2
            assert ai_count == 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])