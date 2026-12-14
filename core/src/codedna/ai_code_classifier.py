"""AI code classifier using CodeBERT-style transformer for supervised AI vs human code classification."""

from __future__ import annotations

import json
import logging
import os
import pickle
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset
from transformers import AutoConfig, AutoModel, AutoTokenizer, PreTrainedModel, PreTrainedTokenizer

from .models import Attribution, AttributionLabel, ProvenanceRegion
from .store import Store
from .classifier import Classifier, ClassifierConfig, EditEvent

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CodeBERTConfig:
    """Configuration for CodeBERT classifier."""

    model_name: str = "microsoft/codebert-base"
    max_length: int = 512
    hidden_size: int = 768
    num_labels: int = 4  # HUMAN, AI_GENERATED, AI_MODIFIED, AMBIGUOUS
    dropout: float = 0.1
    learning_rate: float = 2e-5
    weight_decay: float = 0.01
    warmup_steps: int = 100
    device: str = "cuda" if torch.cuda.is_available() else "cpu"
    model_path: str | None = None  # Path to fine-tuned model


@dataclass(slots=True)
class TrainingSample:
    """A single training sample for the classifier."""

    code: str
    label: AttributionLabel
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "label": self.label.value,
            "file_path": self.file_path,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrainingSample:
        return cls(
            code=data["code"],
            label=AttributionLabel(data["label"]),
            file_path=data.get("file_path"),
            start_line=data.get("start_line"),
            end_line=data.get("end_line"),
            metadata=data.get("metadata", {}),
        )


