"""PyTorch port of ConvMHSA, the deep model published with the NGAFID maintenance dataset.

Source of the original model: the TensorFlow/Keras function ``get_mhsa_model`` in
``NGAFID_DATASET_TF_EXAMPLE.ipynb`` (cell 10) of https://github.com/hyang0129/NGAFIDDATASET,
described in Yang and Desell (2022), arXiv 2210.07317, section 4.2.4. ConvMHSA has the best
binary before/after accuracy in that paper's Table 2. See ``docs/published_benchmark.md``.

Layers, copied from the original (input of 4096 time steps by 23 sensors):

1. Five 1D convolutions, kernel 7, ReLU, "same" padding:
   128 filters stride 1, 128 stride 2, 256 stride 1, 256 stride 2, 512 stride 2.
   The three stride-2 layers cut 4096 time steps to 512.
2. Four Transformer encoder layers: model width 512, 8 heads (64 units per head), feed-forward
   width 1024, dropout 0.1, layer normalization after each residual sum (epsilon 1e-6).
   No positional encoding and no padding mask, as in the original.
3. Global average pooling over time, then one dense unit with a sigmoid.

The binary model has 10,153,857 trainable parameters, the same count as the Keras model.

Differences from the original, each listed in ``docs/published_benchmark.md``:

- Min-max scaling is fit on the training flights only. The original used minimums and
  maximums computed on all flights.
- Padding is filled with NaN before scaling, so padded steps become 0 after scaling, the same
  value given to missing readings. The original padded raw values with 0 before scaling.
- Training stops early on a validation split that the caller passes in. The original trained
  for a fixed number of epochs and kept the weights with the lowest loss on the test fold.
- One epoch is one pass over the training flights. The original used a fixed number of
  batches per epoch drawn from a repeated, shuffled dataset.
- The loss is computed from logits (``BCEWithLogitsLoss``), which equals sigmoid plus binary
  cross-entropy but is more stable in float32.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

MAX_LENGTH = 4096
"""Time steps kept per flight in the published benchmark: the last 4096 seconds."""

N_SENSORS = 23
"""Sensor channels in the NGAFID benchmark arrays."""

_CONV_LAYERS = ((128, 1), (128, 2), (256, 1), (256, 2), (512, 2))
"""(filters, stride) of the five convolutions in the original model. All use kernel size 7."""

_KERNEL_SIZE = 7


def prepare_sequences(flights: Sequence[np.ndarray], max_length: int = MAX_LENGTH) -> np.ndarray:
    """Cut or pad each flight to ``max_length`` time steps.

    Keeps the last ``max_length`` rows of each flight, as the original code does
    (``flight[-max_length:]``), and places them at the start of the output. Steps after the end
    of a shorter flight are filled with NaN, so ``SensorScaler`` ignores them when it is fit and
    sets them to 0 when it transforms.

    Args:
        flights: one array of shape (time_steps, n_sensors) per flight, in time order.
        max_length: number of time steps in the output.

    Returns:
        float32 array of shape (n_flights, max_length, n_sensors).
    """
    if len(flights) == 0:
        raise ValueError("flights is empty")
    n_sensors = flights[0].shape[1]
    out = np.full((len(flights), max_length, n_sensors), np.nan, dtype=np.float32)
    for i, flight in enumerate(flights):
        if flight.ndim != 2 or flight.shape[1] != n_sensors:
            raise ValueError(f"flight {i} has shape {flight.shape}, expected (t, {n_sensors})")
        kept = flight[-max_length:]
        out[i, : kept.shape[0]] = kept
    return out


class SensorScaler:
    """Per-sensor min-max scaling to [0, 1], fit on training flights only.

    The original benchmark scales each sensor with ``(x - min) / (max - min)`` and then replaces
    NaN with 0. This class does the same, but the minimum and maximum come only from the arrays
    passed to ``fit``. NaN values are ignored when fitting.
    """

    def __init__(self) -> None:
        self.mins_: np.ndarray | None = None
        self.ranges_: np.ndarray | None = None

    def fit(self, x: np.ndarray) -> SensorScaler:
        """Learn each sensor's minimum and range from x of shape (n, time_steps, n_sensors)."""
        _check_3d(x)
        flat = x.reshape(-1, x.shape[-1]).astype(np.float64)
        all_nan = np.isnan(flat).all(axis=0)
        mins = np.zeros(flat.shape[1])
        maxs = np.ones(flat.shape[1])
        if (~all_nan).any():
            mins[~all_nan] = np.nanmin(flat[:, ~all_nan], axis=0)
            maxs[~all_nan] = np.nanmax(flat[:, ~all_nan], axis=0)
        ranges = maxs - mins
        # A sensor with one constant value would divide by zero. Its scaled value becomes 0.
        ranges[ranges == 0] = 1.0
        self.mins_ = mins.astype(np.float32)
        self.ranges_ = ranges.astype(np.float32)
        return self

    def transform(self, x: np.ndarray) -> np.ndarray:
        """Scale x with the fitted values, then replace NaN with 0. Returns float32."""
        if self.mins_ is None or self.ranges_ is None:
            raise RuntimeError("SensorScaler is not fitted")
        _check_3d(x)
        if x.shape[-1] != self.mins_.shape[0]:
            raise ValueError(f"x has {x.shape[-1]} sensors, scaler has {self.mins_.shape[0]}")
        scaled = (x.astype(np.float32) - self.mins_) / self.ranges_
        return np.nan_to_num(scaled, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)