@dataclass(slots=True)
class ClassificationResult:
    """Result of AI code classification."""

    file: Path
    start_line: int
    end_line: int
    label: AttributionLabel
    confidence: float
    probabilities: dict[str, float]  # Per-class probabilities
    model_used: str  # "codebert", "heuristic", "ensemble"
    timestamp: datetime = field(default_factory=datetime.now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __len__(self) -> int:
        return self.end_line - self.start_line + 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": str(self.file),
            "start_line": self.start_line,
            "end_line": self.end_line,
            "label": self.label.value,
            "confidence": self.confidence,
            "probabilities": self.probabilities,
            "model_used": self.model_used,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClassificationResult:
        return cls(
            file=Path(data["file"]),
            start_line=data["start_line"],
            end_line=data["end_line"],
            label=AttributionLabel(data["label"]),
            confidence=data["confidence"],
            probabilities=data["probabilities"],
            model_used=data["model_used"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            metadata=data.get("metadata", {}),
        )

    def to_attribution(self) -> Attribution:
        """Convert to Attribution for storage."""
        return Attribution(
            file=self.file,
            start_line=self.start_line,
            end_line=self.end_line,
            label=self.label,
            confidence=self.confidence,
            timestamp=self.timestamp,
            source_hint=self.metadata.get("source_hint"),
            metadata={
                **self.metadata,
                "probabilities": self.probabilities,
                "model_used": self.model_used,
            },
        )


@dataclass(slots=True)
class ModelMetrics:
    """Metrics for the trained model."""

    accuracy: float
    precision: dict[str, float]  # Per-class precision
    recall: dict[str, float]      # Per-class recall
    f1: dict[str, float]          # Per-class F1
    macro_f1: float
    confusion_matrix: list[list[int]]
    training_samples: int
    validation_samples: int
    epochs_trained: int
    training_time_seconds: float
    model_path: str
    timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "accuracy": self.accuracy,
            "precision": self.precision,
            "recall": self.recall,
            "f1": self.f1,
            "macro_f1": self.macro_f1,
            "confusion_matrix": self.confusion_matrix,
            "training_samples": self.training_samples,
            "validation_samples": self.validation_samples,
            "epochs_trained": self.epochs_trained,
            "training_time_seconds": self.training_time_seconds,
            "model_path": self.model_path,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ModelMetrics:
        return cls(
            accuracy=data["accuracy"],
            precision=data["precision"],
            recall=data["recall"],
            f1=data["f1"],
            macro_f1=data["macro_f1"],
            confusion_matrix=data["confusion_matrix"],
            training_samples=data["training_samples"],
            validation_samples=data["validation_samples"],
            epochs_trained=data["epochs_trained"],
            training_time_seconds=data["training_time_seconds"],
            model_path=data["model_path"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
        )


class CodeBERTDataset(Dataset):
    """PyTorch dataset for CodeBERT training."""

    def __init__(
        self,
        samples: list[TrainingSample],
        tokenizer: PreTrainedTokenizer,
        max_length: int = 512,
        label_to_id: dict[str, int] | None = None,
    ):
        self.samples = samples
        self.tokenizer = tokenizer
        self.max_length = max_length
        self.label_to_id = label_to_id or {
            "human": 0,
            "ai-generated": 1,
            "ai-modified": 2,
            "ambiguous": 3,
        }

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int) -> dict[str, torch.Tensor]:
        sample = self.samples[idx]
        encoding = self.tokenizer(
            sample.code,
            truncation=True,
            max_length=self.max_length,
            padding="max_length",
            return_tensors="pt",
        )
        return {
            "input_ids": encoding["input_ids"].squeeze(0),
            "attention_mask": encoding["attention_mask"].squeeze(0),
            "labels": torch.tensor(self.label_to_id[sample.label.value], dtype=torch.long),
        }


class CodeBERTClassifier(nn.Module):
    """CodeBERT-based classifier for AI vs human code detection."""

    def __init__(self, config: CodeBERTConfig):
        super().__init__()
        self.config = config
        self.label_to_id = {
            "human": 0,
            "ai-generated": 1,
            "ai-modified": 2,
            "ambiguous": 3,
        }
        self.id_to_label = {v: k for k, v in self.label_to_id.items()}

        # Load base model
        self.tokenizer = AutoTokenizer.from_pretrained(config.model_name)
        self.base_model = AutoModel.from_pretrained(config.model_name)

        # Classification head
        self.dropout = nn.Dropout(config.dropout)
        self.classifier = nn.Linear(config.hidden_size, config.num_labels)

        # Move to device
        self.to(config.device)
        self.eval()

    def forward(
        self,
        input_ids: torch.Tensor,
        attention_mask: torch.Tensor | None = None,
    ) -> torch.Tensor:
        outputs = self.base_model(input_ids=input_ids, attention_mask=attention_mask)
        # Use [CLS] token representation
        pooled_output = outputs.last_hidden_state[:, 0]
        pooled_output = self.dropout(pooled_output)
        logits = self.classifier(pooled_output)
        return logits

    @torch.no_grad()
    def predict(self, code: str) -> tuple[AttributionLabel, float, dict[str, float]]:
        """Predict label for a single code snippet."""
        self.eval()
        encoding = self.tokenizer(
            code,
            truncation=True,
            max_length=self.config.max_length,
            padding="max_length",
            return_tensors="pt",
        )
        input_ids = encoding["input_ids"].to(self.config.device)
        attention_mask = encoding["attention_mask"].to(self.config.device)

        logits = self.forward(input_ids, attention_mask)
        probs = torch.softmax(logits, dim=-1).cpu().numpy()[0]
        pred_id = int(probs.argmax())
        label = AttributionLabel(self.id_to_label[pred_id])
        confidence = float(probs[pred_id])

        prob_dict = {self.id_to_label[i]: float(probs[i]) for i in range(len(probs))}
        return label, confidence, prob_dict

    @torch.no_grad()
    def predict_batch(self, codes: list[str]) -> list[tuple[AttributionLabel, float, dict[str, float]]]:
        """Predict labels for a batch of code snippets."""
        self.eval()
        results = []
        for code in codes:
            results.append(self.predict(code))
        return results

    def save(self, path: str | Path) -> None:
        """Save model and tokenizer."""
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        self.base_model.save_pretrained(path)
        self.tokenizer.save_pretrained(path)
        # Save classifier head and config
        torch.save(
            {
                "classifier_state": self.classifier.state_dict(),
                "config": self.config,
                "label_to_id": self.label_to_id,
            },
            path / "classifier_head.pt",
        )

    @classmethod
    def load(cls, path: str | Path, device: str | None = None) -> CodeBERTClassifier:
        """Load model from path."""
        path = Path(path)
        # Load config (PyTorch 2.6+ requires weights_only=False for custom classes)
        checkpoint = torch.load(path / "classifier_head.pt", map_location="cpu", weights_only=False)
        config = checkpoint["config"]
        if device:
            config.device = device

        # Create model
        model = cls(config)
        model.base_model = AutoModel.from_pretrained(path)
        model.tokenizer = AutoTokenizer.from_pretrained(path)
        model.classifier.load_state_dict(checkpoint["classifier_state"])
        model.label_to_id = checkpoint["label_to_id"]
        model.id_to_label = {v: k for k, v in model.label_to_id.items()}
        model.to(config.device)
        model.eval()
        return model


class CodeBERTTrainer:
    """Trainer for CodeBERT classifier."""

    def __init__(self, model: CodeBERTClassifier, config: CodeBERTConfig):
        self.model = model
        self.config = config
        self.device = config.device
        self.model.to(self.device)

        self.optimizer = torch.optim.AdamW(
            self.model.parameters(),
            lr=config.learning_rate,
            weight_decay=config.weight_decay,
        )
        self.criterion = nn.CrossEntropyLoss()

    def train_epoch(self, dataloader: DataLoader) -> float:
        """Train for one epoch."""
        self.model.train()
        total_loss = 0.0
        for batch in dataloader:
            input_ids = batch["input_ids"].to(self.device)
            attention_mask = batch["attention_mask"].to(self.device)
            labels = batch["labels"].to(self.device)

            self.optimizer.zero_grad()
            logits = self.model(input_ids, attention_mask)
            loss = self.criterion(logits, labels)
            loss.backward()
            self.optimizer.step()

            total_loss += loss.item()
        return total_loss / len(dataloader)

    @torch.no_grad()
    def evaluate(self, dataloader: DataLoader) -> dict[str, Any]:
        """Evaluate model on validation set."""
        self.model.eval()
        all_preds = []
        all_labels = []
        total_loss = 0.0

        for batch in dataloader:
            input_ids = batch["input_ids"].to(self.device)
            attention_mask = batch["attention_mask"].to(self.device)
            labels = batch["labels"].to(self.device)

            logits = self.model(input_ids, attention_mask)
            loss = self.criterion(logits, labels)
            total_loss += loss.item()

            preds = logits.argmax(dim=-1).cpu().numpy()
            all_preds.extend(preds)
            all_labels.extend(labels.cpu().numpy())

        # Compute metrics
        from sklearn.metrics import accuracy_score, precision_recall_fscore_support, confusion_matrix

        accuracy = accuracy_score(all_labels, all_preds)
        precision, recall, f1, _ = precision_recall_fscore_support(
            all_labels, all_preds, average=None, zero_division=0
        )
        macro_f1 = f1.mean()
        cm = confusion_matrix(all_labels, all_preds)

        label_names = ["human", "ai-generated", "ai-modified", "ambiguous"]
        return {
            "loss": total_loss / len(dataloader),
            "accuracy": accuracy,
            "precision": {label_names[i]: float(precision[i]) for i in range(len(precision))},
            "recall": {label_names[i]: float(recall[i]) for i in range(len(recall))},
            "f1": {label_names[i]: float(f1[i]) for i in range(len(f1))},
            "macro_f1": float(macro_f1),
            "confusion_matrix": cm.tolist(),
        }

    def train(
        self,
        train_loader: DataLoader,
        val_loader: DataLoader | None = None,
        epochs: int = 3,
    ) -> ModelMetrics:
        """Full training loop."""
        import time

        start_time = time.time()
        best_macro_f1 = 0.0
        best_model_state = None

        for epoch in range(epochs):
            train_loss = self.train_epoch(train_loader)
            logger.info(f"Epoch {epoch + 1}/{epochs} - Train Loss: {train_loss:.4f}")

            if val_loader:
                metrics = self.evaluate(val_loader)
                logger.info(
                    f"Epoch {epoch + 1}/{epochs} - Val Loss: {metrics['loss']:.4f}, "
                    f"Acc: {metrics['accuracy']:.4f}, Macro F1: {metrics['macro_f1']:.4f}"
                )
                if metrics["macro_f1"] > best_macro_f1:
                    best_macro_f1 = metrics["macro_f1"]
                    best_model_state = {
                        "classifier_state": self.model.classifier.state_dict(),
                        "base_model_state": self.model.base_model.state_dict(),
                    }

        training_time = time.time() - start_time

        # Load best model if validation was used
        if best_model_state:
            self.model.classifier.load_state_dict(best_model_state["classifier_state"])
            self.model.base_model.load_state_dict(best_model_state["base_model_state"])

        # Final evaluation
        final_metrics = self.evaluate(val_loader) if val_loader else {"accuracy": 0, "macro_f1": 0, "precision": {}, "recall": {}, "f1": {}, "confusion_matrix": []}

        return ModelMetrics(
            accuracy=final_metrics["accuracy"],
            precision=final_metrics["precision"],
            recall=final_metrics["recall"],
            f1=final_metrics["f1"],
            macro_f1=final_metrics["macro_f1"],
            confusion_matrix=final_metrics["confusion_matrix"],
            training_samples=len(train_loader.dataset),
            validation_samples=len(val_loader.dataset) if val_loader else 0,
            epochs_trained=epochs,
            training_time_seconds=training_time,
            model_path=self.config.model_path or "",
        )


class AICodeClassifier:
    """Main classifier combining CodeBERT, heuristic, and ensemble modes."""

    def __init__(
        self,
        config: CodeBERTConfig | None = None,
        heuristic_config: ClassifierConfig | None = None,
        model_path: str | None = None,
    ):
        self.config = config or CodeBERTConfig()
        if model_path:
            self.config.model_path = model_path

        self.heuristic = Classifier(heuristic_config or ClassifierConfig())
        self.store = Store()

        self._codebert: CodeBERTClassifier | None = None
        self._model_loaded = False

    def _load_codebert(self) -> CodeBERTClassifier:
        """Lazy load CodeBERT model."""
        if self._model_loaded:
            return self._codebert

        if self.config.model_path and Path(self.config.model_path).exists():
            logger.info(f"Loading fine-tuned CodeBERT from {self.config.model_path}")
            self._codebert = CodeBERTClassifier.load(self.config.model_path, self.config.device)
        else:
            logger.info(f"Loading base CodeBERT model: {self.config.model_name}")
            self._codebert = CodeBERTClassifier(self.config)

        self._model_loaded = True
        return self._codebert

    def classify_code_bert(
        self,
        code: str,
        file: Path | None = None,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> ClassificationResult:
        """Classify code using CodeBERT model."""
        model = self._load_codebert()
        label, confidence, probs = model.predict(code)

        if end_line is None:
            end_line = start_line + code.count("\n")

        return ClassificationResult(
            file=file or Path("unknown"),
            start_line=start_line,
            end_line=end_line,
            label=label,
            confidence=confidence,
            probabilities=probs,
            model_used="codebert",
            metadata={"code_length": len(code)},
        )

    def classify_heuristic(self, event: EditEvent) -> ClassificationResult:
        """Classify using heuristic classifier."""
        attr = self.heuristic.classify(event)
        return ClassificationResult(
            file=attr.file,
            start_line=attr.start_line,
            end_line=attr.end_line,
            label=attr.label,
            confidence=attr.confidence,
            probabilities={attr.label.value: attr.confidence},
            model_used="heuristic",
            metadata=attr.metadata,
        )

    def classify_ensemble(
        self,
        event: EditEvent,
        codebert_weight: float = 0.7,
    ) -> ClassificationResult:
        """Classify using ensemble of CodeBERT and heuristic."""
        # Get heuristic result
        heuristic_result = self.classify_heuristic(event)

        # Get CodeBERT result
        codebert_result = self.classify_code_bert(
            event.inserted_text,
            file=event.file,
            start_line=event.start_line,
            end_line=event.end_line,
        )

        # Combine probabilities
        combined_probs = {}
        all_labels = set(heuristic_result.probabilities.keys()) | set(codebert_result.probabilities.keys())
        for label in all_labels:
            h_prob = heuristic_result.probabilities.get(label, 0.0)
            c_prob = codebert_result.probabilities.get(label, 0.0)
            combined_probs[label] = (1 - codebert_weight) * h_prob + codebert_weight * c_prob

        # Get final prediction
        final_label_str = max(combined_probs, key=combined_probs.get)
        final_label = AttributionLabel(final_label_str)
        final_confidence = combined_probs[final_label_str]

        return ClassificationResult(
            file=event.file,
            start_line=event.start_line,
            end_line=event.end_line,
            label=final_label,
            confidence=final_confidence,
            probabilities=combined_probs,
            model_used="ensemble",
            metadata={
                "heuristic": heuristic_result.to_dict(),
                "codebert": codebert_result.to_dict(),
                "codebert_weight": codebert_weight,
            },
        )

    def classify(
        self,
        event: EditEvent,
        model: str = "ensemble",
        codebert_weight: float = 0.7,
    ) -> ClassificationResult:
        """Main classification entry point."""
        if model == "codebert":
            return self.classify_code_bert(event.inserted_text, event.file, event.start_line, event.end_line)
        elif model == "heuristic":
            return self.classify_heuristic(event)
        elif model == "ensemble":
            return self.classify_ensemble(event, codebert_weight)
        else:
            raise ValueError(f"Unknown model: {model}")

    def classify_batch(
        self,
        events: list[EditEvent],
        model: str = "ensemble",
        codebert_weight: float = 0.7,
    ) -> list[ClassificationResult]:
        """Classify a batch of events."""
        return [self.classify(e, model, codebert_weight) for e in events]

    def predict_file(
        self,
        file: Path,
        model: str = "ensemble",
        codebert_weight: float = 0.7,
    ) -> list[ClassificationResult]:
        """Predict attributions for an entire file by analyzing its content."""
        content = file.read_text(encoding="utf-8")
        lines = content.split("\n")

        # Simple sliding window approach - in practice, use AST-based chunking
        results = []
        window_size = 50
        stride = 25

        for i in range(0, len(lines), stride):
            window_lines = lines[i : i + window_size]
            if not window_lines:
                continue
            code = "\n".join(window_lines)
            if not code.strip():
                continue

            start = i + 1
            end = min(i + window_size, len(lines))

            event = EditEvent(
                file=file,
                start_line=start,
                end_line=end,
                inserted_text=code,
                deleted_text="",
                timestamp=0,
                duration_ms=0,
                source_hint=None,
            )
            result = self.classify(event, model, codebert_weight)
            results.append(result)

        # Merge adjacent regions with same label (similar to heuristic classifier)
        return self._merge_adjacent(results)

    def _merge_adjacent(self, results: list[ClassificationResult]) -> list[ClassificationResult]:
        """Merge adjacent regions with same label."""
        if not results:
            return []

        merged = [results[0]]
        for result in results[1:]:
            last = merged[-1]
            if (
                result.start_line == last.end_line + 1
                and result.label == last.label
                and abs(result.confidence - last.confidence) < 0.2
            ):
                last.end_line = result.end_line
                last.confidence = (last.confidence + result.confidence) / 2
                # Average probabilities
                for k in last.probabilities:
                    if k in result.probabilities:
                        last.probabilities[k] = (last.probabilities[k] + result.probabilities[k]) / 2
            else:
                merged.append(result)
        return merged

    def train_classifier(
        self,
        data_dir: Path,
        epochs: int = 3,
        batch_size: int = 16,
        val_split: float = 0.2,
    ) -> ModelMetrics:
        """Train CodeBERT classifier on labeled data."""
        # Load training samples
        samples = self._load_training_data(data_dir)
        if not samples:
            raise ValueError(f"No training data found in {data_dir}")

        # Split train/val
        import random

        random.shuffle(samples)
        split_idx = int(len(samples) * (1 - val_split))
        train_samples = samples[:split_idx]
        val_samples = samples[split_idx:]

        logger.info(f"Training samples: {len(train_samples)}, Validation samples: {len(val_samples)}")

        # Create model and datasets
        model = CodeBERTClassifier(self.config)
        train_dataset = CodeBERTDataset(train_samples, model.tokenizer, self.config.max_length)
        val_dataset = CodeBERTDataset(val_samples, model.tokenizer, self.config.max_length)

        train_loader = DataLoader(train_dataset, batch_size=batch_size, shuffle=True)
        val_loader = DataLoader(val_dataset, batch_size=batch_size, shuffle=False)

        # Train
        trainer = CodeBERTTrainer(model, self.config)
        metrics = trainer.train(train_loader, val_loader, epochs)

        # Save model
        if self.config.model_path:
            model.save(self.config.model_path)
            metrics.model_path = self.config.model_path
            logger.info(f"Model saved to {self.config.model_path}")

        # Save metrics
        metrics_path = Path(self.config.model_path or ".") / "metrics.json"
        metrics_path.write_text(json.dumps(metrics.to_dict(), indent=2))

        return metrics

    def _load_training_data(self, data_dir: Path) -> list[TrainingSample]:
        """Load training samples from directory."""
        samples = []
        data_dir = Path(data_dir)

        # Support JSONL format
        for jsonl_file in data_dir.glob("*.jsonl"):
            with jsonl_file.open() as f:
                for line in f:
                    if line.strip():
                        data = json.loads(line)
                        samples.append(TrainingSample.from_dict(data))

        # Support JSON format
        for json_file in data_dir.glob("*.json"):
            with json_file.open() as f:
                data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        samples.append(TrainingSample.from_dict(item))
                else:
                    samples.append(TrainingSample.from_dict(data))

        # Support directory structure: data_dir/label/*.py
        for label in AttributionLabel:
            label_dir = data_dir / label.value
            if label_dir.exists():
                for py_file in label_dir.glob("*.py"):
                    code = py_file.read_text(encoding="utf-8")
                    samples.append(TrainingSample(code=code, label=label, file_path=str(py_file)))

        return samples

    def get_model_metrics(self) -> ModelMetrics | None:
        """Get metrics for the current model."""
        if not self.config.model_path:
            return None
        metrics_path = Path(self.config.model_path) / "metrics.json"
        if metrics_path.exists():
            return ModelMetrics.from_dict(json.loads(metrics_path.read_text()))
        return None

    def save_attributions(self, results: list[ClassificationResult]) -> list[int]:
        """Save classification results to store."""
        attributions = [r.to_attribution() for r in results]
        return self.store.add_batch(attributions)


def create_ai_classifier(
    model: str = "ensemble",
    model_path: str | None = None,
    codebert_config: CodeBERTConfig | None = None,
    heuristic_config: ClassifierConfig | None = None,
) -> AICodeClassifier:
    """Factory to create AI code classifier."""
    config = codebert_config or CodeBERTConfig()
    if model_path:
        config.model_path = model_path
    return AICodeClassifier(config, heuristic_config, model_path)