class _SamePadConv1d(nn.Module):
    """Conv1d with Keras "same" padding.

    Keras pads ``max((ceil(L / s) - 1) * s + k - L, 0)`` steps in total and puts the extra
    step on the right when the total is odd. PyTorch's ``padding="same"`` does not allow
    stride 2, so the padding is computed here.
    """

    def __init__(self, in_channels: int, out_channels: int, kernel_size: int, stride: int):
        super().__init__()
        self.kernel_size = kernel_size
        self.stride = stride
        self.conv = nn.Conv1d(in_channels, out_channels, kernel_size, stride=stride)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        length = x.shape[-1]
        out_length = -(-length // self.stride)
        total = max((out_length - 1) * self.stride + self.kernel_size - length, 0)
        x = F.pad(x, (total // 2, total - total // 2))
        return self.conv(x)


class _EncoderLayer(nn.Module):
    """One encoder layer of the original model (post-norm, as in BERT).

    out1 = LayerNorm(x + Dropout(MultiHeadAttention(x)))
    out2 = LayerNorm(out1 + Dropout(Dense(d_model)(ReLU(Dense(d_ff)(out1)))))
    """

    def __init__(self, d_model: int, n_heads: int, d_ff: int, dropout: float):
        super().__init__()
        self.attention = nn.MultiheadAttention(d_model, n_heads, batch_first=True)
        self.feed_forward = nn.Sequential(
            nn.Linear(d_model, d_ff), nn.ReLU(), nn.Linear(d_ff, d_model)
        )
        self.norm1 = nn.LayerNorm(d_model, eps=1e-6)
        self.norm2 = nn.LayerNorm(d_model, eps=1e-6)
        self.dropout1 = nn.Dropout(dropout)
        self.dropout2 = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        attended, _ = self.attention(x, x, x, need_weights=False)
        out1 = self.norm1(x + self.dropout1(attended))
        return self.norm2(out1 + self.dropout2(self.feed_forward(out1)))


class ConvMHSA(nn.Module):
    """The ConvMHSA network. Input (batch, time_steps, n_sensors); output one logit per flight.

    The defaults are the published sizes. Any number of time steps works, because there is no
    positional encoding and the output is averaged over time.
    """

    def __init__(
        self,
        n_sensors: int = N_SENSORS,
        d_model: int = 512,
        n_heads: int = 8,
        d_ff: int = 1024,
        n_layers: int = 4,
        dropout: float = 0.1,
    ):
        super().__init__()
        convs: list[nn.Module] = []
        in_channels = n_sensors
        for i, (filters, stride) in enumerate(_CONV_LAYERS):
            out_channels = d_model if i == len(_CONV_LAYERS) - 1 else filters
            convs += [_SamePadConv1d(in_channels, out_channels, _KERNEL_SIZE, stride), nn.ReLU()]
            in_channels = out_channels
        self.convs = nn.Sequential(*convs)
        self.encoders = nn.ModuleList(
            _EncoderLayer(d_model, n_heads, d_ff, dropout) for _ in range(n_layers)
        )
        self.head = nn.Linear(d_model, 1)
        self._init_like_keras()

    def _init_like_keras(self) -> None:
        # Keras defaults: Glorot uniform weights and zero biases for Conv1D and Dense.
        for module in self.modules():
            if isinstance(module, nn.Conv1d | nn.Linear):
                nn.init.xavier_uniform_(module.weight)
                nn.init.zeros_(module.bias)
            elif isinstance(module, nn.MultiheadAttention):
                # Keras builds query, key and value as three separate Dense layers.
                for block in module.in_proj_weight.chunk(3, dim=0):
                    nn.init.xavier_uniform_(block)
                nn.init.zeros_(module.in_proj_bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.convs(x.transpose(1, 2)).transpose(1, 2)  # (batch, time, d_model)
        for encoder in self.encoders:
            h = encoder(h)
        return self.head(h.mean(dim=1)).squeeze(-1)


def count_parameters(model: nn.Module) -> int:
    """Number of trainable parameters."""
    return sum(p.numel() for p in model.parameters() if p.requires_grad)


@dataclass
class TrainConfig:
    """Training settings. Defaults follow the published ConvMHSA run where one exists.

    learning_rate: 3e-5, Adam (paper section 4.2.5).
    batch_size: 128 (paper section 4.2.5). Lower it if a laptop runs out of memory.
    max_epochs: upper limit on passes over the training data. The paper used 200 epochs of
        200 batches each. Lower it to shorten training on a CPU.
    patience: stop after this many epochs without a lower validation loss. Not in the
        original, which kept the epoch with the lowest loss on its test fold.
    seed: seeds weight initialization, dropout and the batch order.
    device: "cpu" by default.
    num_threads: CPU threads for torch. None leaves the torch default.
    """

    learning_rate: float = 3e-5
    batch_size: int = 128
    max_epochs: int = 200
    patience: int = 20
    seed: int = 0
    device: str = "cpu"
    num_threads: int | None = None
    verbose: bool = False


@dataclass
class TrainHistory:
    """Per-epoch record of a training run."""

    train_loss: list[float] = field(default_factory=list)
    val_loss: list[float] = field(default_factory=list)
    epoch_seconds: list[float] = field(default_factory=list)
    best_epoch: int = -1
    stopped_early: bool = False


class ConvMHSAClassifier:
    """Fit and apply ConvMHSA on arrays of flights.

    Interface:
        fit(x_train, y_train, x_val, y_val): x arrays are float, shape
            (n_flights, time_steps, n_sensors), unscaled, NaN allowed (see
            ``prepare_sequences``). y arrays hold 1 for a flight before maintenance and 0 for a
            flight after maintenance. The validation split is chosen by the caller and is used
            only for early stopping.
        predict_proba(x): probability that each flight is before maintenance, shape
            (n_flights,).
    """

    def __init__(self, config: TrainConfig | None = None, **model_kwargs: Any):
        self.config = config or TrainConfig()
        self.model_kwargs = model_kwargs
        self.scaler: SensorScaler | None = None
        self.model: ConvMHSA | None = None
        self.history: TrainHistory | None = None

    def fit(
        self,
        x_train: np.ndarray,
        y_train: np.ndarray,
        x_val: np.ndarray,
        y_val: np.ndarray,
    ) -> ConvMHSAClassifier:
        cfg = self.config
        _check_3d(x_train)
        _check_3d(x_val)
        y_train = _check_labels(y_train, len(x_train))
        y_val = _check_labels(y_val, len(x_val))
        if cfg.num_threads is not None:
            torch.set_num_threads(cfg.num_threads)
        torch.manual_seed(cfg.seed)
        rng = np.random.default_rng(cfg.seed)
        device = torch.device(cfg.device)

        self.scaler = SensorScaler().fit(x_train)
        xt = torch.from_numpy(self.scaler.transform(x_train))
        xv = torch.from_numpy(self.scaler.transform(x_val))
        yt = torch.from_numpy(y_train)
        yv = torch.from_numpy(y_val)

        model = ConvMHSA(n_sensors=x_train.shape[-1], **self.model_kwargs).to(device)
        optimizer = torch.optim.Adam(model.parameters(), lr=cfg.learning_rate)
        loss_fn = nn.BCEWithLogitsLoss()
        history = TrainHistory()
        best_loss = float("inf")
        best_state = copy.deepcopy(model.state_dict())
        epochs_without_gain = 0

        for epoch in range(cfg.max_epochs):
            start = time.perf_counter()
            model.train()
            order = rng.permutation(len(xt))
            total, count = 0.0, 0
            for i in range(0, len(order), cfg.batch_size):
                idx = torch.from_numpy(order[i : i + cfg.batch_size])
                xb, yb = xt[idx].to(device), yt[idx].to(device)
                optimizer.zero_grad()
                loss = loss_fn(model(xb), yb)
                loss.backward()
                optimizer.step()
                total += loss.item() * len(idx)
                count += len(idx)
            history.train_loss.append(total / count)
            val_loss = _mean_loss(model, xv, yv, cfg.batch_size, device, loss_fn)
            history.val_loss.append(val_loss)
            history.epoch_seconds.append(time.perf_counter() - start)
            if cfg.verbose:
                print(
                    f"epoch {epoch + 1}: train loss {history.train_loss[-1]:.4f}, "
                    f"val loss {val_loss:.4f}, {history.epoch_seconds[-1]:.1f} s"
                )
            if val_loss < best_loss:
                best_loss = val_loss
                best_state = copy.deepcopy(model.state_dict())
                history.best_epoch = epoch
                epochs_without_gain = 0
            else:
                epochs_without_gain += 1
                if epochs_without_gain >= cfg.patience:
                    history.stopped_early = True
                    break

        model.load_state_dict(best_state)
        model.eval()
        self.model = model
        self.history = history
        return self

    def predict_proba(self, x: np.ndarray) -> np.ndarray:
        """Probability that each flight is before maintenance. Shape (n_flights,)."""
        if self.model is None or self.scaler is None:
            raise RuntimeError("ConvMHSAClassifier is not fitted")
        _check_3d(x)
        device = torch.device(self.config.device)
        xs = torch.from_numpy(self.scaler.transform(x))
        self.model.eval()
        out = []
        with torch.no_grad():
            for i in range(0, len(xs), self.config.batch_size):
                logits = self.model(xs[i : i + self.config.batch_size].to(device))
                out.append(torch.sigmoid(logits).cpu().numpy())
        return np.concatenate(out).astype(np.float64)


def _mean_loss(
    model: nn.Module,
    x: torch.Tensor,
    y: torch.Tensor,
    batch_size: int,
    device: torch.device,
    loss_fn: nn.Module,
) -> float:
    model.eval()
    total = 0.0
    with torch.no_grad():
        for i in range(0, len(x), batch_size):
            xb, yb = x[i : i + batch_size].to(device), y[i : i + batch_size].to(device)
            total += loss_fn(model(xb), yb).item() * len(xb)
    return total / len(x)


def _check_3d(x: np.ndarray) -> None:
    if not isinstance(x, np.ndarray) or x.ndim != 3:
        raise ValueError("expected a numpy array of shape (n_flights, time_steps, n_sensors)")
    if len(x) == 0:
        raise ValueError("array has no flights")


def _check_labels(y: np.ndarray, n: int) -> np.ndarray:
    y = np.asarray(y)
    if y.shape != (n,):
        raise ValueError(f"labels have shape {y.shape}, expected ({n},)")
    if not np.isin(y, (0, 1)).all():
        raise ValueError("labels must be 0 (after maintenance) or 1 (before maintenance)")
    return y.astype(np.float32)
